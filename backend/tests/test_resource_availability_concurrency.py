"""实验室或设备变更与预约并发：使用真实 InnoDB 行锁验证两个提交顺序。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
import threading
from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.database import SessionLocal, engine
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.schemas.equipment import EquipmentUpdateRequest
from app.schemas.lab import LabUpdateRequest
from app.services import agent_tools, equipment_service, lab_service
from tests.conftest import asgi_request, login_and_get_token


@pytest.fixture
def resource():
    admin_token = login_and_get_token("admin", "admin123")
    student_token = login_and_get_token("student", "123456")
    with SessionLocal() as db:
        lab = Lab(name=f"可用性测试-{uuid4().hex}", open_time="08:00", close_time="21:00")
        db.add(lab)
        db.flush()
        equipment = Equipment(lab_id=lab.id, name="测试设备", status=1)
        db.add(equipment)
        db.flush()
        lab_id, equipment_id = lab.id, equipment.id
        db.commit()

    try:
        yield lab_id, equipment_id, admin_token, student_token
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(lab_id=lab_id).delete()
            db.query(Equipment).filter_by(id=equipment_id).delete()
            db.query(Lab).filter_by(id=lab_id).delete()
            db.commit()


def booking_payload(lab_id, start="09:00", end="10:00", equipment_id=None):
    return {
        "lab_id": lab_id,
        "equipment_id": equipment_id,
        "date": (date.today() + timedelta(days=1)).isoformat(),
        "start_time": start,
        "end_time": end,
    }


def ai_confirmation_url(payload):
    with SessionLocal() as db:
        student = db.query(User).filter_by(username="student").one()
        tools = agent_tools.build_tools(student.id, token_version=student.token_version)
    prepare = next(tool for tool in tools if tool.name == "prepare_lab_reservation")
    draft = json.loads(prepare.invoke(payload))
    assert draft["requires_confirmation"]
    return f"/api/ai/actions/{draft['action_id']}/confirm"


@pytest.fixture
def relocation_target(resource):
    _, equipment_id, _, _ = resource
    with SessionLocal() as db:
        lab = Lab(name=f"设备迁移目标-{uuid4().hex}", open_time="08:00", close_time="21:00")
        db.add(lab)
        db.flush()
        target_id = lab.id
        db.commit()
    try:
        yield target_id
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(lab_id=target_id).delete()
            db.query(Reservation).filter_by(equipment_id=equipment_id).delete()
            db.query(Equipment).filter_by(id=equipment_id).delete()
            db.query(Lab).filter_by(id=target_id).delete()
            db.commit()


@pytest.mark.parametrize("first", ["admin", "booking"])
@pytest.mark.parametrize(
    "kind,field,old_value,new_value",
    [
        ("lab", "status", 1, 0),
        ("lab", "open_time", "08:00", "09:30"),
        ("lab", "close_time", "21:00", "09:30"),
        ("equipment", "status", 1, 0),
    ],
)
def test_resource_change_and_booking_cannot_both_succeed(resource, first, kind, field, old_value, new_value):
    lab_id, equipment_id, admin_token, student_token = resource
    target = equipment_id if kind == "equipment" else lab_id
    payload = booking_payload(lab_id, equipment_id=equipment_id if kind == "equipment" else None)
    has_lock = threading.Event()
    contender_ready = threading.Event()

    def before_lock(conn, cursor, statement, parameters, context, executemany):
        if "FROM labs" in statement and "FOR UPDATE" in statement and has_lock.is_set():
            contender_ready.set()

    def after_lock(conn, cursor, statement, parameters, context, executemany):
        if "FROM labs" in statement and "FOR UPDATE" in statement and not has_lock.is_set():
            has_lock.set()
            assert contender_ready.wait(timeout=10)

    def change_resource():
        return asgi_request("PUT", f"/api/{kind}/{target}", {field: new_value}, token=admin_token)[2]

    def book():
        return asgi_request("POST", "/api/reservation", payload, token=student_token)[2]

    event.listen(engine, "before_cursor_execute", before_lock)
    event.listen(engine, "after_cursor_execute", after_lock)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            winner, loser = (change_resource, book) if first == "admin" else (book, change_resource)
            first_call = pool.submit(winner)
            assert has_lock.wait(timeout=10)
            second_call = pool.submit(loser)
            assert first_call.result(timeout=10)["code"] == 200
            blocked = second_call.result(timeout=10)
            assert blocked["code"] == 400, blocked
    finally:
        event.remove(engine, "before_cursor_execute", before_lock)
        event.remove(engine, "after_cursor_execute", after_lock)

    with SessionLocal() as db:
        model = Equipment if kind == "equipment" else Lab
        assert getattr(db.get(model, target), field) == (new_value if first == "admin" else old_value)
        rows = db.query(Reservation).filter_by(lab_id=lab_id).all()
        if first == "admin":
            assert rows == []
        else:
            assert len(rows) == 1 and rows[0].status == 0


def test_shrinking_hours_uses_latest_locked_lab_state(resource):
    lab_id, _, admin_token, student_token = resource
    lab_url = f"/api/lab/{lab_id}"
    assert asgi_request("PUT", lab_url, {"close_time": "18:00"}, token=admin_token)[2]["code"] == 200
    with SessionLocal() as editor:
        cached = editor.get(Lab, lab_id)
        assert cached.close_time == "18:00"
        assert asgi_request("PUT", lab_url, {"close_time": "21:00"}, token=admin_token)[2]["code"] == 200
        payload = booking_payload(lab_id, "19:00", "20:00")
        assert asgi_request("POST", "/api/reservation", payload, token=student_token)[2]["code"] == 200

        with pytest.raises(BusinessException, match="有效预约"):
            lab_service.update_lab(editor, lab_id, LabUpdateRequest(close_time="19:30"))

    with SessionLocal() as db:
        assert db.get(Lab, lab_id).close_time == "21:00"


def test_maintenance_uses_latest_locked_device_state(resource):
    lab_id, equipment_id, admin_token, student_token = resource
    device_url = f"/api/equipment/{equipment_id}"
    assert asgi_request("PUT", device_url, {"status": 0}, token=admin_token)[2]["code"] == 200
    with SessionLocal() as editor:
        cached = editor.get(Equipment, equipment_id)
        assert cached.status == 0
        assert asgi_request("PUT", device_url, {"status": 1}, token=admin_token)[2]["code"] == 200
        payload = booking_payload(lab_id, equipment_id=equipment_id)
        assert asgi_request("POST", "/api/reservation", payload, token=student_token)[2]["code"] == 200

        with pytest.raises(BusinessException, match="有效预约"):
            equipment_service.update_equipment(editor, equipment_id, EquipmentUpdateRequest(status=0))

    with SessionLocal() as db:
        assert db.get(Equipment, equipment_id).status == 1


def test_ai_draft_cannot_book_a_device_that_changed_to_maintenance(resource):
    lab_id, equipment_id, admin_token, student_token = resource
    confirm_url = ai_confirmation_url(booking_payload(lab_id, equipment_id=equipment_id))

    result = asgi_request(
        "PUT", f"/api/equipment/{equipment_id}", {"status": 0}, token=admin_token
    )[2]
    assert result["code"] == 200
    confirmation = asgi_request("POST", confirm_url, token=student_token)[2]
    assert confirmation["code"] == 400
    assert "维修中" in confirmation["message"]
    with SessionLocal() as db:
        assert db.query(Reservation).filter_by(lab_id=lab_id).count() == 0


@pytest.mark.parametrize("first", ["admin", "booking"])
@pytest.mark.parametrize("channel", ["manual", "ai"])
@pytest.mark.parametrize("change", ["move", "delete"])
def test_device_move_or_delete_racing_a_booking(resource, relocation_target, first, channel, change):
    lab_id, equipment_id, admin_token, student_token = resource
    device_url = f"/api/equipment/{equipment_id}"
    payload = booking_payload(lab_id, equipment_id=equipment_id)
    confirm_url = ai_confirmation_url(payload) if channel == "ai" else None
    has_lock = threading.Event()
    contender_ready = threading.Event()

    def lock_target(statement):
        if statement.startswith("DELETE FROM equipments "):
            return "equipment"
        if "FOR UPDATE" in statement:
            if "FROM labs" in statement:
                return "lab"
            if "FROM equipments" in statement:
                return "equipment"
        return None

    def before_lock(conn, cursor, statement, parameters, context, executemany):
        if has_lock.is_set() and lock_target(statement):
            contender_ready.set()

    def after_lock(conn, cursor, statement, parameters, context, executemany):
        target = lock_target(statement)
        if not has_lock.is_set() and target and (first == "admin" or target == "equipment"):
            has_lock.set()
            assert contender_ready.wait(timeout=10)

    def change_device():
        if change == "move":
            return asgi_request("PUT", device_url, {"lab_id": relocation_target}, token=admin_token)[2]
        return asgi_request("DELETE", device_url, token=admin_token)[2]

    def book():
        if confirm_url:
            return asgi_request("POST", confirm_url, token=student_token)[2]
        return asgi_request("POST", "/api/reservation", payload, token=student_token)[2]

    event.listen(engine, "before_cursor_execute", before_lock)
    event.listen(engine, "after_cursor_execute", after_lock)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            winner, loser = (change_device, book) if first == "admin" else (book, change_device)
            first_call = pool.submit(winner)
            assert has_lock.wait(timeout=10)
            second_call = pool.submit(loser)
            winning_response = first_call.result(timeout=10)
            assert winning_response["code"] == 200, winning_response
            blocked = second_call.result(timeout=10)
            expected_code = 404 if first == "admin" and change == "delete" else 400
            assert blocked["code"] == expected_code, blocked
    finally:
        event.remove(engine, "before_cursor_execute", before_lock)
        event.remove(engine, "after_cursor_execute", after_lock)

    with SessionLocal() as db:
        device = db.get(Equipment, equipment_id)
        rows = db.query(Reservation).filter_by(equipment_id=equipment_id).all()
        if first == "booking":
            assert device.lab_id == lab_id
            assert len(rows) == 1 and rows[0].lab_id == lab_id and rows[0].status == 0
        else:
            assert rows == []
            if change == "delete":
                assert device is None
            else:
                assert device.lab_id == relocation_target

    if first == "admin" and change == "move":
        at_new_lab = booking_payload(relocation_target, equipment_id=equipment_id)
        replacement = asgi_request("POST", "/api/reservation", at_new_lab, token=student_token)[2]
        assert replacement["code"] == 200, replacement
        assert replacement["data"]["lab_id"] == relocation_target


def test_only_one_concurrent_delete_reports_success(resource):
    _, equipment_id, admin_token, _ = resource
    barrier = threading.Barrier(2, timeout=10)

    def align_initial_reads(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("SELECT equipments.") and "FOR UPDATE" not in statement:
            barrier.wait()

    def delete():
        return asgi_request("DELETE", f"/api/equipment/{equipment_id}", token=admin_token)[2]

    event.listen(engine, "after_cursor_execute", align_initial_reads)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(delete) for _ in range(2)]
            responses = [request.result(timeout=15) for request in requests]
        assert sorted(response["code"] for response in responses) == [200, 404], responses
    finally:
        event.remove(engine, "after_cursor_execute", align_initial_reads)


def test_device_edit_retries_if_cached_parent_was_removed_after_migration(resource, relocation_target):
    lab_id, equipment_id, admin_token, _ = resource
    device_url = f"/api/equipment/{equipment_id}"
    with SessionLocal() as editor:
        editor.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        assert editor.get(Equipment, equipment_id).lab_id == lab_id
        moved = asgi_request("PUT", device_url, {"lab_id": relocation_target}, token=admin_token)[2]
        assert moved["code"] == 200
        assert asgi_request("DELETE", f"/api/lab/{lab_id}", token=admin_token)[2]["code"] == 200

        edited = equipment_service.update_equipment(
            editor, equipment_id, EquipmentUpdateRequest(spec="迁移后的规格")
        )
        assert edited.lab_id == relocation_target
        assert edited.spec == "迁移后的规格"


def test_delete_checks_historical_booking_even_without_database_fk_enforcement(resource):
    lab_id, equipment_id, _, student_token = resource
    payload = booking_payload(lab_id, equipment_id=equipment_id)
    booking = asgi_request("POST", "/api/reservation", payload, token=student_token)[2]
    assert booking["code"] == 200
    reservation_id = booking["data"]["id"]
    canceled = asgi_request(
        "PUT", f"/api/reservation/{reservation_id}/cancel", token=student_token
    )[2]
    assert canceled["code"] == 200

    # 仅关闭本测试连接的外键校验，用于模拟缺约束的旧表。
    with engine.connect() as conn:
        conn.exec_driver_sql("SET SESSION FOREIGN_KEY_CHECKS=0")
        conn.commit()
        try:
            with Session(bind=conn) as db:
                with pytest.raises(BusinessException, match="存在关联预约"):
                    equipment_service.delete_equipment(db, equipment_id)
        finally:
            conn.exec_driver_sql("SET SESSION FOREIGN_KEY_CHECKS=1")
            conn.commit()

    with SessionLocal() as db:
        assert db.get(Reservation, reservation_id).equipment.id == equipment_id


def submit_to_lab(channel, lab_id, equipment_id, admin_token, student_token, confirm_url=None):
    if channel == "move":
        return asgi_request(
            "PUT", f"/api/equipment/{equipment_id}", {"lab_id": lab_id}, token=admin_token
        )[2]
    if channel == "ai":
        return asgi_request("POST", confirm_url, token=student_token)[2]
    return asgi_request(
        "POST", "/api/reservation", booking_payload(lab_id), token=student_token
    )[2]


@pytest.mark.parametrize("first", ["delete", "incoming"])
@pytest.mark.parametrize("channel", ["manual", "ai", "move"])
def test_lab_deletion_races_booking_or_device_arrival(resource, relocation_target, first, channel):
    source_id, equipment_id, admin_token, student_token = resource
    target_id = relocation_target
    lab_url = f"/api/lab/{target_id}"
    confirm_url = ai_confirmation_url(booking_payload(target_id)) if channel == "ai" else None
    has_lock = threading.Event()
    contender_ready = threading.Event()

    def locks_lab(statement):
        return ("FROM labs" in statement and "FOR UPDATE" in statement) or statement.startswith("DELETE FROM labs ")

    def before_lock(conn, cursor, statement, parameters, context, executemany):
        if locks_lab(statement) and has_lock.is_set():
            contender_ready.set()

    def after_lock(conn, cursor, statement, parameters, context, executemany):
        if locks_lab(statement) and not has_lock.is_set():
            has_lock.set()
            assert contender_ready.wait(timeout=10)

    def delete():
        return asgi_request("DELETE", lab_url, token=admin_token)[2]

    def submit():
        return submit_to_lab(channel, target_id, equipment_id, admin_token, student_token, confirm_url)

    event.listen(engine, "before_cursor_execute", before_lock)
    event.listen(engine, "after_cursor_execute", after_lock)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            winner, loser = (delete, submit) if first == "delete" else (submit, delete)
            first_call = pool.submit(winner)
            assert has_lock.wait(timeout=10)
            second_call = pool.submit(loser)
            result = first_call.result(timeout=15)
            assert result["code"] == 200, result
            blocked = second_call.result(timeout=15)
            assert blocked["code"] == (404 if first == "delete" else 400), blocked
    finally:
        event.remove(engine, "before_cursor_execute", before_lock)
        event.remove(engine, "after_cursor_execute", after_lock)

    with SessionLocal() as db:
        lab = db.get(Lab, target_id)
        bookings = db.query(Reservation).filter_by(lab_id=target_id).all()
        device = db.get(Equipment, equipment_id)
        if first == "delete":
            assert lab is None and bookings == [] and device.lab_id == source_id
        elif channel == "move":
            assert lab is not None and bookings == [] and device.lab_id == lab.id
        else:
            assert lab is not None and len(bookings) == 1
            assert bookings[0].equipment_id is None and bookings[0].lab.id == lab.id


def test_only_one_concurrent_lab_deletion_reports_success(resource, relocation_target):
    _, _, admin_token, _ = resource
    barrier = threading.Barrier(2, timeout=10)
    lab_url = f"/api/lab/{relocation_target}"

    def align_locked_reads(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("SELECT labs.") and "FOR UPDATE" in statement:
            barrier.wait()

    def align_ordinary_reads(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("SELECT labs.") and "FOR UPDATE" not in statement:
            barrier.wait()

    def delete():
        return asgi_request("DELETE", lab_url, token=admin_token)[2]

    event.listen(engine, "before_cursor_execute", align_locked_reads)
    event.listen(engine, "after_cursor_execute", align_ordinary_reads)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(delete) for _ in range(2)]
            responses = [request.result(timeout=15) for request in requests]
        assert sorted(response["code"] for response in responses) == [200, 404], responses
    finally:
        event.remove(engine, "before_cursor_execute", align_locked_reads)
        event.remove(engine, "after_cursor_execute", align_ordinary_reads)


@pytest.mark.parametrize("channel", ["manual", "ai", "move"])
def test_lab_deletion_checks_new_links_after_stale_read_without_fk_check(resource, relocation_target, channel):
    _, equipment_id, admin_token, student_token = resource
    target_id = relocation_target
    confirm_url = ai_confirmation_url(booking_payload(target_id)) if channel == "ai" else None
    # 只关闭删除请求所用连接的外键检查，模拟缺少约束的旧表。
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        conn.exec_driver_sql("SET SESSION FOREIGN_KEY_CHECKS=0")
        conn.commit()
        try:
            with Session(bind=conn) as editor:
                lab = editor.get(Lab, target_id)
                assert lab is not None
                created = submit_to_lab(
                    channel, target_id, equipment_id, admin_token, student_token, confirm_url
                )
                assert created["code"] == 200, created
                if channel == "manual":
                    # 历史预约也必须保留实验室关联。
                    reservation_id = created["data"]["id"]
                    canceled = asgi_request(
                        "PUT", f"/api/reservation/{reservation_id}/cancel", token=student_token
                    )[2]
                    assert canceled["code"] == 200
                with pytest.raises(BusinessException, match="仍有关联设备或预约"):
                    lab_service.delete_lab(editor, target_id)
        finally:
            conn.exec_driver_sql("SET SESSION FOREIGN_KEY_CHECKS=1")
            conn.commit()

    with SessionLocal() as db:
        assert db.get(Lab, target_id) is not None
        if channel == "move":
            assert db.get(Equipment, equipment_id).lab.id == target_id
        else:
            assert db.query(Reservation).filter_by(lab_id=target_id).one().lab.id == target_id


def test_five_requests_for_four_units(resource):
    """真实 MySQL 下，五个并发请求最多占用四台同类设备。"""
    lab_id, equipment_id, _, token = resource
    with SessionLocal() as db:
        equipment_service.update_equipment(db, equipment_id, EquipmentUpdateRequest(quantity=4))
    payload = booking_payload(lab_id, equipment_id=equipment_id)
    barrier = threading.Barrier(5)

    def reserve(_):
        barrier.wait(timeout=10)
        return asgi_request("POST", "/api/reservation", payload, token=token)[2]

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(reserve, range(5)))
    assert sorted(r["code"] for r in results) == [200, 200, 200, 200, 400], results
    assert any("冲突" in r["message"] for r in results)
    with SessionLocal() as db:
        assert db.query(Reservation).filter_by(equipment_id=equipment_id).count() == 4
