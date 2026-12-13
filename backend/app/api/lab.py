"""
实验室管理 API 路由模块（第 15 & 17 章）
权限划分：
- 查询列表 / 详情（GET /api/lab/list、GET /api/lab/{lab_id}）：所有已登录用户（含学生）均可访问
- 新增 / 编辑 / 删除（POST / PUT / DELETE）：在写事务内复核管理员权限。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_admin_for_write, get_current_user
from app.models.user import User
from app.schemas.lab import LabCreateRequest, LabUpdateRequest
from app.services import lab_service

router = APIRouter(prefix="/lab", tags=["实验室管理"])


@router.get("/list", summary="分页查询实验室列表（需登录）")
def get_lab_list(
    page: int = Query(default=1, ge=1, description="当前页码"),
    page_size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    keywords: str | None = Query(default=None, description="关键词（按名称或位置模糊搜）"),
    status: int | None = Query(default=None, ge=0, le=1, description="状态筛选：1-开放，0-关闭"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """查询实验室分页列表（管理员管理页与学生只读列表共用此接口）。"""
    result = lab_service.get_lab_page_list(
        db, page=page, page_size=page_size, keywords=keywords, status=status
    )
    return Response.success(data=result)


@router.get("/{lab_id}", summary="查询单个实验室详情（需登录）")
def get_lab_detail(
    lab_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """按 ID 获取实验室详情。"""
    result = lab_service.get_lab(db, lab_id)
    return Response.success(data=result)


@router.post("", summary="新增实验室（仅管理员）")
def create_lab(
    data: LabCreateRequest,
    current_admin: User = Depends(get_current_admin_for_write),
    db: Session = Depends(get_db),
):
    """管理员新增实验室。"""
    result = lab_service.create_lab(db, data)
    return Response.success(data=result, message="新增实验室成功")


@router.put("/{lab_id}", summary="更新实验室（仅管理员）")
def update_lab(
    lab_id: int,
    data: LabUpdateRequest,
    current_admin: User = Depends(get_current_admin_for_write),
    db: Session = Depends(get_db),
):
    """管理员编辑实验室信息。"""
    result = lab_service.update_lab(db, lab_id, data)
    return Response.success(data=result, message="更新实验室成功")


@router.delete("/{lab_id}", summary="删除实验室（仅管理员）")
def delete_lab(
    lab_id: int,
    current_admin: User = Depends(get_current_admin_for_write),
    db: Session = Depends(get_db),
):
    """管理员删除实验室。"""
    lab_service.delete_lab(db, lab_id)
    return Response.success(message="删除实验室成功")
