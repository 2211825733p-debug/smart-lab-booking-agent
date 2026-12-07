"""
用户模块的 Pydantic 数据结构（Schema）
第 11–12 章升级：
- 新增 UserProfileUpdateRequest（修改当前登录用户个人资料：严格白名单仅放行 name/email/phone/avatar）
- 新增 PasswordUpdateRequest（修改当前登录用户密码：含 UTF-8 72 字节 bcrypt 上限校验）
"""

from pydantic import BaseModel, ConfigDict, Field, field_validator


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

    # 允许直接从 SQLAlchemy ORM 对象（点号属性）转换生成 Pydantic 模型
    model_config = ConfigDict(from_attributes=True)


class UserProfileUpdateRequest(BaseModel):
    """
    用户自己修改个人资料的请求体（PUT /api/user/me）。
    安全设计：只声明允许用户自己修改的 4 个字段（name/email/phone/avatar），
    刻意不声明 username、role、status——即使抓包多传 {"role": "admin"} 也会被 Pydantic 自动忽略！
    """

    # 所有字段均设为可选（默认 None），配合 exclude_unset=True 实现“只更新前端提交了的字段（部分更新）”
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
    def check_bcrypt_bytes(cls, value: str) -> str:
        """与登录/注册保持同一安全标准：按 UTF-8 字节长度限制 <= 72 字节。"""
        if len(value.encode("utf-8")) > 72:
            raise ValueError("密码过长，UTF-8 编码不能超过 72 字节（纯中文最多约 24 字）")
        return value
