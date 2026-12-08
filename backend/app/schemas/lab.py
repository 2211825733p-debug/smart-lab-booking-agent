"""
实验室模块的 Pydantic 数据结构（Schema · 第 15 章）
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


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
