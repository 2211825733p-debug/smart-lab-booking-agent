"""在依赖角色的读写事务内复核会话和权限。"""

from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.models.user import User


def _check_session(user: User | None, token_version: int) -> User:
    if user is None or user.status != 1 or user.token_version != token_version:
        raise BusinessException(message="登录凭证已失效，请重新登录", code=401)
    return user


def _check_admin(user: User) -> None:
    if user.role != "admin":
        raise BusinessException(message="无权限访问，仅管理员可操作", code=403)


def lock_current_session(db: Session, user_id: int, token_version: int) -> User:
    """锁定并刷新账号，直到依赖当前权限的事务结束。"""
    user = db.get(User, user_id, with_for_update={"read": True}, populate_existing=True)
    return _check_session(user, token_version)


def lock_admin_for_write(db: Session, user_id: int, token_version: int) -> None:
    """共享锁保持至写事务结束，避免权限检查后被降权。"""
    _check_admin(lock_current_session(db, user_id, token_version))


def lock_user_for_admin_write(db: Session, current_admin: User, target_id: int) -> User:
    """按用户 ID 顺序锁定操作者和目标，避免两个管理员互相编辑时反向加锁。"""
    admin_id, token_version = current_admin.id, current_admin.token_version
    target = None
    for user_id in sorted({admin_id, target_id}):
        user = db.get(
            User, user_id, with_for_update={"read": user_id != target_id}, populate_existing=True
        )
        if user_id == admin_id:
            _check_admin(_check_session(user, token_version))
        if user_id == target_id:
            target = user
    if target is None:
        raise BusinessException(message="用户不存在", code=404)
    return target
