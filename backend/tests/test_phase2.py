"""隔离预约测试。CI 用 TEST_REDIS_URL 运行真实 Redis 集成测试。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from threading import Barrier
from types import SimpleNamespace

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
import redis

from app.common.exceptions import BusinessException
from app.config import settings
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.main import app
from app.models.reservation import Reservation
from app.schemas.reservation import AvailabilityQuery
from app.services import action_confirm_service as actions, availability, redis_actions
from tests.test_phase1_booking import book, case, preview


def slots(c, **fields):
    return availability.search(c.db, AvailabilityQuery(**(dict(lab_id=c.cs, date=c.sat) | fields)))


def test_readonly_endpoint_and_agent(case):
    c = case
    book(c)
    params = dict(lab_id=c.cs, date=c.sat)
    expected = slots(c)
    assert expected["windows"] == [
        dict(start_time="09:00", end_time="10:00", min_remaining=1),
        dict(start_time="11:00", end_time="17:00", min_remaining=1),
    ]
    answer = json.loads(c.tools["get_availability"].invoke(params))
    assert answer == {"ok": True, **expected}
    stale_user = c.student.token_version
    c.student.token_version = stale_user + 1
    c.db.commit()
    assert json.loads(c.tools["get_availability"].invoke(params))["ok"] is False
    c.student.token_version = stale_user
    c.db.commit()
    previous = app.dependency_overrides.copy()
    try:
        app.dependency_overrides[get_db] = lambda: c.db
        app.dependency_overrides[get_current_user] = lambda: c.student
        client = TestClient(app)
        path = "/api/reservation/availability"
        assert client.get(path, params=params).json()["data"] == expected
        assert client.get(path, params=params | {"start_time": "11:00"}).status_code == 422
    finally:
        app.dependency_overrides = previous
    assert c.db.query(Reservation).count() == 1
    assert actions._pending_actions == {}


def test_quantity_capacity_and_recommended_duration(case):
    c = case
    for _ in range(3):
        book(c)
    params = dict(equipment_id=c.gpu, start_time="10:00", end_time="11:00")
    assert slots(c, **params)["available"]
    book(c)
    result = slots(c, **params)
    assert result["available"] is False
    assert result["alternatives"] == preview(c)["alternatives"]
    assert [s["start_time"] for s in result["alternatives"]] == ["11:00","09:00","11:30"]
    for slot in result["alternatives"]:
        assert slots(c, equipment_id=c.gpu, **slot)["available"]
        assert availability.minutes(slot["end_time"]) - availability.minutes(slot["start_time"]) == 60
    with pytest.raises(BusinessException, match="可改约"):
        book(c)


def test_weekend_fallback_and_time_cutoff(case):
    c = case
    result = slots(c, lab_id=c.chem, start_time="10:00", end_time="11:30")
    assert not result["windows"]
    assert len(result["alternatives"]) == 3
    assert all(s["date"] == c.mon for s in result["alternatives"])
    today = availability.search(c.db, AvailabilityQuery(lab_id=c.cs, date=c.sat),
                                now=datetime.fromisoformat(c.sat + "T16:47:00"))
    assert today["windows"][0]["start_time"] == "16:47"
    assert slots(c, lab_id=c.chem, start_time="01:00", end_time="23:00")["alternatives"] == []


def test_incompatible_equipment_and_dates(case):
    c = case
    with pytest.raises(BusinessException):
        slots(c, lab_id=c.chem, equipment_id=c.gpu)
    for fields in [{"date": "2099-02-31"}, {"start_time":"08:55"},
                   {"start_time":"11:00", "end_time":"11:00"}]:
        with pytest.raises(ValidationError):
            slots(c, **fields)


@pytest.fixture
def shared_store(monkeypatch):
    url = os.environ.get("TEST_REDIS_URL")
    if url:
        clients = [redis.Redis.from_url(url, decode_responses=True) for _ in range(2)]
    else:
        fake = pytest.importorskip("fakeredis")
        server = fake.FakeServer()
        clients = [fake.FakeRedis(server=server, decode_responses=True) for _ in range(2)]
    monkeypatch.setattr(settings, "REDIS_URL", "first")
    monkeypatch.setattr(redis_actions, "client", lambda name: clients[0 if name == "first" else 1])
    yield clients
    for client in clients:
        client.close()


def test_shared_confirmation_owner_and_release(case, shared_store):
    c = case
    ticket = preview(c)["action_id"]
    assert 0 < shared_store[1].ttl(redis_actions.key(ticket)) <= 300
    assert not actions._pending_actions
    with pytest.raises(BusinessException) as exc:
        actions.reject_pending_action(SimpleNamespace(id=c.student.id+1,token_version=1), ticket)
    assert exc.value.code == 403
    assert redis_actions.take("other", ticket, c.student.id, c.student.token_version+1) is None
    settings.REDIS_URL = "second"
    created = actions.confirm_pending_action(c.db, c.student, ticket)
    assert created["reservation"]["equipment_id"] == c.gpu
    with pytest.raises(BusinessException) as exc:
        actions.confirm_pending_action(c.db, c.student, ticket)
    assert exc.value.code == 404
    cancel = json.loads(c.tools["prepare_cancel_reservation"].invoke(
        {"reservation_id": created["reservation"]["id"]}))
    actions.reject_pending_action(c.student, cancel["action_id"])
    assert not shared_store[0].exists(redis_actions.key(cancel["action_id"]))
    assert c.db.query(Reservation).one().status == 0


def test_redis_concurrent_consumption_and_expiry(case, shared_store):
    c = case
    owner, version = c.student.id, c.student.token_version
    ticket = preview(c)["action_id"]
    gate = Barrier(2)
    def consume(worker):
        gate.wait(timeout=5)
        return redis_actions.take(worker, ticket, owner, version)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(consume, ["first","second"]))
    assert sum(r is not None for r in results) == 1
    expired = preview(c)["action_id"]
    assert shared_store[1].pexpireat(redis_actions.key(expired), 1)
    assert redis_actions.take("first", expired, owner, version) is None


def test_unavailable_redis_does_not_create_local_draft(case, monkeypatch):
    def unavailable(_):
        raise redis.ConnectionError("test")
    monkeypatch.setattr(settings, "REDIS_URL", "test")
    monkeypatch.setattr(redis_actions, "client", unavailable)
    assert preview(case)["ok"] is False
    assert not actions._pending_actions
