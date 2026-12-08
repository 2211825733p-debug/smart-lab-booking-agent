"""
预约核心算法、并发防超卖、设备锁协同与 SQL 计数自动化测试（backend/tests/test_reservation_concurrency.py）
覆盖审计项：
1. 半开区间边界（端点相接放行、重叠拦截）与整间/设备交叉互斥
2. 5 线程并发抢约防超卖实测（真实 MySQL InnoDB FOR UPDATE：严格 1 笔成功、4 笔拦截）
3. 设备更新统一父行锁 + 存在未来有效预约时禁止停用维修或迁移实验室（审计 #5）
4. 三表 joinedload SQL 次数断言（严格 2 条 SQL，杜绝 3N+1）
5. IDOR 越权取消防御(403) + 管理员审核状态机 + 过期扫描
"""

from datetime import date, timedelta
import threading

from sqlalchemy import event

from app.common.exceptions import BusinessException
from app.database import SessionLocal, engine
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.schemas.equipment import EquipmentUpdateRequest
from app.schemas.lab import LabUpdateRequest
from app.schemas.reservation import ReservationCreateRequest
from app.services import equipment_service, lab_service, reservation_service
from tests.conftest import asgi_request, login_and_get_token


def test_reservation_intervals_cross_conflict_concurrency_and_locks():
    """综合验证半开区间、交叉互斥、5 线程并发防超卖与设备活跃预约保护。"""
    tomorrow = (date.today() + timedelta(days=1)).strftime("%Y-%m-%d")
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
