"""验证改权已经提交后，已通过初次鉴权的请求不能沿用旧权限。"""

from concurrent.futures import ThreadPoolExecutor
import threading
from uuid import uuid4

import pytest
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials
from pymysql.constants import ER
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.dependencies.auth import bearer_scheme, get_current_admin, get_current_user
from app.main import app
from app.database import SessionLocal, engine, get_db
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.schemas.user import UserAdminUpdateRequest
from app.services import dashboard_service, equipment_service, reservation_service, user_service
from tests.conftest import asgi_request, login_and_get_token
from tests.test_user_deletion_concurrency import booking_account, booking_request


def set_role(user_id, admin_token, role):
    return asgi_request("PUT", f"/api/user/{user_id}", {"role": role}, token=admin_token)[2]


@pytest.mark.parametrize("channel", ["manual", "ai"])
def test_role_change_blocks_booking_after_authentication(booking_account, channel, monkeypatch):
    user_id, admin_token, student_token, _ = booking_account
    path, data = booking_request(booking_account, channel)
    authenticated = threading.Event()
    resume = threading.Event()
    original = reservation_service.create_reservation

    def pause_after_auth(*args, **kwargs):
        authenticated.set()
        assert resume.wait(timeout=10)
        return original(*args, **kwargs)

    monkeypatch.setattr(reservation_service, "create_reservation", pause_after_auth)
    with ThreadPoolExecutor(max_workers=1) as pool:
        booking = pool.submit(asgi_request, "POST", path, data, token=student_token)
        try:
            assert authenticated.wait(timeout=10)
            assert set_role(user_id, admin_token, "admin")["code"] == 200
        finally:
            resume.set()
        result = booking.result(timeout=10)[2]
        assert result["code"] == 401, result

    with SessionLocal() as db:
        assert db.query(Reservation).filter_by(user_id=user_id).count() == 0


@pytest.mark.parametrize(
    "operation",
    [
        "create_lab", "update_lab", "delete_lab", "create_equipment", "update_equipment",
        "delete_equipment", "create_user", "update_user", "delete_user", "reset_password", "audit",
    ],
)
def test_demotion_blocks_each_admin_write_after_initial_auth(booking_account, operation, monkeypatch):
    actor_id, admin_token, student_token, payload = booking_account
    lab_id = payload["lab_id"]
    new_name = f"角色回归-{uuid4().hex}"
    target_name = f"target_{uuid4().hex}"
    equipment_id = target_id = booking_id = None
    if operation == "audit":
        booked = asgi_request("POST", "/api/reservation", payload, token=student_token)[2]
        assert booked["code"] == 200, booked
        booking_id = booked["data"]["id"]
    with SessionLocal() as db:
        username = db.get(User, actor_id).username
        if operation in ("update_equipment", "delete_equipment"):
            equipment = Equipment(lab_id=lab_id, name="角色回归设备", status=1)
            db.add(equipment)
            db.flush()
            equipment_id = equipment.id
        if operation in ("update_user", "delete_user", "reset_password"):
            target = User(username=target_name, name=target_name, password="unused-test-value")
            db.add(target)
            db.flush()
            target_id = target.id
        db.commit()

    routes = {
        "create_lab": ("POST", "/api/lab", {"name": new_name}),
        "update_lab": ("PUT", f"/api/lab/{lab_id}", {"status": 0}),
        "delete_lab": ("DELETE", f"/api/lab/{lab_id}", None),
        "create_equipment": ("POST", "/api/equipment", {"lab_id": lab_id, "name": new_name}),
        "update_equipment": ("PUT", f"/api/equipment/{equipment_id}", {"status": 0}),
        "delete_equipment": ("DELETE", f"/api/equipment/{equipment_id}", None),
        "create_user": ("POST", "/api/user", {"username": target_name}),
        "update_user": ("PUT", f"/api/user/{target_id}", {"role": "admin"}),
        "delete_user": ("DELETE", f"/api/user/{target_id}", None),
        "reset_password": ("PUT", f"/api/user/{target_id}/reset-password", None),
        "audit": ("PUT", f"/api/reservation/{booking_id}/audit", {"status": 1}),
    }
    assert set_role(actor_id, admin_token, "admin")["code"] == 200
    old_token = login_and_get_token(username, "123456")
    authenticated = threading.Event()
    resume = threading.Event()

    def pause_after_admin_auth(request: Request, user: User = Depends(get_current_user)):
        admin = get_current_admin(user)
        if request.headers.get("authorization") == f"Bearer {old_token}":
            authenticated.set()
            assert resume.wait(timeout=10)
        return admin

    monkeypatch.setitem(app.dependency_overrides, get_current_admin, pause_after_admin_auth)
    try:
        method, path, data = routes[operation]
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(asgi_request, method, path, data, token=old_token)
            try:
                assert authenticated.wait(timeout=10)
                assert set_role(actor_id, admin_token, "student")["code"] == 200
            finally:
                resume.set()
            result = request.result(timeout=10)[2]
            assert result["code"] == 401, result

        fresh_token = login_and_get_token(username, "123456")
        assert asgi_request(method, path, data, token=fresh_token)[0] == 403
        with SessionLocal() as db:
            assert db.get(Lab, lab_id).status == 1
            assert db.query(Lab.id).filter_by(name=new_name).first() is None
            assert db.query(Equipment.id).filter_by(name=new_name).first() is None
            if equipment_id:
                assert db.get(Equipment, equipment_id).status == 1
            if target_id:
                target = db.get(User, target_id)
                assert target.role == "student" and target.token_version == 1
            else:
                assert db.query(User.id).filter_by(username=target_name).first() is None
            if booking_id:
                assert db.get(Reservation, booking_id).status == 0
    finally:
        with SessionLocal() as db:
            db.query(Equipment).filter_by(lab_id=lab_id).delete()
            db.query(Lab).filter_by(name=new_name).delete()
            db.query(User).filter_by(username=target_name).delete()
            db.commit()


def test_equipment_retry_rechecks_permissions_after_rollback(booking_account, monkeypatch):
    actor_id, admin_token, _, payload = booking_account
    assert set_role(actor_id, admin_token, "admin")["code"] == 200
    with SessionLocal() as db:
        username = db.get(User, actor_id).username
        target = Lab(name=f"迁移重试-{uuid4().hex}")
        equipment = Equipment(lab_id=payload["lab_id"], name="迁移重试设备")
        db.add_all([target, equipment])
        db.flush()
        target_id, equipment_id = target.id, equipment.id
        db.commit()
    old_token = login_and_get_token(username, "123456")
    url = f"/api/equipment/{equipment_id}"
    snapshot_ready = threading.Event()
    allow_first_attempt = threading.Event()
    retry_ready = threading.Event()
    allow_retry = threading.Event()
    calls = 0
    original = equipment_service.lock_admin_for_write

    def pause_before_recheck(db, user_id, version):
        nonlocal calls
        if user_id == actor_id:
            calls += 1
            if calls == 2:
                retry_ready.set()
                assert allow_retry.wait(timeout=10)
        return original(db, user_id, version)

    def pause_after_parent_snapshot(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("SELECT equipments.lab_id ") and not snapshot_ready.is_set():
            snapshot_ready.set()
            assert allow_first_attempt.wait(timeout=10)

    monkeypatch.setattr(equipment_service, "lock_admin_for_write", pause_before_recheck)
    event.listen(engine, "after_cursor_execute", pause_after_parent_snapshot)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(asgi_request, "PUT", url, {"status": 0}, token=old_token)
            try:
                assert snapshot_ready.wait(timeout=10)
                assert asgi_request("PUT", url, {"lab_id": target_id}, token=admin_token)[2]["code"] == 200
                allow_first_attempt.set()
                assert retry_ready.wait(timeout=10)
                assert set_role(actor_id, admin_token, "student")["code"] == 200
            finally:
                allow_first_attempt.set()
                allow_retry.set()
            result = request.result(timeout=10)[2]
            assert result["code"] == 401, result
        with SessionLocal() as db:
            current = db.get(Equipment, equipment_id)
            assert current.lab_id == target_id and current.status == 1
    finally:
        event.remove(engine, "after_cursor_execute", pause_after_parent_snapshot)
        with SessionLocal() as db:
            db.query(Equipment).filter_by(id=equipment_id).delete()
            db.query(Lab).filter_by(id=target_id).delete()
            db.commit()


def test_two_admins_cannot_both_demote_each_other(booking_account, monkeypatch):
    first_id, admin_token, _, _ = booking_account
    other_name = f"peer_{uuid4().hex}"
    assert set_role(first_id, admin_token, "admin")["code"] == 200
    created = asgi_request(
        "POST", "/api/user", {"username": other_name, "role": "admin"}, token=admin_token
    )[2]
    assert created["code"] == 200
    second_id = created["data"]["id"]
    with SessionLocal() as db:
        first_name = db.get(User, first_id).username
    first_token = login_and_get_token(first_name, "123456")
    second_token = login_and_get_token(other_name, "123456")
    barrier = threading.Barrier(2, timeout=10)

    def align_initial_auth(user: User = Depends(get_current_user)):
        authorized = get_current_admin(user)
        if user.id in (first_id, second_id):
            barrier.wait()
        return authorized

    monkeypatch.setitem(app.dependency_overrides, get_current_admin, align_initial_auth)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(set_role, second_id, first_token, "student")
            second = pool.submit(set_role, first_id, second_token, "student")
            assert sorted([first.result(timeout=15)["code"], second.result(timeout=15)["code"]]) == [200, 401]
        with SessionLocal() as db:
            assert sorted([db.get(User, first_id).role, db.get(User, second_id).role]) == ["admin", "student"]
    finally:
        with SessionLocal() as db:
            db.query(User).filter_by(id=second_id).delete()
            db.commit()


@pytest.mark.parametrize("view", ["users", "reservations", "dashboard"])
def test_demotion_blocks_sensitive_read_after_initial_auth(booking_account, view, monkeypatch):
    actor_id, admin_token, student_token, payload = booking_account
    own = asgi_request("POST", "/api/reservation", payload, token=student_token)[2]
    assert own["code"] == 200
    other = asgi_request(
        "POST", "/api/reservation", {**payload, "start_time": "10:00", "end_time": "11:00"},
        token=admin_token,
    )[2]
    assert other["code"] == 200
    own_id, other_id = own["data"]["id"], other["data"]["id"]
    paths = {
        "users": ("/api/user/list", {"keywords": "admin"}),
        "reservations": ("/api/reservation/list", {"lab_id": payload["lab_id"], "only_mine": False}),
        "dashboard": ("/api/dashboard/stats", None),
    }
    path, query = paths[view]

    try:
        with SessionLocal() as db:
            username = db.get(User, actor_id).username
        assert set_role(actor_id, admin_token, "admin")["code"] == 200
        old_token = login_and_get_token(username, "123456")
        genuine_admin = asgi_request("GET", path, query=query, token=old_token)[2]
        assert genuine_admin["code"] == 200
        admin_data = genuine_admin["data"]
        if view == "users":
            assert any(user["username"] == "admin" for user in admin_data["list"])
        elif view == "reservations":
            assert {row["id"] for row in admin_data["list"]} == {own_id, other_id}
        else:
            assert admin_data["user_count"] is not None
            assert any(row["id"] == other_id for row in admin_data["recent_reservations"])

        authenticated = threading.Event()
        resume = threading.Event()

        def pause_after_auth(
            request: Request,
            credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
            db: Session = Depends(get_db),
        ):
            user = get_current_user(credentials, db)
            if request.headers.get("authorization") == f"Bearer {old_token}":
                authenticated.set()
                assert resume.wait(timeout=10)
            return user

        monkeypatch.setitem(app.dependency_overrides, get_current_user, pause_after_auth)
        with ThreadPoolExecutor(max_workers=1) as pool:
            read = pool.submit(asgi_request, "GET", path, query=query, token=old_token)
            try:
                assert authenticated.wait(timeout=10)
                assert set_role(actor_id, admin_token, "student")["code"] == 200
            finally:
                resume.set()
            result = read.result(timeout=10)[2]
            assert result["code"] == 401, result
            assert result["data"] is None

        fresh_token = login_and_get_token(username, "123456")
        _, _, scoped = asgi_request("GET", path, query=query, token=fresh_token)
        if view == "users":
            assert scoped["code"] == 403 and scoped["data"] is None
        elif view == "reservations":
            assert scoped["code"] == 200 and scoped["data"]["total"] == 1
            assert [row["id"] for row in scoped["data"]["list"]] == [own_id]
        else:
            assert scoped["code"] == 200 and scoped["data"]["role"] == "student"
            assert scoped["data"]["user_count"] is None
            assert scoped["data"]["total_reservation_count"] == 1
            assert [row["id"] for row in scoped["data"]["recent_reservations"]] == [own_id]
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(id=other_id).delete()
            db.commit()


def test_sensitive_read_keeps_role_lock_until_transaction_finishes(booking_account, monkeypatch):
    actor_id, admin_token, _, _ = booking_account
    assert set_role(actor_id, admin_token, "admin")["code"] == 200
    with SessionLocal() as db:
        username = db.get(User, actor_id).username
    token = login_and_get_token(username, "123456")
    reading = threading.Event()
    finish_read = threading.Event()
    original = dashboard_service.get_dashboard_stats

    def pause_data_read(db, user):
        reading.set()
        assert finish_read.wait(timeout=10)
        return original(db, user)

    monkeypatch.setattr(dashboard_service, "get_dashboard_stats", pause_data_read)
    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(asgi_request, "GET", "/api/dashboard/stats", token=token)
        try:
            assert reading.wait(timeout=10)
            with engine.connect() as conn:
                old_timeout = conn.exec_driver_sql("SELECT @@SESSION.innodb_lock_wait_timeout").scalar_one()
                conn.exec_driver_sql("SET SESSION innodb_lock_wait_timeout=1")
                conn.commit()
                try:
                    with Session(bind=conn) as editor:
                        admin = editor.query(User).filter_by(username="admin").one()
                        with pytest.raises(OperationalError) as error:
                            user_service.update_user(
                                editor, actor_id, UserAdminUpdateRequest(role="student"), admin
                            )
                        assert error.value.orig.args[0] == ER.LOCK_WAIT_TIMEOUT
                finally:
                    conn.exec_driver_sql("SET SESSION innodb_lock_wait_timeout=%s", (old_timeout,))
                    conn.commit()
        finally:
            finish_read.set()

        completed = request.result(timeout=10)[2]
        assert completed["code"] == 200 and completed["data"]["role"] == "admin"

    assert set_role(actor_id, admin_token, "student")["code"] == 200
    assert asgi_request("GET", "/api/dashboard/stats", token=token)[2]["code"] == 401
