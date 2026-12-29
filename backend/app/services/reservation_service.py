"""
预约业务逻辑层（Reservation Service · 第 18–19 章核心模块！）

🔥 本文件是全项目后端最核心的业务模块（同时供 HTTP 接口和后续第 24 章 LangGraph Agent 复用！）：
【第 18 章】预约提交核心：
1. 7 重前置合法性校验（日期、时间先后、当天当前时刻、实验室开放与时段、设备归属与正常状态）
2. 悲观锁防并发超卖：冲突查询前用 `.with_for_update()` 锁住父资源 labs 行，
   既把同一实验室的并发抢约串行化，又避免 MySQL REPEATABLE READ 下的旧快照陷阱！
3. 半开区间重叠冲突检测算法：
   已有预约 [s1, e1) 与目标预约 [s2, e2) 重叠的充要条件为：s1 < e2 AND e1 > s2
   （端点相接如 09:00-10:00 与 10:00-11:00 不冲突！）
4. 整间实验室与单台设备的交叉互斥矩阵（与知识库《设备使用.md》规则完全一致）：
   - 预约整间实验室：与该实验室当天该时段内的【任何】有效预约（整间或任一设备）都互斥；
   - 预约具体设备：每单占一台，按同类设备同时占用峰值判断余量，整室预约优先互斥。

【第 19 章】查询、取消、审核状态机与过期定时扫描：
5. `get_reservation_page_list`：角色数据隔离 + 三表 `joinedload` 消灭 3N+1 查询！
6. `cancel_reservation`：行锁防并发 + IDOR 越权校验（403） + 状态机（仅 0 待审核 -> 3 已取消）
7. `audit_reservation`：行锁防并发 + 状态机（仅 0 待审核 -> 1 已通过 / 2 已拒绝） + 防误批已过期预约
8. `expire_pending_reservations` / `run_expire_scan`：按主键分批取消过期未审核预约，
   并通过 `asyncio.to_thread` 放进线程池执行，绝不阻塞 FastAPI 异步事件循环！
"""

import asyncio
from datetime import datetime
import logging

from pymysql.constants import ER
from sqlalchemy import and_, bindparam, or_, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, joinedload

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.database import SessionLocal
from app.services.booking_rules import at_capacity, hours_error
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.ai_receipt import AIReceipt, receipt_key, stage_receipt
from app.models.reservation import Reservation
from app.models.user import User
from app.services import availability
from app.schemas.reservation import AvailabilityQuery, ReservationCreateRequest, ReservationResponse

logger = logging.getLogger("uvicorn.error")
MAX_BOOKING_ATTEMPTS = 3
EXPIRY_BATCH_SIZE = 100

# 预约状态中文映射，便于给出清晰的业务错误提示
STATUS_LABELS = {
    0: "待审核",
    1: "已通过",
    2: "已拒绝",
    3: "已取消",
}


def _to_response(item: Reservation) -> ReservationResponse:
    """将 Reservation ORM 对象转为带用户/实验室/设备中文名的响应对象。"""
    res = ReservationResponse.model_validate(item)
    res.user_name = item.user.name if item.user else None
    res.lab_name = item.lab.name if item.lab else None
    res.equipment_name = item.equipment.name if item.equipment else None
    res.type = "设备" if item.equipment_id else "实验室"
    return res


def _lock_booking_user(db: Session, user_id: int, token_version: int) -> None:
    """在预约写入结束前保护并复核请求通过鉴权时的会话。"""
    # 共享锁允许同一用户的多个预约并发检查，同时与账号删除和会话吊销串行化。
    active_user = (
        db.query(User.id)
        .filter(User.id == user_id, User.status == 1, User.token_version == token_version)
        .with_for_update(read=True)
        .first()
    )
    if not active_user:
        raise BusinessException(message="预约人账号或登录凭证已失效，请重新登录", code=401)


class BookingConflict(BusinessException):
    """资源冲突时由调用方提供备选时段。"""


def _load_existing_idempotent_booking(
    db: Session, action_id: str, user_id: int, token_version: int, data: ReservationCreateRequest
) -> ReservationResponse | None:
    """按幂等操作键回查当前用户会话已提交的预约记录（防止连点/超时重发重复建单）。"""
    receipt = (
        db.query(AIReceipt)
        .filter_by(
            action_key=receipt_key(action_id),
            user_id=user_id,
            cancelled=False,
        )
        .first()
    )
    if not receipt:
        return None
    if receipt.token_version != token_version:
        raise BusinessException(message="该预约键属于旧会话，请核对已有预约后重新提交", code=409)
    item = (
        db.query(Reservation)
        .options(
            joinedload(Reservation.user),
            joinedload(Reservation.lab),
            joinedload(Reservation.equipment),
        )
        .filter(Reservation.id == receipt.reservation_id, Reservation.user_id == user_id)
        .first()
    )
    if item is None:
        raise BusinessException(message="无法核实原预约，请刷新预约列表", code=409)
    if (
        item.lab_id != data.lab_id
        or item.equipment_id != data.equipment_id
        or item.date != data.date
        or item.start_time != data.start_time
        or item.end_time != data.end_time
        or (item.remark or "").strip() != (data.remark or "").strip()
    ):
        raise BusinessException(message="同一预约键不能用于不同的预约内容，请核对后重新提交", code=409)
    return _to_response(item)


def create_reservation(
    db: Session,
    current_user: User,
    data: ReservationCreateRequest,
    *,
    action_id: str | None = None,
    return_existing_on_duplicate: bool = False,
) -> ReservationResponse:
    """创建预约；支持死锁自动重试、AI 二次确认回执与手动表单幂等防重。"""
    user_id, token_version = current_user.id, current_user.token_version

    def replay() -> ReservationResponse | None:
        if not return_existing_on_duplicate or action_id is None:
            return None
        return _load_existing_idempotent_booking(db, action_id, user_id, token_version, data)

    existing = replay()
    if existing is not None:
        return existing

    for attempt in range(1, MAX_BOOKING_ATTEMPTS + 1):
        try:
            reservation = _stage_reservation(db, user_id, token_version, data)
            stage_receipt(db, reservation, action_id, token_version, cancelled=False)
            db.commit()
            break
        except IntegrityError:
            db.rollback()
            existing = replay()
            if existing is not None:
                return existing
            raise
        except BookingConflict as exc:
            # 先释放资源行锁，再重新读取最新可用时段与跨实验室推荐。
            db.rollback()
            # 同一请求可能在等待行锁期间已占完最后一个名额，先核对其回执。
            existing = replay()
            if existing is not None:
                return existing
            query = AvailabilityQuery(**data.model_dump(exclude={"remark"}))
            options = availability.search(db, query)
            if not options["available"]:
                raise BookingConflict(exc.message + "。" + availability.recommendation_text(options)) from exc
            raise
        except OperationalError as exc:
            db.rollback()
            error_code = exc.orig.args[0] if exc.orig else None
            if error_code == ER.LOCK_DEADLOCK and attempt < MAX_BOOKING_ATTEMPTS:
                continue
            if error_code in (ER.LOCK_DEADLOCK, ER.LOCK_WAIT_TIMEOUT):
                raise BusinessException(message="预约并发请求较多，请稍后重试", code=409) from exc
            raise

    # 数据已经提交，刷新响应失败时不能重做提交。
    db.refresh(reservation)
    return _to_response(reservation)


def check_capacity(
    db: Session, data: ReservationCreateRequest, equipment: Equipment | None, *, lock: bool
) -> None:
    """草案预检与最终写入共用规则。写入时调用方已锁定实验室和设备。"""
    query = db.query(Reservation).filter(
        Reservation.lab_id == data.lab_id,
        Reservation.date == data.date,
        Reservation.status.in_([0, 1]),
        Reservation.start_time < data.end_time,
        Reservation.end_time > data.start_time,
    )
    if equipment is not None:
        query = query.filter(or_(
            Reservation.equipment_id == equipment.id, Reservation.equipment_id.is_(None)
        ))
    if lock:
        query = query.with_for_update().populate_existing()
    if equipment is None:
        if query.first():
            raise BookingConflict(message="时段冲突：实验室或内部设备已被预约", code=400)
        return
    rows = query.all()
    if any(row.equipment_id is None for row in rows):
        raise BookingConflict(message="时段冲突：整间实验室已被预约", code=400)
    if at_capacity(rows, equipment.quantity):
        raise BookingConflict(message=f"时段冲突：设备「{equipment.name}」已全部被预约", code=400)


def _stage_reservation(
    db: Session,
    user_id: int,
    token_version: int,
    data: ReservationCreateRequest,
) -> Reservation:
    """
    提交实验室或设备预约申请（含 7 重校验 + 悲观锁 + 半开区间冲突检测）。

    参数：
        db: 当前请求的数据库会话
        user_id: 通过 JWT 鉴权得到的真实登录用户 ID
        token_version: 请求通过鉴权时的会话版本
        data: 预约请求体（ReservationCreateRequest）
    返回：
        已加入会话的待审核预约，由调用方提交
    """
    # ==================== 校验 1–3：时间合法性（纯内存计算，无需查库） ====================
    now = datetime.now()
    current_date = now.strftime("%Y-%m-%d")
    current_time = now.strftime("%H:%M")

    if data.date < current_date:
        raise BusinessException(message="预约日期不能早于今天", code=400)

    # 必须是 <=（不能只写 <，否则 09:00~09:00 零分钟预约会漏过去！）
    if data.end_time <= data.start_time:
        raise BusinessException(message="预约结束时间必须晚于开始时间", code=400)

    if data.date == current_date and data.start_time < current_time:
        raise BusinessException(message="当天的预约开始时间不能早于当前时刻", code=400)

    _lock_booking_user(db, user_id, token_version)

    # ==================== 校验 4–5：锁住父资源实验室行 + 拿锁后重检时间 + 校验开放时段 ====================
    # 🔥 并发与事务核心（面试题库 Q12 + 审计发现 #5 加固）：
    # 1. 对目标实验室行执行 SELECT ... FROM labs WHERE id = ? FOR UPDATE 加排他行锁；
    # 2. 预约按 users -> labs -> equipments -> reservations 的顺序加锁。
    #    不同实验室的空时段查询仍可能竞争 InnoDB 的间隙锁。
    lab = db.query(Lab).filter(Lab.id == data.lab_id).with_for_update().populate_existing().first()
    if not lab:
        raise BusinessException(message="实验室不存在", code=404)

    # 拿锁后重新读取服务器当前时刻，防止请求在等锁期间预约开始时间已经过去！
    now_after_lock = datetime.now()
    current_date_after_lock = now_after_lock.strftime("%Y-%m-%d")
    current_time_after_lock = now_after_lock.strftime("%H:%M")
    if data.date < current_date_after_lock or (
        data.date == current_date_after_lock and data.start_time < current_time_after_lock
    ):
        raise BusinessException(message="所选预约开始时间已过，请选择更晚的时段", code=400)

    if lab.status != 1:
        raise BusinessException(message=f"实验室「{lab.name}」当前已关闭，无法预约", code=400)
    reason = hours_error(lab, data.date, data.start_time, data.end_time)
    if reason:
        raise BusinessException(message=reason, code=400)

    # ==================== 校验 6：若预约具体设备，加行锁核对设备存在、归属该实验室且未维修 ====================
    equipment: Equipment | None = None
    if data.equipment_id is not None:
        equipment = (
            db.query(Equipment)
            .filter(Equipment.id == data.equipment_id)
            .with_for_update()
            .populate_existing()
            .first()
        )
        if not equipment:
            raise BusinessException(message="所选实验室设备不存在", code=404)
        # 安全细节：防止前端/大模型把“A 实验室”和“B 实验室的设备”混搭提交！
        if equipment.lab_id != data.lab_id:
            raise BusinessException(
                message=f"设备「{equipment.name}」不属于实验室「{lab.name}」", code=400
            )
        if equipment.status != 1:
            raise BusinessException(
                message=f"设备「{equipment.name}」正在维修中，暂不可预约", code=400
            )

    # ==================== 校验 7：半开区间重叠冲突检测 + 整间/设备交叉互斥 ====================
    check_capacity(db, data, equipment, lock=True)

    # ==================== 全部校验通过：准备待提交的预约 ====================
    reservation = Reservation(
        user_id=user_id,
        lab_id=data.lab_id,
        equipment_id=data.equipment_id,
        date=data.date,
        start_time=data.start_time,
        end_time=data.end_time,
        remark=data.remark.strip() if data.remark else None,
        status=0,  # 新提交预约固定为 0（待审核）
    )
    db.add(reservation)
    return reservation


def get_reservation_page_list(
    db: Session,
    current_user: User,
    page: int = 1,
    page_size: int = 10,
    status: int | None = None,
    lab_id: int | None = None,
    only_mine: bool = False,
) -> PageResponse:
    """
    分页查询预约记录（第 19 章）：
    1. 角色数据隔离：非管理员永远只能查到自己的记录（即使前端恶意传 only_mine=False 也无效）；
       管理员默认看全站预约，传 only_mine=True 时看自己的预约。
    2. 性能优化（面试高频考点）：使用三表 joinedload 一次性 LEFT OUTER JOIN 带出
       user / lab / equipment，把原本 1 + 3N 次数据库查询压缩为固定 2 次（1 COUNT + 1 JOIN）！
    """
    query = db.query(Reservation)

    # 权限隔离核心：学生无条件锁定为当前登录用户；管理员按 only_mine 决定视角
    if current_user.role != "admin" or only_mine:
        query = query.filter(Reservation.user_id == current_user.id)

    # ⚠️ 必须用 is not None，因为 status=0（待审核）在 Python 里是假值！
    if status is not None:
        query = query.filter(Reservation.status == status)

    if lab_id is not None:
        query = query.filter(Reservation.lab_id == lab_id)

    # 先算总条数（纯单表 COUNT，避免不必要的多表 JOIN）
    total = query.count()

    # 再用 joinedload 预加载关联对象，彻底消灭 N+1（准确说是 3N+1）查询
    items = (
        query.options(
            joinedload(Reservation.user),
            joinedload(Reservation.lab),
            joinedload(Reservation.equipment),
        )
        .order_by(Reservation.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    result = [_to_response(item) for item in items]
    return PageResponse(list=result, total=total)


def cancel_reservation(
    db: Session,
    current_user: User,
    reservation_id: int,
    *, action_id: str | None = None,
) -> ReservationResponse:
    """
    取消预约（PUT /api/reservation/{id}/cancel · 第 19 章）：
    - 统一锁序 `users -> labs -> reservations`：先无锁读取 lab_id 快照再锁父实验室行，
      最后锁预约主键并更新 status，彻底消除新增复合二级索引 `ix_reservations_lab_date_status`
      后与并发创建/审核之间的 InnoDB 主键↔二级索引 AB-BA 死锁（MySQL 1213）；
    - 防越权（IDOR 安全防御）：必须校验 reservation.user_id == current_user.id，他人预约返回 403；
    - 状态机校验：仅 status == 0（待审核）允许取消并流转为 3（已取消）。
    """
    item: Reservation | None = None
    for _ in range(MAX_BOOKING_ATTEMPTS):
        _lock_booking_user(db, current_user.id, current_user.token_version)
        snapshot = (
            db.query(Reservation.lab_id)
            .filter(Reservation.id == reservation_id)
            .first()
        )
        if not snapshot:
            raise BusinessException(message="预约记录不存在", code=404)

        snap_lab_id = snapshot[0]
        # 与 create_reservation / audit_reservation 在同一把实验室行锁上串行化，避免二级索引 AB-BA 死锁
        db.query(Lab).filter(Lab.id == snap_lab_id).with_for_update().populate_existing().first()

        item = (
            db.query(Reservation)
            .filter(Reservation.id == reservation_id)
            .with_for_update()
            .populate_existing()
            .first()
        )
        if not item:
            db.rollback()
            raise BusinessException(message="预约记录不存在", code=404)
        # 极罕见并发下若该预约所属实验室发生变化，回滚并按新 lab_id 重新加锁
        if item.lab_id != snap_lab_id:
            db.rollback()
            continue
        break
    else:
        raise BusinessException(message="预约关联资源正在变更，请稍后重试", code=409)

    # 防水平越权（IDOR）：绝不能只凭 reservation_id 就修改，必须核对归属人！
    if item.user_id != current_user.id:
        raise BusinessException(message="无权取消他人的预约记录", code=403)

    if item.status != 0:
        label = STATUS_LABELS.get(item.status, str(item.status))
        raise BusinessException(
            message=f"当前预约状态为「{label}」，仅待审核状态的预约可以取消",
            code=400,
        )

    item.status = 3
    stage_receipt(db, item, action_id, current_user.token_version, cancelled=True)
    db.commit()
    db.refresh(item)
    return _to_response(item)


def audit_reservation(
    db: Session,
    reservation_id: int,
    status: int,
    *,
    audit_remark: str | None = None,
) -> ReservationResponse:
    """
    管理员审核预约（PUT /api/reservation/{id}/audit）：
    - 角色权限由路由层 Depends(get_current_admin_for_write) 在同一写事务内复核；
    - 严格遵循全局锁顺序 `labs -> equipments -> reservations`（若并发变更则回滚重试）；
    - 状态机约束：仅允许从 0（待审核）单向流转到 1（已通过）或 2（已拒绝）；
    - 审核通过前在锁内重检：未过期、实验室开放且在时段内、设备未维修且未迁移、容量峰值未超限。
    """
    if status not in (1, 2):
        raise BusinessException(message="审核状态无效，仅支持 1（通过）或 2（拒绝）", code=400)

    item: Reservation | None = None
    lab: Lab | None = None
    equipment: Equipment | None = None

    for _ in range(MAX_BOOKING_ATTEMPTS):
        snapshot = (
            db.query(Reservation.lab_id, Reservation.equipment_id)
            .filter(Reservation.id == reservation_id)
            .first()
        )
        if not snapshot:
            raise BusinessException(message="预约记录不存在", code=404)

        snap_lab_id, snap_eq_id = snapshot
        lab = (
            db.query(Lab)
            .filter(Lab.id == snap_lab_id)
            .with_for_update()
            .populate_existing()
            .first()
        )
        equipment = None
        if snap_eq_id is not None:
            equipment = (
                db.query(Equipment)
                .filter(Equipment.id == snap_eq_id)
                .with_for_update()
                .populate_existing()
                .first()
            )
        item = (
            db.query(Reservation)
            .filter(Reservation.id == reservation_id)
            .with_for_update()
            .populate_existing()
            .first()
        )
        if not item:
            db.rollback()
            raise BusinessException(message="预约记录不存在", code=404)
        if item.lab_id != snap_lab_id or item.equipment_id != snap_eq_id:
            db.rollback()
            continue
        break
    else:
        raise BusinessException(message="预约关联资源正在变更，请稍后重试", code=409)

    if item.status != 0:
        label = STATUS_LABELS.get(item.status, str(item.status))
        raise BusinessException(
            message=f"当前预约状态为「{label}」，无法重复审核",
            code=400,
        )

    # 如果管理员点击「通过」，在持有全部父资源行锁的状态下执行完整性与容量复核
    if status == 1:
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        now_time = now.strftime("%H:%M")
        if item.date < today or (item.date == today and item.end_time <= now_time):
            raise BusinessException(
                message="该预约时段已过期，无法审核通过（请选择拒绝或等待系统自动取消）",
                code=400,
            )
        if not lab or lab.status != 1:
            raise BusinessException(
                message="目标实验室当前已关闭，无法审核通过",
                code=400,
            )
        reason = hours_error(lab, item.date, item.start_time, item.end_time)
        if reason:
            raise BusinessException(message=reason, code=400)
        if item.equipment_id is not None:
            if not equipment or equipment.status != 1:
                raise BusinessException(
                    message="目标设备当前正在维修中，无法审核通过",
                    code=400,
                )
            if equipment.lab_id != item.lab_id:
                raise BusinessException(
                    message="目标设备已迁移至其他实验室，无法审核通过",
                    code=400,
                )

        # 排他复核：排除本单自身，确认无整间互斥且设备并发占用未超过当前设备总数
        overlap_query = db.query(Reservation).filter(
            Reservation.lab_id == item.lab_id,
            Reservation.date == item.date,
            Reservation.id != item.id,
            Reservation.status.in_([0, 1]),
            Reservation.start_time < item.end_time,
            Reservation.end_time > item.start_time,
        )
        if equipment is not None:
            overlap_query = overlap_query.filter(
                or_(
                    Reservation.equipment_id == equipment.id,
                    Reservation.equipment_id.is_(None),
                )
            )
        overlaps = overlap_query.with_for_update().populate_existing().all()
        if equipment is None and overlaps:
            raise BusinessException(
                message="该时段存在其他有效预约，整间实验室预约无法审核通过",
                code=400,
            )
        if equipment is not None:
            if any(row.equipment_id is None for row in overlaps):
                raise BusinessException(
                    message="该时段整间实验室已被预约，设备预约无法审核通过",
                    code=400,
                )
            if at_capacity(overlaps, equipment.quantity):
                raise BusinessException(
                    message=f"该时段设备「{equipment.name}」已达到可用数量上限（{equipment.quantity} 台），无法审核通过",
                    code=400,
                )

    item.status = status
    if audit_remark is not None:
        item.audit_remark = audit_remark.strip() or None
    db.commit()
    db.refresh(item)
    return _to_response(item)


def expire_pending_reservations() -> int:
    """取消扫描开始时已过期且仍待审核的预约，返回实际变更条数。"""
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    now_time = now.strftime("%H:%M")
    reservations = Reservation.__table__
    pending_and_expired = and_(
        reservations.c.status == 0,
        or_(
            reservations.c.date < today,
            and_(reservations.c.date == today, reservations.c.end_time <= now_time),
        ),
    )
    # 按主键逐条定位，避免扫描 UPDATE 锁住不符合条件的未来预约。
    expire_one = (
        update(reservations)
        .where(reservations.c.id == bindparam("reservation_id"), pending_and_expired)
        .values(status=3)
    )

    expired_count = 0
    last_id = 0
    with SessionLocal() as db:
        while True:
            ids = db.scalars(
                select(reservations.c.id)
                .where(reservations.c.id > last_id, pending_and_expired)
                .order_by(reservations.c.id)
                .limit(EXPIRY_BATCH_SIZE)
            ).all()
            if not ids:
                break

            # 候选查询不加锁；写入时重新核对状态，保留已提交的审核或取消结果。
            changed = db.execute(expire_one, [{"reservation_id": row_id} for row_id in ids]).rowcount
            db.commit()
            expired_count += changed
            last_id = ids[-1]

    if expired_count:
        logger.info("定时扫描完成：已自动取消 %d 条过期未审核预约", expired_count)
    return expired_count


async def run_expire_scan(interval_seconds: int = 60) -> None:
    """
    后台常驻协程：在 FastAPI lifespan 启动时通过 asyncio.create_task() 拉起。

    ⚠️ 避坑重点：
    - expire_pending_reservations 是同步阻塞的 MySQL I/O，必须用 `await asyncio.to_thread(...)`
      丢进线程池执行，否则每 60 秒都会把 FastAPI 整个异步事件循环卡住一下！
    - 捕获普通异常记日志后继续循环，防止一次偶发数据库抖动导致后台扫描线程永久挂掉；
    - 收到 asyncio.CancelledError（服务停机/热重载时）正常退出，不吞掉取消信号。
    """
    while True:
        try:
            await asyncio.to_thread(expire_pending_reservations)
        except asyncio.CancelledError:
            logger.info("过期预约后台定时扫描任务已优雅停止")
            raise
        except Exception as exc:
            logger.warning("过期预约定时扫描发生异常，将在下个周期重试：%s", exc)
        await asyncio.sleep(interval_seconds)
