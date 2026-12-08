"""
首页数据看板聚合统计 Schema（第 26 章）
"""

from pydantic import BaseModel, Field

from app.schemas.reservation import ReservationResponse


class DashboardStatsResponse(BaseModel):
    """
    首页聚合统计响应（GET /api/dashboard/stats）：
    - 一次请求返回全部统计卡片数字与最近 5 条预约动态，避免前端串行发多个 list 请求拖慢首屏！
    - 管理员视角统计全站预约与用户总数；学生视角仅统计本人预约且不返回 user_count（保护数据边界）。
    """

    role: str = Field(..., description="当前登录角色：admin 或 student")
    open_lab_count: int = Field(..., description="当前处于开放中状态的实验室数量")
    total_lab_count: int = Field(..., description="实验室总数")
    normal_equipment_count: int = Field(..., description="当前正常可用设备数量")
    total_equipment_count: int = Field(..., description="设备总数")
    pending_reservation_count: int = Field(..., description="待审核预约数（管理员看全站 / 学生看本人）")
    approved_reservation_count: int = Field(..., description="已通过预约数（管理员看全站 / 学生看本人）")
    total_reservation_count: int = Field(..., description="预约总数（管理员看全站 / 学生看本人）")
    user_count: int | None = Field(default=None, description="全站用户总数（仅管理员可见）")
    ai_configured: bool = Field(..., description="后端是否已配置 LLM_API_KEY")
    recent_reservations: list[ReservationResponse] = Field(
        default_factory=list, description="最近 5 条预约动态（管理员看全站 / 学生看本人）"
    )
