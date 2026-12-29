"""真实模型评测专用跨进程累计控费模块（backend/evals/budget.py）。

设计目的（任务书五）：
- 常驻服务使用内存/Redis 计数，而评测 CLI 每次启动都会新建独立进程，容易在多次试跑/完整集/专项集/
  失败重试/进程重启间重置预算。
- 本模块通过持久化 JSON 账本（加锁原子写入，单位为整数微元，1 元 = 1,000,000 微元）强制跨进程累计限额：
  1. 单价缺失或 <= 0 时直接拒绝调用；
  2. 每次调用前按保守最坏费用（消息字节 + 工具 Schema + 最大输出 Token）预留额度，余量不足即停；
  3. 收到真实 usage 后按实际 Token 结算并释放差额；缺失用量、超时、异常重试一律保守保留预留额；
  4. 绝不放宽常驻服务 llm_limits 限额。
"""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import time
from typing import Any
from uuid import uuid4

MICRO_YUAN_PER_YUAN = 1_000_000


class EvalBudgetExceeded(RuntimeError):
    """评测累计预算不足或计价信息不合法，强制停止后续付费模型调用。"""


def micro_cost(input_tokens: int, output_tokens: int, input_yuan_per_m: float, output_yuan_per_m: float) -> int:
    """按每百万 Token 单价计算整数微元费用（向上取整，保守不低估）。"""
    if not all(math.isfinite(rate) and rate > 0 for rate in (input_yuan_per_m, output_yuan_per_m)):
        raise EvalBudgetExceeded("模型计价单价缺失或非正数，无法可靠控费，已停止调用")
    raw = input_tokens * float(input_yuan_per_m) + output_tokens * float(output_yuan_per_m)
    return int(raw) if raw == int(raw) else int(raw) + 1


def estimate_worst_case_micro(
    messages: list[Any],
    schema_bytes: int,
    max_output_tokens: int,
    input_yuan_per_m: float,
    output_yuan_per_m: float,
) -> int:
    """按 UTF-8 字节数（保守上界）+ 工具 Schema + 最大输出 Token 计算单次最坏预留费用（微元）。"""
    size = max(0, int(schema_bytes)) + 512
    for msg in messages:
        content = getattr(msg, "content", msg)
        if isinstance(content, str):
            text = content
        else:
            text = json.dumps(content, ensure_ascii=False, default=str)
        size += 96 + len(text.encode("utf-8"))
        tool_calls = getattr(msg, "tool_calls", None) or []
        if tool_calls:
            size += len(json.dumps(tool_calls, ensure_ascii=False, default=str).encode("utf-8"))
    return micro_cost(size, int(max_output_tokens), input_yuan_per_m, output_yuan_per_m)


class PersistentEvalBudget:
    """基于本地 JSON 账本 + 排他锁文件的跨进程评测累计预算控制器。"""

    def __init__(
        self,
        ledger_path: Path,
        budget_yuan: float,
        input_yuan_per_m: float,
        output_yuan_per_m: float,
    ):
        if not math.isfinite(budget_yuan) or budget_yuan <= 0:
            raise EvalBudgetExceeded("评测总预算上限必须大于 0 元")
        if not all(math.isfinite(rate) and rate > 0 for rate in (input_yuan_per_m, output_yuan_per_m)):
            raise EvalBudgetExceeded("输入/输出计价单价必须大于 0 元/百万 Token")
        self.ledger_path = Path(ledger_path)
        self.lock_path = self.ledger_path.with_suffix(self.ledger_path.suffix + ".lock")
        self.cap_micro = int(Decimal(str(budget_yuan)) * MICRO_YUAN_PER_YUAN)
        if self.cap_micro < 1:
            raise EvalBudgetExceeded("评测总预算不足 1 微元")
        self.input_yuan_per_m = float(input_yuan_per_m)
        self.output_yuan_per_m = float(output_yuan_per_m)

    @contextmanager
    def _file_lock(self, timeout_s: float = 10.0):
        """使用操作系统级文件锁（进程崩溃/强杀自动释放，杜绝僵死 .lock 文件）。"""
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + timeout_s
        fp = open(self.lock_path, "a+b")
        locked = False
        try:
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt
                        fp.seek(0)
                        msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise EvalBudgetExceeded(f"获取评测预算账本锁超时：{self.lock_path}") from None
                    time.sleep(0.05)
            yield
        finally:
            if locked:
                try:
                    if os.name == "nt":
                        import msvcrt
                        fp.seek(0)
                        msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            fp.close()

    def _load(self) -> dict[str, Any]:
        if not self.ledger_path.exists():
            return {
                "cap_micro": self.cap_micro,
                "charged_micro": 0,
                "held_micro": 0,
                "reservations": {},
                "requests": 0,
                "settled_requests": 0,
                "missing_usage_requests": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "runs": 0,
            }
        data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        # 不允许后续进程通过传更大的 --budget-yuan 突破历史账本已记录的更严格上限
        if "cap_micro" in data:
            self.cap_micro = min(self.cap_micro, int(data["cap_micro"]))
        # 持锁期间立即保存收紧的上限，即使本次预留被拒绝也不能在重启后回退。
        if data.get("cap_micro") != self.cap_micro:
            data["cap_micro"] = self.cap_micro
            self._save(data)
        return data

    def _save(self, data: dict[str, Any]) -> None:
        tmp = self.ledger_path.with_suffix(self.ledger_path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.ledger_path)

    def reserve(self, amount_micro: int, label: str = "") -> str:
        """在发起单次模型请求前预留最坏费用；余额不足立即抛 EvalBudgetExceeded。"""
        if amount_micro <= 0:
            raise EvalBudgetExceeded("预留费用必须为正整数微元")
        with self._file_lock():
            data = self._load()
            used = int(data["charged_micro"]) + int(data["held_micro"])
            if used + amount_micro > self.cap_micro:
                if not self.ledger_path.exists():
                    self._save(data)
                remain = max(0, self.cap_micro - used) / MICRO_YUAN_PER_YUAN
                need = amount_micro / MICRO_YUAN_PER_YUAN
                raise EvalBudgetExceeded(
                    f"评测累计预算不足：剩余 {remain:.6f} 元，本次最坏预留需 {need:.6f} 元（已停止调用）"
                )
            ticket = uuid4().hex
            data["held_micro"] = int(data["held_micro"]) + amount_micro
            data["requests"] = int(data["requests"]) + 1
            data["reservations"][ticket] = {"amount_micro": amount_micro, "label": label}
            self._save(data)
            return ticket

    def settle(self, ticket: str, input_tokens: int | None, output_tokens: int | None) -> None:
        """收到真实用量时按实际费用结算并释放差额；缺失用量时保守保留预留额。"""
        with self._file_lock():
            data = self._load()
            item = data["reservations"].pop(ticket, None)
            if not item:
                return
            held_amt = int(item["amount_micro"])
            if (
                type(input_tokens) is int
                and type(output_tokens) is int
                and input_tokens > 0
                and output_tokens >= 0
            ):
                charged = micro_cost(
                    input_tokens, output_tokens, self.input_yuan_per_m, self.output_yuan_per_m
                )
                data["held_micro"] = max(0, int(data["held_micro"]) - held_amt)
                data["charged_micro"] = int(data["charged_micro"]) + charged
                data["settled_requests"] = int(data["settled_requests"]) + 1
                data["input_tokens"] = int(data["input_tokens"]) + input_tokens
                data["output_tokens"] = int(data["output_tokens"]) + output_tokens
            else:
                # 缺失用量、超时或失败重试：保守计入已预留金额，绝不退回制造超支风险
                data["missing_usage_requests"] = int(data["missing_usage_requests"]) + 1
            self._save(data)

    def mark_missing_usage(self, ticket: str) -> None:
        """显式标记超时/异常未返回用量，保留预留额作为保守已用额度。"""
        self.settle(ticket, None, None)

    def snapshot(self) -> dict[str, Any]:
        """返回脱敏后的累计预算快照，供评测报告记录。"""
        with self._file_lock():
            data = self._load()
            charged = int(data["charged_micro"])
            held = int(data["held_micro"])
            return {
                "ledger_path": str(self.ledger_path.name),
                "cap_yuan": round(self.cap_micro / MICRO_YUAN_PER_YUAN, 6),
                "charged_yuan": round(charged / MICRO_YUAN_PER_YUAN, 6),
                "held_yuan": round(held / MICRO_YUAN_PER_YUAN, 6),
                "total_committed_yuan": round((charged + held) / MICRO_YUAN_PER_YUAN, 6),
                "remaining_yuan": round(max(0, self.cap_micro - charged - held) / MICRO_YUAN_PER_YUAN, 6),
                "requests": int(data["requests"]),
                "settled_requests": int(data["settled_requests"]),
                "missing_usage_requests": int(data["missing_usage_requests"]),
                "input_tokens": int(data["input_tokens"]),
                "output_tokens": int(data["output_tokens"]),
            }
