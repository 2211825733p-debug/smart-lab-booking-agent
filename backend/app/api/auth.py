"""
认证相关 API 路由模块（Controller / 路由层）
包含公开接口（无需携带 JWT Token）：
- POST /api/auth/login    用户登录
- POST /api/auth/register 用户注册（第 09 章新增）
"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest
from app.services import auth_limits, auth_service

router = APIRouter(prefix="/auth", tags=["权限验证"])


@router.post("/login", summary="用户登录")
def login(
    request: Request,
    data: LoginRequest,
    db: Session = Depends(get_db),
):
    """用户登录接口（POST /api/auth/login）：校验账号密码并返回 JWT Token 与用户信息。"""
    auth_limits.admit(request, data.username)
    result = auth_service.login(db, data)
    return Response.success(data=result, message="登录成功")


@router.post("/register", summary="用户注册")
def register(
    request: Request,
    data: RegisterRequest,
    db: Session = Depends(get_db),
):
    """
    用户注册接口（POST /api/auth/register）：
    校验账号不重复后，将密码经 bcrypt 加密写入数据库，默认分配 student（学生）角色。
    """
    auth_limits.admit(request)
    result = auth_service.register(db, data)
    return Response.success(data=result, message="注册成功，请登录")


@router.post("/logout", summary="退出登录并立即撤销当前 JWT（需登录）")
def logout(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """服务端递增 token_version，令此前签发的 JWT 立即失效。"""
    auth_service.logout(db, current_user)
    return Response.success(message="已退出登录，旧凭证已失效")
