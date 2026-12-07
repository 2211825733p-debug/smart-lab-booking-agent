"""
用户相关 API 路由模块（第 11–12 章升级）
包含受 JWT 保护的个人中心接口：
- GET  /api/user/me          获取当前登录用户信息
- PUT  /api/user/me          修改当前登录用户资料（姓名/邮箱/手机号/头像）
- PUT  /api/user/password    修改当前登录用户密码
- GET  /api/user/admin-check 管理员权限测试接口
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_admin, get_current_user
from app.models.user import User
from app.schemas.user import PasswordUpdateRequest, UserProfileUpdateRequest
from app.services import user_service

router = APIRouter(prefix="/user", tags=["用户信息接口"])


@router.get("/me", summary="获取当前登录用户信息（需登录）")
def get_me(
    current_user: User = Depends(get_current_user),
):
    """查询当前登录用户自己的脱敏资料。"""
    return Response.success(data=user_service.get_user_info(current_user))


@router.put("/me", summary="修改个人资料（需登录）")
def update_me(
    data: UserProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    修改当前登录用户的姓名、邮箱、手机号或头像。
    注意：无需传 user_id，后端直接修改 JWT 鉴权出来的 current_user，彻底杜绝水平越权改别人资料！
    """
    result = user_service.update_profile(db, current_user, data)
    return Response.success(data=result, message="个人资料更新成功")


@router.put("/password", summary="修改密码（需登录）")
def update_password(
    data: PasswordUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """校验原密码后更新为新密码（bcrypt 加密存储）；前端修改成功后会清除本地登录态并要求重新登录。"""
    user_service.update_password(db, current_user, data)
    return Response.success(message="密码修改成功，请重新登录")


@router.get("/admin-check", summary="管理员权限测试接口（仅管理员可访问）")
def check_admin_permission(
    current_admin: User = Depends(get_current_admin),
):
    """仅管理员可访问，学生访问返回统一 403 格式。"""
    return Response.success(
        data=user_service.get_user_info(current_admin),
        message=f"管理员权限校验通过，欢迎你：{current_admin.name}",
    )
