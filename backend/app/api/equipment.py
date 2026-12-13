"""
实验室设备管理 API 路由模块（第 16 & 17 章）
权限划分：
- 查询列表（GET /api/equipment/list）：所有已登录用户（含学生查看实验室设备）均可访问
- 新增 / 编辑 / 删除（POST / PUT / DELETE）：仅管理员（Depends(get_current_admin)）可操作
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_admin, get_current_admin_for_write, get_current_user
from app.models.user import User
from app.schemas.equipment import EquipmentCreateRequest, EquipmentUpdateRequest
from app.services import equipment_service

router = APIRouter(prefix="/equipment", tags=["实验室设备管理"])


@router.get("/list", summary="分页查询设备列表（需登录）")
def get_equipment_list(
    page: int = Query(default=1, ge=1, description="当前页码"),
    page_size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    keywords: str | None = Query(default=None, description="关键词（按名称或型号模糊搜）"),
    lab_id: int | None = Query(default=None, ge=1, description="按所属实验室 ID 筛选"),
    status: int | None = Query(default=None, ge=0, le=1, description="状态筛选：1-正常，0-维修"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """分页查询设备列表（底层使用 joinedload 一次性带出 lab_name，无 N+1 查询）。"""
    result = equipment_service.get_equipment_page_list(
        db, page=page, page_size=page_size, keywords=keywords, lab_id=lab_id, status=status
    )
    return Response.success(data=result)


@router.post("", summary="新增设备（仅管理员）")
def create_equipment(
    data: EquipmentCreateRequest,
    current_admin: User = Depends(get_current_admin_for_write),
    db: Session = Depends(get_db),
):
    """管理员新增实验室设备。"""
    result = equipment_service.create_equipment(db, data)
    return Response.success(data=result, message="新增设备成功")


@router.put("/{equipment_id}", summary="编辑设备（仅管理员）")
def update_equipment(
    equipment_id: int,
    data: EquipmentUpdateRequest,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """管理员更新设备信息。"""
    result = equipment_service.update_equipment(
        db, equipment_id, data, admin_session=(current_admin.id, current_admin.token_version)
    )
    return Response.success(data=result, message="更新设备成功")


@router.delete("/{equipment_id}", summary="删除设备（仅管理员）")
def delete_equipment(
    equipment_id: int,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """管理员删除设备。"""
    equipment_service.delete_equipment(
        db, equipment_id, admin_session=(current_admin.id, current_admin.token_version)
    )
    return Response.success(message="删除设备成功")
