"""
用户模块的 Pydantic 数据结构（Schema · 第 13–14 章升级）
包含：
- UserResponse               对外返回的脱敏用户信息（不含 password）
- UserProfileUpdateRequest   用户自己改个人资料（白名单：name/email/phone/avatar）
- PasswordUpdateRequest      用户自己改密码（含 UTF-8 72 字节校验）
- UserCreateRequest          管理员新增用户（可指定角色与初始状态）
- UserAdminUpdateRequest     管理员编辑指定用户（可改姓名/角色/邮箱/手机/状态）
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _check_bcrypt_bytes(value: str) -> str:
    """公共校验：bcrypt 算法底层限制密码 UTF-8 编码不超过 72 字节。"""
    if len(value.encode("utf-8")) > 72:
        raise ValueError("密码过长，UTF-8 编码不能超过 72 字节（纯中文最多约 24 字）")
    return value


class UserResponse(BaseModel):
    """对外返回的用户基础信息结构（刻意不包含 password，防止密码哈希泄露）。"""

    id: int
    username: str
    name: str
    role: str
    email: str | None = None
    phone: str | None = None
    avatar: str | None = None
    status: int

    model_config = ConfigDict(from_attributes=True)


class UserProfileUpdateRequest(BaseModel):
    """用户自己修改个人资料的请求体（PUT /api/user/me），绝不接收 role / status 防越权。"""

    name: str | None = Field(default=None, min_length=1, max_length=50, description="用户姓名")
    email: str | None = Field(default=None, max_length=100, description="邮箱")
    phone: str | None = Field(default=None, max_length=50, description="手机号")
    avatar: str | None = Field(default=None, max_length=255, description="头像 URL")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is not None:
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("姓名不能为空格")
            return cleaned
        return value


class PasswordUpdateRequest(BaseModel):
    """用户修改自己密码的请求体（PUT /api/user/password）。"""

    old_password: str = Field(..., min_length=1, description="原密码")
    new_password: str = Field(
        ..., min_length=6, description="新密码（至少 6 位，UTF-8 不超过 72 字节）"
    )

    @field_validator("old_password", "new_password")
    @classmethod
    def validate_password_bytes(cls, value: str) -> str:
        return _check_bcrypt_bytes(value)


class UserCreateRequest(BaseModel):
    """
    管理员新增用户的请求体（POST /api/user · 第 14 章）。
    Literal["student", "admin"] 是 Python 的字面量类型约束：只允许传这两个固定值，乱传会直接报 422。
    """

    username: str = Field(..., min_length=2, max_length=50, description="登录账号")
    # 管理员新增时如果不填密码，默认给初始密码 "123456"
    password: str = Field(default="123456", min_length=6, description="初始密码（默认 123456）")
    name: str | None = Field(default=None, max_length=50, description="用户姓名（不填则同账号）")
    role: Literal["student", "admin"] = Field(default="student", description="角色：student / admin")
    email: str | None = Field(default=None, max_length=100, description="邮箱")
    phone: str | None = Field(default=None, max_length=50, description="手机号")
    avatar: str | None = Field(default=None, max_length=255, description="头像 URL")
    status: Literal[0, 1] = Field(default=1, description="状态：1-正常，0-禁用")

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("账号去掉空格后至少需要 2 个字符")
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return _check_bcrypt_bytes(value)


class UserAdminUpdateRequest(BaseModel):
    """
    管理员编辑指定用户的请求体（PUT /api/user/{user_id} · 第 14 章）。
    不在这里修改账号和密码（重置密码走独立接口 PUT /api/user/{user_id}/reset-password，职责更清晰）。
    """

    name: str | None = Field(default=None, min_length=1, max_length=50, description="用户姓名")
    role: Literal["student", "admin"] | None = Field(default=None, description="角色")
    email: str | None = Field(default=None, max_length=100, description="邮箱")
    phone: str | None = Field(default=None, max_length=50, description="手机号")
    avatar: str | None = Field(default=None, max_length=255, description="头像 URL")
    status: Literal[0, 1] | None = Field(default=None, description="状态：1-正常，0-禁用")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is not None:
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("姓名不能为空格")
            return cleaned
        return value
