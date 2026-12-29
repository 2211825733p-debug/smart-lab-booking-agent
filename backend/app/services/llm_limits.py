"""
AI 调用限流、单用户并发保护、Token 预算预扣结算与可观测统计模块。

核心设计：
1. 不保存任何用户提问原文与 API Key；所有金额在账本中均以「微元（整数，1 元 = 1,000,000 微元）」累计，杜绝浮点误差。
2. 每次调大模型前通过 Redis Lua（或单机锁）原子校验并预扣保守费用；收到真实 usage 后结算差额；
   若超时/断线/无 usage，则保留预扣至北京时间零点重置，宁可高估绝不失控透支。
3. 同步记录真实可观测指标：调用成功/失败数、限流拦截数、工具调用次数、平均响应耗时。
"""

from collections import deque
from hashlib import sha256
import json
import logging
from threading import Lock
from time import time
from uuid import uuid4

from app.common.exceptions import BusinessException
from app.config import settings
from app.services.redis_actions import RedisError, client

logger = logging.getLogger(__name__)
_PREFIX = "lab:{llm}:v1:"
_LEDGER = _PREFIX + "budget"
_FIELDS = (
    "charged",
    "held",
    "input",
    "output",
    "samples",
    "succeeded",
    "failed",
    "limited",
    "tools",
    "latency_ms",
)

# Redis 原子准入 Lua 脚本：
# KEYS = [all_calls, user_calls, user_rpm_zset, budget_hash]
# ARGV = [daily_calls, user_daily_calls, user_rpm, mode("chat"|"call"), ticket, amount, budget_cap]
_SCRIPT = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local expiry = 86400 - ((tonumber(t[1]) + 28800) % 86400)
if tonumber(redis.call('GET', KEYS[1]) or 0) >= tonumber(ARGV[1]) then
    redis.call('HINCRBY', KEYS[4], 'limited', 1)
    redis.call('EXPIREAT', KEYS[4], tonumber(t[1]) + expiry)
    return 1
end
if tonumber(redis.call('GET', KEYS[2]) or 0) >= tonumber(ARGV[2]) then
    redis.call('HINCRBY', KEYS[4], 'limited', 1)
    redis.call('EXPIREAT', KEYS[4], tonumber(t[1]) + expiry)
    return 2
end
local spent = tonumber(redis.call('HGET', KEYS[4], 'charged') or 0)
local held = tonumber(redis.call('HGET', KEYS[4], 'held') or 0)
local amount = tonumber(ARGV[6])
if spent + held >= tonumber(ARGV[7]) or spent + held + amount > tonumber(ARGV[7]) then
    redis.call('HINCRBY', KEYS[4], 'limited', 1)
    redis.call('EXPIREAT', KEYS[4], tonumber(t[1]) + expiry)
    return 4
end
if ARGV[4] == 'chat' then
    redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', now - 60000)
    if redis.call('ZCARD', KEYS[3]) >= tonumber(ARGV[3]) then
        redis.call('HINCRBY', KEYS[4], 'limited', 1)
        redis.call('EXPIREAT', KEYS[4], tonumber(t[1]) + expiry)
        return 3
    end
    redis.call('ZADD', KEYS[3], now, ARGV[5])
    redis.call('EXPIRE', KEYS[3], 61)
else
    if amount > 0 then
        redis.call('HSET', KEYS[4], ARGV[5], amount)
        redis.call('HINCRBY', KEYS[4], 'held', amount)
        redis.call('EXPIREAT', KEYS[4], tonumber(t[1]) + expiry)
    end
    for i = 1, 2 do
        redis.call('INCR', KEYS[i])
        redis.call('EXPIREAT', KEYS[i], tonumber(t[1]) + expiry)
    end
end
return 0
"""

# 原子结算脚本：将单次预扣额替换为真实 Token 费用，确保同一 ticket 仅结算一次
_SETTLE = """
local amount = redis.call('HGET', KEYS[1], ARGV[1])
if not amount then return 0 end
redis.call('HDEL', KEYS[1], ARGV[1])
redis.call('HINCRBY', KEYS[1], 'held', -tonumber(amount))
redis.call('HINCRBY', KEYS[1], 'charged', ARGV[2])
redis.call('HINCRBY', KEYS[1], 'input', ARGV[3])
redis.call('HINCRBY', KEYS[1], 'output', ARGV[4])
redis.call('HINCRBY', KEYS[1], 'samples', 1)
return 1
"""

# IP 滑动窗口限流脚本（防止同一出口 IP 切多账号刷接口）
_IP_SCRIPT = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - 60000)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[1]) then
    return 1
end
redis.call('ZADD', KEYS[1], now, ARGV[2])
redis.call('EXPIRE', KEYS[1], 61)
return 0
"""

_MESSAGES = {
    4: "今日 AI 剩余预算不足，请使用普通预约或明天再试",
    1: "今日全站 AI 调用已达上限，请使用普通预约或明天再试",
    2: "你的今日 AI 调用已达上限，请使用普通预约或明天再试",
    3: "提问过于频繁，请稍后再试",
    5: "当前 IP 提问过于频繁，请稍后再试",
    6: "你当前已有正在生成的对话，请等待完成或停止后再试",
}


class LocalLimits:
    """未配置 Redis 时的单进程开发回退实现（服务重启后清零）。"""

    def __init__(self):
        self.lock = Lock()
        self.day = None
        self.total = 0
        self.users: dict[int, int] = {}
        self.windows: dict[int, deque] = {}
        self.ip_windows: dict[str, deque] = {}
        self.active_streams: dict[int, dict[str, float]] = {}
        self.holds: dict[str, int] = {}
        self.ledger: dict[str, int] = dict.fromkeys(_FIELDS, 0)

    def reset_day(self, now: float) -> None:
        """按北京时间（UTC+8）零点重置日级计数与账本。"""
        day = int((now + 28800) // 86400)
        if day != self.day:
            self.day, self.total = day, 0
            self.users.clear()
            self.holds = {}
            self.ledger = dict.fromkeys(_FIELDS, 0)

    def check(self, uid: int, chat: bool, ticket: str, amount: int, cap: int) -> int:
        with self.lock:
            now = time()
            self.reset_day(now)
            used = self.ledger["charged"] + self.ledger["held"]
            if used >= cap or used + amount > cap:
                self.ledger["limited"] += 1
                return 4
            if self.total >= settings.LLM_DAILY_CALLS:
                self.ledger["limited"] += 1
                return 1
            if self.users.get(uid, 0) >= settings.LLM_USER_DAILY_CALLS:
                self.ledger["limited"] += 1
                return 2
            if chat:
                self.windows = {k: v for k, v in self.windows.items() if v and v[-1] > now - 60}
                window = self.windows.setdefault(uid, deque())
                while window and window[0] <= now - 60:
                    window.popleft()
                if len(window) >= settings.LLM_USER_RPM:
                    self.ledger["limited"] += 1
                    return 3
                window.append(now)
            else:
                if amount:
                    self.holds[ticket] = amount
                    self.ledger["held"] += amount
                self.total += 1
                self.users[uid] = self.users.get(uid, 0) + 1
            return 0

    def check_ip(self, ip: str) -> bool:
        with self.lock:
            now = time()
            self.reset_day(now)
            self.ip_windows = {k: v for k, v in self.ip_windows.items() if v and v[-1] > now - 60}
            window = self.ip_windows.setdefault(ip, deque())
            while window and window[0] <= now - 60:
                window.popleft()
            if len(window) >= settings.LLM_IP_RPM:
                self.ledger["limited"] += 1
                return False
            window.append(now)
            return True

    def acquire_stream(self, uid: int, slot: str, ttl: int = 120) -> bool:
        with self.lock:
            now = time()
            slots = self.active_streams.setdefault(uid, {})
            for sid in [k for k, exp in slots.items() if exp <= now]:
                del slots[sid]
            if len(slots) >= settings.LLM_USER_CONCURRENCY:
                self.ledger["limited"] += 1
                return False
            slots[slot] = now + ttl
            return True

    def release_stream(self, uid: int, slot: str) -> None:
        with self.lock:
            slots = self.active_streams.get(uid)
            if slots:
                slots.pop(slot, None)
                if not slots:
                    del self.active_streams[uid]

    def bump_metric(self, field: str, delta: int = 1) -> None:
        with self.lock:
            self.reset_day(time())
            self.ledger[field] = self.ledger.get(field, 0) + delta


_local = LocalLimits()


def _daily_expiry(now_ts: float | None = None) -> int:
    """计算距离下一个北京时间零点的过期时间戳（秒）。"""
    t = int(now_ts if now_ts is not None else time())
    return t + (86400 - ((t + 28800) % 86400))


def _incr_metric(field: str, delta: int = 1) -> None:
    """无副作用地累加当日可观测计数（统计故障不影响主业务）。"""
    if delta <= 0:
        return
    if settings.REDIS_URL:
        try:
            with client(settings.REDIS_URL).pipeline() as pipe:
                pipe.hincrby(_LEDGER, field, delta).expireat(_LEDGER, _daily_expiry()).execute()
        except (RedisError, ValueError):
            logger.debug("AI 指标写入跳过：%s", field)
        return
    _local.bump_metric(field, delta)


def record_call_outcome(*, ok: bool, latency_ms: int = 0) -> None:
    """记录单次上游模型调用的真实结果与耗时（毫秒）。"""
    _incr_metric("succeeded" if ok else "failed", 1)
    if latency_ms > 0:
        _incr_metric("latency_ms", int(latency_ms))


def record_tool_call() -> None:
    """记录一次 Agent 工具调用计数。"""
    _incr_metric("tools", 1)


def check_ip(ip: str | None) -> None:
    """按来源 IP 做 60 秒滑动窗口限流，防止切换多个账号刷爆对话接口。"""
    if not ip:
        return
    if settings.REDIS_URL:
        ip_key = _PREFIX + "ip:" + sha256(ip.encode("utf-8")).hexdigest()
        try:
            limited = client(settings.REDIS_URL).eval(
                _IP_SCRIPT, 1, ip_key, settings.LLM_IP_RPM, uuid4().hex
            )
        except (RedisError, ValueError):
            raise BusinessException("AI 额度服务暂不可用，请稍后重试", 503) from None
        if limited:
            _incr_metric("limited", 1)
            raise BusinessException(_MESSAGES[5], 429)
    elif settings.APP_ENV.strip().lower() in ("prod", "production"):
        raise BusinessException("生产环境需要配置共享 AI 额度服务", 503)
    elif not _local.check_ip(ip):
        raise BusinessException(_MESSAGES[5], 429)


def acquire_stream_slot(uid: int) -> str:
    """为指定用户申请一个活跃对话并发槽位（自动 TTL 防进程异常导致永久锁死）。"""
    slot = uuid4().hex
    if settings.REDIS_URL:
        slot_key = _PREFIX + f"conc:{uid}"
        now_ms = int(time() * 1000)
        try:
            db = client(settings.REDIS_URL)
            db.zremrangebyscore(slot_key, "-inf", now_ms - 120000)
            if db.zcard(slot_key) >= settings.LLM_USER_CONCURRENCY:
                _incr_metric("limited", 1)
                raise BusinessException(_MESSAGES[6], 429)
            db.zadd(slot_key, {slot: now_ms})
            db.expire(slot_key, 125)
        except BusinessException:
            raise
        except (RedisError, ValueError):
            raise BusinessException("AI 额度服务暂不可用，请稍后重试", 503) from None
    elif not _local.acquire_stream(uid, slot):
        raise BusinessException(_MESSAGES[6], 429)
    return slot


def release_stream_slot(uid: int, slot: str | None) -> None:
    """在请求完成、异常或客户端主动断流时释放并发槽位。"""
    if not slot:
        return
    if settings.REDIS_URL:
        try:
            client(settings.REDIS_URL).zrem(_PREFIX + f"conc:{uid}", slot)
        except (RedisError, ValueError):
            logger.debug("释放 AI 并发槽位失败（等待 TTL 自动过期）")
        return
    _local.release_stream(uid, slot)


def check(uid: int, *, chat: bool = False, amount: int = 0) -> str:
    """检查新对话准入（chat=True）或在上游发送前预扣 1 次调用额度与估算费用。"""
    if not settings.LLM_ENABLED:
        raise BusinessException("AI 服务已暂停，普通预约仍可使用", 503)
    ticket = uuid4().hex
    cap = settings.LLM_DAILY_BUDGET_FEN * 10000
    if settings.REDIS_URL:
        prefix = _PREFIX
        try:
            code = client(settings.REDIS_URL).eval(
                _SCRIPT, 4, prefix + "all", prefix + f"user:{uid}", prefix + f"rpm:{uid}", _LEDGER,
                settings.LLM_DAILY_CALLS, settings.LLM_USER_DAILY_CALLS,
                settings.LLM_USER_RPM, "chat" if chat else "call", ticket, amount, cap,
            )
        except (RedisError, ValueError):
            raise BusinessException("AI 额度服务暂不可用，请稍后重试", 503) from None
    elif settings.APP_ENV.strip().lower() in ("prod", "production"):
        raise BusinessException("生产环境需要配置共享 AI 额度服务", 503)
    else:
        code = _local.check(uid, chat, ticket, amount, cap)
    if code:
        raise BusinessException(_MESSAGES[code], 429)
    return ticket


def _cost(inputs: int, outputs: int) -> int:
    """按配置的每百万 Token 单价计算整数微元费用。"""
    return (
        inputs * settings.LLM_INPUT_YUAN_PER_MILLION
        + outputs * settings.LLM_OUTPUT_YUAN_PER_MILLION
    )


def reserve(uid: int, messages, schema_bytes: int) -> str:
    """
    在调用上游大模型前按 UTF-8 字节数 + 工具 Schema + 最大输出 Token 进行保守预扣。
    说明：UTF-8 字节数是保守上界估算，并非模型服务商精确 Tokenizer 计数。
    """
    size = schema_bytes + 512
    for msg in messages:
        size += 96 + len(str(msg.content).encode("utf-8"))
        size += len(json.dumps(getattr(msg, "tool_calls", []), ensure_ascii=False).encode("utf-8"))
    return check(uid, amount=_cost(size, settings.LLM_MAX_OUTPUT_TOKENS))


def settle(ticket: str, usage) -> None:
    """收到真实 Token 用量后原子结算预扣差额；缺失/超时/异常时保留预扣金额。"""
    if not isinstance(usage, dict):
        return
    inputs, outputs = usage.get("input_tokens"), usage.get("output_tokens")
    if type(inputs) is not int or type(outputs) is not int or inputs <= 0 or outputs < 0:
        return
    charged = _cost(inputs, outputs)
    if settings.REDIS_URL:
        try:
            client(settings.REDIS_URL).eval(_SETTLE, 1, _LEDGER, ticket, charged, inputs, outputs)
        except (RedisError, ValueError):
            logger.warning("AI 用量结算暂不可用，保留预扣金额")
        return
    with _local.lock:
        _local.reset_day(time())
        hold = _local.holds.pop(ticket, None)
        if hold is not None:
            for field, delta in zip(
                ("charged", "held", "input", "output", "samples"),
                (charged, -hold, inputs, outputs, 1),
            ):
                _local.ledger[field] += delta


def user_quota(uid: int) -> dict:
    """返回指定用户本人的今日调用配额（不含全站账单与敏感预算数据）。"""
    if settings.REDIS_URL:
        try:
            used = int(client(settings.REDIS_URL).get(_PREFIX + f"user:{uid}") or 0)
        except (RedisError, ValueError):
            raise BusinessException("AI 额度服务暂不可用", 503) from None
    else:
        with _local.lock:
            _local.reset_day(time())
            used = _local.users.get(uid, 0)
    api_key = (settings.LLM_API_KEY or "").strip()
    configured = bool(api_key and not api_key.startswith("请替换"))
    return dict(
        used_today=used,
        daily_limit=settings.LLM_USER_DAILY_CALLS,
        remaining_today=max(0, settings.LLM_USER_DAILY_CALLS - used),
        rpm_limit=settings.LLM_USER_RPM,
        concurrency_limit=settings.LLM_USER_CONCURRENCY,
        mode="live_llm" if configured else "unconfigured",
        enabled=settings.LLM_ENABLED,
    )


def summary() -> dict:
    """返回管理员可见的全站今日 AI 用量、Token 消耗、估算费用与运行质量指标。"""
    if settings.REDIS_URL:
        try:
            with client(settings.REDIS_URL).pipeline() as pipe:
                total, values = pipe.get(_PREFIX + "all").hmget(_LEDGER, _FIELDS).execute()
            total = int(total or 0)
            ledger = dict(zip(_FIELDS, [int(v or 0) for v in values]))
        except (RedisError, ValueError):
            raise BusinessException("AI 额度服务暂不可用", 503) from None
    else:
        with _local.lock:
            _local.reset_day(time())
            total, ledger = _local.total, _local.ledger.copy()

    done_calls = ledger["succeeded"] + ledger["failed"]
    success_rate = round(ledger["succeeded"] / done_calls * 100, 1) if done_calls > 0 else None
    avg_latency_ms = round(ledger["latency_ms"] / done_calls) if done_calls > 0 else None
    budget_yuan = settings.LLM_DAILY_BUDGET_FEN / 100
    estimated_yuan = ledger["charged"] / 1000000
    held_yuan = ledger["held"] / 1000000
    api_key = (settings.LLM_API_KEY or "").strip()
    configured = bool(api_key and not api_key.startswith("请替换"))

    return dict(
        calls=total,
        limit=settings.LLM_DAILY_CALLS,
        budget_fen=settings.LLM_DAILY_BUDGET_FEN,
        estimated_yuan=estimated_yuan,
        held_yuan=held_yuan,
        remaining_yuan=round(max(0.0, budget_yuan - estimated_yuan - held_yuan), 6),
        input_tokens=ledger["input"],
        output_tokens=ledger["output"],
        total_tokens=ledger["input"] + ledger["output"],
        usage_samples=ledger["samples"],
        succeeded_calls=ledger["succeeded"],
        failed_calls=ledger["failed"],
        rate_limited_calls=ledger["limited"],
        success_rate=success_rate,
        avg_latency_ms=avg_latency_ms,
        tool_calls=ledger["tools"],
        model=settings.LLM_MODEL,
        enabled=settings.LLM_ENABLED,
        mode="live_llm" if configured else "unconfigured",
        shared=bool(settings.REDIS_URL),
        estimation_note=(
            f"按输入 {settings.LLM_INPUT_YUAN_PER_MILLION} 元/百万 Token、"
            f"输出 {settings.LLM_OUTPUT_YUAN_PER_MILLION} 元/百万 Token 保守估算"
        ),
    )
