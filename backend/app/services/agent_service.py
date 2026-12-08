"""
LangGraph 智能预约 Agent 编排服务（Agent Service · 第 24 章核心！）

大白话看懂 LangGraph 状态图（StateGraph）的运转结构：
    START ──▶ [agent 节点：调用绑定了 7 个工具的 ChatOpenAI]
                    │
                    ├── (tools_condition 判断：大模型返回了 tool_calls？)
                    │        │ 是
                    │        ▼
                    │   [tools 节点：ToolNode 自动并行/依次执行对应 Python 工具]
                    │        │
                    │        └──▶ 带着 ToolMessage 结果回到 [agent 节点] 继续推理！
                    │
                    └── (无 tool_calls：大模型已整理好最终中文回答) ──▶ END

🔥 相比第 23 章手写 for 循环的 3 大架构跃迁：
1. 标准化状态机（MessagesState + ToolNode + tools_condition）：告别手写 JSON Schema 和手动拼装 tool_calls 字典；
2. 完整预约读写闭环：查日期 → 查规章(RAG) → 查开放实验室/设备 → 复述要素请用户二次确认 → 自动落库预约 / 取消预约；
3. 为第 25 章 SSE 流式输出做好准备：`build_agent` 开启 `streaming=True`，下一章只需加 `astream_events(version="v2")` 即可秒变过程可见的打字机流式 Agent！
"""

import asyncio
from collections.abc import AsyncIterator
import logging
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.errors import GraphRecursionError
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    RateLimitError,
)
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.config import settings
from app.models.user import User
from app.schemas.ai import ChatRequest, ChatResponse
from app.services import agent_tools

logger = logging.getLogger("uvicorn.error")

# 上下文滑动窗口：最多向 Agent 注入最近 20 条历史对话
MAX_HISTORY_MESSAGES = 20

# 图最大步数上限（agent 节点和 tools 节点每运行一次各算 1 步，12 步足够完成 5 轮工具调用并防止无限空转）
GRAPH_RECURSION_LIMIT = 12

# 工具英文名 -> 中文展示标签（供前端展示调用过程，下一章 SSE 也会复用这份映射！）
TOOL_LABELS: dict[str, str] = {
    "get_today": "获取当前日期",
    "search_lab_docs": "检索实验室知识库",
    "list_open_labs": "查询开放实验室",
    "list_lab_equipments": "查询实验室设备",
    "list_my_reservations": "查询我的预约",
    "create_lab_reservation": "提交预约申请",
    "cancel_my_reservation": "取消预约申请",
}

SYSTEM_PROMPT = """你是「智能实验室预约系统」的专属智能预约 Agent，回答风格简洁、准确、友好，善用清晰的 Markdown 排版。

## 你拥有的工具能力
1. `get_today`：获取服务器当前真实日期、星期几与时刻；
2. `search_lab_docs`：检索本校实验室规章制度、安全规范、文档开放时间说明与设备使用规则；
3. `list_open_labs` / `list_lab_equipments`：实时查询 MySQL 中开放中的实验室和设备清单；
4. `list_my_reservations`：查询当前登录用户本人的预约记录；
5. `create_lab_reservation`：在用户明确确认后，为当前用户提交正式预约单；
6. `cancel_my_reservation`：在用户明确确认后，取消当前用户的某条「待审核」预约。

## 必须严格遵守的 5 条铁律
1. **相对日期自动换算**：当用户提到「今天」「明天」「后天」「这周末」等相对时间时，**必须先调用 `get_today` 拿到真实日期再自行换算**，绝不要反问“请问今天是几号”！
2. **禁止编造 ID 与数据**：查询实验室/设备/预约记录必须调工具获取真实数据；若提交预约缺少 `lab_id` 或 `equipment_id`，必须先调 `list_open_labs` / `list_lab_equipments` 查清真实 ID，绝不瞎猜！
3. **写操作二次确认机制（极其重要！）**：
   - 在调用 `create_lab_reservation` 之前，必须先向用户清晰复述全部预约要素（**实验室名称与 ID、设备名称与 ID（若有）、具体日期 YYYY-MM-DD、开始~结束时间、用途备注**），并询问「请确认是否提交以上预约？」；
   - 在用户明确回复「确认」「好的，提交吧」「确认预约」等肯定指令之前，**绝对不要调用 `create_lab_reservation`**；
   - 同理，调用 `cancel_my_reservation` 之前，也必须先列出待取消的预约编号与时段并得到用户明确确认！
4. **状态如实告知**：预约提交成功后状态为「待审核」，必须提醒用户等待管理员审核通过后方可使用；若工具返回冲突或校验失败原因，请原样用友好中文告知用户并建议更换时段。
5. **规章问题查知识库**：凡涉及安全规范、能否带零食、开放时间说明、取消规则等问题，优先调用 `search_lab_docs`。"""


def _ensure_api_key() -> str:
    """在构图前先校验 LLM_API_KEY，避免未配置时进入 LangChain 抛晦涩异常。"""
    api_key = (settings.LLM_API_KEY or "").strip()
    if not api_key or api_key.startswith("请替换"):
        raise BusinessException(
            message="尚未配置大模型 API Key，请先在 backend/.env 中填写 LLM_API_KEY 后重试",
            code=400,
        )
    return api_key


def _extract_text(content: Any) -> str:
    """
    安全提取 LangChain AIMessage.content 中的纯文本。
    修复原版对 list 类型 content 直接调 .strip() 导致 AttributeError 的隐患！
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text")
                if text:
                    parts.append(str(text))
            elif isinstance(part, str):
                parts.append(part)
        return "".join(parts).strip()
    return str(content).strip()


def _build_history(data: ChatRequest) -> list:
    """将前端传来的多轮 user/assistant 消息清洗、截断（最近 20 条）并转为 LangChain 消息对象。"""
    cleaned = [
        (msg.role, msg.content.strip())
        for msg in (data.messages or [])
        if msg.role in ("user", "assistant") and msg.content.strip()
    ]
    if not cleaned:
        raise BusinessException(message="请输入您要对话的内容", code=400)
    if cleaned[-1][0] != "user":
        raise BusinessException(message="对话列表最后一条消息必须来自用户提问", code=400)

    windowed = cleaned[-MAX_HISTORY_MESSAGES:]
    history: list = []
    for role, text in windowed:
        if role == "user":
            history.append(HumanMessage(content=text))
        else:
            history.append(AIMessage(content=text))
    return history


def create_chat_model() -> ChatOpenAI:
    """创建配置好超时与流式开关的 LangChain ChatOpenAI 客户端（独立函数方便单元测试 Mock）。"""
    api_key = _ensure_api_key()
    return ChatOpenAI(
        api_key=api_key,
        base_url=(settings.LLM_BASE_URL or "").strip() or None,
        model=settings.LLM_MODEL,
        temperature=0,  # Agent 决策与工具参数提取需要高度确定性，温度设为 0
        timeout=settings.LLM_TIMEOUT,
        streaming=True,  # 提前开启流式支持，为第 25 章 SSE astream_events 无缝衔接
    )


def _tool_output_preview(output: Any, limit: int = 160) -> str:
    """
    将工具执行结果收成短预览字符串推给前端“过程可见”折叠区，
    避免把几千字节的完整 JSON 刷屏展示给用户（完整结果仍保留在 LangGraph 状态里给大模型推理）。
    """
    if isinstance(output, ToolMessage):
        output = output.content
    text = output if isinstance(output, str) else str(output)
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _chunk_text(chunk: Any) -> str:
    """从 LangChain AIMessageChunk 中提取本次增量吐出的纯文本片段（保留前导空格/换行，绝不 strip！）。"""
    if chunk is None:
        return ""
    content = getattr(chunk, "content", None)
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text")
                if text:
                    parts.append(str(text))
            elif isinstance(part, str):
                parts.append(part)
        return "".join(parts)
    return str(content)


def build_agent(db: Session, current_user: User, llm: Any | None = None, *, use_async: bool = False):
    """
    编译并返回当前请求专属的 LangGraph ReAct 状态图：
    START -> agent -> (有 tool_calls ? tools -> agent : END)

    参数 use_async:
    - False（默认）：用于同步 `agent.invoke`（POST /api/ai/chat）
    - True：用于异步 `agent.astream_events(version="v2")`（POST /api/ai/chat/stream），
      使用 `async def agent_node` 调用 `await model_with_tools.ainvoke(...)`，实现真正零缓冲逐 token 流式推送！
    """
    tools = agent_tools.build_tools(db, current_user)
    model = llm if llm is not None else create_chat_model()
    model_with_tools = model.bind_tools(tools)

    graph = StateGraph(MessagesState)

    if use_async:
        async def async_agent_node(state: MessagesState):
            """异步大脑节点：支持逐 token 触发 on_chat_model_stream 事件。"""
            response = await model_with_tools.ainvoke(state["messages"])
            return {"messages": [response]}

        graph.add_node("agent", async_agent_node)
    else:
        def agent_node(state: MessagesState):
            """同步大脑节点：把当前累计的消息列表交给大模型决策（答复或调工具）。"""
            response = model_with_tools.invoke(state["messages"])
            return {"messages": [response]}

        graph.add_node("agent", agent_node)

    graph.add_node("tools", ToolNode(tools))

    graph.add_edge(START, "agent")
    # tools_condition 是 LangGraph 内置条件路由：检查最后一条 AIMessage 是否带 tool_calls
    graph.add_conditional_edges("agent", tools_condition)
    # 工具执行完毕后必须回到 agent 节点，让大模型结合工具结果继续思考或总结输出
    graph.add_edge("tools", "agent")

    return graph.compile()


async def stream_agent(
    db: Session,
    current_user: User,
    data: ChatRequest,
) -> AsyncIterator[dict[str, Any]]:
    """
    异步 SSE 事件生成器（第 25 章核心！）：
    一边跑 LangGraph 状态图，一边实时 yield 结构化事件字典给 FastAPI StreamingResponse：
    - `status`     : 阶段提示（如「正在思考...」）
    - `tool_start` : 某个业务工具开始执行（含英文 name 与中文 label）
    - `tool_end`   : 该工具执行完毕（含精简结果预览 preview）
    - `token`      : 大模型逐字生成的增量文本片段（仅采集 agent 节点，过滤内部噪声）
    - `done`       : 整轮流式生成正常结束（附带模型名）
    - `error`      : 发生异常时以 SSE 帧温和通知前端（HTTP 200 流已发出后不能再抛普通 JSON 异常）
    """
    try:
        history = _build_history(data)
        agent = build_agent(db, current_user, use_async=True)
        inputs = {"messages": [SystemMessage(content=SYSTEM_PROMPT), *history]}

        yield {"type": "status", "message": "正在思考..."}

        async for event in agent.astream_events(
            inputs,
            version="v2",
            config={"recursion_limit": GRAPH_RECURSION_LIMIT},
        ):
            kind = event.get("event")

            if kind == "on_tool_start":
                name = event.get("name") or ""
                logger.info("SSE Agent 开始调用工具：%s", name)
                yield {
                    "type": "tool_start",
                    "name": name,
                    "label": TOOL_LABELS.get(name, name),
                }

            elif kind == "on_tool_end":
                name = event.get("name") or ""
                output = (event.get("data") or {}).get("output")
                yield {
                    "type": "tool_end",
                    "name": name,
                    "label": TOOL_LABELS.get(name, name),
                    "preview": _tool_output_preview(output),
                }

            elif kind == "on_chat_model_stream":
                # 只采集来自 agent 节点的正文 token，丢弃可能存在的其他内部节点输出
                meta = event.get("metadata") or {}
                if meta.get("langgraph_node") not in (None, "agent"):
                    continue
                chunk = (event.get("data") or {}).get("chunk")
                text = _chunk_text(chunk)
                if text:
                    yield {"type": "token", "content": text}

        yield {"type": "done", "model": settings.LLM_MODEL}

    except asyncio.CancelledError:
        # 前端用户点击「停止生成」主动断开连接时，正常退出生成器释放资源
        logger.info("SSE 流式对话已被客户端主动取消（user_id=%s）", current_user.id)
        raise
    except BusinessException as exc:
        yield {"type": "error", "message": exc.message}
    except GraphRecursionError:
        logger.warning("SSE Agent 触发最大递归步数限制（recursion_limit=%d）", GRAPH_RECURSION_LIMIT)
        yield {
            "type": "error",
            "message": "本次任务推理步骤过多，AI 未能在限定步数内完成，请把需求说得更具体后再试",
        }
    except AuthenticationError:
        logger.warning("SSE 大模型认证失败：请检查 backend/.env 中的 LLM_API_KEY")
        yield {
            "type": "error",
            "message": "大模型 API Key 无效或已过期，请检查 backend/.env 配置",
        }
    except RateLimitError:
        yield {
            "type": "error",
            "message": "大模型接口请求过于频繁或账户额度不足，请稍后重试",
        }
    except APITimeoutError:
        yield {"type": "error", "message": "大模型响应超时，请稍后重试"}
    except APIConnectionError:
        yield {
            "type": "error",
            "message": "无法连接大模型服务，请检查网络或 LLM_BASE_URL 配置",
        }
    except Exception as exc:
        logger.exception("SSE 流式对话发生未知异常：%s", exc)
        yield {"type": "error", "message": "AI 智能助手暂时不可用，请稍后重试"}


def run_agent(db: Session, current_user: User, data: ChatRequest) -> ChatResponse:
    """
    同步执行一次 LangGraph 智能预约 Agent 对话（POST /api/ai/chat · 第 24 章）。
    返回包含最终 Markdown 回复、模型名以及本次触发过的工具名称列表（used_tools）。
    """
    history = _build_history(data)
    agent = build_agent(db, current_user)

    # 记住输入消息长度，只统计本轮新产生的 ToolMessage，避免把历史记录误算进来
    input_messages = [SystemMessage(content=SYSTEM_PROMPT), *history]
    input_len = len(input_messages)

    try:
        result = agent.invoke(
            {"messages": input_messages},
            config={"recursion_limit": GRAPH_RECURSION_LIMIT},
        )
    except BusinessException:
        raise
    except GraphRecursionError:
        logger.warning("LangGraph Agent 触发最大递归步数限制（recursion_limit=%d）", GRAPH_RECURSION_LIMIT)
        raise BusinessException(
            message="本次任务推理步骤过多，AI 未能在限定步数内完成，请把需求说得更具体后再试",
            code=502,
        )
    except AuthenticationError:
        logger.warning("大模型认证失败：请检查 backend/.env 中的 LLM_API_KEY 是否正确")
        raise BusinessException(
            message="大模型 API Key 无效或已过期，请检查 backend/.env 配置",
            code=502,
        )
    except RateLimitError:
        logger.warning("大模型接口触发限流或余额不足")
        raise BusinessException(
            message="大模型接口请求过于频繁或账户额度不足，请稍后重试",
            code=429,
        )
    except APITimeoutError:
        logger.warning("大模型接口调用超时（timeout=%ss）", settings.LLM_TIMEOUT)
        raise BusinessException(
            message="大模型响应超时，请稍后重试",
            code=504,
        )
    except APIConnectionError as exc:
        logger.warning("无法连接大模型服务（base_url=%s）：%s", settings.LLM_BASE_URL, exc)
        raise BusinessException(
            message="无法连接大模型服务，请检查网络或 LLM_BASE_URL 配置",
            code=502,
        )
    except Exception as exc:
        logger.exception("LangGraph Agent 执行发生未知异常：%s", exc)
        raise BusinessException(
            message="AI 智能助手暂时不可用，请稍后重试",
            code=502,
        )

    all_messages = result.get("messages") or []
    new_messages = all_messages[input_len:]

    # 收集本轮实际执行过的工具名称（按顺序展示给前端做绿色徽章）
    used_tools: list[str] = [
        msg.name for msg in new_messages if isinstance(msg, ToolMessage) and msg.name
    ]
    if used_tools:
        logger.info("LangGraph Agent 本轮依次执行工具：%s", used_tools)

    # 从后往前找最后一条带正文的 AIMessage 作为最终答复
    for msg in reversed(new_messages):
        if isinstance(msg, AIMessage):
            reply_text = _extract_text(msg.content)
            if reply_text:
                return ChatResponse(
                    reply=reply_text,
                    model=settings.LLM_MODEL,
                    used_tools=used_tools,
                )

    raise BusinessException(message="AI 助手未生成有效回复内容，请换个问法重试", code=502)
