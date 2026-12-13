"""
用户相关 API 路由模块（第 13–14 章升级）
分为两类权限：
1. 普通已登录用户（Depends(get_current_user)）：
   - GET  /api/user/me          获取当前用户信息
   - PUT  /api/user/me          修改个人资料
   - PUT  /api/user/password    修改个人密码
2. 管理员专属接口（Depends(get_current_admin)，学生调用直接返回 403）：
   - GET    /api/user/list                      分页搜索用户列表
   - POST   /api/user                           新增用户
   - PUT    /api/user/{user_id}                 编辑指定用户
   - DELETE /api/user/{user_id}                 删除指定用户
   - PUT    /api/user/{user_id}/reset-password  一键重置指定用户密码为 123456
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import (
    get_current_admin,
    get_current_admin_for_role_read,
    get_current_admin_for_write,
    get_current_user,
)
from app.models.user import User
from app.schemas.user import (
    PasswordUpdateRequest,
    UserAdminUpdateRequest,
    UserCreateRequest,
    UserProfileUpdateRequest,
)
from app.services import user_service

router = APIRouter(prefix="/user", tags=["用户信息接口"])


# ==================== 当前用户个人中心接口 ====================


@router.get("/me", summary="获取当前登录用户信息（需登录）")
def get_me(current_user: User = Depends(get_current_user)):
    """查询当前登录用户自己的脱敏资料。"""
    return Response.success(data=user_service.get_user_info(current_user))


@router.put("/me", summary="修改个人资料（需登录）")
def update_me(
    data: UserProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """修改当前登录用户的姓名、邮箱、手机号或头像。"""
    result = user_service.update_profile(db, current_user, data)
    return Response.success(data=result, message="个人资料更新成功")


@router.put("/password", summary="修改密码（需登录）")
def update_password(
    data: PasswordUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """校验原密码后更新为新密码（bcrypt 加密存储）。"""
    user_service.update_password(db, current_user, data)
    return Response.success(message="密码修改成功，请重新登录")


@router.get("/admin-check", summary="管理员权限测试接口（仅管理员）")
def check_admin_permission(current_admin: User = Depends(get_current_admin)):
    """用于直观验证管理员 200 / 学生 403 的权限拦截效果。"""
    return Response.success(
        data=user_service.get_user_info(current_admin),
        message=f"管理员权限校验通过，欢迎你：{current_admin.name}",
    )


# ==================== 第 13–14 章：管理员用户管理 CRUD 接口 ====================


@router.get("/list", summary="分页查询用户列表（仅管理员）")
def get_user_list(
    # Query(默认值, ge=最小值, le=最大值)：自动限制分页参数合法范围，防止恶意传 page_size=999999 拖垮数据库
    page: int = Query(default=1, ge=1, description="当前页码（从 1 开始）"),
    page_size: int = Query(default=10, ge=1, le=100, description="每页条数（1~100）"),
    keywords: str | None = Query(default=None, description="搜索关键词（匹配账号或姓名）"),
    current_admin: User = Depends(get_current_admin_for_role_read),
    db: Session = Depends(get_db),
):
    """管理员分页查询用户列表，支持按账号或姓名模糊搜索。"""
    result = user_service.get_user_page_list(db, page=page, page_size=page_size, keywords=keywords)
    return Response.success(data=result)


@router.post("", summary="新增用户（仅管理员）")
def create_user(
    data: UserCreateRequest,
    current_admin: User = Depends(get_current_admin_for_write),
    db: Session = Depends(get_db),
):
    """管理员后台新增用户（可指定角色与初始状态）。"""
    result = user_service.create_user(db, data)
    return Response.success(data=result, message="新增用户成功")


@router.put("/{user_id}", summary="编辑指定用户（仅管理员）")
def update_user(
    user_id: int,
    data: UserAdminUpdateRequest,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """管理员修改指定用户的姓名、角色、联系方式或启禁用状态。"""
    result = user_service.update_user(db, user_id, data, current_admin)
    return Response.success(data=result, message="更新用户成功")


@router.delete("/{user_id}", summary="删除指定用户（仅管理员）")
def delete_user(
    user_id: int,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """管理员删除指定用户（不可删除当前登录管理员自己）。"""
    user_service.delete_user(db, user_id, current_admin)
    return Response.success(message="删除用户成功")


@router.put("/{user_id}/reset-password", summary="重置用户密码为 123456（仅管理员）")
def reset_password(
    user_id: int,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """管理员一键帮忘记密码的用户重置密码为默认初始密码 123456。"""
    default_pwd = user_service.reset_user_password(db, user_id, current_admin)
    return Response.success(
        data={"default_password": default_pwd},
        message=f"密码已重置为：{default_pwd}",
    )
