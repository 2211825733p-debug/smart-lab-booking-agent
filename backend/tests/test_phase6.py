"""Isolated regression tests. No network requests to an LLM provider."""
from concurrent.futures import ThreadPoolExecutor
import os
from uuid import uuid4
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from redis.exceptions import ConnectionError as RedisConnectionError

from app.common.exceptions import BusinessException
from app.config import settings
from app.dependencies.auth import get_current_user_for_role_read
from app.main import app
from app.services import agent_service as agent, auth_limits, llm_limits
from tests.conftest import asgi_request


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(settings, "APP_ENV", "dev")
    monkeypatch.setattr(settings, "LLM_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_DAILY_BUDGET_FEN", 2)
    monkeypatch.setattr(settings, "LLM_INPUT_YUAN_PER_MILLION", 2)
    monkeypatch.setattr(settings, "LLM_OUTPUT_YUAN_PER_MILLION", 8)
    monkeypatch.setattr(settings, "AUTH_TRUSTED_PROXY_HOST", "")
    monkeypatch.setattr(settings, "AUTH_LOGIN_ACCOUNT_RPM", 2)
    monkeypatch.setattr(settings, "AUTH_LOGIN_RPM", 3)
    monkeypatch.setattr(settings, "AUTH_REGISTER_RPM", 1)
    monkeypatch.setattr(llm_limits, "_local", llm_limits.LocalLimits())


@pytest.fixture(params=["memory", "redis"])
def backend(request, monkeypatch):
    if request.param == "redis":
        url = os.environ.get("TEST_REDIS_URL")
        if url:
            db = llm_limits.client(url)
        else:
            redis = pytest.importorskip("fakeredis")
            pytest.importorskip("lupa")
            db = redis.FakeRedis(decode_responses=True)
        scope = uuid4().hex + ":"
        monkeypatch.setattr(llm_limits, "_PREFIX", scope + "llm:")
        monkeypatch.setattr(llm_limits, "_LEDGER", scope + "llm:budget")
        monkeypatch.setattr(auth_limits, "_PREFIX", scope + "auth:")
        def cleanup():
            keys = list(db.scan_iter(scope + "*"))
            if keys:
                db.delete(*keys)
        request.addfinalizer(cleanup)
        monkeypatch.setattr(settings, "REDIS_URL", "redis://test")
        for module in (llm_limits, auth_limits):
            monkeypatch.setattr(module, "client", lambda url: db)
    return request.param


def test_context_clips_old_pairs_preserving_system_and_current_tools(monkeypatch):
    monkeypatch.setattr(settings, "LLM_MAX_CONTEXT_CHARS", 3000)
    first = SystemMessage(content="系统")
    old = [HumanMessage(content="旧" * 1200), AIMessage(content="答" * 1200)]
    last = [HumanMessage(content="查空档"), AIMessage(content=""),
            ToolMessage(content="空" * 1000, tool_call_id="one")]
    messages = [first, *old, *last]
    assert agent._model_input(messages) == [first, *last]
    assert len(messages) == 6
    with pytest.raises(BusinessException) as too_long:
        agent._model_input([first, HumanMessage(content="新" * 3001)])
    assert too_long.value.code == 413


def test_proxy_address_is_trusted_only_for_configured_peer(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_TRUSTED_PROXY_HOST", "frontend")
    monkeypatch.setattr(auth_limits, "getaddrinfo", lambda *_: [(None,) * 4 + (("192.0.2.1", 0),)])
    r = SimpleNamespace(client=SimpleNamespace(host="192.0.2.10"), headers={"x-real-ip": "192.0.2.99"})
    assert auth_limits._source(r) == "192.0.2.10"
    r.client.host = "192.0.2.1"
    assert auth_limits._source(r) == "192.0.2.99"


def test_auth_windows_independent(backend):
    request = SimpleNamespace(client=SimpleNamespace(host="192.0.2.10"))
    auth_limits.admit(request, "Sam")
    auth_limits.admit(request, " sam ")
    with pytest.raises(HTTPException) as denied:
        auth_limits.admit(request, "SAM")
    assert denied.value.status_code == 429 and 1 <= int(denied.value.headers["Retry-After"]) <= 60
    auth_limits.admit(request, "other")
    with pytest.raises(HTTPException):
        auth_limits.admit(request, "third")
    auth_limits.admit(request)
    with pytest.raises(HTTPException):
        auth_limits.admit(request)
    request.client.host = "192.0.2.11"
    auth_limits.admit(request, "Sam")


def test_auth_limit_response_and_expiry(monkeypatch):
    now = [100]
    monkeypatch.setattr(auth_limits, "monotonic", lambda: now[0])
    payload = dict(username="absent-phase6", password="unused")
    for _ in range(2):
        assert asgi_request("POST", "/api/auth/login", payload)[2]["code"] == 400
    status, headers, body = asgi_request("POST", "/api/auth/login", payload)
    assert status == body["code"] == 429 and headers["retry-after"] == "60"
    now[0] += 60
    assert asgi_request("POST", "/api/auth/login", payload)[2]["code"] == 400


def test_budget_admission_is_atomic(backend):
    def reserve(uid):
        try:
            return llm_limits.check(uid, amount=8000)
        except BusinessException as err:
            assert err.code == 429
            return None
    with ThreadPoolExecutor(max_workers=6) as pool:
        tickets = [x for x in pool.map(reserve, range(12)) if x]
    assert len(tickets) == 2
    assert llm_limits.summary()["calls"] == 2
    assert llm_limits.summary()["held_yuan"] == 0.016
    usage = dict(input_tokens=1000, output_tokens=125)
    llm_limits.settle(tickets[0], usage)
    llm_limits.settle(tickets[0], usage)
    llm_limits.settle(tickets[1], None)
    s = llm_limits.summary()
    assert s["estimated_yuan"] == 0.003 and s["held_yuan"] == 0.008
    assert s["usage_samples"] == 1 and s["input_tokens"] == 1000 and s["output_tokens"] == 125
    assert reserve(42)
    assert not reserve(43)


def test_late_usage_does_not_consume_new_days_budget(monkeypatch):
    monkeypatch.setattr(llm_limits, "time", lambda: 57599)
    ticket = llm_limits.check(1, amount=20000)
    with pytest.raises(BusinessException, match="预算"):
        llm_limits.check(1, chat=True)
    monkeypatch.setattr(llm_limits, "time", lambda: 57600)
    llm_limits.settle(ticket, dict(input_tokens=100, output_tokens=10))
    assert llm_limits.summary()["calls"] == 0
    assert llm_limits.summary()["estimated_yuan"] == 0


def test_usage_admin_only(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_current_user_for_role_read,
                        lambda: SimpleNamespace(role="student"))
    assert asgi_request("GET", "/api/ai/usage")[0] == 403
    monkeypatch.setitem(app.dependency_overrides, get_current_user_for_role_read,
                        lambda: SimpleNamespace(role="admin"))
    status, _, body = asgi_request("GET", "/api/ai/usage")
    assert status == body["code"] == 200
    assert body["data"]["budget_fen"] == 2


def test_redis_fault_stops_paid_call_and_auth(monkeypatch):
    def down(url):
        raise RedisConnectionError("no connection")
    monkeypatch.setattr(settings, "REDIS_URL", "redis://test")
    monkeypatch.setattr(auth_limits, "client", down)
    monkeypatch.setattr(llm_limits, "client", down)
    with pytest.raises(HTTPException) as err:
        auth_limits.admit(SimpleNamespace(client=None))
    assert err.value.status_code == 503
    with pytest.raises(BusinessException) as fault:
        llm_limits.reserve(42, [HumanMessage(content="hi")], 300)
    assert fault.value.code == 503


def test_prompt_is_grounded_in_registered_tools():
    import re

    names = {tool.name for tool in agent.agent_tools.build_tools(1, token_version=1)}
    mentioned = set(re.findall(r"[a-z]+(?:_[a-z]+)+", agent.SYSTEM_PROMPT))
    assert mentioned - {"requires_confirmation", "min_remaining"} == names
    assert len(agent.SYSTEM_PROMPT) < 1500


def test_proposal_guard_scopes_writes_to_current_turn():
    request = HumanMessage(content="取消 11")
    action = ToolMessage(content="{}", name="prepare_cancel_reservation", tool_call_id="first")
    one = AIMessage(content="", tool_calls=[
        dict(name="prepare_cancel_reservation", args={"reservation_id": 11}, id="second")
    ])
    agent._check_proposals([action, request], one)
    agent._check_proposals([request, action], AIMessage(content="请核对卡片"))
    with pytest.raises(BusinessException) as err:
        agent._check_proposals([request, action], one)
    assert err.value.code == 409


def test_parallel_proposals_blocked_before_tool_dispatch(monkeypatch):
    from app.services import action_confirm_service as actions

    monkeypatch.setattr(settings, "LLM_DAILY_BUDGET_FEN", 100)
    monkeypatch.setattr(actions, "_pending_actions", {})
    class Model:
        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            return AIMessage(content="", tool_calls=[
                dict(name="prepare_cancel_reservation", args={"reservation_id": i}, id=str(i))
                for i in (11, 12)
            ])

    graph = agent.build_agent(1, llm=Model(), token_version=1)
    with pytest.raises(BusinessException, match="未生成确认单"):
        graph.invoke({"messages": [HumanMessage(content="取消两个预约")]})
    assert not actions._pending_actions
    assert llm_limits.summary()["calls"] == 1


def test_graph_accounts_after_response(monkeypatch):
    monkeypatch.setattr(settings, "LLM_DAILY_BUDGET_FEN", 100)
    class Model:
        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            assert llm_limits.summary()["held_yuan"] > 0
            return AIMessage(content="ok", usage_metadata=dict(input_tokens=100, output_tokens=20, total_tokens=120))

    graph = agent.build_agent(1, llm=Model(), token_version=1)
    graph.invoke({"messages": [HumanMessage(content="你好")]})
    usage = llm_limits.summary()
    assert usage["estimated_yuan"] == 0.00036 and usage["held_yuan"] == 0


def test_prod_security_rejects_weak_secrets_and_default_db_passwords():
    """生产环境启动闸门须拒绝默认/过短 JWT 密钥及默认/弱数据库口令。"""
    from app.config import Settings, validate_runtime_security

    strong_jwt = "S" * 40
    strong_db = "mysql+pymysql://appuser:VeryStrongPass_2026!@db.internal:3306/lab_agent"

    # 默认 JWT 密钥
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_runtime_security(Settings(APP_ENV="prod", JWT_SECRET_KEY="dev-secret-key-change-me", DATABASE_URL=strong_db))
    # 过短 JWT 密钥
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_runtime_security(Settings(APP_ENV="prod", JWT_SECRET_KEY="short-key", DATABASE_URL=strong_db))
    # 默认开发数据库连接串
    with pytest.raises(RuntimeError, match="DATABASE_URL|开发数据库"):
        validate_runtime_security(
            Settings(APP_ENV="prod", JWT_SECRET_KEY=strong_jwt, DATABASE_URL="mysql+pymysql://root:123456@127.0.0.1:3306/lab_agent")
        )
    # 即使改了 host/user，仍使用弱口令 123456 也必须拒绝
    with pytest.raises(RuntimeError, match="弱口令"):
        validate_runtime_security(
            Settings(APP_ENV="production", JWT_SECRET_KEY=strong_jwt, DATABASE_URL="mysql+pymysql://root:123456@mysql:3306/lab_agent")
        )
    # 强密钥 + 非默认强口令应放行
    validate_runtime_security(Settings(APP_ENV="prod", JWT_SECRET_KEY=strong_jwt, DATABASE_URL=strong_db))


def test_prod_rejects_demo_seed_scripts(monkeypatch):
    """生产环境必须拒绝执行默认演示账号与演示数据初始化脚本。"""
    import init_admin
    import init_demo_data

    monkeypatch.setattr(settings, "APP_ENV", "prod")
    with pytest.raises(RuntimeError, match="拒绝初始化默认弱口令演示账号"):
        init_admin.init_default_users()
    with pytest.raises(RuntimeError, match="拒绝自动写入演示实验室"):
        init_demo_data.seed_labs_and_equipments()

    monkeypatch.setattr(settings, "APP_ENV", "production")
    with pytest.raises(RuntimeError, match="拒绝初始化默认弱口令演示账号"):
        init_admin.init_default_users()
    with pytest.raises(RuntimeError, match="拒绝自动写入演示实验室"):
        init_demo_data.seed_labs_and_equipments()
