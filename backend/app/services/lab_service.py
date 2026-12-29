"""
实验室业务逻辑层（Lab Service · 第 15 章）
说明：该 Service 不仅供 HTTP 路由调用，后续第 23–24 章的 AI Agent 工具（list_open_labs）也会直接复用它！
"""

from datetime import datetime

from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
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
    min_capacity: int | None = None,
) -> PageResponse:
    """
    分页查询实验室列表，支持按「名称 / 位置 / 简介」模糊搜索、按「开放状态」与「最低容纳人数」筛选。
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
                Lab.description.ilike(f"%{kw}%"),
            )
        )

    if status is not None:
        query = query.filter(Lab.status == status)

    if min_capacity is not None:
        query = query.filter(Lab.capacity >= min_capacity)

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
    """
    管理员更新实验室（双 AI 审计加固）：
    1. 与 create_reservation 保持一致先对目标 Lab 行加 `FOR UPDATE` 排他行锁；
    2. 若准备关闭实验室（status -> 0）或缩窄开放时间，检查是否存在尚未结束且受影响的有效预约并拦截；
    3. 修改名称排除自身查重，并在 commit 时捕获并发重名的 IntegrityError 转为 400。
    """
    # 加锁读到最新数据后，还要刷新同一会话中已加载的对象。
    lab = db.query(Lab).filter(Lab.id == lab_id).with_for_update().populate_existing().first()
    if not lab:
        raise BusinessException(message="实验室不存在", code=404)

    payload = data.model_dump(exclude_unset=True)

    # 未传入时保留原值，显式 null 表示移除这一侧的时间限制。
    new_open = payload.get("open_time", lab.open_time)
    new_close = payload.get("close_time", lab.close_time)
    new_status = payload.get("status") if payload.get("status") is not None else lab.status
    _validate_open_hours(new_open, new_close)

    # 若准备关闭实验室或缩窄开放时段，拦截存在受影响的未来有效预约
    is_closing = new_status == 0 and lab.status != 0
    is_shrinking_open = bool(new_open and (not lab.open_time or new_open > lab.open_time))
    is_shrinking_close = bool(new_close and (not lab.close_time or new_close < lab.close_time))

    if is_closing or is_shrinking_open or is_shrinking_close:
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        now_time = now.strftime("%H:%M")
        active_query = db.query(Reservation).filter(
            Reservation.lab_id == lab_id,
            Reservation.status.in_([0, 1]),
            or_(
                Reservation.date > today,
                and_(Reservation.date == today, Reservation.end_time > now_time),
            ),
        )
        if not is_closing:
            # 仅缩窄开放时间时，只拦截落在新开放区间之外的有效预约
            outside_conds = []
            if new_open:
                outside_conds.append(Reservation.start_time < new_open)
            if new_close:
                outside_conds.append(Reservation.end_time > new_close)
            if outside_conds:
                active_query = active_query.filter(or_(*outside_conds))

        conflict_booking = active_query.with_for_update().first()
        if conflict_booking:
            db.rollback()
            action_desc = "关闭该实验室" if is_closing else "缩窄开放时间"
            raise BusinessException(
                message=(
                    f"该实验室在 {conflict_booking.date} "
                    f"{conflict_booking.start_time}~{conflict_booking.end_time} "
                    f"存在有效预约，请先处理对应预约后再{action_desc}"
                ),
                code=400,
            )

    # 若修改了实验室名称，查重时必须加上 Lab.id != lab_id 排除自己
    if "name" in payload and payload["name"] is not None:
        exists = db.query(Lab).filter(Lab.name == payload["name"], Lab.id != lab_id).first()
        if exists:
            db.rollback()
            raise BusinessException(message=f"实验室「{payload['name']}」已存在", code=400)

    for field, value in payload.items():
        if field in ("name", "capacity", "status") and value is None:
            continue
        setattr(lab, field, value)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise BusinessException(message=f"实验室「{lab.name}」已存在", code=400)

    db.refresh(lab)
    return LabResponse.model_validate(lab)


def delete_lab(db: Session, lab_id: int) -> None:
    """锁定实验室并检查设备、预约关联后，再执行删除。"""
    lab = db.query(Lab).filter(Lab.id == lab_id).with_for_update().populate_existing().first()
    if not lab:
        raise BusinessException(message="实验室不存在", code=404)

    blocked_message = "该实验室下仍有关联设备或预约记录，无法删除（可先删除设备或将实验室设为关闭）"
    # 与预约和设备迁入保持同一锁顺序。锁定读能看到等待实验室锁期间刚提交的关联。
    for model in (Equipment, Reservation):
        linked = db.query(model.id).filter(model.lab_id == lab_id).with_for_update().first()
        if linked:
            db.rollback()
            raise BusinessException(message=blocked_message, code=400)

    db.delete(lab)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BusinessException(message=blocked_message, code=400) from exc
