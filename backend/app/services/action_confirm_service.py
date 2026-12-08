"""
Agent 写操作服务端二次确认闸门（Action Confirmation Service · 修复审计发现 #1！）

🔥 为什么不能只靠 System Prompt 让大模型“等用户说确认再落库”？
- Prompt 只是软约束：如果遇到间接提示词注入、大模型幻觉误判，或客户端篡改历史消息伪造“用户已确认”，
  直接能写数据库的工具就会在未经真实审批的情况下写入或取消数据！
- 生产级硬约束（两阶段提交 + 一次性 Nonce）：
  1. 【阶段 1 · AI 生成待确认草案】：Agent 的写工具（`prepare_lab_reservation` / `prepare_cancel_reservation`）
     只校验参数并在服务端保存一条绑定 `user_id`、带 5 分钟有效期与高强度随机 `action_id` 的待确认单，
     **物理上绝不直接写 `reservations` 表！**
  2. 【阶段 2 · 用户显式调鉴权接口执行】：前端渲染交互式确认卡片，用户点击「确认执行」后直接请求
     `POST /api/ai/actions/{action_id}/confirm`；服务端重新 JWT 鉴权、核对归属人、原子消费一次性 Nonce
     （防重复提交/重放攻击），最后才调用 `reservation_service` 真正落库！
"""

from dataclasses import dataclass
import secrets
import threading
import time
from typing import Any

from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.models.user import User
from app.schemas.reservation import ReservationCreateRequest
from app.services import reservation_service

# 待确认草案有效期：5 分钟（超时自动失效，防止陈旧确认卡片被误点）
ACTION_TTL_SECONDS = 300


@dataclass
class PendingAction:
    """服务端暂存的一条待确认写操作草案。"""

    action_id: str
    user_id: int
    action_type: str  # "create_reservation" | "cancel_reservation"
    payload: dict[str, Any]
    summary: dict[str, Any]
    expires_at: float


# 进程内线程安全暂存表（单机部署适用；多实例分布式部署可无缝替换为 Redis + SETEX/GETDEL）
_store_lock = threading.Lock()
_pending_actions: dict[str, PendingAction] = {}


def _purge_expired_locked(now: float) -> None:
    """清理已过期的待确认草案（必须在持有 _store_lock 时调用）。"""
    expired_ids = [aid for aid, item in _pending_actions.items() if item.expires_at <= now]
    for aid in expired_ids:
        _pending_actions.pop(aid, None)


def create_pending_action(
    user_id: int,
    action_type: str,
    payload: dict[str, Any],
    summary: dict[str, Any],
) -> dict[str, Any]:
    """创建并保存一条绑定当前用户、带一次性 Nonce 的服务端待确认草案。"""
    now = time.time()
    action_id = secrets.token_urlsafe(24)
    record = PendingAction(
        action_id=action_id,
        user_id=user_id,
        action_type=action_type,
        payload=payload,
        summary=summary,
        expires_at=now + ACTION_TTL_SECONDS,
    )
    with _store_lock:
        _purge_expired_locked(now)
        _pending_actions[action_id] = record

    return {
        "action_id": action_id,
        "action_type": action_type,
        "summary": summary,
        "expires_in": ACTION_TTL_SECONDS,
    }


def confirm_pending_action(
    db: Session,
    current_user: User,
    action_id: str,
) -> dict[str, Any]:
    """
    用户显式点击确认后，由服务端重新鉴权、核对归属、原子消费一次性 Nonce 并真正执行数据库写入。
    """
    now = time.time()
    with _store_lock:
        _purge_expired_locked(now)
        record = _pending_actions.get(action_id)
        if not record:
            raise BusinessException(
                message="该确认单不存在、已处理或已过期，请让 AI 重新生成",
                code=404,
            )
        # 严格校验归属人（先验权再消费，防止他人探测并消耗本人确认单）
        if record.user_id != current_user.id:
            raise BusinessException(message="无权确认他人的待执行操作", code=403)
        if record.expires_at <= now:
            _pending_actions.pop(action_id, None)
            raise BusinessException(message="该确认单已过期，请让 AI 重新生成", code=400)

        # 原子弹出消费一次性 Nonce：即使连点两次确认按钮，第二次也会立刻返回 404，杜绝重复写库！
        _pending_actions.pop(action_id, None)

    if record.action_type == "create_reservation":
        req = ReservationCreateRequest(**record.payload)
        created = reservation_service.create_reservation(db, current_user, req)
        return {
            "action_type": "create_reservation",
            "message": f"预约已正式提交（编号 #{created.id}），当前状态为「待审核」，请等待管理员审核",
            "reservation": created.model_dump(mode="json"),
        }

    if record.action_type == "cancel_reservation":
        reservation_id = int(record.payload["reservation_id"])
        cancelled = reservation_service.cancel_reservation(db, current_user, reservation_id)
        return {
            "action_type": "cancel_reservation",
            "message": f"预约（编号 #{cancelled.id}）已成功取消，该时段已释放",
            "reservation": cancelled.model_dump(mode="json"),
        }

    raise BusinessException(message=f"未知的操作类型：{record.action_type}", code=400)


def reject_pending_action(current_user: User, action_id: str) -> None:
    """用户点击「取消」放弃该待确认草案，服务端校验归属后立即销毁 Nonce。"""
    now = time.time()
    with _store_lock:
        _purge_expired_locked(now)
        record = _pending_actions.get(action_id)
        if not record:
            return
        if record.user_id != current_user.id:
            raise BusinessException(message="无权操作他人的待确认草案", code=403)
        _pending_actions.pop(action_id, None)
