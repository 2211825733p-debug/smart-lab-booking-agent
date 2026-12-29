"""
预约模块的 Pydantic 请求与响应数据结构（第 18–19 章）
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ReservationCreateRequest(BaseModel):
    """
    提交预约请求体（POST /api/reservation）。
    安全注意：这里刻意不接收 user_id 和 status！
    user_id 必须从 JWT 鉴权后的 current_user 获取，status 必须由后端固定初始化为 0（待审核）。
    """

    lab_id: int = Field(..., ge=1, description="实验室 ID")
    equipment_id: int | None = Field(default=None, ge=1, description="设备 ID（不传则预约整间实验室）")
    # 用正则 pattern 严格校验日期与时间格式，防止传入 "2026/12/8" 或 "9:00" 导致字符串比较出错！
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="预约日期，格式 YYYY-MM-DD")
    start_time: str = Field(..., pattern=r"^\d{2}:\d{2}$", description="开始时间，格式 HH:MM")
    end_time: str = Field(..., pattern=r"^\d{2}:\d{2}$", description="结束时间，格式 HH:MM")
    remark: str | None = Field(default=None, max_length=255, description="预约用途/备注（选填）")

    @field_validator("date")
    @classmethod
    def validate_real_date(cls, value: str) -> str:
        """校验是否为日历上真实存在的日期（例如拦截 2026-02-30 这种非法日期）。"""
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("预约日期不是有效的日历日期") from exc
        return value

    @field_validator("start_time", "end_time")
    @classmethod
    def validate_real_time(cls, value: str) -> str:
        """校验是否为真实有效的 24 小时制时刻（00:00 ~ 23:59）。"""
        try:
            datetime.strptime(value, "%H:%M")
        except ValueError as exc:
            raise ValueError("时间格式无效，应为 00:00 到 23:59 之间的 HH:MM") from exc
        return value


class AvailabilityQuery(BaseModel):
    lab_id: int = Field(ge=1)
    equipment_id: int | None = Field(default=None, ge=1)
    date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    start_time: str | None = Field(default=None, pattern=r"^[0-9]{2}:[0-9]{2}$")
    end_time: str | None = Field(default=None, pattern=r"^[0-9]{2}:[0-9]{2}$")

    @model_validator(mode="after")
    def check_interval(self):
        ReservationCreateRequest.validate_real_date(self.date)
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError("请同时提供开始时间和结束时间")
        if self.start_time is not None:
            ReservationCreateRequest.validate_real_time(self.start_time)
            ReservationCreateRequest.validate_real_time(self.end_time)
            if self.start_time >= self.end_time:
                raise ValueError("结束时间必须晚于开始时间")
        return self


class ReservationAuditRequest(BaseModel):
    """
    管理员审核预约请求体（PUT /api/reservation/{id}/audit · 第 19 章）。
    使用 Literal[1, 2] 在入参层就彻底拦截非法的目标状态（如 0、3、99），返回 422。
    """

    status: Literal[1, 2] = Field(..., description="审核结果：1-已通过，2-已拒绝")
    audit_remark: str | None = Field(
        default=None, max_length=255, description="审核备注/拒绝原因（选填）"
    )


class ReservationResponse(BaseModel):
    """对外返回的预约记录结构（含关联补全的中文名称与预约类型）。"""

    id: int
    user_id: int
    user_name: str | None = None
    lab_id: int
    lab_name: str | None = None
    equipment_id: int | None = None
    equipment_name: str | None = None
    # 预约类型："设备" | "实验室"
    type: str = "实验室"
    date: str
    start_time: str
    end_time: str
    remark: str | None = None
    audit_remark: str | None = None
    # 0-待审核，1-已通过，2-已拒绝，3-已取消
    status: int
    create_time: datetime | None = None

    model_config = ConfigDict(from_attributes=True)
