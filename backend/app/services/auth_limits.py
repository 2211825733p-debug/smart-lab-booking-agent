"""登录与注册接口的 60 秒滑动窗口限流模块（支持 Redis Lua 共享限流与单机内存回退）。"""

from collections import deque
from hashlib import sha256
from ipaddress import ip_address
from socket import getaddrinfo
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException, Request

from app.config import settings
from app.services.redis_actions import RedisError, client

# Redis 原子滑动窗口 Lua 脚本：同时校验来源 IP 与「来源 IP + 账号」双维度计数
_SCRIPT = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
for i, key in ipairs(KEYS) do
    redis.call('ZREMRANGEBYSCORE', key, '-inf', now - 60000)
    if redis.call('ZCARD', key) >= tonumber(ARGV[i]) then
        local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
        return math.ceil((oldest[2] + 60000 - now) / 1000)
    end
end
for _, key in ipairs(KEYS) do
    redis.call('ZADD', key, now, ARGV[#ARGV])
    redis.call('EXPIRE', key, 61)
end
return 0
"""
_PREFIX = "lab:{auth}:"
_windows: dict[str, deque] = {}
_lock = Lock()

# 可信反向代理主机名 DNS 解析结果缓存（TTL=60 秒，避免每次请求同步阻塞 getaddrinfo）
_PROXY_DNS_TTL_SECONDS = 60.0
_proxy_dns_cache: dict[str, tuple[float, set[str]]] = {}


def _resolve_trusted_proxy_ips(hostname: str) -> set[str]:
    """带 60 秒 TTL 缓存解析可信反代 IP 集合，减少同步 DNS 查询开销。"""
    now = monotonic()
    cached = _proxy_dns_cache.get(hostname)
    if cached and cached[0] > now:
        return cached[1]
    try:
        rows = getaddrinfo(hostname, None)
        ips = {row[4][0] for row in rows if row and len(row) >= 5 and row[4]}
    except OSError:
        ips = set()
    _proxy_dns_cache[hostname] = (now + _PROXY_DNS_TTL_SECONDS, ips)
    return ips


def _local(keys: list[str], caps: list[int]) -> int:
    """未配置 Redis 时的单进程滑动窗口限流实现。"""
    with _lock:
        now = monotonic()
        # 顺手清理已过期的空窗口键，防止内存长期增长
        for key in list(_windows):
            if not _windows[key] or _windows[key][-1] <= now - 60:
                del _windows[key]
        for key, cap in zip(keys, caps):
            win = _windows.get(key)
            if win:
                while win and win[0] <= now - 60:
                    win.popleft()
                if len(win) >= cap:
                    return max(1, 60 - int(now - win[0]))
        for key in keys:
            _windows.setdefault(key, deque()).append(now)
        return 0


def _source(request: Request) -> str:
    """提取客户端真实 IP：仅当直连对端属于可信反代时才信任 Nginx 覆写的 X-Real-IP。"""
    peer = request.client.host if request.client else "unknown"
    headers = getattr(request, "headers", None) or {}
    real_ip = headers.get("x-real-ip")
    if settings.AUTH_TRUSTED_PROXY_HOST and real_ip:
        try:
            if peer in _resolve_trusted_proxy_ips(settings.AUTH_TRUSTED_PROXY_HOST):
                return str(ip_address(real_ip))
        except ValueError:
            pass
    return peer


def get_client_source(request: Request) -> str:
    """对外暴露的可信客户端来源 IP 解析函数（供 AI IP 限流复用）。"""
    return _source(request)


def admit(request: Request, username: str | None = None) -> None:
    """
    校验登录/注册请求是否允许通过限流：
    - username is None -> 注册限流（按来源 IP）
    - username 非空    -> 登录限流（按来源 IP 与 来源 IP+账号 双窗口）
    超限返回 HTTP 429 与 Retry-After 响应头；已配 Redis 不可用时 fail-closed 返回 503。
    """
    host = _source(request)
    scope = "register" if username is None else "login"
    prefix = _PREFIX + scope + ":"
    keys = [prefix + sha256(host.encode("utf-8")).hexdigest()]
    caps = [settings.AUTH_REGISTER_RPM if username is None else settings.AUTH_LOGIN_RPM]
    if username is not None:
        identity = host + "\0" + username.strip().casefold()
        keys.append(prefix + sha256(identity.encode("utf-8")).hexdigest())
        caps.append(settings.AUTH_LOGIN_ACCOUNT_RPM)
    if settings.REDIS_URL:
        try:
            retry = client(settings.REDIS_URL).eval(_SCRIPT, len(keys), *keys, *caps, uuid4().hex)
        except (RedisError, ValueError):
            raise HTTPException(503, "认证限流服务暂不可用，请稍后重试") from None
    else:
        retry = _local(keys, caps)
    if retry:
        raise HTTPException(
            429,
            f"请求过于频繁，请在 {retry} 秒后重试",
            headers={"Retry-After": str(retry)},
        )
