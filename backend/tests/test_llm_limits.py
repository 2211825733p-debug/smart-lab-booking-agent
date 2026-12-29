"""No live API calls. Run the Redis path with TEST_REDIS_URL or fakeredis[lua]."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from types import SimpleNamespace
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.common.exceptions import BusinessException
from app.config import settings
from app.dependencies.auth import get_current_user
from app.main import app
from app.services import agent_service as agent, llm_limits as limits
from tests.conftest import asgi_request


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(limits, "_local", limits.LocalLimits())
    for key, value in dict(REDIS_URL="", APP_ENV="dev", LLM_ENABLED=True, LLM_USER_RPM=2,
                           LLM_USER_DAILY_CALLS=3, LLM_DAILY_CALLS=5, LLM_TURN_CALLS=2,
                           LLM_MAX_CONTEXT_CHARS=4000, LLM_API_KEY="unused").items():
        monkeypatch.setattr(settings, key, value)


def test_minute_rolls_and_daily_limits_reset_at_beijing_midnight(monkeypatch):
    monkeypatch.setattr(limits, "time", lambda: 57539)
    limits.check(1, chat=True)
    limits.check(1, chat=True)
    with pytest.raises(BusinessException, match="频繁"):
        limits.check(1, chat=True)
    monkeypatch.setattr(limits, "time", lambda: 57599)
    limits.check(1, chat=True)
    for _ in range(3):
        limits.check(1)
    with pytest.raises(BusinessException, match="你的今日"):
        limits.check(1)
    limits.check(2)
    limits.check(2)
    with pytest.raises(BusinessException, match="全站"):
        limits.check(3)
    monkeypatch.setattr(limits, "time", lambda: 57600)
    limits.check(1)
    limits.check(1, chat=True)
    with pytest.raises(BusinessException, match="频繁"):
        limits.check(1, chat=True)


@pytest.mark.parametrize("shared", [False, True])
def test_concurrent_daily_budget(monkeypatch, shared):
    if shared:
        url = os.getenv("TEST_REDIS_URL")
        if url:
            db = limits.client(url)
        else:
            db = pytest.importorskip("fakeredis").FakeRedis(decode_responses=True)
            pytest.importorskip("lupa")
        # Namespace every key so an integration test cannot touch application counters.
        prefix = uuid4().hex + ":"

        def run(script, n, *args):
            return db.eval(script, n, *[prefix + k for k in args[:n]], *args[n:])

        monkeypatch.setattr(settings, "REDIS_URL", "redis://test")
        monkeypatch.setattr(limits, "client", lambda url: SimpleNamespace(eval=run))
        limits.check(1, chat=True)
        limits.check(1, chat=True)
        with pytest.raises(BusinessException, match="频繁"):
            limits.check(1, chat=True)

    def attempt(uid):
        try:
            limits.check(uid)
            return True
        except BusinessException as exc:
            assert exc.code == 429
            return False

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(attempt, [1] * 12)) == 3
        assert sum(pool.map(attempt, range(2, 14))) == 2
    if shared:
        keys = list(db.scan_iter(prefix + "*"))
        assert keys and all(db.ttl(key) >= 0 for key in keys)
        db.delete(*keys)


def test_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    with pytest.raises(BusinessException, match="共享"):
        limits.check(1)
    monkeypatch.setattr(settings, "REDIS_URL", "redis://test")

    def offline(url):
        raise RedisConnectionError("sensitive detail")

    monkeypatch.setattr(limits, "client", offline)
    with pytest.raises(BusinessException, match="暂不可用") as err:
        limits.check(1)
    assert err.value.code == 503 and "sensitive" not in err.value.message
    assert limits._local.total == 0


def test_both_routes_share_admission(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_current_user,
                        lambda: SimpleNamespace(id=1, token_version=1))
    data = {"messages": [{"role": "user", "content": "你好"}]}
    limits.check(1, chat=True)
    limits.check(1, chat=True)
    for path in ("/api/ai/chat", "/api/ai/chat/stream"):
        status, _, body = asgi_request("POST", path, payload=data)
        assert status == body["code"] == 429
    monkeypatch.setattr(settings, "LLM_ENABLED", False)
    assert asgi_request("POST", "/api/ai/chat/stream", payload=data)[0] == 503


def test_model_context_and_private_confirmation_id():
    history = [HumanMessage(content="预约"), AIMessage(content="")]
    ticket = ToolMessage(content=json.dumps(dict(requires_confirmation=True, action_id="private")),
                         name="prepare_lab_reservation", tool_call_id="call")
    assert "private" not in agent._model_input(history + [ticket])[-1].content
    assert "private" in ticket.content
    with pytest.raises(BusinessException, match="上限"):
        agent._model_input(history + [ticket, AIMessage(content="")])
    with pytest.raises(BusinessException, match="过长"):
        agent._model_input([HumanMessage(content="a" * 4001)])
    # Earlier turns do not reduce the per-turn allowance.
    assert agent._model_input(history + history)


def test_deepseek_options_scoped_to_official_host(monkeypatch):
    monkeypatch.setattr(settings, "LLM_BASE_URL", "https://api.deepseek.com/v1")
    monkeypatch.setattr(agent, "ChatOpenAI", lambda **kwargs: kwargs)
    opts = agent.create_chat_model()
    assert opts["extra_body"]["thinking"]["type"] == "disabled"
    assert opts["extra_body"]["max_tokens"] == settings.LLM_MAX_OUTPUT_TOKENS
    assert opts["max_retries"] == 0
    monkeypatch.setattr(settings, "LLM_BASE_URL", "https://example.org/v1")
    opts = agent.create_chat_model()
    assert "extra_body" not in opts and opts["max_tokens"] == settings.LLM_MAX_OUTPUT_TOKENS


def test_user_quota_ip_limit_concurrency_slot_and_metrics(monkeypatch):
    monkeypatch.setattr(settings, "LLM_IP_RPM", 2)
    monkeypatch.setattr(settings, "LLM_USER_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "LLM_DAILY_BUDGET_FEN", 100)
    monkeypatch.setattr(settings, "LLM_USER_DAILY_CALLS", 10)
    monkeypatch.setattr(settings, "LLM_DAILY_CALLS", 20)

    # IP 限流
    limits.check_ip("10.0.0.1")
    limits.check_ip("10.0.0.1")
    with pytest.raises(BusinessException, match="IP"):
        limits.check_ip("10.0.0.1")

    # 并发槽位申请与释放
    slot = limits.acquire_stream_slot(7)
    with pytest.raises(BusinessException, match="正在生成"):
        limits.acquire_stream_slot(7)
    limits.release_stream_slot(7, slot)
    slot2 = limits.acquire_stream_slot(7)
    limits.release_stream_slot(7, slot2)

    # 真实统计与本人配额接口
    limits.record_call_outcome(ok=True, latency_ms=200)
    limits.record_call_outcome(ok=False, latency_ms=400)
    limits.record_tool_call()
    s = limits.summary()
    assert s["succeeded_calls"] == 1 and s["failed_calls"] == 1
    assert s["success_rate"] == 50.0 and s["avg_latency_ms"] == 300
    assert s["tool_calls"] == 1 and s["rate_limited_calls"] == 2

    q = limits.user_quota(7)
    assert q["daily_limit"] == 10 and q["remaining_today"] == 10
    monkeypatch.setitem(app.dependency_overrides, get_current_user,
                        lambda: SimpleNamespace(id=7, token_version=1))
    st, _, body = asgi_request("GET", "/api/ai/quota")
    assert st == 200 and body["code"] == 200 and body["data"]["daily_limit"] == 10
