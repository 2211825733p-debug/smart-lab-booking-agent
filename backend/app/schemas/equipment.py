"""
实验室设备模块的 Pydantic 数据结构（Schema · 第 16 章）
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EquipmentResponse(BaseModel):
    """
    对外返回的设备信息结构。
    说明：lab_name 不是 equipments 数据库表里的列，而是查询时通过 joinedload 关联 Lab 表补全的“所属实验室名称”，
    方便前端表格直接显示名称而不需要显示枯燥的 lab_id 数字！
    """

    id: int
    lab_id: int
    lab_name: str | None = None
    name: str
    description: str | None = None
    img: str | None = None
    spec: str | None = None
    quantity: int
    status: int

    model_config = ConfigDict(from_attributes=True)


class EquipmentCreateRequest(BaseModel):
    """管理员新增设备请求体。"""

    lab_id: int = Field(..., ge=1, description="所属实验室 ID")
    name: str = Field(..., min_length=1, max_length=50, description="设备名称")
    description: str | None = Field(default=None, max_length=500, description="设备说明")
    img: str | None = Field(default=None, max_length=255, description="设备图片")
    spec: str | None = Field(default=None, max_length=100, description="型号规格")
    quantity: int = Field(default=1, ge=1, le=1000, description="设备数量")
    status: Literal[0, 1] = Field(default=1, description="状态：1-正常，0-维修")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("设备名称不能为空")
        return cleaned


class EquipmentUpdateRequest(BaseModel):
    """管理员编辑设备请求体（所有字段可选，支持部分更新）。"""

    lab_id: int | None = Field(default=None, ge=1, description="所属实验室 ID")
    name: str | None = Field(default=None, min_length=1, max_length=50, description="设备名称")
    description: str | None = Field(default=None, max_length=500, description="设备说明")
    img: str | None = Field(default=None, max_length=255, description="设备图片")
    spec: str | None = Field(default=None, max_length=100, description="型号规格")
    quantity: int | None = Field(default=None, ge=1, le=1000, description="设备数量")
    status: Literal[0, 1] | None = Field(default=None, description="状态：1-正常，0-维修")

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is not None:
            cleaned = value.strip()
            if not cleaned:
                raise ValueError("设备名称不能为空")
            return cleaned
        return value
