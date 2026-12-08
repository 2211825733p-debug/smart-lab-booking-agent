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
    lab = db.query(Lab).filter(Lab.id == data.lab_id).first()
    if not lab:
        raise BusinessException(message="所属实验室不存在", code=404)

    exists = (
        db.query(Equipment)
        .filter(Equipment.lab_id == data.lab_id, Equipment.name == data.name)
        .first()
    )
    if exists:
        raise BusinessException(message=f"实验室「{lab.name}」中已存在同名设备「{data.name}」", code=400)

    equipment = Equipment(**data.model_dump())
    db.add(equipment)
    db.commit()
    db.refresh(equipment)
    return _to_response(equipment)


def update_equipment(
    db: Session, equipment_id: int, data: EquipmentUpdateRequest
) -> EquipmentResponse:
    """
    管理员更新设备（二轮审计加固：严格锁顺序 + 并发迁移快照漂移回滚重试！）：
    1. 严格遵循与 create_reservation 一致的锁顺序：先按升序锁父表 labs 行 -> 再锁子表 equipments 行；
    2. 若在读取初始 lab_id 快照与拿到设备行锁之间，另一事务把设备迁移到了其他实验室，
       立即检测到 `equipment.lab_id != old_lab_id`，回滚事务并重新读取重试（最多 3 次），
       彻底杜绝 KeyError/500 与漏锁真实父实验室！
    3. 若该设备存在未结束的「待审核(0)/已通过(1)」有效预约，禁止将其改为维修或迁移实验室。
    """
    payload = data.model_dump(exclude_unset=True)
    max_retries = 3

    for _attempt in range(max_retries):
        # 1. 先轻查当前归属 lab_id 以便按固定升序先锁父表 labs 行
        snapshot = db.query(Equipment.lab_id).filter(Equipment.id == equipment_id).first()
        if not snapshot:
            raise BusinessException(message="实验室设备不存在", code=404)

        old_lab_id = snapshot[0]
        requested_lab_id = (
            payload.get("lab_id") if payload.get("lab_id") is not None else old_lab_id
        )

        # 2. 按升序锁住涉及到的父实验室行（单室锁 1 行，跨室迁移按 id 升序锁 2 行防死锁）
        lab_ids_to_lock = sorted({old_lab_id, requested_lab_id})
        locked_labs = (
            db.query(Lab)
            .filter(Lab.id.in_(lab_ids_to_lock))
            .order_by(Lab.id.asc())
            .with_for_update()
            .all()
        )
        locked_lab_map = {item.id: item for item in locked_labs}
        if requested_lab_id not in locked_lab_map:
            db.rollback()
            raise BusinessException(message="所属实验室不存在", code=404)

        # 3. 再锁设备行并核对归属未在等锁期间发生漂移
        equipment = (
            db.query(Equipment)
            .filter(Equipment.id == equipment_id)
            .with_for_update()
            .first()
        )
        if not equipment:
            db.rollback()
            raise BusinessException(message="实验室设备不存在", code=404)

        if equipment.lab_id != old_lab_id:
            # 另一事务刚刚迁移了该设备：回滚释放旧锁，下轮按最新真实 lab_id 重新加锁，绝不破坏锁顺序！
            db.rollback()
            continue

        target_lab_id = (
            payload.get("lab_id") if payload.get("lab_id") is not None else equipment.lab_id
        )
        target_name = payload.get("name") if payload.get("name") is not None else equipment.name
        target_status = (
            payload.get("status") if payload.get("status") is not None else equipment.status
        )
        target_lab = locked_lab_map[target_lab_id]

        # 4. 若准备停用维修（status -> 0）或迁移实验室（lab_id 变更），检查是否存在尚未结束的有效预约！
        is_disabling = target_status == 0 and equipment.status != 0
        is_moving_lab = target_lab_id != equipment.lab_id
        if is_disabling or is_moving_lab:
            now = datetime.now()
            today = now.strftime("%Y-%m-%d")
            now_time = now.strftime("%H:%M")
            active_booking = (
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
                .first()
            )
            if active_booking:
                action_desc = "迁移所属实验室" if is_moving_lab else "设为维修中"
                db.rollback()
                raise BusinessException(
                    message=(
                        f"该设备在 {active_booking.date} {active_booking.start_time}~{active_booking.end_time} "
                        f"存在有效预约，请先处理对应预约后再{action_desc}"
                    ),
                    code=400,
                )

        exists = (
            db.query(Equipment)
            .filter(
                Equipment.lab_id == target_lab_id,
                Equipment.name == target_name,
                Equipment.id != equipment_id,
            )
            .first()
        )
        if exists:
            db.rollback()
            raise BusinessException(
                message=f"实验室「{target_lab.name}」中已存在同名设备「{target_name}」",
                code=400,
            )

        for field, value in payload.items():
            if field in ("lab_id", "name", "quantity", "status") and value is None:
                continue
            setattr(equipment, field, value)

        db.commit()
        db.refresh(equipment)
        res = EquipmentResponse.model_validate(equipment)
        res.lab_name = target_lab.name
        return res

    raise BusinessException(message="设备归属正在被其他操作修改，请稍后重试", code=409)


def delete_equipment(db: Session, equipment_id: int) -> None:
    """管理员删除设备：若已有预约关联，捕获 IntegrityError 提示改为维修状态。"""
    equipment = db.query(Equipment).filter(Equipment.id == equipment_id).first()
    if not equipment:
        raise BusinessException(message="实验室设备不存在", code=404)

    db.delete(equipment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise BusinessException(
            message="该设备存在关联预约记录无法删除，建议将其状态设为「维修中」",
            code=400,
        )
