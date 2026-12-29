"""
实验室设备 ORM 数据模型（第 16 章）
对应数据库表：equipments（实验室设备表）
重点概念：
1. ForeignKey("labs.id")：数据库外键约束，保证每台设备必须归属一个真实存在的实验室
2. relationship()：SQLAlchemy 对象关系声明，让代码里可以直接写 equipment.lab.name 取所属实验室名称
   （列表查询时务必配合 joinedload(Equipment.lab) 预加载，避免 N+1 查询性能坑！）
"""

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.lab import Lab


class Equipment(Base):
    """实验室设备表模型（多对一关联 labs 表：一个实验室可有多台设备）。"""

    __tablename__ = "equipments"
    __table_args__ = (
        # 按所属实验室与设备状态筛选时走此复合索引
        Index("ix_equipments_lab_status", "lab_id", "status"),
        {"comment": "实验室设备表"},
    )

    # 外键字段：指向 labs 表的 id 主键
    lab_id: Mapped[int] = mapped_column(ForeignKey("labs.id"), nullable=False, comment="所属实验室ID")
    name: Mapped[str] = mapped_column(String(50), nullable=False, comment="设备名称")
    description: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="设备说明")
    img: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="设备图片路径")
    spec: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="型号规格")
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="设备数量")
    # 设备状态：1-正常可预约，0-维修中不可预约
    status: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, comment="状态：0-维修，1-正常"
    )

    # ORM 关系属性：不是数据库列，用于通过 equipment.lab 拿到关联的 Lab 对象
    lab: Mapped[Lab] = relationship()
