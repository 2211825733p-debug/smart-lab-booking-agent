"""
预约核心算法、并发防超卖、设备锁协同与 SQL 计数自动化测试（backend/tests/test_reservation_concurrency.py）
覆盖审计项：
1. 半开区间边界（端点相接放行、重叠拦截）与整间/设备交叉互斥
2. 5 线程并发抢约防超卖实测（真实 MySQL InnoDB FOR UPDATE：严格 1 笔成功、4 笔拦截）
3. 设备更新统一父行锁 + 存在未来有效预约时禁止停用维修或迁移实验室（审计 #5）
4. 三表 joinedload SQL 次数断言（严格 2 条 SQL，杜绝 3N+1）
5. IDOR 越权取消防御(403) + 管理员审核状态机 + 过期扫描
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
import threading
from uuid import uuid4

import pytest
from sqlalchemy import event

from app.common.exceptions import BusinessException
from app.database import SessionLocal, engine
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.schemas.equipment import EquipmentCreateRequest, EquipmentUpdateRequest
from app.schemas.lab import LabUpdateRequest
from app.schemas.reservation import ReservationCreateRequest
from app.services import equipment_service, lab_service, reservation_service
from tests.conftest import asgi_request, login_and_get_token


@pytest.mark.parametrize("operation", ["create", "rename"])
def test_equipment_duplicate_check_reads_after_old_snapshot(operation):
    """鉴权已建立事务快照时，查重仍须看到其他请求刚提交的设备。"""
    name = f"查重设备-{uuid4().hex}"
    previous_name = f"待改名-{uuid4().hex}"
    with SessionLocal() as db:
        lab_id = db.query(Lab.id).order_by(Lab.id).first()[0]

    try:
        with SessionLocal() as stale, SessionLocal() as writer:
            target = None
            if operation == "rename":
                target = equipment_service.create_equipment(
                    writer, EquipmentCreateRequest(lab_id=lab_id, name=previous_name)
                )
            stale.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            assert stale.query(Equipment.id).filter_by(lab_id=lab_id, name=name).first() is None
            equipment_service.create_equipment(
                writer, EquipmentCreateRequest(lab_id=lab_id, name=name)
            )

            with pytest.raises(BusinessException, match="已存在同名设备"):
                if target is None:
                    equipment_service.create_equipment(
                        stale, EquipmentCreateRequest(lab_id=lab_id, name=name)
                    )
                else:
                    equipment_service.update_equipment(
                        stale, target.id, EquipmentUpdateRequest(name=name)
                    )
    finally:
        with SessionLocal() as db:
            db.query(Equipment).filter(
                Equipment.lab_id == lab_id, Equipment.name.in_([name, previous_name])
            ).delete(synchronize_session=False)
            db.commit()


def test_lab_update_validates_hours_after_clearing_a_bound():
    admin_token = login_and_get_token("admin", "admin123")
    _, _, created = asgi_request(
        "POST",
        "/api/lab",
        {"name": f"开放时间测试-{uuid4().hex}", "open_time": "08:00", "close_time": "21:00"},
        token=admin_token,
    )
    assert created["code"] == 200
    lab_url = f"/api/lab/{created['data']['id']}"

    try:
        _, _, updated = asgi_request(
            "PUT", lab_url, {"open_time": "22:00", "close_time": None}, token=admin_token
        )
        assert updated["code"] == 200
        assert updated["data"]["open_time"] == "22:00"
        assert updated["data"]["close_time"] is None

        _, _, invalid = asgi_request(
            "PUT", lab_url, {"close_time": "21:00"}, token=admin_token
        )
        assert invalid["code"] == 400
    finally:
        asgi_request("DELETE", lab_url, token=admin_token)


def test_first_bookings_in_different_labs_survive_concurrent_empty_slot_checks():
    """不同实验室无冲突时，两条预约都应能落库，即使 InnoDB 让其中一条事务重试。"""
    tokens = [login_and_get_token("student", "123456"), login_and_get_token("admin", "admin123")]
    day = (date.today() + timedelta(days=1)).isoformat()
    with SessionLocal() as db:
        labs = [Lab(name=f"并发测试-{uuid4().hex}") for _ in range(2)]
        db.add_all(labs)
        db.flush()
        lab_ids = [lab.id for lab in labs]
        db.commit()

    insert_barrier = threading.Barrier(2, timeout=10)
    seen = threading.local()

    def align_first_inserts(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("INSERT INTO reservations ") and not getattr(seen, "inserted", False):
            seen.inserted = True
            insert_barrier.wait()

    def book(lab_id, token):
        _, _, body = asgi_request(
            "POST", "/api/reservation",
            {"lab_id": lab_id, "date": day, "start_time": "09:00", "end_time": "10:00"},
            token=token,
        )
        return body

    event.listen(engine, "before_cursor_execute", align_first_inserts)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(book, lab_id, token) for lab_id, token in zip(lab_ids, tokens)]
            replies = [request.result(timeout=15) for request in requests]
        assert [reply["code"] for reply in replies] == [200, 200], replies
        with SessionLocal() as db:
            counts = db.query(Reservation).filter(Reservation.lab_id.in_(lab_ids)).all()
            assert sorted(item.lab_id for item in counts) == sorted(lab_ids)
    finally:
        event.remove(engine, "before_cursor_execute", align_first_inserts)
        with SessionLocal() as db:
            db.query(Reservation).filter(Reservation.lab_id.in_(lab_ids)).delete()
            db.query(Lab).filter(Lab.id.in_(lab_ids)).delete()
            db.commit()


@pytest.mark.parametrize("audit_status", [1, 2])
def test_approve_or_reject_vs_cancel_and_rebook(audit_status):
    """真实 API 三方并发，同一预约只能有一个最终状态，同一时段最多一笔有效预约。"""
    student_token = login_and_get_token("student", "123456")
    admin_token = login_and_get_token("admin", "admin123")
    day = (date.today() + timedelta(days=1)).isoformat()
    with SessionLocal() as db:
        lab = Lab(name=f"审核取消测试-{uuid4().hex}")
        db.add(lab)
        db.flush()
        lab_id = lab.id
        db.commit()

    payload = {"lab_id": lab_id, "date": day, "start_time": "11:00", "end_time": "12:00"}
    barrier = threading.Barrier(3, timeout=10)

    def race(method, path, data, token):
        barrier.wait()
        return asgi_request(method, path, data, token=token)[2]

    try:
        _, _, booked = asgi_request("POST", "/api/reservation", payload, token=student_token)
        assert booked["code"] == 200, booked
        reservation_id = booked["data"]["id"]
        path = f"/api/reservation/{reservation_id}"

        with ThreadPoolExecutor(max_workers=3) as pool:
            audit = pool.submit(race, "PUT", f"{path}/audit", {"status": audit_status}, admin_token)
            cancel = pool.submit(race, "PUT", f"{path}/cancel", None, student_token)
            rebook = pool.submit(race, "POST", "/api/reservation", payload, admin_token)
            audited, canceled, replacement = [request.result(timeout=15) for request in (audit, cancel, rebook)]

        assert sorted([audited["code"], canceled["code"]]) == [200, 400]
        winning_status = audit_status if audited["code"] == 200 else 3
        assert replacement["code"] in (200, 400)
        if winning_status == 1:
            assert replacement["code"] == 400
        elif replacement["code"] == 400:
            _, _, replacement = asgi_request("POST", "/api/reservation", payload, token=admin_token)
            assert replacement["code"] == 200

        with SessionLocal() as db:
            assert db.get(Reservation, reservation_id).status == winning_status
            active = db.query(Reservation).filter(
                Reservation.lab_id == lab_id, Reservation.status.in_([0, 1])
            ).all()
            expected_id = reservation_id if winning_status == 1 else replacement["data"]["id"]
            assert [item.id for item in active] == [expected_id]
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(lab_id=lab_id).delete()
            db.query(Lab).filter_by(id=lab_id).delete()
            db.commit()


@pytest.mark.parametrize("first_action", ["cancel", "audit"])
def test_locking_status_check_refreshes_a_preloaded_reservation(first_action):
    """即使会话已读过待审核状态，也不能覆盖另一事务提交的终态。"""
    student_token = login_and_get_token("student", "123456")
    admin_token = login_and_get_token("admin", "admin123")
    with SessionLocal() as db:
        lab_id = db.query(Lab.id).filter_by(status=1).order_by(Lab.id).first()[0]

    _, _, booked = asgi_request(
        "POST", "/api/reservation",
        {"lab_id": lab_id, "date": (date.today() + timedelta(days=1)).isoformat(),
         "start_time": "15:00", "end_time": "16:00"},
        token=student_token,
    )
    assert booked["code"] == 200, booked
    reservation_id = booked["data"]["id"]
    path = f"/api/reservation/{reservation_id}"

    try:
        with SessionLocal() as db:
            cached = db.get(Reservation, reservation_id)
            assert cached.status == 0
            if first_action == "cancel":
                _, _, first = asgi_request("PUT", f"{path}/cancel", token=student_token)
                assert first["code"] == 200
                with pytest.raises(BusinessException, match="已取消"):
                    reservation_service.audit_reservation(db, reservation_id, 1)
            else:
                _, _, first = asgi_request("PUT", f"{path}/audit", {"status": 1}, token=admin_token)
                assert first["code"] == 200
                student = db.query(User).filter_by(username="student").one()
                with pytest.raises(BusinessException, match="已通过"):
                    reservation_service.cancel_reservation(db, student, reservation_id)

        with SessionLocal() as db:
            assert db.get(Reservation, reservation_id).status == first["data"]["status"]
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(id=reservation_id).delete()
            db.commit()


def test_reservation_intervals_cross_conflict_concurrency_and_locks():
    """综合验证半开区间、交叉互斥、5 线程并发防超卖与设备活跃预约保护。"""
    # 第二间种子实验室周末关闭，抢约测试使用下一个工作日。
    target = date.today() + timedelta(days=1)
    while target.weekday() >= 5:
        target += timedelta(days=1)
    tomorrow = target.isoformat()
    created_ids: list[int] = []

    db_init = SessionLocal()
    try:
        labs = db_init.query(Lab).filter(Lab.status == 1).order_by(Lab.id.asc()).all()
        assert len(labs) >= 2
        lab1, lab2 = labs[0], labs[1]
        lab1_eqs = (
            db_init.query(Equipment)
            .filter(Equipment.lab_id == lab1.id, Equipment.status == 1)
            .order_by(Equipment.id.asc())
            .all()
        )
        assert len(lab1_eqs) >= 2
        eq_a, eq_b = lab1_eqs[0], lab1_eqs[1]
    finally:
        db_init.close()

    stu_token = login_and_get_token("student", "123456")

    try:
        # 1. 整间预约 [09:00, 10:00) 成功；端点相接 [10:00, 11:00) 放行；重叠 [09:30, 10:30) 拦截
        _, _, r1 = asgi_request(
            "POST",
            "/api/reservation",
            {"lab_id": lab1.id, "date": tomorrow, "start_time": "09:00", "end_time": "10:00"},
            token=stu_token,
        )
        assert r1["code"] == 200
        created_ids.append(r1["data"]["id"])

        _, _, r_adj = asgi_request(
            "POST",
            "/api/reservation",
            {"lab_id": lab1.id, "date": tomorrow, "start_time": "10:00", "end_time": "11:00"},
            token=stu_token,
        )
        assert r_adj["code"] == 200
        created_ids.append(r_adj["data"]["id"])

        _, _, r_overlap = asgi_request(
            "POST",
            "/api/reservation",
            {"lab_id": lab1.id, "date": tomorrow, "start_time": "09:30", "end_time": "10:30"},
            token=stu_token,
        )
        assert r_overlap["code"] == 400

        # 2. 交叉互斥：整间已约时段禁约内部设备；单台设备已约时禁约整间但同室另一台设备放行
        _, _, r_cross1 = asgi_request(
            "POST",
            "/api/reservation",
            {
                "lab_id": lab1.id,
                "equipment_id": eq_a.id,
                "date": tomorrow,
                "start_time": "09:00",
                "end_time": "10:00",
            },
            token=stu_token,
        )
        assert r_cross1["code"] == 400

        _, _, r_eq_a = asgi_request(
            "POST",
            "/api/reservation",
            {
                "lab_id": lab1.id,
                "equipment_id": eq_a.id,
                "date": tomorrow,
                "start_time": "13:00",
                "end_time": "14:00",
            },
            token=stu_token,
        )
        assert r_eq_a["code"] == 200
        created_ids.append(r_eq_a["data"]["id"])

        _, _, r_whole_blocked = asgi_request(
            "POST",
            "/api/reservation",
            {"lab_id": lab1.id, "date": tomorrow, "start_time": "13:00", "end_time": "14:00"},
            token=stu_token,
        )
        assert r_whole_blocked["code"] == 400

        _, _, r_eq_b = asgi_request(
            "POST",
            "/api/reservation",
            {
                "lab_id": lab1.id,
                "equipment_id": eq_b.id,
                "date": tomorrow,
                "start_time": "13:00",
                "end_time": "14:00",
            },
            token=stu_token,
        )
        assert r_eq_b["code"] == 200
        created_ids.append(r_eq_b["data"]["id"])

        # 3. 设备存在有效未来预约时，管理员禁止将其改为维修中或迁移实验室（审计 #5）
        db_eq = SessionLocal()
        try:
            try:
                equipment_service.update_equipment(db_eq, eq_a.id, EquipmentUpdateRequest(status=0))
                raise AssertionError("设备存在有效预约时不应允许设为维修中")
            except BusinessException as exc:
                assert exc.code == 400 and "有效预约" in exc.message
                db_eq.rollback()

            try:
                equipment_service.update_equipment(
                    db_eq, eq_a.id, EquipmentUpdateRequest(lab_id=lab2.id)
                )
                raise AssertionError("设备存在有效预约时不应允许迁移实验室")
            except BusinessException as exc:
                assert exc.code == 400 and "有效预约" in exc.message
                db_eq.rollback()
        finally:
            db_eq.close()

        # 4. 5 线程并发抢约同一 Lab 2 时段 [14:00, 15:00) -> 严格 1 成功 + 4 冲突，0 超卖！
        barrier = threading.Barrier(5)
        results: list[tuple[str, object]] = []
        lock = threading.Lock()

        def worker(idx: int):
            db = SessionLocal()
            try:
                user = db.query(User).filter(User.username == "student").first()
                req = ReservationCreateRequest(
                    lab_id=lab2.id,
                    date=tomorrow,
                    start_time="14:00",
                    end_time="15:00",
                    remark=f"pytest-并发-{idx}",
                )
                barrier.wait()
                res = reservation_service.create_reservation(db, user, req)
                with lock:
                    results.append(("OK", res.id))
                    created_ids.append(res.id)
            except BusinessException as exc:
                db.rollback()
                with lock:
                    results.append(("CONFLICT", exc.message))
            finally:
                db.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        ok_items = [r for r in results if r[0] == "OK"]
        conflict_items = [r for r in results if r[0] == "CONFLICT"]
        assert len(ok_items) == 1 and len(conflict_items) == 4, results

        # 5. 三表 joinedload SQL 次数验证：无论返回多少条记录，必须严格只发 2 条 SQL！
        sql_log: list[str] = []

        def before_exec(conn, cursor, statement, parameters, context, executemany):
            sql_log.append(statement)

        db_sql = SessionLocal()
        try:
            adm = db_sql.query(User).filter(User.username == "admin").first()
            event.listen(engine, "before_cursor_execute", before_exec)
            try:
                page = reservation_service.get_reservation_page_list(db_sql, adm, page=1, page_size=10)
            finally:
                event.remove(engine, "before_cursor_execute", before_exec)
            assert len(page.list) >= 3
            assert len(sql_log) == 2, f"期望 2 条 SQL，实际 {len(sql_log)} 条"
            assert "LEFT OUTER JOIN" in sql_log[1].upper()
        finally:
            db_sql.close()
    finally:
        if created_ids:
            db_clean = SessionLocal()
            try:
                db_clean.query(Reservation).filter(Reservation.id.in_(created_ids)).delete(
                    synchronize_session=False
                )
                db_clean.commit()
            finally:
                db_clean.close()


def test_concurrent_equipment_migration_and_update_no_keyerror():
    """验证并发迁移设备与更新设备交错执行时，快照回滚重试生效，绝不出现 KeyError/500 或死锁。"""
    db_init = SessionLocal()
    temp_eq_id: int | None = None
    try:
        labs = db_init.query(Lab).filter(Lab.status == 1).order_by(Lab.id.asc()).all()
        assert len(labs) >= 2
        lab_a, lab_b = labs[0].id, labs[1].id
        temp_eq = Equipment(lab_id=lab_a, name="并发迁移测试设备_tmp", spec="T-1", quantity=1, status=1)
        db_init.add(temp_eq)
        db_init.commit()
        db_init.refresh(temp_eq)
        temp_eq_id = temp_eq.id
    finally:
        db_init.close()

    errors: list[Exception] = []
    barrier = threading.Barrier(2)

    def move_worker():
        db_w = SessionLocal()
        try:
            barrier.wait()
            equipment_service.update_equipment(
                db_w, temp_eq_id, EquipmentUpdateRequest(lab_id=lab_b)
            )
        except Exception as exc:
            db_w.rollback()
            errors.append(exc)
        finally:
            db_w.close()

    def edit_worker():
        db_w = SessionLocal()
        try:
            barrier.wait()
            equipment_service.update_equipment(
                db_w, temp_eq_id, EquipmentUpdateRequest(spec="T-2-并发修改")
            )
        except Exception as exc:
            db_w.rollback()
            errors.append(exc)
        finally:
            db_w.close()

    try:
        t1 = threading.Thread(target=move_worker)
        t2 = threading.Thread(target=edit_worker)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert len(errors) == 0, f"并发迁移/更新不应触发异常（特别是 KeyError）：{errors}"
    finally:
        if temp_eq_id is not None:
            db_clean = SessionLocal()
            try:
                db_clean.query(Equipment).filter(Equipment.id == temp_eq_id).delete(
                    synchronize_session=False
                )
                db_clean.commit()
            finally:
                db_clean.close()


def test_lab_update_guard_idor_audit_and_expired_scan():
    """验证实验室更新活跃预约拦截、HH:MM 校验、IDOR 越权取消(403)、审核状态机与过期定时扫描。"""
    tomorrow = (date.today() + timedelta(days=1)).strftime("%Y-%m-%d")
    yesterday = (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
    created_ids: list[int] = []

    stu_token = login_and_get_token("student", "123456")
    adm_token = login_and_get_token("admin", "admin123")

    db_init = SessionLocal()
    try:
        lab = db_init.query(Lab).filter(Lab.status == 1).order_by(Lab.id.asc()).first()
        stu = db_init.query(User).filter(User.username == "student").first()
        adm = db_init.query(User).filter(User.username == "admin").first()
        assert lab and stu and adm
        lab_id, stu_id, adm_id = lab.id, stu.id, adm.id
    finally:
        db_init.close()

    try:
        # 1. 非法单数字小时 "8:00" 必须被 LabUpdateRequest 拦截为 422
        _, _, bad_time = asgi_request(
            "PUT", f"/api/lab/{lab_id}", {"open_time": "8:00"}, token=adm_token
        )
        assert bad_time["code"] == 422

        # 2. 创建一条学生待审核预约与一条管理员待审核预约
        _, _, s_res = asgi_request(
            "POST",
            "/api/reservation",
            {"lab_id": lab_id, "date": tomorrow, "start_time": "09:00", "end_time": "10:00"},
            token=stu_token,
        )
        _, _, a_res = asgi_request(
            "POST",
            "/api/reservation",
            {"lab_id": lab_id, "date": tomorrow, "start_time": "10:00", "end_time": "11:00"},
            token=adm_token,
        )
        assert s_res["code"] == 200 and a_res["code"] == 200
        s_id, a_id = s_res["data"]["id"], a_res["data"]["id"]
        created_ids.extend([s_id, a_id])

        # 3. 实验室存在有效未来预约时，禁止关闭实验室或把开放时间缩窄到 09:30！
        db_lab = SessionLocal()
        try:
            try:
                lab_service.update_lab(db_lab, lab_id, LabUpdateRequest(status=0))
                raise AssertionError("存在有效预约时不应允许关闭实验室")
            except BusinessException as exc:
                assert exc.code == 400 and "有效预约" in exc.message

            try:
                lab_service.update_lab(db_lab, lab_id, LabUpdateRequest(open_time="09:30"))
                raise AssertionError("缩窄开放时间覆盖有效预约时应拦截")
            except BusinessException as exc:
                assert exc.code == 400 and "有效预约" in exc.message
        finally:
            db_lab.close()

        # 4. IDOR 防越权：学生试图取消管理员预约 -> 403；学生取消自己预约 -> 200 (status=3)
        _, _, idor = asgi_request("PUT", f"/api/reservation/{a_id}/cancel", token=stu_token)
        assert idor["code"] == 403

        _, _, cancel_ok = asgi_request("PUT", f"/api/reservation/{s_id}/cancel", token=stu_token)
        assert cancel_ok["code"] == 200 and cancel_ok["data"]["status"] == 3

        # 5. 审核状态机：学生审核 -> 403；管理员通过 -> 1；再审核 -> 400
        _, _, stu_audit = asgi_request(
            "PUT", f"/api/reservation/{a_id}/audit", {"status": 1}, token=stu_token
        )
        assert stu_audit["code"] == 403
        _, _, adm_audit = asgi_request(
            "PUT", f"/api/reservation/{a_id}/audit", {"status": 1}, token=adm_token
        )
        assert adm_audit["code"] == 200 and adm_audit["data"]["status"] == 1
        _, _, re_audit = asgi_request(
            "PUT", f"/api/reservation/{a_id}/audit", {"status": 2}, token=adm_token
        )
        assert re_audit["code"] == 400

        # 6. 过期未审核预约定时扫描：历史待审核自动置 3，不影响未来已通过记录
        db_exp = SessionLocal()
        try:
            exp_row = Reservation(
                user_id=stu_id,
                lab_id=lab_id,
                date=yesterday,
                start_time="09:00",
                end_time="10:00",
                status=0,
                remark="pytest-过期扫描测试",
            )
            db_exp.add(exp_row)
            db_exp.commit()
            db_exp.refresh(exp_row)
            exp_id = exp_row.id
            created_ids.append(exp_id)
        finally:
            db_exp.close()

        cleaned = reservation_service.expire_pending_reservations()
        assert cleaned >= 1

        db_chk = SessionLocal()
        try:
            assert db_chk.get(Reservation, exp_id).status == 3
            assert db_chk.get(Reservation, a_id).status == 1
        finally:
            db_chk.close()
    finally:
        if created_ids:
            db_clean = SessionLocal()
            try:
                db_clean.query(Reservation).filter(Reservation.id.in_(created_ids)).delete(
                    synchronize_session=False
                )
                db_clean.commit()
            finally:
                db_clean.close()


@pytest.fixture
def expiry_race_case(monkeypatch):
    cutoff = datetime.combine(date.today(), time(10, 0))

    class FixedClock(datetime):
        @classmethod
        def now(cls):
            return cutoff

    monkeypatch.setattr(reservation_service, "datetime", FixedClock)
    student_token = login_and_get_token("student", "123456")
    admin_token = login_and_get_token("admin", "admin123")
    day = cutoff.date().isoformat()
    with SessionLocal() as db:
        student_id = db.query(User.id).filter_by(username="student").scalar()
        lab = Lab(name=f"过期并发测试-{uuid4().hex}", open_time="08:00", close_time="21:00")
        db.add(lab)
        db.flush()
        lab_id = lab.id
        future, expired, approved = [
            Reservation(
                user_id=student_id, lab_id=lab_id, date=day,
                start_time=start, end_time=end, status=status,
            )
            for start, end, status in [("11:00", "12:00", 0), ("09:00", "10:00", 0), ("08:00", "09:00", 1)]
        ]
        db.add_all([future, expired, approved])
        db.flush()
        ids = (future.id, expired.id, approved.id)
        db.commit()

    try:
        yield lab_id, day, ids, student_token, admin_token
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(lab_id=lab_id).delete()
            db.query(Lab).filter_by(id=lab_id).delete()
            db.commit()


def test_expiry_scan_does_not_wait_for_a_locked_future_booking(expiry_race_case):
    _, _, (future_id, expired_id, approved_id), _, _ = expiry_race_case
    with ThreadPoolExecutor(max_workers=1) as pool, SessionLocal() as reviewer:
        reviewer.query(Reservation).filter_by(id=future_id).with_for_update().one()
        scan = pool.submit(reservation_service.expire_pending_reservations)
        try:
            assert scan.result(timeout=3) == 1
        finally:
            reviewer.rollback()

    with SessionLocal() as db:
        assert db.get(Reservation, future_id).status == 0
        assert db.get(Reservation, expired_id).status == 3
        assert db.get(Reservation, approved_id).status == 1


def test_expiry_scan_processes_all_batches_and_can_safely_rerun(expiry_race_case, monkeypatch):
    lab_id, day, (future_id, expired_id, approved_id), _, _ = expiry_race_case
    monkeypatch.setattr(reservation_service, "EXPIRY_BATCH_SIZE", 1)
    with SessionLocal() as db:
        extra = Reservation(
            user_id=db.get(Reservation, expired_id).user_id,
            lab_id=lab_id,
            date=(date.fromisoformat(day) - timedelta(days=1)).isoformat(),
            start_time="09:00", end_time="10:00", status=0,
        )
        db.add(extra)
        db.flush()
        extra_id = extra.id
        db.commit()

    assert reservation_service.expire_pending_reservations() == 2
    assert reservation_service.expire_pending_reservations() == 0
    with SessionLocal() as db:
        assert [db.get(Reservation, i).status for i in (future_id, expired_id, approved_id, extra_id)] == [0, 3, 1, 3]


@pytest.mark.parametrize("manual_action", ["reject", "cancel"])
def test_expiry_respects_a_manual_decision_committed_before_its_update(expiry_race_case, manual_action):
    _, _, (_, expired_id, _), student_token, admin_token = expiry_race_case
    scanner_ready = threading.Event()
    allow_update = threading.Event()
    scanner_thread = threading.local()

    def pause_scanner(conn, cursor, statement, parameters, context, executemany):
        if getattr(scanner_thread, "active", False) and statement.startswith("UPDATE reservations "):
            scanner_ready.set()
            assert allow_update.wait(timeout=10)

    def scan_expired():
        scanner_thread.active = True
        return reservation_service.expire_pending_reservations()

    event.listen(engine, "before_cursor_execute", pause_scanner)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            scan = pool.submit(scan_expired)
            try:
                assert scanner_ready.wait(timeout=10)
                path = f"/api/reservation/{expired_id}"
                if manual_action == "reject":
                    _, _, result = asgi_request("PUT", f"{path}/audit", {"status": 2}, token=admin_token)
                    expected_status = 2
                else:
                    _, _, result = asgi_request("PUT", f"{path}/cancel", token=student_token)
                    expected_status = 3
                assert result["code"] == 200
            finally:
                allow_update.set()
            assert scan.result(timeout=10) == 0
    finally:
        event.remove(engine, "before_cursor_execute", pause_scanner)

    with SessionLocal() as db:
        assert db.get(Reservation, expired_id).status == expected_status


def test_expiry_boundary_vs_concurrent_approval_and_cancel(expiry_race_case):
    lab_id, day, (_, expired_id, approved_id), student_token, admin_token = expiry_race_case
    path = f"/api/reservation/{expired_id}"
    barrier = threading.Barrier(3, timeout=10)

    def race(operation, *args, **kwargs):
        barrier.wait()
        return operation(*args, **kwargs)

    with ThreadPoolExecutor(max_workers=3) as pool:
        scan = pool.submit(race, reservation_service.expire_pending_reservations)
        approval = pool.submit(
            race, asgi_request, "PUT", f"{path}/audit", {"status": 1}, token=admin_token
        )
        cancel = pool.submit(race, asgi_request, "PUT", f"{path}/cancel", token=student_token)
        assert approval.result(timeout=10)[2]["code"] == 400
        cancel_code = cancel.result(timeout=10)[2]["code"]
        assert cancel_code in (200, 400)
        assert scan.result(timeout=10) + int(cancel_code == 200) == 1

    with SessionLocal() as db:
        assert db.get(Reservation, expired_id).status == 3
        assert db.get(Reservation, approved_id).status == 1

    _, _, new_booking = asgi_request(
        "POST", "/api/reservation",
        {"lab_id": lab_id, "date": day, "start_time": "10:00", "end_time": "11:00"},
        token=student_token,
    )
    assert new_booking["code"] == 200, new_booking


@pytest.mark.parametrize("quantity", [1, 4])
def test_idempotency_key_deduplicates_five_concurrent_submits(quantity):
    """5 次同键并发提交，最后一台设备与仍有余量时都必须返回同一笔预约。"""
    token = login_and_get_token("student", "123456")
    day = (date.today() + timedelta(days=2)).isoformat()
    with SessionLocal() as db:
        lab = Lab(name=f"幂等测试-{uuid4().hex}", open_time="08:00", close_time="21:00")
        db.add(lab)
        db.flush()
        eq = Equipment(lab_id=lab.id, name="幂等GPU", quantity=quantity, status=1)
        db.add(eq)
        db.flush()
        lab_id, eq_id = lab.id, eq.id
        db.commit()

    idem_key = f"idem-{uuid4().hex}"
    barrier = threading.Barrier(5, timeout=10)

    def submit(_):
        barrier.wait()
        from tests.conftest import asgi_raw_request
        import json

        # 使用自定义请求头发送 Idempotency-Key
        from app.main import app
        import asyncio
        from urllib.parse import urlencode

        body_bytes = json.dumps(
            {
                "lab_id": lab_id,
                "equipment_id": eq_id,
                "date": day,
                "start_time": "10:00",
                "end_time": "11:00",
                "remark": "幂等防重并发测试",
            }
        ).encode("utf-8")
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/reservation",
            "raw_path": b"/api/reservation",
            "query_string": urlencode({}).encode("ascii"),
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body_bytes)).encode("ascii")),
                (b"authorization", f"Bearer {token}".encode("ascii")),
                (b"idempotency-key", idem_key.encode("ascii")),
            ],
            "client": ("127.0.0.1", 50001),
            "server": ("127.0.0.1", 8000),
        }

        async def run():
            sent = False
            chunks = []

            async def receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(msg):
                if msg["type"] == "http.response.body":
                    chunks.append(msg.get("body", b""))

            await app(scope, receive, send)
            return json.loads(b"".join(chunks).decode("utf-8"))

        return asyncio.run(run())

    try:
        with ThreadPoolExecutor(max_workers=5) as pool:
            replies = list(pool.map(submit, range(5)))
        assert all(r["code"] == 200 for r in replies), replies
        ids = {r["data"]["id"] for r in replies}
        assert len(ids) == 1, f"期望 5 次幂等提交返回同一预约 ID，实际：{ids}"
        with SessionLocal() as db:
            assert db.query(Reservation).filter_by(lab_id=lab_id).count() == 1
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(lab_id=lab_id).delete()
            db.query(Equipment).filter_by(id=eq_id).delete()
            db.query(Lab).filter_by(id=lab_id).delete()
            db.commit()


def test_audit_reservation_checks_lab_eq_status_capacity_and_saves_remark():
    """验证管理员审核锁内复核设备迁移/维修/容量与保存拒绝原因 audit_remark。"""
    student_token = login_and_get_token("student", "123456")
    admin_token = login_and_get_token("admin", "admin123")
    day = (date.today() + timedelta(days=3)).isoformat()
    with SessionLocal() as db:
        lab = Lab(name=f"审核复核-{uuid4().hex}", open_time="08:00", close_time="21:00")
        other_lab = Lab(name=f"审核迁入-{uuid4().hex}", open_time="08:00", close_time="21:00")
        db.add_all([lab, other_lab])
        db.flush()
        eq = Equipment(lab_id=lab.id, name="审核测试设备", quantity=2, status=1)
        db.add(eq)
        db.flush()
        lab_id, other_id, eq_id = lab.id, other_lab.id, eq.id
        db.commit()

    try:
        _, _, r1 = asgi_request(
            "POST",
            "/api/reservation",
            {"lab_id": lab_id, "equipment_id": eq_id, "date": day, "start_time": "09:00", "end_time": "10:00"},
            token=student_token,
        )
        _, _, r2 = asgi_request(
            "POST",
            "/api/reservation",
            {"lab_id": lab_id, "equipment_id": eq_id, "date": day, "start_time": "09:00", "end_time": "10:00"},
            token=admin_token,
        )
        assert r1["code"] == 200 and r2["code"] == 200
        rid1, rid2 = r1["data"]["id"], r2["data"]["id"]

        # 模拟历史异常：设备被改到其他实验室后，审批通过必须被拦下
        with SessionLocal() as db:
            db.get(Equipment, eq_id).lab_id = other_id
            db.commit()
        _, _, moved_audit = asgi_request(
            "PUT", f"/api/reservation/{rid1}/audit", {"status": 1}, token=admin_token
        )
        assert moved_audit["code"] == 400 and "迁移" in moved_audit["message"]

        # 迁回并模拟超额预约（数量缩至 1 台后，已有 2 笔待审核），审批第 1 笔应拦截超限
        with SessionLocal() as db:
            target_eq = db.get(Equipment, eq_id)
            target_eq.lab_id = lab_id
            target_eq.quantity = 1
            db.commit()
        _, _, cap_audit = asgi_request(
            "PUT", f"/api/reservation/{rid1}/audit", {"status": 1}, token=admin_token
        )
        assert cap_audit["code"] == 400 and "上限" in cap_audit["message"]

        # 拒绝并填写 audit_remark，随后再审第 2 笔即可成功通过
        _, _, reject_res = asgi_request(
            "PUT",
            f"/api/reservation/{rid1}/audit",
            {"status": 2, "audit_remark": "优先保障毕业设计"},
            token=admin_token,
        )
        assert reject_res["code"] == 200
        assert reject_res["data"]["audit_remark"] == "优先保障毕业设计"

        _, _, approve_res = asgi_request(
            "PUT", f"/api/reservation/{rid2}/audit", {"status": 1}, token=admin_token
        )
        assert approve_res["code"] == 200 and approve_res["data"]["status"] == 1
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(lab_id=lab_id).delete()
            db.query(Equipment).filter_by(id=eq_id).delete()
            db.query(Lab).filter(Lab.id.in_([lab_id, other_id])).delete()
            db.commit()


def test_manual_and_ai_confirmation_race_for_last_unit():
    """普通表单预约与 AI 确认卡片并发争抢最后 1 台设备时，严格 1 笔成功 1 笔冲突。"""
    import json
    from app.services import agent_tools

    student_token = login_and_get_token("student", "123456")
    day = (date.today() + timedelta(days=4)).isoformat()
    with SessionLocal() as db:
        student = db.query(User).filter_by(username="student").one()
        lab = Lab(name=f"AI表单并发-{uuid4().hex}", open_time="08:00", close_time="21:00")
        db.add(lab)
        db.flush()
        eq = Equipment(lab_id=lab.id, name="最后一台示波器", quantity=1, status=1)
        db.add(eq)
        db.flush()
        lab_id, eq_id, stu_id, stu_tv = lab.id, eq.id, student.id, student.token_version
        db.commit()

    payload = {
        "lab_id": lab_id,
        "equipment_id": eq_id,
        "date": day,
        "start_time": "14:00",
        "end_time": "15:00",
    }
    tools = {t.name: t for t in agent_tools.build_tools(stu_id, token_version=stu_tv)}
    draft = json.loads(tools["prepare_lab_reservation"].invoke(payload))
    assert draft["requires_confirmation"] is True
    confirm_url = f"/api/ai/actions/{draft['action_id']}/confirm"

    barrier = threading.Barrier(2, timeout=10)

    def race(path, body):
        barrier.wait()
        return asgi_request("POST", path, body, token=student_token)[2]

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_manual = pool.submit(race, "/api/reservation", payload)
            f_ai = pool.submit(race, confirm_url, None)
            codes = sorted([f_manual.result(timeout=15)["code"], f_ai.result(timeout=15)["code"]])
        assert codes == [200, 400], codes
        with SessionLocal() as db:
            assert db.query(Reservation).filter_by(lab_id=lab_id).count() == 1
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(lab_id=lab_id).delete()
            db.query(Equipment).filter_by(id=eq_id).delete()
            db.query(Lab).filter_by(id=lab_id).delete()
            db.commit()
