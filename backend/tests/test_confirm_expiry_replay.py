"""确认凭证三态分离（不存在 / 真实过期 / 已消费重放）、HTTP 与业务 code 区分、真实 429 限额及反例测试。

覆盖要点：
1. 从未存在的凭证：POST /confirm 返回 HTTP 200 + 业务 code=404，GET /receipt 返回 confirmed=False，DB 0 写入。
2. 真实生成后过期的凭证：
   - 内存模式：推进 monotonic 超过 TTL，确认服务端判定过期（HTTP 200 + code=404），DB 0 写入；
   - Redis 模式（优先连 TEST_REDIS_URL，否则 fakeredis+lupa）：显式证明仅改 Python monotonic
     不会让 Redis 键过期，改用隔离环境短 TTL（AI_ACTION_TTL_SECONDS=1）并等待真实 TTL 到期后
     服务端返回 HTTP 200 + code=404，DB 0 写入。
3. 已成功消费的同一凭证再次提交：首次 200 落库 1 条 + 回执 1 条，重放 404 且 DB 仍严格 1 条。
4. 显式区分 HTTP 状态码与响应体 code：真实限额 429 返回 HTTP 429 + code=429；业务 404 返回 HTTP 200 + code=404。
5. 回归反例：构造“消费后未删除 Nonce”的缺陷替身，证明防重放断言能捕获重复提交缺陷。
"""

from datetime import date, timedelta
import os
import time
from uuid import uuid4

import pytest

from app.config import settings
from app.database import SessionLocal
from app.models.ai_receipt import AIReceipt, receipt_key
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.services import action_confirm_service as actions, auth_limits, llm_limits, redis_actions
from tests.conftest import asgi_request, login_and_get_token


def _pick_lab_and_student():
    """读取隔离测试库中的开放实验室与学生账号。"""
    with SessionLocal() as db:
        student = db.query(User).filter_by(username="student").one()
        lab = db.query(Lab).filter_by(status=1).order_by(Lab.id.asc()).first()
        assert lab is not None
        return student.id, student.token_version, lab.id


def _create_draft(student_id: int, token_version: int, lab_id: int, target_day: str, remark: str) -> dict:
    """调用服务端真实 create_pending_action 生成待确认预约草案。"""
    return actions.create_pending_action(
        user_id=student_id,
        token_version=token_version,
        action_type="create_reservation",
        payload={
            "lab_id": lab_id,
            "equipment_id": None,
            "date": target_day,
            "start_time": "11:00",
            "end_time": "12:00",
            "remark": remark,
        },
        summary={"title": "确认提交实验室预约", "lab_name": "测试实验室", "date": target_day},
    )


def _count_by_remark(remark: str) -> int:
    with SessionLocal() as db:
        return db.query(Reservation).filter(Reservation.remark == remark).count()


def _cleanup_by_ids(ids: list[int]) -> None:
    if not ids:
        return
    with SessionLocal() as db:
        db.query(Reservation).filter(Reservation.id.in_(ids)).delete(synchronize_session=False)
        db.commit()


@pytest.fixture
def action_backend(request, monkeypatch):
    """在内存与 Redis（TEST_REDIS_URL 优先，否则 fakeredis）两种后端间参数化运行。"""
    mode = request.param
    if mode == "memory":
        monkeypatch.setattr(settings, "REDIS_URL", "")
        monkeypatch.setattr(actions, "_pending_actions", {})
        return "memory", None

    url = os.environ.get("TEST_REDIS_URL")
    if url:
        rdb = redis_actions.client(url)
    else:
        fakeredis = pytest.importorskip("fakeredis")
        pytest.importorskip("lupa")
        rdb = fakeredis.FakeRedis(decode_responses=True)
    # 隔离键前缀，防止触碰共享数据；同时为 auth_limits 注入同一个测试客户端（因 auth_limits 直接导入了 client 引用）
    ns = f"p10test:{uuid4().hex}:"
    monkeypatch.setattr(redis_actions, "key", lambda aid: f"{ns}{aid}")
    monkeypatch.setattr(redis_actions, "client", lambda _url: rdb)
    monkeypatch.setattr(auth_limits, "client", lambda _url: rdb)
    monkeypatch.setattr(auth_limits, "_PREFIX", f"{ns}auth:")
    monkeypatch.setattr(settings, "REDIS_URL", "redis://isolated-test")

    def cleanup():
        keys = list(rdb.scan_iter(f"{ns}*"))
        if keys:
            rdb.delete(*keys)

    request.addfinalizer(cleanup)
    return "redis", rdb


@pytest.mark.parametrize("action_backend", ["memory", "redis"], indirect=True)
def test_nonexistent_credential_returns_body_404_and_no_write(action_backend):
    """情况 1：从未存在的凭证 -> HTTP 200 + code=404，回执 confirmed=False，DB 0 写入。"""
    token = login_and_get_token("student", "123456")
    fake_id = f"never-existed-{uuid4().hex}"
    before = _count_by_remark("不应存在的凭证测试")

    http_st, _, body = asgi_request("POST", f"/api/ai/actions/{fake_id}/confirm", token=token)
    assert http_st == 200, f"BusinessException 按约定返回 HTTP 200，实得 {http_st}"
    assert body["code"] == 404

    r_st, _, r_body = asgi_request("GET", f"/api/ai/actions/{fake_id}/receipt", token=token)
    assert r_st == 200 and r_body["code"] == 200
    assert r_body["data"] == {"confirmed": False}
    assert _count_by_remark("不应存在的凭证测试") == before


def test_real_generated_credential_expires_memory_clock(monkeypatch):
    """情况 2a：内存模式下真实生成确认单后推进 monotonic 超过 TTL，服务端判定过期。"""
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(actions, "_pending_actions", {})
    now = [5000.0]
    monkeypatch.setattr(actions, "monotonic", lambda: now[0])

    student_id, tv, lab_id = _pick_lab_and_student()
    token = login_and_get_token("student", "123456")
    target_day = (date.today() + timedelta(days=20)).isoformat()
    remark = f"P10-MEM-EXPIRY-{uuid4().hex[:8]}"

    draft = _create_draft(student_id, tv, lab_id, target_day, remark)
    assert draft["expires_in"] == 300
    # 推进时间恰好达到 TTL -> 必须失效
    now[0] += 300.0

    http_st, _, body = asgi_request("POST", f"/api/ai/actions/{draft['action_id']}/confirm", token=token)
    assert http_st == 200 and body["code"] == 404
    assert _count_by_remark(remark) == 0


def test_real_generated_credential_expires_redis_real_ttl(monkeypatch):
    """情况 2b：Redis 模式下仅改 monotonic 不会让键过期；短 TTL 真实到期后服务端返回 404 且 DB 0 写入。"""
    url = os.environ.get("TEST_REDIS_URL")
    if url:
        rdb = redis_actions.client(url)
    else:
        fakeredis = pytest.importorskip("fakeredis")
        pytest.importorskip("lupa")
        rdb = fakeredis.FakeRedis(decode_responses=True)

    ns = f"p10ttl:{uuid4().hex}:"
    monkeypatch.setattr(redis_actions, "key", lambda aid: f"{ns}{aid}")
    monkeypatch.setattr(redis_actions, "client", lambda _url: rdb)
    monkeypatch.setattr(auth_limits, "client", lambda _url: rdb)
    monkeypatch.setattr(auth_limits, "_PREFIX", f"{ns}auth:")
    monkeypatch.setattr(settings, "REDIS_URL", "redis://isolated-ttl")
    # 仅在测试中设置短 TTL=1 秒，生产默认值仍严格为 300 秒
    monkeypatch.setattr(settings, "AI_ACTION_TTL_SECONDS", 1)

    student_id, tv, lab_id = _pick_lab_and_student()
    token = login_and_get_token("student", "123456")
    target_day = (date.today() + timedelta(days=21)).isoformat()
    remark = f"P10-REDIS-EXPIRY-{uuid4().hex[:8]}"

    try:
        draft = _create_draft(student_id, tv, lab_id, target_day, remark)
        assert draft["expires_in"] == 1
        rkey = redis_actions.key(draft["action_id"])

        # 显式证明：只改 Python monotonic 不会让 Redis 真实 TTL 消失
        monkeypatch.setattr(actions, "monotonic", lambda: 999999.0)
        assert rdb.ttl(rkey) >= 1 or rdb.pttl(rkey) > 0

        # 等待真实 Redis TTL 到期
        time.sleep(1.35)
        assert rdb.get(rkey) is None

        http_st, _, body = asgi_request("POST", f"/api/ai/actions/{draft['action_id']}/confirm", token=token)
        assert http_st == 200 and body["code"] == 404
        assert _count_by_remark(remark) == 0
    finally:
        keys = list(rdb.scan_iter(f"{ns}*"))
        if keys:
            rdb.delete(*keys)


@pytest.mark.parametrize("action_backend", ["memory", "redis"], indirect=True)
def test_consumed_credential_replay_blocked_and_receipt_recorded(action_backend):
    """情况 3：已成功消费的同一凭证再次提交 -> 仅 1 条预约 + 1 条回执，重放返回 code=404。"""
    student_id, tv, lab_id = _pick_lab_and_student()
    token = login_and_get_token("student", "123456")
    target_day = (date.today() + timedelta(days=22)).isoformat()
    remark = f"P10-REPLAY-{uuid4().hex[:8]}"
    created_ids: list[int] = []

    try:
        draft = _create_draft(student_id, tv, lab_id, target_day, remark)
        aid = draft["action_id"]

        st1, _, b1 = asgi_request("POST", f"/api/ai/actions/{aid}/confirm", token=token)
        assert st1 == 200 and b1["code"] == 200, b1
        rid = b1["data"]["reservation"]["id"]
        created_ids.append(rid)

        # 第二次重放同一凭证
        st2, _, b2 = asgi_request("POST", f"/api/ai/actions/{aid}/confirm", token=token)
        assert st2 == 200 and b2["code"] == 404, b2

        assert _count_by_remark(remark) == 1
        with SessionLocal() as db:
            receipts = db.query(AIReceipt).filter_by(action_key=receipt_key(aid)).all()
            assert len(receipts) == 1
            assert receipts[0].reservation_id == rid
            assert receipts[0].user_id == student_id
            assert receipts[0].cancelled is False
    finally:
        _cleanup_by_ids(created_ids)


def test_real_backend_429_distinguished_from_business_envelope(monkeypatch):
    """真实后端限额返回 HTTP 429 + code=429，区别于 BusinessException 的 HTTP 200 + 业务 code=404。"""
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(settings, "APP_ENV", "dev")
    monkeypatch.setattr(settings, "LLM_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_USER_RPM", 1)
    monkeypatch.setattr(settings, "LLM_IP_RPM", 10)
    monkeypatch.setattr(settings, "LLM_DAILY_CALLS", 10)
    monkeypatch.setattr(settings, "LLM_USER_DAILY_CALLS", 10)
    monkeypatch.setattr(llm_limits, "_local", llm_limits.LocalLimits())

    student_id, _, _ = _pick_lab_and_student()
    token = login_and_get_token("student", "123456")
    # 预先消耗 1 次对话额度
    llm_limits.check(student_id, chat=True)

    http_st, _, body = asgi_request(
        "POST",
        "/api/ai/chat/stream",
        payload={"messages": [{"role": "user", "content": "触发真实限额测试"}]},
        token=token,
    )
    assert http_st == 429 and body["code"] == 429


def test_counterexample_replay_bug_would_be_caught(monkeypatch):
    """回归反例：若 _take 错误地使用 .get() 而未 .pop() 销毁 Nonce，重放断言必须能抓出缺陷。"""
    monkeypatch.setattr(settings, "REDIS_URL", "")
    store: dict = {}
    monkeypatch.setattr(actions, "_pending_actions", store)

    student_id, tv, lab_id = _pick_lab_and_student()
    token = login_and_get_token("student", "123456")
    target_day = (date.today() + timedelta(days=23)).isoformat()
    remark = f"P10-BUGDEMO-{uuid4().hex[:8]}"
    created_ids: list[int] = []

    def buggy_take(current_user, action_id):
        # 故意不 pop，模拟“重放漏洞”
        return store.get(action_id)

    monkeypatch.setattr(actions, "_take", buggy_take)
    try:
        draft = _create_draft(student_id, tv, lab_id, target_day, remark)
        aid = draft["action_id"]
        _, _, first = asgi_request("POST", f"/api/ai/actions/{aid}/confirm", token=token)
        assert first["code"] == 200
        created_ids.append(first["data"]["reservation"]["id"])

        # 第二次在漏洞下不会返回 404（要么重复落库要么触发回执唯一键错误）
        replay_ok = False
        try:
            _, _, second = asgi_request("POST", f"/api/ai/actions/{aid}/confirm", token=token)
            replay_ok = second.get("code") == 404
        except Exception:
            replay_ok = False
        assert not replay_ok, "防重放检测逻辑未能抓出未销毁 Nonce 的回归缺陷！"
    finally:
        _cleanup_by_ids(created_ids)
