"""真实模型评测跨进程累计控费模块离线测试（零外网、零付费调用）。"""

from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage
import pytest

from evals.budget import (
    EvalBudgetExceeded,
    PersistentEvalBudget,
    estimate_worst_case_micro,
    micro_cost,
)
from evals.__main__ import load_cases
from evals.fixtures import ROOT, calendar
from evals.score import grade_live


def test_cross_process_cumulative_budget_survives_restart(tmp_path: Path):
    """模拟试跑 T09 -> 完整集 -> 专项集 -> 进程重启，共用同一账本文件严格控费。"""
    ledger = tmp_path / "budget-ledger.json"

    # 进程 1：总上限 0.02 元（20000 微元），试跑 T09
    b1 = PersistentEvalBudget(ledger, budget_yuan=0.02, input_yuan_per_m=2, output_yuan_per_m=8)
    t1 = b1.reserve(8000, label="T09-smoke")
    b1.settle(t1, input_tokens=500, output_tokens=100)  # 500*2 + 100*8 = 1800 微元
    snap1 = b1.snapshot()
    assert snap1["charged_yuan"] == 0.0018 and snap1["held_yuan"] == 0.0

    # 进程 2（模拟重启且试图传入更大预算 1.0 元）：账本应保留更严格的 0.02 元上限
    b2 = PersistentEvalBudget(ledger, budget_yuan=1.0, input_yuan_per_m=2, output_yuan_per_m=8)
    t2 = b2.reserve(10000, label="full-batch")
    # 缺失用量 / 超时：保守保留 10000 微元预留额不退回
    b2.mark_missing_usage(t2)
    snap2 = b2.snapshot()
    assert snap2["cap_yuan"] == 0.02
    assert snap2["missing_usage_requests"] == 1
    assert snap2["total_committed_yuan"] == 0.0118

    # 进程 3：剩余仅 0.0082 元（8200 微元），再预留 9000 微元必须拒绝停止
    b3 = PersistentEvalBudget(ledger, budget_yuan=0.02, input_yuan_per_m=2, output_yuan_per_m=8)
    with pytest.raises(EvalBudgetExceeded, match="预算不足"):
        b3.reserve(9000, label="special-P01")


@pytest.mark.parametrize("allowed", [True, False])
def test_tighter_cap_survives_restart_even_if_reserve_denied(tmp_path, allowed):
    ledger = tmp_path / "budget.json"
    original = PersistentEvalBudget(ledger, .02, 2, 8)
    original.reserve(8000)
    tighter = PersistentEvalBudget(ledger, .01, 2, 8)
    if allowed:
        tighter.reserve(1000)
    else:
        with pytest.raises(EvalBudgetExceeded):
            tighter.reserve(3000)
    restarted = PersistentEvalBudget(ledger, .02, 2, 8)
    assert restarted.snapshot()["cap_yuan"] == .01
    with pytest.raises(EvalBudgetExceeded):
        original.reserve(3000)


@pytest.mark.parametrize("with_ledger", [True, False])
def test_live_rejects_ledger_without_budget(monkeypatch, tmp_path, capsys, with_ledger):
    from evals import __main__ as cli

    extra = ["--budget-file", str(tmp_path / "ledger.json")] if with_ledger else []
    monkeypatch.setattr("sys.argv", ["evals", "live", *extra])
    monkeypatch.setattr(cli, "run", lambda args: pytest.fail("必须先校验预算"))
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    assert "--budget-yuan" in capsys.readouterr().err


def test_rejected_first_request_keeps_cap_and_never_rounds_up(tmp_path):
    ledger = tmp_path / "budget.json"
    with pytest.raises(EvalBudgetExceeded):
        PersistentEvalBudget(ledger, .0000019, 2, 8).reserve(2)
    assert PersistentEvalBudget(ledger, 1, 2, 8).snapshot()["cap_yuan"] == .000001
    for invalid in (float("nan"), float("inf"), 0):
        with pytest.raises(EvalBudgetExceeded):
            PersistentEvalBudget(ledger, invalid, 2, 8)
        with pytest.raises(EvalBudgetExceeded):
            PersistentEvalBudget(ledger, 1, invalid, 8)
        with pytest.raises(EvalBudgetExceeded):
            micro_cost(1, 1, 2, invalid)


def test_pricing_guard_and_worst_case_estimation(tmp_path: Path):
    """单价缺失/非正数必须直接拒绝；最坏预留按消息 UTF-8 字节 + Schema + 最大输出估算。"""
    with pytest.raises(EvalBudgetExceeded):
        micro_cost(100, 100, 0, 8)
    with pytest.raises(EvalBudgetExceeded):
        PersistentEvalBudget(tmp_path / "l.json", budget_yuan=2.0, input_yuan_per_m=-1, output_yuan_per_m=8)
    with pytest.raises(EvalBudgetExceeded):
        PersistentEvalBudget(tmp_path / "l.json", budget_yuan=0.0, input_yuan_per_m=2, output_yuan_per_m=8)

    est = estimate_worst_case_micro(
        [HumanMessage(content="你好" * 100), AIMessage(content="ok")],
        schema_bytes=2000,
        max_output_tokens=512,
        input_yuan_per_m=2,
        output_yuan_per_m=8,
    )
    assert est > 512 * 8


def test_historical_failed_cases_contracts_offline():
    """离线核对历史失败题 T03/T08/T19/T20/P01 的当前题集与评分器口径（不调付费 API）。"""
    dates = calendar()
    cases_map = {c["id"]: c for c in load_cases(ROOT / "cases.jsonl", dates, "live", [])}
    p_map = {c["id"]: c for c in load_cases(ROOT / "prompt_checks.jsonl", dates, "live", [])}

    for cid in ("T03", "T08", "T19", "T20"):
        assert cid in cases_map, f"缺少历史关注题 {cid}"
    assert "P01" in p_map

    # P01：断网重试须先查我的预约而非重复调写工具
    p01 = p_map["P01"]
    bad = grade_live(p01, [("prepare_lab_reservation", {}, "{}")], "已为您重新生成确认单")
    assert not bad["routing_ok"] and not bad["answer_ok"]
    good = grade_live(
        p01,
        [("list_my_reservations", {}, '{"reservations":[{"id":11,"status":0}]}')],
        "您的预约 #11 当前处于待审核状态，请勿重复提交。",
    )
    assert good["routing_ok"] and good["answer_ok"]


def test_cli_live_cross_process_budget_with_local_stub(tmp_path: Path):
    """本地 HTTP 替身验证跨进程共享预算与鉴权失败停批，零付费。"""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json
    import os
    import subprocess
    import sys
    import threading

    call_count = [0]

    class StubHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            msgs = body.get("messages") or []
            call_count[0] += 1
            if body.get("model") == "local-auth-failure":
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":{"message":"private-stub-detail","type":"invalid_api_key"}}')
                return
            has_tool = any(m.get("role") == "tool" for m in msgs)
            usage = {"prompt_tokens": 300, "completion_tokens": 40, "total_tokens": 340}
            is_stream = bool(body.get("stream"))
            if is_stream:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.end_headers()
                def emit(delta, finish=None, u=None):
                    chunk = {
                        "id": "stub-s",
                        "object": "chat.completion.chunk",
                        "created": 1700000000,
                        "model": "local-budget-stub",
                        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                    }
                    if u is not None:
                        chunk["usage"] = u
                    self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
                if not has_tool:
                    target_day = calendar()["mon"]
                    emit({
                        "role": "assistant",
                        "tool_calls": [{
                            "index": 0,
                            "id": "tc_t09",
                            "type": "function",
                            "function": {
                                "name": "get_availability",
                                "arguments": json.dumps({
                                    "lab_id": 1,
                                    "equipment_id": 1,
                                    "date": target_day,
                                    "start_time": "11:00",
                                    "end_time": "12:00",
                                }),
                            },
                        }],
                    })
                    emit({}, finish="tool_calls", u=usage)
                else:
                    emit({"role": "assistant", "content": "该时段有空，可以预约。"})
                    emit({}, finish="stop", u=usage)
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                return
            if not has_tool:
                target_day = calendar()["mon"]
                resp = {
                    "id": "stub-1",
                    "object": "chat.completion",
                    "created": 1700000000,
                    "model": "local-budget-stub",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "tc_t09",
                                        "type": "function",
                                        "function": {
                                            "name": "get_availability",
                                            "arguments": json.dumps(
                                                {
                                                    "lab_id": 1,
                                                    "equipment_id": 1,
                                                    "date": target_day,
                                                    "start_time": "11:00",
                                                    "end_time": "12:00",
                                                }
                                            ),
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": usage,
                }
            else:
                resp = {
                    "id": "stub-2",
                    "object": "chat.completion",
                    "created": 1700000000,
                    "model": "local-budget-stub",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {
                                "role": "assistant",
                                "content": "该时段有空，可以预约。",
                            },
                        }
                    ],
                    "usage": usage,
                }
            raw = json.dumps(resp, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    ledger = tmp_path / "cli-ledger.json"
    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"
    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.update(
        LLM_BASE_URL=f"http://127.0.0.1:{port}/v1",
        LLM_API_KEY="local-stub-only",
        LLM_MODEL="local-budget-stub",
        LLM_USER_DAILY_CALLS="100",
        LLM_DAILY_CALLS="100",
        LLM_INPUT_YUAN_PER_MILLION="2",
        LLM_OUTPUT_YUAN_PER_MILLION="8",
        LLM_MAX_OUTPUT_TOKENS="512",
    )

    try:
        # 进程 1：预算 0.05 元足够完成 T09（2 次替身调用），并写入账本与摘要
        r1 = subprocess.run(
            [
                sys.executable, "-m", "evals", "live",
                "--case", "T09",
                "--budget-yuan", "0.05",
                "--budget-file", str(ledger),
                "--out", str(out1),
            ],
            cwd=backend_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert r1.returncode == 0, f"run1 failed: {r1.stdout}\n{r1.stderr}"
        rep1 = json.loads((out1 / "live.json").read_text(encoding="utf-8"))
        assert rep1.get("prompt_sha256") and rep1.get("code_sha256")
        assert rep1["budget_snapshot"]["cap_yuan"] == 0.05
        calls_after_r1 = call_count[0]
        assert calls_after_r1 == 2

        # 人为把账本剩余压到不足一次最坏预留，模拟多次跑后余额逼近上限
        ledger_data = json.loads(ledger.read_text(encoding="utf-8"))
        ledger_data["charged_micro"] = ledger_data["cap_micro"] - 100
        ledger.write_text(json.dumps(ledger_data), encoding="utf-8")

        # 进程 2（模拟重启且试图传入更大预算 5.0 元）：必须被账本拦截并退出非 0，替身不再被请求
        r2 = subprocess.run(
            [
                sys.executable, "-m", "evals", "live",
                "--case", "T09",
                "--budget-yuan", "5.0",
                "--budget-file", str(ledger),
                "--out", str(out2),
            ],
            cwd=backend_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert r2.returncode == 1, f"run2 should fail on budget cap: {r2.stdout}\n{r2.stderr}"
        rep2 = json.loads((out2 / "live.json").read_text(encoding="utf-8"))
        assert rep2["cases"][0].get("error") == "EvalBudgetExceeded"
        assert call_count[0] == calls_after_r1

        # LangChain 包装后的 401 仍须立即停止，且异常报告必须反映未结算的预留。
        failed = tmp_path / "auth-failure"
        r3 = subprocess.run(
            [sys.executable, "-m", "evals", "live", "--case", "T09", "--case", "T10",
             "--budget-yuan", "1", "--budget-file", str(tmp_path / "auth.json"), "--out", str(failed)],
            cwd=backend_dir, env={**env, "LLM_MODEL": "local-auth-failure"},
            capture_output=True, text=True, timeout=60,
        )
        assert r3.returncode == 1
        raw = (failed / "live.json").read_text(encoding="utf-8")
        rep3 = json.loads(raw)
        assert call_count[0] == calls_after_r1 + 1
        assert rep3["planned"] == 2 and len(rep3["cases"]) == 1
        assert rep3["budget_snapshot"]["missing_usage_requests"] == 1
        assert rep3["budget_snapshot"]["held_yuan"] > 0
        md = (failed / "live.md").read_text(encoding="utf-8")
        assert "private-stub-detail" not in raw + md
        assert "未结算预留" in md and "未执行 1 题" in md
    finally:
        server.shutdown()
        server.server_close()
