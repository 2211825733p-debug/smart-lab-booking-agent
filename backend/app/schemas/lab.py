"""
实验室模块的 Pydantic 数据结构（Schema · 第 15 章）
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _validate_hhmm(value: str | None) -> str | None:
    """校验时间字段严格为 24 小时制 HH:MM（如 08:30），防止存入 '8:00' 破坏字符串字典序比较。"""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) != 5 or cleaned[2] != ":":
        raise ValueError("时间格式必须为 HH:MM（例如 08:00）")
    try:
        datetime.strptime(cleaned, "%H:%M")
    except ValueError as exc:
        raise ValueError("时间格式无效，应为 00:00 到 23:59 之间的 HH:MM") from exc
    return cleaned


class LabResponse(BaseModel):
    """对外返回的实验室信息结构。"""

    id: int
    name: str
    description: str | None = None
    location: str | None = None
    capacity: int
    open_time: str | None = None
    close_time: str | None = None
    img: str | None = None
    status: int

    model_config = ConfigDict(from_attributes=True)


class LabCreateRequest(BaseModel):
    """管理员新增实验室请求体。"""

    name: str = Field(..., min_length=1, max_length=50, description="实验室名称")
    description: str | None = Field(default=None, max_length=500, description="实验室简介")
    location: str | None = Field(default=None, max_length=100, description="位置")
    capacity: int = Field(default=30, ge=0, le=1000, description="容纳人数")
    open_time: str | None = Field(default="08:00", max_length=20, description="开放开始时间 HH:MM")
    close_time: str | None = Field(default="21:00", max_length=20, description="开放结束时间 HH:MM")
    img: str | None = Field(default=None, max_length=255, description="封面图路径")
    status: Literal[0, 1] = Field(default=1, description="状态：1-开放，0-关闭")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("实验室名称不能为空")
        return cleaned

    @field_validator("open_time", "close_time")
    @classmethod
    def validate_times(cls, value: str | None) -> str | None:
        return _validate_hhmm(value)


class LabUpdateRequest(BaseModel):
    """管理员更新实验室请求体（所有字段可选，支持部分更新）。"""

    name: str | None = Field(default=None, min_length=1, max_length=50, description="实验室名称")
    description: str | None = Field(default=None, max_length=500, description="实验室简介")
    location: str | None = Field(default=None, max_length=100, description="位置")
    capacity: int | None = Field(default=None, ge=0, le=1000, description="容纳人数")
    open_time: str | None = Field(default=None, max_length=20, description="开放开始时间 HH:MM")
    close_time: str | None = Field(default=None, max_length=20, description="开放结束时间 HH:MM")
    img: str | None = Field(default=None, max_length=255, description="封面图路径")
    status: Literal[0, 1] | None = Field(default=None, description="状态：1-开放，0-关闭")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is not None:
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("实验室名称不能为空")
            return cleaned
        return value

    @field_validator("open_time", "close_time")
    @classmethod
    def validate_times(cls, value: str | None) -> str | None:
        return _validate_hhmm(value)
