"""
实验室设备业务逻辑层（Equipment Service · 第 16 章）
🔥 面试高频核心考点：使用 joinedload(Equipment.lab) 预加载所属实验室，彻底杜绝 ORM 的 N+1 查询问题！
- 不用 joinedload：查 10 条设备发 1 条 SQL，循环里读 item.lab.name 再发 10 条 SQL = 共 11 次数据库往返！
- 用了 joinedload：SQLAlchemy 自动合成 1 条 LEFT OUTER JOIN SQL 一次性带出实验室名称！
"""

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.equipment import Equipment
from app.models.lab import Lab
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
    """管理员更新设备：校验目标实验室存在，且同实验室下排除自身后不重名。"""
    equipment = (
        db.query(Equipment)
        .options(joinedload(Equipment.lab))
        .filter(Equipment.id == equipment_id)
        .first()
    )
    if not equipment:
        raise BusinessException(message="实验室设备不存在", code=404)

    payload = data.model_dump(exclude_unset=True)
    target_lab_id = payload.get("lab_id", equipment.lab_id)
    target_name = payload.get("name", equipment.name)

    lab = db.query(Lab).filter(Lab.id == target_lab_id).first()
    if not lab:
        raise BusinessException(message="所属实验室不存在", code=404)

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
        raise BusinessException(message=f"实验室「{lab.name}」中已存在同名设备「{target_name}」", code=400)

    for field, value in payload.items():
        if field in ("lab_id", "name", "quantity", "status") and value is None:
            continue
        setattr(equipment, field, value)

    db.commit()
    db.refresh(equipment)
    # 关键：返回组装好 lab_name 的 _to_response(equipment)，不要漏掉 lab_name！
    return _to_response(equipment)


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
