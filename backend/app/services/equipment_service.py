"""
实验室设备业务逻辑层（Equipment Service · 第 16 章）
🔥 面试高频核心考点：使用 joinedload(Equipment.lab) 预加载所属实验室，彻底杜绝 ORM 的 N+1 查询问题！
- 不用 joinedload：查 10 条设备发 1 条 SQL，循环里读 item.lab.name 再发 10 条 SQL = 共 11 次数据库往返！
- 用了 joinedload：SQLAlchemy 自动合成 1 条 LEFT OUTER JOIN SQL 一次性带出实验室名称！
"""

from datetime import datetime

from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.schemas.equipment import (
    EquipmentCreateRequest,
    EquipmentResponse,
    EquipmentUpdateRequest,
)
from app.services.booking_rules import at_capacity
from app.services.admin_access import lock_admin_for_write


def _to_response(equipment: Equipment) -> EquipmentResponse:
    """将 Equipment ORM 对象转为带 lab_name 的响应结构。"""
    res = EquipmentResponse.model_validate(equipment)
    res.lab_name = equipment.lab.name if equipment.lab else None
    return res


def get_equipment_page_list(
    db: Session,
    page: int = 1,
    page_size: int = 10,
    keywords: str | None = None,
    lab_id: int | None = None,
    status: int | None = None,
) -> PageResponse:
    """
    分页查询设备列表，支持按「所属实验室」「名称/型号规格」「状态」组合筛选。
    """
    # 基础筛选查询（用于 count 算总数，不带 joinedload 更轻量）
    base_query = db.query(Equipment)

    if lab_id is not None:
        base_query = base_query.filter(Equipment.lab_id == lab_id)

    if status is not None:
        base_query = base_query.filter(Equipment.status == status)

    kw = (keywords or "").strip()
    if kw:
        base_query = base_query.filter(
            or_(
                Equipment.name.ilike(f"%{kw}%"),
                Equipment.spec.ilike(f"%{kw}%"),
            )
        )

    total = base_query.count()

    # 核心优化：查询当前页数据时加上 .options(joinedload(Equipment.lab))，
    # 通过一次 LEFT OUTER JOIN 把所属实验室信息一并查出，避免下面循环触发 N+1 查询！
    items = (
        base_query.options(joinedload(Equipment.lab))
        .order_by(Equipment.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return PageResponse(
        list=[_to_response(item) for item in items],
        total=total,
    )


def create_equipment(db: Session, data: EquipmentCreateRequest) -> EquipmentResponse:
    """管理员新增设备：先确认所属实验室存在，再校验同实验室下设备不重名。"""
    # 与设备改名和迁移使用同一把实验室行锁，避免同时通过同名校验。
    lab = db.query(Lab).filter(Lab.id == data.lab_id).with_for_update().first()
    if not lab:
        raise BusinessException(message="所属实验室不存在", code=404)

    exists = (
        db.query(Equipment)
        .filter(Equipment.lab_id == data.lab_id, Equipment.name == data.name)
        .with_for_update()
        .first()
    )
    if exists:
        raise BusinessException(message=f"实验室「{lab.name}」中已存在同名设备「{data.name}」", code=400)

    equipment = Equipment(**data.model_dump())
    db.add(equipment)
    db.commit()
    db.refresh(equipment)
    return _to_response(equipment)


def _lock_equipment_for_write(
    db: Session,
    equipment_id: int,
    destination_lab_id: int | None = None,
    *,
    admin_session: tuple[int, int] | None = None,
) -> tuple[Equipment, Lab]:
    """按预约的顺序锁定实验室和设备；若设备已迁移，重新锁定实际归属。"""
    for _ in range(3):
        # 迁移重试会回滚并释放管理员锁，每轮都用原会话版本复核。
        if admin_session is not None:
            lock_admin_for_write(db, *admin_session)
        snapshot = db.query(Equipment.lab_id).filter(Equipment.id == equipment_id).first()
        if not snapshot:
            raise BusinessException(message="实验室设备不存在", code=404)

        old_lab_id = snapshot[0]
        requested_lab_id = old_lab_id if destination_lab_id is None else destination_lab_id
        lab_ids_to_lock = sorted({old_lab_id, requested_lab_id})
        locked_labs = (
            db.query(Lab)
            .filter(Lab.id.in_(lab_ids_to_lock))
            .order_by(Lab.id.asc())
            .with_for_update()
            .populate_existing()
            .all()
        )
        equipment = (
            db.query(Equipment)
            .filter(Equipment.id == equipment_id)
            .with_for_update()
            .populate_existing()
            .first()
        )
        if not equipment:
            db.rollback()
            raise BusinessException(message="实验室设备不存在", code=404)

        if equipment.lab_id != old_lab_id:
            # 原实验室可能已经删除；先识别设备迁移，再判断目标实验室是否存在。
            db.rollback()
            continue

        target_lab = next((lab for lab in locked_labs if lab.id == requested_lab_id), None)
        if target_lab is None:
            db.rollback()
            raise BusinessException(message="所属实验室不存在", code=404)
        return equipment, target_lab

    raise BusinessException(message="设备归属正在被其他操作修改，请稍后重试", code=409)


def update_equipment(
    db: Session,
    equipment_id: int,
    data: EquipmentUpdateRequest,
    *,
    admin_session: tuple[int, int] | None = None,
) -> EquipmentResponse:
    """更新设备；仍有有效预约时禁止停用或迁移。"""
    payload = data.model_dump(exclude_unset=True)
    equipment, target_lab = _lock_equipment_for_write(
        db, equipment_id, data.lab_id, admin_session=admin_session
    )
    target_name = data.name if data.name is not None else equipment.name
    is_disabling = data.status == 0 and equipment.status != 0
    is_moving_lab = target_lab.id != equipment.lab_id
    shrinking = data.quantity is not None and data.quantity < equipment.quantity
    if is_disabling or is_moving_lab or shrinking:
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        now_time = now.strftime("%H:%M")
        active_bookings = (
            db.query(Reservation)
            .filter(
                Reservation.equipment_id == equipment_id,
                Reservation.status.in_([0, 1]),
                or_(
                    Reservation.date > today,
                    and_(Reservation.date == today, Reservation.end_time > now_time),
                ),
            )
            .with_for_update()
            .populate_existing()
            .all()
        )
        if shrinking and at_capacity(active_bookings, data.quantity + 1):
            db.rollback()
            raise BusinessException(message="设备数量不能低于已有预约的同时占用量", code=400)
        if active_bookings and (is_disabling or is_moving_lab):
            active_booking = active_bookings[0]
            action_desc = "迁移所属实验室" if is_moving_lab else "设为维修中"
            message = (
                f"该设备在 {active_booking.date} {active_booking.start_time}~{active_booking.end_time} "
                f"存在有效预约，请先处理对应预约后再{action_desc}"
            )
            db.rollback()
            raise BusinessException(message=message, code=400)

    # 以锁定读查重，避免使用加锁前建立的事务快照。
    exists = (
        db.query(Equipment.id)
        .filter(
            Equipment.lab_id == target_lab.id,
            Equipment.name == target_name,
            Equipment.id != equipment_id,
        )
        .with_for_update()
        .first()
    )
    if exists:
        message = f"实验室「{target_lab.name}」中已存在同名设备「{target_name}」"
        db.rollback()
        raise BusinessException(message=message, code=400)

    for field, value in payload.items():
        if field in ("lab_id", "name", "quantity", "status") and value is None:
            continue
        setattr(equipment, field, value)

    db.commit()
    db.refresh(equipment)
    return _to_response(equipment)


def delete_equipment(
    db: Session, equipment_id: int, *, admin_session: tuple[int, int] | None = None
) -> None:
    """在锁内检查预约关联，再删除设备。历史预约也保留对应设备。"""
    equipment, _ = _lock_equipment_for_write(db, equipment_id, admin_session=admin_session)
    blocked_message = "该设备存在关联预约记录无法删除，建议将其状态设为「维修中」"
    linked = (
        db.query(Reservation.id)
        .filter(Reservation.equipment_id == equipment_id)
        .with_for_update()
        .first()
    )
    if linked:
        db.rollback()
        raise BusinessException(message=blocked_message, code=400)

    db.delete(equipment)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BusinessException(message=blocked_message, code=400) from exc
