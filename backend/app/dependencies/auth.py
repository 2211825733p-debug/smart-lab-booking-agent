"""
FastAPI 身份认证与权限校验依赖模块（安检门）

核心用法（依赖注入）：
1. 普通需要登录的接口：在函数参数里加上 current_user: User = Depends(get_current_user)
   -> 未登录、Token 过期、账号被删或被禁用，都会在进入接口代码之前被直接拦下并返回 401！
2. 仅限管理员的接口：在函数参数里加上 current_user: User = Depends(get_current_admin)
   -> 先自动走一遍 get_current_user 验登录，再校验 role == "admin"，学生访问会被拦下并返回 403！
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.services.admin_access import lock_admin_for_write, lock_current_session
from app.utils.jwt import decode_access_token

# HTTPBearer 会自动从请求头读取 "Authorization: Bearer <token>" 并剥离前缀 "Bearer "
# 相比 OAuth2PasswordBearer，它还能让 Swagger /docs 右上角的 Authorize 弹窗支持直接粘贴 Token 测试，非常顺手
bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    # credentials 是 FastAPI 自动提取出来的认证对象，里面 credentials.credentials 就是纯 Token 字符串
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    # 依赖嵌套：鉴权函数自己也可以用 Depends(get_db) 借出数据库连接去查用户表
    db: Session = Depends(get_db),
) -> User:
    """
    核心鉴权依赖：解析请求头里的 JWT Token，查库验证用户有效且未被禁用，最后返回当前登录的 User ORM 对象。
    """
    # 1. 检查请求头是否携带了 Bearer Token
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="请先登录后再访问",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials

    # 2. 用密钥验证 Token 签名是否合法、是否已过期
    try:
        payload = decode_access_token(token)
    except Exception:
        # 无论是过期、签名不对还是乱填的字符串，统一返回 401 让前端引导重新登录
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已失效，请重新登录",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 3. 从解析出的载荷里取出 user_id
    user_id = payload.get("user_id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的登录凭证",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 4. 去数据库实时核对用户（防止 Token 还在有效期内，但账号已被删除或被管理员禁用）
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        # 重要：必须先判空再访问 user.status，否则账号被删时会抛出 AttributeError 500 崩溃
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户不存在，请重新登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if user.status != 1:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="账号已被禁用，请联系管理员",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 5. 核对会话版本号 tv（修复审计发现 #6）：
    # 只要用户改过密码、被管理员重置密码、变更角色或主动退出登录，旧 Token 立刻失效！
    token_tv = payload.get("tv")
    if token_tv != user.token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录凭证已失效（密码变更或已退出登录），请重新登录",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 6. 所有检查全部通过，把当前登录用户对象注入到接口函数中直接使用
    return user


def get_current_admin(current_user: User = Depends(get_current_user)) -> User:
    """
    管理员专属权限依赖（基于角色控制的 RBAC 鉴权）。
    演示“依赖链”：它直接依赖 get_current_user，所以会自动先完成登录校验，再检查角色是否为 admin。
    """
    if current_user.role != "admin":
        # 401 表示“没登录”，403 表示“已登录但权限不够”——这两个状态码含义要分清！
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权限访问，仅管理员可操作",
        )
    return current_user


def get_current_admin_for_write(
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> User:
    """在路由使用的同一个写事务中重新核对并锁定管理员权限。"""
    lock_admin_for_write(db, current_admin.id, current_admin.token_version)
    return current_admin


def get_current_user_for_role_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """在读取依赖角色的数据前，使用同一读事务复核会话并锁定角色。"""
    return lock_current_session(db, current_user.id, current_user.token_version)


def get_current_admin_for_role_read(
    current_user: User = Depends(get_current_user_for_role_read),
) -> User:
    """按当前锁定的角色判定能否读取管理数据。"""
    return get_current_admin(current_user)
