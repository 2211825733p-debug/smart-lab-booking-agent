"""
用户业务逻辑层（User Service · 第 11–14 章）
包含两大块：
1. 当前用户个人中心：查资料、部分更新资料、验原密改密
2. 管理员用户管理：分页+关键词模糊搜索、新增用户、编辑用户、删除用户、一键重置密码（含防管理员误删/自锁保护）
"""

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.reservation import Reservation
from app.models.user import User
from app.schemas.user import (
    PasswordUpdateRequest,
    UserAdminUpdateRequest,
    UserCreateRequest,
    UserProfileUpdateRequest,
    UserResponse,
)
from app.services.admin_access import lock_user_for_admin_write
from app.utils.password import hash_password, verify_password

# 管理员一键重置密码后的默认初始密码
DEFAULT_RESET_PASSWORD = "123456"


def get_user_info(user: User) -> UserResponse:
    """将 User ORM 对象脱敏转换为 UserResponse。"""
    return UserResponse.model_validate(user)


def update_profile(db: Session, user: User, data: UserProfileUpdateRequest) -> UserResponse:
    """部分更新当前登录用户的个人资料（姓名、邮箱、手机号、头像）。"""
    update_fields = data.model_dump(exclude_unset=True)
    for field, value in update_fields.items():
        if field == "name" and value is None:
            continue
        setattr(user, field, value)

    db.commit()
    db.refresh(user)
    return UserResponse.model_validate(user)


def update_password(db: Session, user: User, data: PasswordUpdateRequest) -> None:
    """修改当前登录用户的密码：验原密码 -> 防同密 -> bcrypt 重新加盐入库。"""
    if not verify_password(data.old_password, user.password):
        raise BusinessException(message="原密码输入错误", code=400)

    if data.old_password == data.new_password:
        raise BusinessException(message="新密码不能与原密码相同", code=400)

    user.password = hash_password(data.new_password)
    # 使用 SQL 原子表达式递增 token_version（SET token_version = token_version + 1），彻底消除并发丢失更新！
    user.token_version = User.token_version + 1
    db.commit()
    db.refresh(user)


# ==================== 第 13–14 章：管理员用户管理业务 ====================


def get_user_page_list(
    db: Session,
    page: int = 1,
    page_size: int = 10,
    keywords: str | None = None,
) -> PageResponse:
    """
    分页查询用户列表，支持按「账号」或「姓名」关键词模糊搜索。

    SQLAlchemy 核心查询套路（后面实验室、设备、预约分页全是一样的写法！）：
    1. query = db.query(User)                  # 准备查 users 表
    2. query = query.filter(or_(...))          # 拼接 WHERE username LIKE '%kw%' OR name LIKE '%kw%'
    3. total = query.count()                   # 先算符合条件的总条数（供前端分页器计算总页数）
    4. .order_by(User.id.desc())               # 按 ID 倒序，最新创建的用户排最前面
    5. .offset((page - 1) * page_size).limit(page_size)  # 分页切片（如第 2 页跳过前 10 条，取 10 条）
    """
    query = db.query(User)

    # 去掉关键词首尾空格，仅在非空时追加模糊搜索条件
    kw = (keywords or "").strip()
    if kw:
        # 必须用 sqlalchemy.or_（不能用 Python 内置的 operator.or_！）
        # ilike 表示不区分大小写的模糊匹配，%kw% 表示只要包含该关键字就命中
        query = query.filter(
            or_(
                User.username.ilike(f"%{kw}%"),
                User.name.ilike(f"%{kw}%"),
            )
        )

    total = query.count()
    items = (
        query.order_by(User.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    return PageResponse(
        list=[UserResponse.model_validate(item) for item in items],
        total=total,
    )


def create_user(db: Session, data: UserCreateRequest) -> UserResponse:
    """管理员新增用户：校验账号唯一 -> bcrypt 加密初始密码 -> 入库。"""
    exists = db.query(User).filter(User.username == data.username).first()
    if exists:
        raise BusinessException(message=f"账号「{data.username}」已存在", code=400)

    display_name = (data.name or "").strip() or data.username
    new_user = User(
        username=data.username,
        password=hash_password(data.password),
        name=display_name,
        role=data.role,
        email=data.email.strip() if data.email else None,
        phone=data.phone.strip() if data.phone else None,
        avatar=data.avatar or None,
        status=data.status,
    )
    db.add(new_user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise BusinessException(message=f"账号「{data.username}」已存在", code=400)

    db.refresh(new_user)
    return UserResponse.model_validate(new_user)


def update_user(
    db: Session,
    user_id: int,
    data: UserAdminUpdateRequest,
    current_admin: User,
) -> UserResponse:
    """管理员编辑指定用户：含防管理员禁用自己或把自己降权为学生的安全保护。"""
    user = lock_user_for_admin_write(db, current_admin, user_id)

    update_fields = data.model_dump(exclude_unset=True)

    # 防自锁保护：防止管理员手滑把自己禁用或改成普通学生，导致系统没人能管
    if user.id == current_admin.id:
        if update_fields.get("status") == 0:
            raise BusinessException(message="不能禁用当前登录的管理员账号", code=400)
        if update_fields.get("role") == "student":
            raise BusinessException(message="不能将当前登录的管理员降级为学生", code=400)

    old_status = user.status
    old_role = user.role

    for field, value in update_fields.items():
        if field in ("name", "role", "status") and value is None:
            continue
        setattr(user, field, value)

    # 若管理员禁用了账号或变更了角色权限，数据库原子递增 token_version 令旧会话立即失效
    if user.status != old_status or user.role != old_role:
        user.token_version = User.token_version + 1

    db.commit()
    db.refresh(user)
    return UserResponse.model_validate(user)


def delete_user(db: Session, user_id: int, current_admin: User) -> None:
    """锁定用户并保护其预约关联后再删除，禁止管理员删除自己。"""
    if user_id == current_admin.id:
        raise BusinessException(message="不能删除当前登录的管理员账号", code=400)

    user = lock_user_for_admin_write(db, current_admin, user_id)

    blocked_message = "该用户存在关联业务记录无法直接删除，建议将其状态设为「禁用」"
    # 与预约提交使用相同的用户行锁；锁定读能看到刚提交的预约，包括历史记录。
    linked = db.query(Reservation.id).filter(Reservation.user_id == user_id).with_for_update().first()
    if linked:
        db.rollback()
        raise BusinessException(message=blocked_message, code=400)

    db.delete(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BusinessException(message=blocked_message, code=400) from exc


def reset_user_password(db: Session, user_id: int, current_admin: User) -> str:
    """
    管理员一键重置指定用户密码（解决学生忘记密码的问题，无需短信/邮箱服务）。
    返回重置后的明文初始密码（"123456"）供管理员告知学生，数据库里仍存 bcrypt 哈希。
    """
    user = lock_user_for_admin_write(db, current_admin, user_id)

    user.password = hash_password(DEFAULT_RESET_PASSWORD)
    # 管理员重置密码后数据库原子递增 token_version，强制踢下线该用户的全部旧会话
    user.token_version = User.token_version + 1
    db.commit()
    db.refresh(user)
    return DEFAULT_RESET_PASSWORD
