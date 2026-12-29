"""已提交 AI 操作与幂等预约的只读回执表（随关联预约保留，用于断线核实与防重复写入）。"""

from hashlib import sha256

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def receipt_key(action_id: str) -> str:
    """将原始确认单 ID 或幂等键转为定长 SHA-256 摘要，避免明文落库泄露内部凭证。"""
    return sha256(action_id.encode("utf-8")).hexdigest()


class AIReceipt(Base):
    """AI 写操作 / 幂等手动预约的原子回执模型（对应表 ai_action_receipts）。"""

    __tablename__ = "ai_action_receipts"
    __table_args__ = (
        # 按用户和会话版本号联合查询回执时走此复合索引
        Index("ix_ai_receipts_user_tv", "user_id", "token_version"),
        {"comment": "AI 操作与幂等预约回执表"},
    )

    # 唯一摘要键：确保同一个确认单或幂等键绝不会产生重复回执与重复写库
    action_key: Mapped[str] = mapped_column(String(64), unique=True, comment="操作/幂等键 SHA-256 摘要")
    # 关联预约 ID；若预约记录被清理则级联删除回执
    reservation_id: Mapped[int] = mapped_column(
        ForeignKey("reservations.id", ondelete="CASCADE"), comment="关联预约记录ID"
    )
    user_id: Mapped[int] = mapped_column(comment="操作用户ID")
    token_version: Mapped[int] = mapped_column(comment="发起操作时的 JWT 会话版本号")
    cancelled: Mapped[bool] = mapped_column(comment="是否为取消操作回执：False-新建，True-取消")


def stage_receipt(db, item, action_id, version, *, cancelled: bool) -> None:
    """
    在同一数据库事务内暂存回执记录（不单独提交）。
    先调用 db.flush() 申请自增预约 ID，再写入回执，保证预约变更与回执同成功、同回滚。
    """
    if action_id is None:
        return
    db.flush()
    db.add(
        AIReceipt(
            action_key=receipt_key(action_id),
            reservation_id=item.id,
            user_id=item.user_id,
            token_version=version,
            cancelled=cancelled,
        )
    )
