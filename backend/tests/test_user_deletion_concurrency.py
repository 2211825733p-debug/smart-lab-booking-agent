"""在真实 MySQL 中验证删除预约人、吊销会话与预约写入的并发行为。"""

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
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.schemas.reservation import ReservationCreateRequest
from app.schemas.user import UserAdminUpdateRequest
from app.services import agent_tools, reservation_service, user_service
from tests.conftest import asgi_request, login_and_get_token


@pytest.fixture
def booking_account():
    admin_token = login_and_get_token("admin", "admin123")
    name = f"booking_{uuid4().hex}"
    created = asgi_request("POST", "/api/user", {"username": name}, token=admin_token)[2]
    assert created["code"] == 200, created
    user_id = created["data"]["id"]
    student_token = login_and_get_token(name, "123456")
    with SessionLocal() as db:
        lab = Lab(name=f"预约人并发测试-{uuid4().hex}", open_time="08:00", close_time="21:00")
        db.add(lab)
        db.flush()
        lab_id = lab.id
        db.commit()

    payload = {
        "lab_id": lab_id,
        "date": (date.today() + timedelta(days=1)).isoformat(),
        "start_time": "09:00",
        "end_time": "10:00",
    }
    try:
        yield user_id, admin_token, student_token, payload
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(user_id=user_id).delete()
            db.query(User).filter_by(id=user_id).delete()
            db.query(Lab).filter_by(id=lab_id).delete()
            db.commit()


def ai_action_url(user_id, tool_name, arguments):
    with SessionLocal() as db:
        version = db.get(User, user_id).token_version
    tools = agent_tools.build_tools(user_id, token_version=version)
    prepare = next(tool for tool in tools if tool.name == tool_name)
    draft = json.loads(prepare.invoke(arguments))
    assert draft["requires_confirmation"], draft
    return f"/api/ai/actions/{draft['action_id']}/confirm"


def booking_request(account, channel):
    user_id, _, _, payload = account
    if channel == "ai":
        return ai_action_url(user_id, "prepare_lab_reservation", payload), None
    return "/api/reservation", payload


@pytest.mark.parametrize("channel", ["manual", "ai"])
@pytest.mark.parametrize("first", ["delete", "booking"])
def test_delete_user_racing_an_authenticated_booking(booking_account, channel, first):
    user_id, admin_token, student_token, _ = booking_account
    path, payload = booking_request(booking_account, channel)
    booking_ready = threading.Event()
    proceed = threading.Event()

    def before_execute(conn, cursor, statement, parameters, context, executemany):
        if first == "delete" and (
            ("FROM labs" in statement and "FOR UPDATE" in statement)
            or ("users.token_version =" in statement and ("LOCK IN SHARE MODE" in statement or "FOR SHARE" in statement))
        ):
            # 请求已通过鉴权，但还未取得能保护预约人关联的锁。
            booking_ready.set()
            assert proceed.wait(timeout=10)
        if first == "booking" and (
            statement.startswith("DELETE FROM users ")
            or ("FROM users" in statement and "FOR UPDATE" in statement)
        ):
            proceed.set()

    def after_execute(conn, cursor, statement, parameters, context, executemany):
        if first == "booking" and statement.startswith("INSERT INTO reservations "):
            booking_ready.set()
            assert proceed.wait(timeout=10)

    def book():
        return asgi_request("POST", path, payload, token=student_token)[2]

    def delete():
        return asgi_request("DELETE", f"/api/user/{user_id}", token=admin_token)[2]

    event.listen(engine, "before_cursor_execute", before_execute)
    event.listen(engine, "after_cursor_execute", after_execute)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            booked = pool.submit(book)
            try:
                assert booking_ready.wait(timeout=10)
                deleted = pool.submit(delete)
                if first == "delete":
                    assert deleted.result(timeout=10)["code"] == 200
                    proceed.set()
                    result = booked.result(timeout=10)
                    assert result["code"] == 401, result
                else:
                    assert booked.result(timeout=10)["code"] == 200
                    result = deleted.result(timeout=10)
                    assert result["code"] == 400, result
            finally:
                proceed.set()
    finally:
        event.remove(engine, "before_cursor_execute", before_execute)
        event.remove(engine, "after_cursor_execute", after_execute)

    with SessionLocal() as db:
        user = db.get(User, user_id)
        rows = db.query(Reservation).filter_by(user_id=user_id).all()
        if first == "delete":
            assert user is None and rows == []
        else:
            assert user is not None and len(rows) == 1
            assert rows[0].user.id == user_id and rows[0].status == 0


def test_booking_rechecks_deleted_user_without_database_fk(booking_account):
    user_id, admin_token, _, payload = booking_account
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        conn.exec_driver_sql("SET SESSION FOREIGN_KEY_CHECKS=0")
        conn.commit()
        try:
            with Session(bind=conn) as db:
                authenticated = db.get(User, user_id)
                result = asgi_request("DELETE", f"/api/user/{user_id}", token=admin_token)[2]
                assert result["code"] == 200
                with pytest.raises(BusinessException) as error:
                    reservation_service.create_reservation(db, authenticated, ReservationCreateRequest(**payload))
                assert error.value.code == 401
        finally:
            conn.exec_driver_sql("SET SESSION FOREIGN_KEY_CHECKS=1")
            conn.commit()

    with SessionLocal() as db:
        assert db.query(Reservation).filter_by(user_id=user_id).count() == 0


def test_delete_rechecks_new_historical_booking_without_database_fk(booking_account):
    user_id, _, student_token, payload = booking_account
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        conn.exec_driver_sql("SET SESSION FOREIGN_KEY_CHECKS=0")
        conn.commit()
        try:
            with Session(bind=conn) as db:
                admin = db.query(User).filter_by(username="admin").one()
                assert db.get(User, user_id) is not None
                booked = asgi_request("POST", "/api/reservation", payload, token=student_token)[2]
                assert booked["code"] == 200
                reservation_id = booked["data"]["id"]
                canceled = asgi_request(
                    "PUT", f"/api/reservation/{reservation_id}/cancel", token=student_token
                )[2]
                assert canceled["code"] == 200
                with pytest.raises(BusinessException, match="存在关联业务记录"):
                    user_service.delete_user(db, user_id, admin)
        finally:
            conn.exec_driver_sql("SET SESSION FOREIGN_KEY_CHECKS=1")
            conn.commit()

    with SessionLocal() as db:
        assert db.get(Reservation, reservation_id).user.id == user_id


def test_only_one_concurrent_user_delete_reports_success(booking_account):
    user_id, admin_token, _, _ = booking_account
    barrier = threading.Barrier(2, timeout=10)

    def targets_user(statement, parameters):
        return statement.startswith("SELECT users.") and user_id in parameters.values()

    def before_read(conn, cursor, statement, parameters, context, executemany):
        if targets_user(statement, parameters) and "FOR UPDATE" in statement:
            barrier.wait()

    def after_read(conn, cursor, statement, parameters, context, executemany):
        if targets_user(statement, parameters) and "FOR UPDATE" not in statement:
            barrier.wait()

    def delete():
        return asgi_request("DELETE", f"/api/user/{user_id}", token=admin_token)[2]

    event.listen(engine, "before_cursor_execute", before_read)
    event.listen(engine, "after_cursor_execute", after_read)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(delete) for _ in range(2)]
            responses = [request.result(timeout=10) for request in requests]
        assert sorted(response["code"] for response in responses) == [200, 404], responses
    finally:
        event.remove(engine, "before_cursor_execute", before_read)
        event.remove(engine, "after_cursor_execute", after_read)


def revoke_session(account, mode):
    user_id, admin_token, student_token, _ = account
    if mode == "disable":
        return asgi_request("PUT", f"/api/user/{user_id}", {"status": 0}, token=admin_token)[2]
    if mode == "reset":
        return asgi_request("PUT", f"/api/user/{user_id}/reset-password", token=admin_token)[2]
    return asgi_request("POST", "/api/auth/logout", token=student_token)[2]


@pytest.mark.parametrize("mode", ["disable", "reset", "logout"])
@pytest.mark.parametrize("channel", ["manual", "ai", "cancel", "ai_cancel"])
def test_revocation_after_authentication_prevents_booking_write(booking_account, mode, channel, monkeypatch):
    user_id, _, student_token, payload = booking_account
    is_cancel = channel in ("cancel", "ai_cancel")
    if is_cancel:
        booked = asgi_request("POST", "/api/reservation", payload, token=student_token)[2]
        assert booked["code"] == 200
        reservation_id = booked["data"]["id"]
        method, path, data = "PUT", f"/api/reservation/{reservation_id}/cancel", None
        if channel == "ai_cancel":
            method = "POST"
            path = ai_action_url(user_id, "prepare_cancel_reservation", {"reservation_id": reservation_id})
    else:
        method = "POST"
        path, data = booking_request(booking_account, channel)

    authorized = threading.Event()
    resume_write = threading.Event()
    service_name = "cancel_reservation" if is_cancel else "create_reservation"
    original = getattr(reservation_service, service_name)

    def pause_after_auth(*args, **kwargs):
        # 两条入口均已通过鉴权；AI 入口也已核对草案归属和原会话版本。
        authorized.set()
        assert resume_write.wait(timeout=10)
        return original(*args, **kwargs)

    monkeypatch.setattr(reservation_service, service_name, pause_after_auth)
    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(asgi_request, method, path, data, token=student_token)
        try:
            assert authorized.wait(timeout=10)
            revoked = revoke_session(booking_account, mode)
            assert revoked["code"] == 200, revoked
        finally:
            resume_write.set()
        result = request.result(timeout=10)[2]
        assert result["code"] == 401, result

    with SessionLocal() as db:
        rows = db.query(Reservation).filter_by(user_id=user_id).all()
        if is_cancel:
            assert [(row.id, row.status) for row in rows] == [(reservation_id, 0)]
        else:
            assert rows == []


@pytest.mark.parametrize("mode", ["disable", "reset", "logout"])
def test_ai_confirmation_holding_user_lock_commits_before_revocation(booking_account, mode):
    user_id, _, student_token, _ = booking_account
    path, data = booking_request(booking_account, "ai")
    insert_ready = threading.Event()
    revoke_ready = threading.Event()

    def before_sql(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE users ") or ("FROM users" in statement and "FOR UPDATE" in statement):
            revoke_ready.set()

    def after_sql(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("INSERT INTO reservations "):
            insert_ready.set()
            assert revoke_ready.wait(timeout=10)

    event.listen(engine, "before_cursor_execute", before_sql)
    event.listen(engine, "after_cursor_execute", after_sql)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            booking = pool.submit(asgi_request, "POST", path, data, token=student_token)
            assert insert_ready.wait(timeout=10)
            revocation = pool.submit(revoke_session, booking_account, mode)
            assert booking.result(timeout=15)[2]["code"] == 200
            assert revocation.result(timeout=15)["code"] == 200
    finally:
        event.remove(engine, "before_cursor_execute", before_sql)
        event.remove(engine, "after_cursor_execute", after_sql)

    assert asgi_request("GET", "/api/user/me", token=student_token)[0] == 401
    with SessionLocal() as db:
        assert db.query(Reservation).filter_by(user_id=user_id).one().status == 0


def test_disable_rechecks_user_if_another_admin_reenabled_the_account(booking_account):
    user_id, admin_token, _, payload = booking_account
    assert revoke_session(booking_account, "disable")["code"] == 200
    with SessionLocal() as editor:
        editor.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        cached = editor.get(User, user_id)
        assert cached.status == 0
        admin = editor.query(User).filter_by(username="admin").one()
        restored = asgi_request("PUT", f"/api/user/{user_id}", {"status": 1}, token=admin_token)[2]
        assert restored["code"] == 200
        token = login_and_get_token(cached.username, "123456")

        disabled = user_service.update_user(editor, user_id, UserAdminUpdateRequest(status=0), admin)
        assert disabled.status == 0
        assert asgi_request("POST", "/api/reservation", payload, token=token)[2]["code"] == 401
