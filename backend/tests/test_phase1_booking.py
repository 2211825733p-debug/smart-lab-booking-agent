"""Run with pytest --noconftest tests/test_phase1_booking.py (SQLite only)."""
from datetime import date, timedelta
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.common.exceptions import BusinessException
from app.database import Base
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.schemas.equipment import EquipmentUpdateRequest
from app.schemas.reservation import ReservationCreateRequest
from app.services import action_confirm_service, agent_tools, equipment_service, reservation_service


@pytest.fixture()
def case(monkeypatch):
    # ASGI 测试线程与主线程共享同一份隔离库。
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    factory = sessionmaker(bind=engine, autoflush=False)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(action_confirm_service.settings, "REDIS_URL", "")
    monkeypatch.setattr(agent_tools, "SessionLocal", factory)
    monkeypatch.setattr(action_confirm_service, "_pending_actions", {})
    with factory() as db:
        student = User(username="test", name="test", password="unused", role="student")
        cs = Lab(name="计算机实验室", open_time="08:00", close_time="21:00")
        chem = Lab(name="化学实验室", open_time="08:30", close_time="18:00")
        db.add_all([cs, chem, student])
        db.flush()
        gpu = Equipment(lab_id=cs.id, name="高性能 GPU 工作站", quantity=4)
        db.add(gpu)
        db.commit()
        tools = {t.name: t for t in agent_tools.build_tools(student.id, token_version=student.token_version)}
        saturday = date.today() + timedelta(days=7 + (5 - date.today().weekday()) % 7)
        yield SimpleNamespace(
            db=db, student=student, gpu=gpu.id, cs=cs.id, chem=chem.id, sat=saturday.isoformat(),
            mon=(saturday + timedelta(days=2)).isoformat(), tools=tools,
        )
    engine.dispose()


def book(c, **fields):
    payload = dict(lab_id=c.cs, equipment_id=c.gpu, date=c.sat, start_time="10:00", end_time="11:00")
    return reservation_service.create_reservation(c.db, c.student, ReservationCreateRequest(**(payload | fields)))


def manual_booking(c, **changes):
    fields = dict(lab_id=c.cs, date=c.mon, start_time="09:00", end_time="10:00", remark="实验")
    return reservation_service.create_reservation(
        c.db, c.student, ReservationCreateRequest(**(fields | changes)),
        action_id=f"manual:{c.student.id}:retry", return_existing_on_duplicate=True,
    )


def test_manual_retry_requires_same_payload(case):
    first = manual_booking(case)
    assert manual_booking(case, remark=" 实验 ").id == first.id
    for change in (
        dict(lab_id=case.chem), dict(equipment_id=case.gpu), dict(date=case.sat),
        dict(start_time="08:30"), dict(end_time="10:30"), dict(remark="其他用途"),
    ):
        with pytest.raises(BusinessException) as exc:
            manual_booking(case, **change)
        assert exc.value.code == 409
    assert case.db.query(Reservation).count() == 1


def test_manual_retry_after_capacity_race(case, monkeypatch):
    first = manual_booking(case)
    lookup = reservation_service._load_existing_idempotent_booking

    def miss_first_read(*args, **kwargs):
        # 模拟另一请求在首次回查之后、当前请求取得实验室锁之前提交。
        monkeypatch.setattr(reservation_service, "_load_existing_idempotent_booking", lookup)
        return None

    monkeypatch.setattr(reservation_service, "_load_existing_idempotent_booking", miss_first_read)
    assert manual_booking(case).id == first.id
    assert case.db.query(Reservation).count() == 1


def test_manual_retry_cannot_reuse_previous_session_receipt(case):
    manual_booking(case, equipment_id=case.gpu)
    case.student.token_version += 1
    case.db.commit()
    with pytest.raises(BusinessException) as exc:
        manual_booking(case, equipment_id=case.gpu)
    assert exc.value.code == 409
    assert case.db.query(Reservation).count() == 1


def test_cancel_receipt_and_transaction_rollback(case, monkeypatch):
    from app.models.ai_receipt import AIReceipt, receipt_key
    c = case
    created = book(c)
    action = json.loads(c.tools["prepare_cancel_reservation"].invoke({"reservation_id": created.id}))
    action_confirm_service.confirm_pending_action(c.db, c.student, action["action_id"])
    receipt = c.db.query(AIReceipt).filter_by(action_key=receipt_key(action["action_id"])).one()
    assert receipt.cancelled and receipt.reservation_id == created.id

    def fail_commit():
        c.db.flush()
        raise RuntimeError("commit failed")

    monkeypatch.setattr(c.db, "commit", fail_commit)
    req = ReservationCreateRequest(lab_id=c.cs, date=c.mon, start_time="10:00", end_time="11:00")
    with pytest.raises(RuntimeError, match="commit failed"):
        reservation_service.create_reservation(c.db, c.student, req, action_id="failed-write")
    c.db.rollback()
    assert c.db.query(AIReceipt).count() == 1
    assert c.db.query(Reservation).count() == 1


def preview(c, **fields):
    payload = dict(lab_id=c.cs, equipment_id=c.gpu, date=c.sat, start_time="10:00", end_time="11:00")
    return json.loads(c.tools["prepare_lab_reservation"].invoke(payload | fields))


def test_weekend_and_weekday(case):
    c = case
    chem = dict(lab_id=c.chem, equipment_id=None)
    assert "周末" in preview(c, **chem)["error"]
    with pytest.raises(BusinessException):
        book(c, **chem)
    c.db.rollback()
    legacy = Reservation(user_id=c.student.id, date=c.sat, start_time="12:00", end_time="13:00", **chem)
    c.db.add(legacy)
    c.db.commit()
    with pytest.raises(BusinessException):
        reservation_service.audit_reservation(c.db, legacy.id, 1)
    c.db.rollback()
    assert book(c, date=c.mon, **chem).status == 0
    for start, end in [("08:59", "10:00"), ("16:00", "17:01")]:
        with pytest.raises(BusinessException):
            book(c, start_time=start, end_time=end)
        c.db.rollback()
    assert book(c, start_time="09:00", end_time="17:00").status == 0


def test_peak_capacity_recheck_and_release(case):
    c = case
    for _ in range(3):
        book(c)
    draft = preview(c)
    assert draft["requires_confirmation"]
    fourth = book(c)
    assert "冲突" in preview(c)["error"]
    with pytest.raises(BusinessException):
        action_confirm_service.confirm_pending_action(c.db, c.student, draft["action_id"])
    c.db.rollback()
    assert c.db.query(Reservation).count() == 4
    with pytest.raises(BusinessException):
        equipment_service.update_equipment(c.db, c.gpu, EquipmentUpdateRequest(quantity=3))
    reservation_service.cancel_reservation(c.db, c.student, fourth.id)
    assert book(c).status == 0
    assert book(c, start_time="11:00", end_time="12:00").status == 0


def test_disjoint_intervals_and_room_exclusion(case):
    c = case
    equipment_service.update_equipment(c.db, c.gpu, EquipmentUpdateRequest(quantity=2))
    book(c, end_time="10:30")
    book(c, start_time="10:30")
    assert book(c).status == 0
    with pytest.raises(BusinessException):
        book(c, equipment_id=None)
    c.db.rollback()
    book(c, equipment_id=None, date=c.mon)
    assert "冲突" in preview(c, date=c.mon)["error"]


def test_expiry_at_exact_deadline(case, monkeypatch):
    c = case
    monkeypatch.setattr(action_confirm_service, "monotonic", lambda: 10)
    ticket = preview(c)
    assert ticket["expires_in"] == 300
    monkeypatch.setattr(action_confirm_service, "monotonic", lambda: 310)
    with pytest.raises(BusinessException) as err:
        action_confirm_service.confirm_pending_action(c.db, c.student, ticket["action_id"])
    assert err.value.code == 404
    assert c.db.query(Reservation).count() == 0
