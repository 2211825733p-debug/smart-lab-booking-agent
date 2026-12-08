"""
实验室业务逻辑层（Lab Service · 第 15 章）
说明：该 Service 不仅供 HTTP 路由调用，后续第 23–24 章的 AI Agent 工具（list_open_labs）也会直接复用它！
"""

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.lab import Lab
from app.schemas.lab import LabCreateRequest, LabResponse, LabUpdateRequest


def _validate_open_hours(open_time: str | None, close_time: str | None) -> None:
    """校验开放时间合法性：若同时填了起止时间，结束时间必须晚于开始时间。"""
    if open_time and close_time and close_time <= open_time:
        raise BusinessException(message="关闭时间必须晚于开放时间", code=400)


def get_lab_page_list(
    db: Session,
    page: int = 1,
    page_size: int = 10,
    keywords: str | None = None,
    status: int | None = None,
) -> PageResponse:
    """
    分页查询实验室列表，支持按「名称 / 位置」模糊搜索及按「开放状态」筛选。
    避坑：判断状态筛选必须写 `if status is not None:`！
    如果写成 `if status:`，当筛选 status=0（已关闭）时会因为 bool(0) 为 False 导致条件失效！
    """
    query = db.query(Lab)

    kw = (keywords or "").strip()
    if kw:
        query = query.filter(
            or_(
                Lab.name.ilike(f"%{kw}%"),
                Lab.location.ilike(f"%{kw}%"),
            )
        )

    if status is not None:
        query = query.filter(Lab.status == status)

    total = query.count()
    items = (
        query.order_by(Lab.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return PageResponse(
        list=[LabResponse.model_validate(item) for item in items],
        total=total,
    )


def get_lab(db: Session, lab_id: int) -> LabResponse:
    """按主键查询单个实验室详情。"""
    lab = db.query(Lab).filter(Lab.id == lab_id).first()
    if not lab:
        raise BusinessException(message="实验室不存在", code=404)
    return LabResponse.model_validate(lab)


def create_lab(db: Session, data: LabCreateRequest) -> LabResponse:
    """管理员新增实验室：校验名称唯一与开放时间合法后写入数据库。"""
    _validate_open_hours(data.open_time, data.close_time)

    exists = db.query(Lab).filter(Lab.name == data.name).first()
    if exists:
        raise BusinessException(message=f"实验室「{data.name}」已存在", code=400)

    lab = Lab(**data.model_dump())
    db.add(lab)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise BusinessException(message=f"实验室「{data.name}」已存在", code=400)

    db.refresh(lab)
    return LabResponse.model_validate(lab)


def update_lab(db: Session, lab_id: int, data: LabUpdateRequest) -> LabResponse:
    """管理员更新实验室：修改名称时排除自身查重（Lab.id != lab_id），支持部分更新。"""
    lab = db.query(Lab).filter(Lab.id == lab_id).first()
    if not lab:
        raise BusinessException(message="实验室不存在", code=404)

    payload = data.model_dump(exclude_unset=True)

    # 校验更新后的开放/关闭时间仍然合理
    new_open = payload.get("open_time", lab.open_time)
    new_close = payload.get("close_time", lab.close_time)
    _validate_open_hours(new_open, new_close)

    # 若修改了实验室名称，查重时必须加上 Lab.id != lab_id 排除自己，否则不改名保存也会报“已存在”
    if "name" in payload and payload["name"] is not None:
        exists = db.query(Lab).filter(Lab.name == payload["name"], Lab.id != lab_id).first()
        if exists:
            raise BusinessException(message=f"实验室「{payload['name']}」已存在", code=400)

    for field, value in payload.items():
        if field in ("name", "capacity", "status") and value is None:
            continue
        setattr(lab, field, value)

    db.commit()
    db.refresh(lab)
    return LabResponse.model_validate(lab)


def delete_lab(db: Session, lab_id: int) -> None:
    """管理员删除实验室：若实验室下仍有设备或预约外键关联，捕获 IntegrityError 给出友好中文提示。"""
    lab = db.query(Lab).filter(Lab.id == lab_id).first()
    if not lab:
        raise BusinessException(message="实验室不存在", code=404)

    db.delete(lab)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise BusinessException(
            message="该实验室下仍有关联设备或预约记录，无法删除（可先删除设备或将实验室设为关闭）",
            code=400,
        )
