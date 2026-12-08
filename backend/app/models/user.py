"""
用户 ORM 数据模型（Object-Relational Mapping，对象关系映射）
大白话：用写 Python 类的方式定义数据库表结构，以后查表/插数据不用手拼 SQL 语句
对应数据库表：users（用户信息表）
继承自 app.database.Base 后，会自动拥有 id（主键）、create_time、update_time 三个公共字段
"""

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class User(Base):
    """用户信息表模型，存储管理员和学生的账号及基础资料。"""

    # 指定映射到 MySQL 中的实际表名
    __tablename__ = "users"
    # 给整张表加数据库注释（在 Navicat / DataGrip 里能看到）
    __table_args__ = {"comment": "用户信息表"}

    # Mapped[str] 是 SQLAlchemy 2.0 的类型标注写法，告诉编辑器和框架这个字段在 Python 里是字符串
    # mapped_column(...) 定义数据库里的列属性：
    # - String(50) 对应 MySQL 的 VARCHAR(50)
    # - unique=True 表示唯一约束，防止数据库里出现两个同名账号
    # - nullable=False 表示不能为空（NOT NULL）
    username: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, comment="登录账号"
    )

    # 密码列：只保存 bcrypt 加密后的哈希字符串（长度约 60 字符，预留 255 足够扩展），绝不存明文
    password: Mapped[str] = mapped_column(String(255), nullable=False, comment="密码哈希")

    # 用户显示姓名（例如“管理员”“张三”）
    name: Mapped[str] = mapped_column(String(50), nullable=False, comment="用户姓名")

    # 角色字段：用于区分权限，default="student" 表示新建用户不传角色时默认为学生
    role: Mapped[str] = mapped_column(
        String(50), nullable=False, default="student", comment="角色：student-学生，admin-管理员"
    )

    # Mapped[str | None] + nullable=True：允许数据库存 NULL，对应 Python 的 None
    email: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="邮箱")
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="手机号")
    avatar: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="头像地址")

    # 账号启用状态：1=正常可用，0=已被管理员禁用（禁用后即使密码正确也无法登录）
    status: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, comment="状态：0-禁用，1-正常"
    )

    # JWT 会话版本号（修复审计发现 #6）：
    # 每次改密、管理员重置密码、禁用/变权或主动退出登录时自增，令该用户此前签发的所有旧 Token 瞬间失效！
    token_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1", comment="JWT 会话版本号"
    )
