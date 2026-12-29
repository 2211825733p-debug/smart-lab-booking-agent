"""
实验室/设备预约 API 路由模块（第 18–19 章）
接口前缀：/api/reservation
"""

from fastapi import APIRouter, Depends, Header, Path, Query
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import (
    get_current_admin_for_write,
    get_current_user,
    get_current_user_for_role_read,
)
from app.models.user import User
from app.schemas.reservation import AvailabilityQuery, ReservationAuditRequest, ReservationCreateRequest
from app.services import availability, reservation_service

router = APIRouter(prefix="/reservation", tags=["预约管理"])


@router.get("/availability", summary="查询当天连续空档及同等时长的可选时段")
def get_availability(
    query: AvailabilityQuery = Query(),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return Response.success(data=availability.search(db, query))


@router.get("/list", summary="分页查询预约列表（学生看本人 / 管理员看全站或本人）")
def list_reservations(
    page: int = Query(default=1, ge=1, description="页码（从 1 开始）"),
    page_size: int = Query(default=10, ge=1, le=100, description="每页条数（最大 100）"),
    status: int | None = Query(
        default=None, ge=0, le=3, description="状态筛选：0-待审核 1-已通过 2-已拒绝 3-已取消"
    ),
    lab_id: int | None = Query(default=None, ge=1, description="按实验室 ID 筛选"),
    only_mine: bool = Query(
        default=False, description="管理员传 true 时仅查看自己的预约；学生始终只能看自己的"
    ),
    current_user: User = Depends(get_current_user_for_role_read),
    db: Session = Depends(get_db),
):
    """分页查询预约记录，使用三表 joinedload 预加载关联中文名称。"""
    result = reservation_service.get_reservation_page_list(
        db=db,
        current_user=current_user,
        page=page,
        page_size=page_size,
        status=status,
        lab_id=lab_id,
        only_mine=only_mine,
    )
    return Response.success(data=result)


@router.post("", summary="提交实验室或设备预约（需登录，支持 Idempotency-Key 幂等防重）")
def create_reservation(
    data: ReservationCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    提交预约申请（POST /api/reservation）：
    - equipment_id 不传或为 null -> 预约整间实验室
    - equipment_id 传设备 ID -> 预约指定设备
    - 可选请求头 Idempotency-Key（>=8 字符）：防止连续点击或超时重发产生重复预约，同时保留有意多台预约能力。
    """
    cleaned_key = (idempotency_key or "").strip()
    scoped_action_id = (
        f"manual:{current_user.id}:{cleaned_key}" if len(cleaned_key) >= 8 else None
    )
    result = reservation_service.create_reservation(
        db,
        current_user,
        data,
        action_id=scoped_action_id,
        return_existing_on_duplicate=bool(scoped_action_id),
    )
    return Response.success(data=result, message="预约已提交，请等待管理员审核")


@router.put("/{reservation_id}/cancel", summary="取消本人的待审核预约")
def cancel_reservation(
    reservation_id: int = Path(..., ge=1, description="预约记录 ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """仅本人且处于待审核（status=0）状态的预约可取消，取消后变为 3（已取消）。"""
    result = reservation_service.cancel_reservation(db, current_user, reservation_id)
    return Response.success(data=result, message="预约已取消")


@router.put("/{reservation_id}/audit", summary="管理员审核预约（通过 / 拒绝，支持选填审核备注）")
def audit_reservation(
    data: ReservationAuditRequest,
    reservation_id: int = Path(..., ge=1, description="预约记录 ID"),
    _admin: User = Depends(get_current_admin_for_write),
    db: Session = Depends(get_db),
):
    """在写事务内按统一锁序复核管理员权限、资源状态与容量，仅待审核预约可审核。"""
    result = reservation_service.audit_reservation(
        db, reservation_id, data.status, audit_remark=data.audit_remark
    )
    msg = "审核已通过" if data.status == 1 else "已拒绝该预约申请"
    return Response.success(data=result, message=msg)
