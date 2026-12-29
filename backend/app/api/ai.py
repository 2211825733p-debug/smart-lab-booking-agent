"""
AI 智能助手 API 路由模块（生产级并发与安全加固完全体！）
接口前缀：/api/ai

接口清单：
1. `POST /api/ai/chat`                     ：LangGraph Agent 同步对话（兼容 Swagger 联调）
2. `POST /api/ai/chat/stream`              ：LangGraph Agent SSE 流式对话（过程可见 + 无阻塞验权 + 工具短连接）
3. `POST /api/ai/actions/{action_id}/confirm` ：服务端二次确认执行接口（一次性 Nonce + 重新 JWT 鉴权）
4. `POST /api/ai/actions/{action_id}/reject`  ：取消/销毁待确认草案

🔥 相比第 25 章初版再进一步加固（修复审计发现 #1、#4、#7）：
- `/chat/stream` 不再在整条 SSE 长连接期间一直霸占 1 条 MySQL 连接，也不在事件循环里同步调 `db.get`：
  1) 生成器开头在线程池核对账号状态和会话版本；
  2) 随后每次工具调用自己独立短借/快还 `SessionLocal()`，高并发下绝不耗尽数据库连接池！
- 写操作彻底收口到 `/actions/{action_id}/confirm`，大模型无法绕过用户显式点击直接改库！
"""

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import Response
from app.database import SessionLocal, get_db
from app.dependencies.auth import get_current_admin_for_role_read, get_current_user
from app.models.ai_receipt import AIReceipt, receipt_key
from app.models.user import User
from app.schemas.ai import ChatRequest
from app.services import action_confirm_service, agent_service, auth_limits, llm_limits

router = APIRouter(prefix="/ai", tags=["AI 智能助手"])


def _sse_frame(payload: dict) -> str:
    """将事件字典编码为标准 SSE 数据帧：以 `data: ` 开头，以双换行 `\\n\\n` 结束。"""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _is_session_active(user_id: int, token_version: int) -> bool:
    """在独立数据库会话中核对账号状态和会话版本。"""
    with SessionLocal() as db:
        user = db.get(User, user_id)
        return user is not None and user.status == 1 and user.token_version == token_version


def _admit(user_id: int, client_ip: str | None = None) -> str:
    """统一执行 IP 限流、用户分钟/日额度检查，并申请单用户并发槽位。"""
    try:
        llm_limits.check_ip(client_ip)
        llm_limits.check(user_id, chat=True)
        return llm_limits.acquire_stream_slot(user_id)
    except BusinessException as exc:
        raise HTTPException(status_code=exc.code, detail=exc.message) from None


@router.post("/chat", summary="LangGraph 智能预约 Agent 同步对话（需登录）")
def ai_chat(
    request: Request,
    data: ChatRequest,
    current_user: User = Depends(get_current_user),
):
    """同步调用 LangGraph Agent，所有工具各自独立短借数据库会话，结束必释放并发槽位。"""
    ip = auth_limits.get_client_source(request)
    slot = _admit(current_user.id, ip)
    try:
        result = agent_service.run_agent(current_user, data)
    except BusinessException as exc:
        if exc.code in (413, 429, 503):
            raise HTTPException(status_code=exc.code, detail=exc.message) from None
        raise
    finally:
        llm_limits.release_stream_slot(current_user.id, slot)
    return Response.success(data=result)


@router.post("/chat/stream", summary="LangGraph 智能预约 Agent 流式对话 SSE（过程可见，需登录）")
async def ai_chat_stream(
    request: Request,
    data: ChatRequest,
    current_user: User = Depends(get_current_user),
):
    """
    SSE 流式对话接口（text/event-stream）：
    边执行 LangGraph 工具链边实时推送 status / tool_start / tool_end / action_confirm / token / done / error 事件。
    客户端断开连接或异常中断时，finally 中保证释放并发槽位。
    """
    user_id = current_user.id
    token_version = current_user.token_version
    ip = auth_limits.get_client_source(request)
    slot = await asyncio.to_thread(_admit, user_id, ip)

    async def event_gen():
        try:
            # 放入线程池执行同步 DB 核对，绝不阻塞 FastAPI 事件循环！
            active = await asyncio.to_thread(_is_session_active, user_id, token_version)
            if not active:
                yield _sse_frame(
                    {"type": "error", "message": "当前登录会话已失效，请重新登录"}
                )
                return

            async for event in agent_service.stream_agent(user_id, data, token_version=token_version):
                yield _sse_frame(event)
        finally:
            await asyncio.to_thread(llm_limits.release_stream_slot, user_id, slot)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream; charset=utf-8",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/quota", summary="查看当前登录用户本人的今日 AI 调用配额")
def ai_quota(current_user: User = Depends(get_current_user)):
    """任意已登录用户仅可查看自己的剩余调用额度与当前运行模式，不返回全站预算。"""
    return Response.success(data=llm_limits.user_quota(current_user.id))


@router.get("/usage", summary="查看全站今日 AI 用量与估算预算（仅管理员）")
def ai_usage(current_admin: User = Depends(get_current_admin_for_role_read)):
    """仅管理员可查看全站请求量、成功率、平均耗时、工具调用数、限流数与估算费用。"""
    return Response.success(data=llm_limits.summary())


@router.get("/actions/{action_id}/receipt", summary="查询当前会话已提交的预约操作回执")
def action_receipt(
    action_id: str = Path(..., min_length=8, max_length=128),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    receipt = db.query(AIReceipt).filter_by(
        action_key=receipt_key(action_id), user_id=current_user.id,
        token_version=current_user.token_version,
    ).first()
    if not receipt:
        # Absence is inconclusive while a commit is in progress.
        return Response.success(data={"confirmed": False})
    verb = "已取消" if receipt.cancelled else "已提交"
    return Response.success(data={"confirmed": True, "reservation_id": receipt.reservation_id,
                                  "message": f"已核实，预约 #{receipt.reservation_id} {verb}。"})


@router.post("/actions/{action_id}/confirm", summary="确认执行 AI 生成的预约/取消草案（一次性 Nonce）")
def confirm_ai_action(
    action_id: str = Path(..., min_length=8, max_length=128, description="服务端下发的一次性确认单 ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """服务端二次确认闸门：重新 JWT 鉴权、核对归属人、原子消费一次性 Nonce 后真正落库。"""
    result = action_confirm_service.confirm_pending_action(db, current_user, action_id)
    return Response.success(data=result, message=result["message"])


@router.post("/actions/{action_id}/reject", summary="取消 AI 生成的待确认草案")
def reject_ai_action(
    action_id: str = Path(..., min_length=8, max_length=128, description="服务端下发的一次性确认单 ID"),
    current_user: User = Depends(get_current_user),
):
    """用户放弃该草案，服务端立即销毁对应 Nonce。"""
    action_confirm_service.reject_pending_action(current_user, action_id)
    return Response.success(message="已取消该操作草案")
