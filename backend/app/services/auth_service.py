"""
认证业务逻辑层（Service 层）
第 09 章升级：新增 register() 用户注册业务（账号查重 -> bcrypt 加密 -> 强制默认 student 角色 -> 唯一约束并发兜底）。
"""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.models.user import User
from app.schemas.auth import LoginRequest, LoginResponse, RegisterRequest
from app.schemas.user import UserResponse
from app.utils.jwt import create_access_token
from app.utils.password import hash_password, verify_password


def login(db: Session, data: LoginRequest) -> LoginResponse:
    """
    校验用户账号、密码及账号状态，验证通过后签发 JWT Token 并返回脱敏用户信息。

    参数：
        db: SQLAlchemy 数据库会话对象（由 Depends(get_db) 自动传入）
        data: 已通过 Pydantic 校验的登录请求体
    返回：
        LoginResponse 对象（包含 token 和脱敏后的 user）
    """
    # 1. 根据账号查 users 表
    user = db.query(User).filter(User.username == data.username).first()

    # 2. 校验用户是否存在 + bcrypt 密码匹配（统一提示，防账号枚举）
    if not user or not verify_password(data.password, user.password):
        raise BusinessException(message="账号或密码错误", code=400)

    # 3. 校验账号启用状态（1=正常，0=禁用）
    if user.status != 1:
        raise BusinessException(message="账号已被禁用，请联系管理员", code=403)

    # 4. 签发带当前 token_version 的 JWT 通行证并返回脱敏用户信息
    token = create_access_token(user_id=user.id, token_version=user.token_version)
    return LoginResponse(token=token, user=UserResponse.model_validate(user))


def logout(db: Session, current_user: User) -> None:
    """
    服务端主动退出登录（二轮审计加固：数据库原子自增防并发丢失更新）：
    使用 SQL 表达式 `token_version = token_version + 1` 在 InnoDB 行锁下原子递增，
    避免并发吊销请求读到相同旧版本号导致丢失更新！
    """
    db.query(User).filter(User.id == current_user.id).update(
        {User.token_version: User.token_version + 1},
        synchronize_session=False,
    )
    db.commit()
    db.refresh(current_user)


def register(db: Session, data: RegisterRequest) -> UserResponse:
    """
    注册新用户（仅开放注册普通学生账号）。

    步骤：
        1. 检查账号是否已被占用
        2. 使用 bcrypt 对明文密码加盐哈希
        3. 服务端强制写入 role="student"、status=1（防提权漏洞）
        4. 提交事务入库，并捕获 IntegrityError 处理并发同名注册竞态
    """
    # 1. 前置查重：如果账号已存在，立刻抛出业务异常中断流程
    existing_user = db.query(User).filter(User.username == data.username).first()
    if existing_user:
        raise BusinessException(message="该账号已被注册，请换一个账号", code=400)

    # 2. 构造 ORM 模型对象（密码必须经过 hash_password 加密，绝不存明文）
    display_name = (data.name or "").strip() or data.username
    new_user = User(
        username=data.username,
        password=hash_password(data.password),
        name=display_name,
        # 安全红线：注册接口永远由后端硬编码默认角色为 student，绝不信任前端传入的 role
        role="student",
        status=1,
    )

    # 3. 写入数据库：db.add 加入待提交队列 -> db.commit 真正落盘 MySQL -> db.refresh 回读自增 id
    db.add(new_user)
    try:
        db.commit()
    except IntegrityError:
        # 并发兜底：极端情况下两个请求同一毫秒注册同名账号，靠数据库 users.username 的 UNIQUE 约束兜底拦截
        # 事务失败后必须 rollback() 回滚会话，避免连接处于脏状态
        db.rollback()
        raise BusinessException(message="该账号已被注册，请换一个账号", code=400)

    db.refresh(new_user)
    # 返回脱敏后的新用户信息（不含 password）
    return UserResponse.model_validate(new_user)
