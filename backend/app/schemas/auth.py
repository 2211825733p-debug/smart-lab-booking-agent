"""
认证模块（登录/注册）的 Pydantic 请求与响应数据结构
作用：
1. 进门安检（LoginRequest / RegisterRequest）：自动校验必填项、账号去空格与密码 UTF-8 72 字节上限
2. 出门包装（LoginResponse）：约定登录成功后 data 里返回 JWT 通行证（token）与脱敏用户信息（user）
"""

from pydantic import BaseModel, Field, field_validator

from app.schemas.user import UserResponse


def _check_bcrypt_byte_length(value: str) -> str:
    """
    公共校验函数：校验密码转为 UTF-8 后的字节数不超过 72 字节。
    原因：Pydantic 的 max_length 按字符计数，而 bcrypt 底层限制的是 UTF-8 字节数（1 个汉字占 3 字节）。
    抽取成公共函数后，LoginRequest 与 RegisterRequest 都能复用，避免重复代码。
    """
    if len(value.encode("utf-8")) > 72:
        raise ValueError("密码过长，UTF-8 编码不能超过 72 字节（纯中文最多约 24 字）")
    return value


class LoginRequest(BaseModel):
    """登录接口请求体：前端 POST /api/auth/login 时必须传的 JSON 字段。"""

    username: str = Field(..., min_length=1, max_length=50, description="登录账号")
    password: str = Field(..., min_length=1, description="登录密码（UTF-8 编码不超过 72 字节）")

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return _check_bcrypt_byte_length(value)


class RegisterRequest(BaseModel):
    """
    用户注册接口请求体：前端 POST /api/auth/register 时提交的 JSON 字段。
    安全注意：这里刻意【不接收】role（角色）和 status（状态）字段！
    防止恶意用户抓包篡改请求体、自己传一个 {"role": "admin"} 直接注册成管理员（提权漏洞）。
    """

    username: str = Field(..., min_length=2, max_length=50, description="注册账号（2~50 字符）")
    password: str = Field(
        ..., min_length=6, description="注册密码（至少 6 位，UTF-8 编码不超过 72 字节）"
    )
    # 姓名选填：前端没传时，业务层会默认用 username 作为初始显示姓名
    name: str | None = Field(default=None, max_length=50, description="用户姓名（选填）")

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        """去掉账号首尾空格，防止只敲一堆空格也能注册成功。"""
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("账号去掉空格后至少需要 2 个字符")
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return _check_bcrypt_byte_length(value)


class LoginResponse(BaseModel):
    """登录接口成功返回的数据结构：包含 JWT 通行证与脱敏用户信息。"""

    token: str
    user: UserResponse
