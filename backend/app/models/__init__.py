"""ORM 数据模型包：集中导出全部 5 张表模型，确保 Base.metadata.create_all 在任意入口都能建齐表结构。"""

from app.models.ai_receipt import AIReceipt  # noqa: F401
from app.models.equipment import Equipment  # noqa: F401
from app.models.lab import Lab  # noqa: F401
from app.models.reservation import Reservation  # noqa: F401
from app.models.user import User  # noqa: F401

__all__ = ["User", "Lab", "Equipment", "Reservation", "AIReceipt"]
