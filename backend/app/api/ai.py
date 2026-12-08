"""
AI 智能助手 API 路由模块（第 20–25 章）
接口前缀：/api/ai

接口清单：
1. `POST /api/ai/chat`        ：同步整段返回版（保留，方便 Swagger 一键联调与兼容）
2. `POST /api/ai/chat/stream` ：第 25 章核心 **SSE 流式输出 + 过程可见**版！

🔥 面试必考避坑（FastAPI 0.106 ~ 0.117 依赖生命周期陷阱，本项目 FastAPI=0.115.13）：
- `StreamingResponse` 在路由函数 return 的那一刻，路由参数里的 `Depends(get_db)` 就会立刻执行
  `finally: db.close()` 关闭数据库连接——此时异步生成器 `event_gen()` 甚至还没开始跑！
- 因此 `/chat/stream` **绝不能把 `Depends(get_db)` 或鉴权得到的 ORM `current_user` 直接带进生成器**！
- 正确做法：在生成器外部只保存纯标量 `user_id = current_user.id`，在 `event_gen()` 内部使用
  `with SessionLocal() as db:` 独立开关数据库会话，并重新查库核对用户未被禁用，流结束或客户端断开时自动释放连接！
"""

import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import SessionLocal, get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.ai import ChatRequest
from app.services import agent_service

router = APIRouter(prefix="/ai", tags=["AI 智能助手"])


def _sse_frame(payload: dict) -> str:
    """将事件字典编码为标准 SSE 数据帧：以 `data: ` 开头，以双换行 `\\n\\n` 结束。"""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/chat", summary="LangGraph 智能预约 Agent 同步对话（需登录）")
def ai_chat(
    data: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    接收多轮对话历史 messages，运行 LangGraph 状态图并在整段生成完成后一次性返回 JSON。
    保持普通 `def` 同步路由，由 FastAPI 线程池并发执行，避免阻塞事件循环。
    """
    result = agent_service.run_agent(db, current_user, data)
    return Response.success(data=result)


@router.post("/chat/stream", summary="LangGraph 智能预约 Agent 流式对话 SSE（过程可见，需登录）")
async def ai_chat_stream(
    data: ChatRequest,
    current_user: User = Depends(get_current_user),
):
    """
    SSE 流式对话接口（text/event-stream）：
    边执行 LangGraph 工具链边实时向前端推送 status / tool_start / tool_end / token / done / error 事件。
    """
    # ⚠️ 只提取标量 user_id，绝不把 Depends(get_current_user) 的 detached ORM 对象带入流式生成器！
    user_id = current_user.id

    async def event_gen():
        # 生成器真正开始产出数据时才开启独立数据库会话；流正常结束、报错或前端点击「停止生成」均会可靠关闭！
        with SessionLocal() as db:
            stream_user = db.get(User, user_id)
            # 再次核对账号状态，防止鉴权与流式执行之间账号被删除或禁用
            if stream_user is None or stream_user.status != 1:
                yield _sse_frame(
                    {"type": "error", "message": "当前账号不存在或已被禁用，请重新登录"}
                )
                return

            async for event in agent_service.stream_agent(db, stream_user, data):
                yield _sse_frame(event)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream; charset=utf-8",
        headers={
            # 禁用浏览器、Vite 代理及线上 Nginx 缓存/缓冲，确保每个 token 毫秒级直达前端！
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
