"""
预约信息 ORM 数据模型（第 18 章）
对应数据库表：reservations（实验室/设备预约记录表）
核心设计：
- 用同一张表统一承载「整间实验室预约（equipment_id 为 NULL）」和「单台设备预约（equipment_id 为具体设备ID）」，
  这样查询、取消、审核、过期扫描全都能共用一套表结构和状态机！
"""

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.user import User


class Reservation(Base):
    """实验室/设备预约表模型。"""

    __tablename__ = "reservations"
    __table_args__ = (
        # 冲突检测与可用时段查询核心复合索引
        Index("ix_reservations_lab_date_status", "lab_id", "date", "status"),
        # 设备余量统计复合索引
        Index("ix_reservations_eq_date_status", "equipment_id", "date", "status"),
        # 本人预约与状态筛选复合索引
        Index("ix_reservations_user_status", "user_id", "status"),
        # 60 秒后台过期未审核扫描复合索引
        Index("ix_reservations_status_date_end", "status", "date", "end_time"),
        {"comment": "预约信息表"},
    )

    # 外键：预约发起人（来自 JWT 鉴权，绝不由前端传入）
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, comment="预约人ID")
    # 外键：预约所属实验室
    lab_id: Mapped[int] = mapped_column(ForeignKey("labs.id"), nullable=False, comment="实验室ID")
    # 外键（可空）：NULL 表示预约整间实验室；非空表示预约该实验室下的指定设备
    equipment_id: Mapped[int | None] = mapped_column(
        ForeignKey("equipments.id"), nullable=True, comment="设备ID（为空表示预约整间实验室）"
    )
    # 预约日期，格式 YYYY-MM-DD（如 "2026-12-10"），字符串定长格式可直接按字典序比较先后
    date: Mapped[str] = mapped_column(String(20), nullable=False, comment="预约日期 YYYY-MM-DD")
    # 预约起止时间，格式 HH:MM（如 "09:00" / "11:00"），半开区间 [start_time, end_time)
    start_time: Mapped[str] = mapped_column(String(20), nullable=False, comment="开始时间 HH:MM")
    end_time: Mapped[str] = mapped_column(String(20), nullable=False, comment="结束时间 HH:MM")
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="预约备注/用途")
    # 管理员审核备注（选填，拒绝预约时用于说明真实原因，供用户与 AI 助手如实查询）
    audit_remark: Mapped[str | None] = mapped_column(
        String(255), nullable=True, comment="管理员审核备注/拒绝原因"
    )
    # 预约状态机：0-待审核（占位），1-已通过（占位），2-已拒绝（释放），3-已取消（释放）
    status: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="预约状态：0-待审核，1-已通过，2-已拒绝，3-已取消",
    )

    # ORM 关联属性：列表查询时配合 joinedload 一次性带出预约人、实验室、设备名称
    user: Mapped[User] = relationship()
    lab: Mapped[Lab] = relationship()
    equipment: Mapped[Equipment | None] = relationship()
