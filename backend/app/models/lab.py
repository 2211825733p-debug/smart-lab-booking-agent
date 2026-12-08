"""
实验室 ORM 数据模型（第 15 章）
对应数据库表：labs（实验室信息表）
继承自 app.database.Base，自动拥有 id、create_time、update_time 三个公共字段
"""

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Lab(Base):
    """实验室信息表模型。"""

    __tablename__ = "labs"
    __table_args__ = {"comment": "实验室信息表"}

    # 实验室名称设为唯一约束，防止录入两个重名实验室
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, comment="实验室名称")
    description: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="实验室简介")
    location: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="所在位置")
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=30, comment="容纳人数")
    # 开放起止时间统一用 "HH:MM" 字符串（如 "08:00" / "21:00"），第 18 章预约校验时可直接按字典序比较大小
    open_time: Mapped[str | None] = mapped_column(String(20), nullable=True, comment="开放开始时间")
    close_time: Mapped[str | None] = mapped_column(String(20), nullable=True, comment="开放结束时间")
    img: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="封面图片路径")
    # 实验室状态：1-开放可预约，0-关闭维护中
    status: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, comment="状态：0-关闭，1-开放"
    )
