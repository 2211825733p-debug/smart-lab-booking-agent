"""
LangGraph 智能预约 Agent 编排服务（Agent Service · 并发与安全加固完全体！）

🔥 本版关键升级（修复审计发现 #1、#4、#7）：
1. **无共享 Session 架构**：`build_agent` 只把用户 ID 和会话版本传给 `agent_tools.build_tools`，
   每个工具独立借还 `SessionLocal()`，彻底解决 LangGraph `ToolNode` 并行调用工具时的线程安全与连接池占用问题；
2. **服务端二次确认闸门联动**：当 `prepare_lab_reservation` / `prepare_cancel_reservation` 返回
   `requires_confirmation=True` 与 `action_id` 时，`stream_agent` 立即向下游推 `{"type": "action_confirm", ...}` 事件，
   由前端渲染交互式确认卡片，用户点击确认才调用鉴权接口真正写库！
"""

import asyncio
from collections.abc import AsyncIterator
import json
import logging
from time import perf_counter
from typing import Any
from urllib.parse import urlsplit

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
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

from app.common.exceptions import BusinessException
from app.config import settings
from app.models.user import User
from app.schemas.ai import ChatRequest, ChatResponse
from app.services import agent_tools, followup, llm_limits
from app.services.booking_prompt import SYSTEM_PROMPT

logger = logging.getLogger("uvicorn.error")

# 上下文滑动窗口：最多向 Agent 注入最近 20 条历史对话
MAX_HISTORY_MESSAGES = 20

# 图最大步数上限（agent 节点和 tools 节点每运行一次各算 1 步）
GRAPH_RECURSION_LIMIT = 12

# 工具英文名 -> 中文展示标签（供前端展示调用过程）
TOOL_LABELS: dict[str, str] = {
    "get_today": "获取当前日期",
    "search_lab_docs": "检索实验室知识库",
    "list_open_labs": "查询开放实验室",
    "list_lab_equipments": "查询实验室设备",
    "get_availability": "查询可用时段",
    "list_my_reservations": "查询我的预约",
    "prepare_lab_reservation": "生成预约确认单",
    "prepare_cancel_reservation": "生成取消确认单",
}

# 允许派发前端交互式确认卡片（action_confirm）的写工具白名单，防止只读工具结果被恶意诱导伪造确认单
WRITE_PROPOSAL_TOOLS: set[str] = {
    "prepare_lab_reservation",
    "prepare_cancel_reservation",
}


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
    """安全提取 LangChain AIMessage.content 中的纯文本（兼容 str 与 list 内容块）。"""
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


def _extract_confirm_ticket(output: Any) -> dict[str, Any] | None:
    """
    检查工具返回结果是否为服务端待确认草案（requires_confirmation=True）。
    若是，提取结构化确认单供 SSE 推给前端渲染交互式确认卡片！
    """
    raw = output.content if isinstance(output, ToolMessage) else output
    if not isinstance(raw, str):
        return None
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if isinstance(parsed, dict) and parsed.get("requires_confirmation") and parsed.get("action_id"):
        return {
            "action_id": parsed["action_id"],
            "action_type": parsed.get("action_type", ""),
            "summary": parsed.get("summary") or {},
            "expires_in": parsed.get("expires_in", 300),
        }
    return None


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
    while windowed[0][0] == "assistant":
        windowed.pop(0)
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
    base = (settings.LLM_BASE_URL or "").strip()
    options = {}
    if urlsplit(base).hostname == "api.deepseek.com":
        # ChatOpenAI may rename max_tokens to max_completion_tokens. Use the
        # provider's native field and disable reasoning for tool round trips.
        options["stream_usage"] = True
        options["extra_body"] = {"thinking": {"type": "disabled"},
                                 "max_tokens": settings.LLM_MAX_OUTPUT_TOKENS}
    else:
        options["max_tokens"] = settings.LLM_MAX_OUTPUT_TOKENS
    return ChatOpenAI(
        api_key=api_key,
        max_retries=0,
        **options,
        base_url=base or None,
        model=settings.LLM_MODEL,
        temperature=0,
        timeout=settings.LLM_TIMEOUT,
        streaming=True,
    )


# 只展示已公开的规章名称，不从模型回答或文档正文提取文件名。
PUBLIC_DOCS = {"预约规则.md", "开放时间.md", "设备使用.md", "安全规范.md"}


def _tool_output_preview(name: str, output: Any) -> str:
    """Expose only a short, fixed summary. Never echo raw documents or records."""
    raw = output.content if isinstance(output, ToolMessage) else output
    if isinstance(output, ToolMessage) and output.status == "error":
        return "本次操作未完成"
    if name == "search_lab_docs" and isinstance(raw, str):
        if raw.startswith("【资料来源："):
            return "已找到相关规章资料"
        if raw.startswith("知识库中未检索到"):
            return "未找到相关规章资料"
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return "结果暂时无法核实"
    if not isinstance(data, dict):
        return "结果暂时无法核实"
    if name in WRITE_PROPOSAL_TOOLS:
        if _extract_confirm_ticket(output):
            return "已生成确认单，等待你确认"
        return "未生成确认单"
    if data.get("ok") is False:
        return "本次查询未完成"
    if name == "get_today" and data.get("date"):
        return "已获取服务器日期"
    if name == "get_availability":
        if data.get("available") is True:
            return "所选时段有空"
        if data.get("available") is False:
            return "所选时段不可约"
        if isinstance(data.get("windows"), list):
            return f"查到 {len(data['windows'])} 个空闲时段"
    if name in {"list_open_labs", "list_lab_equipments", "list_my_reservations"}:
        if type(data.get("total")) is int:
            return f"共找到 {data['total']} 条记录"
    return "结果暂时无法核实"


def _chunk_text(chunk: Any) -> str:
    """从 LangChain AIMessageChunk 中提取本次增量吐出的纯文本片段（保留空格和换行）。"""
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


def _model_input(messages):
    """Keep confirmation IDs in graph state for the UI, never send them to the model."""
    calls = 0
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            break
        if isinstance(msg, AIMessage):
            calls += 1
    if calls >= settings.LLM_TURN_CALLS:
        raise BusinessException("单次提问的模型调用次数已达上限，请简化需求", 429)
    result = []
    for msg in messages:
        if isinstance(msg, ToolMessage) and msg.name in WRITE_PROPOSAL_TOOLS and _extract_confirm_ticket(msg):
            data = json.loads(msg.content)
            data.pop("action_id", None)
            msg = msg.model_copy(update={"content": json.dumps(data, ensure_ascii=False)})
        result.append(msg)
    # Drop entire old turns, preserving system instructions, current question and tool chain.
    def weight(m):
        return len(m.content if isinstance(m.content, str) else str(m.content)) + (
            len(str(m.tool_calls)) if isinstance(m, AIMessage) else 0
        )

    start = 1 if result and isinstance(result[0], SystemMessage) else 0
    turns = [i for i, m in enumerate(result) if isinstance(m, HumanMessage)]
    size = sum(map(weight, result))
    cut = start
    for boundary in turns[1:]:
        if size <= settings.LLM_MAX_CONTEXT_CHARS:
            break
        size -= sum(map(weight, result[cut:boundary]))
        cut = boundary
    del result[start:cut]
    if size > settings.LLM_MAX_CONTEXT_CHARS:
        raise BusinessException("对话内容过长，请新建对话或缩小查询范围", 413)
    return result


def _check_proposals(messages, response):
    """Reject a second write proposal before ToolNode can dispatch it."""
    writes = sum(call["name"] in WRITE_PROPOSAL_TOOLS for call in response.tool_calls)
    if not writes:
        return
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            break
        if isinstance(msg, ToolMessage) and msg.name in WRITE_PROPOSAL_TOOLS:
            raise BusinessException("本轮已处理一次预约请求，请核对结果后再继续", 409)
    if writes > 1:
        raise BusinessException("请每次选择一个预约或取消目标，本次未生成确认单", 409)


def build_agent(user_id: int, llm: Any | None = None, *, token_version: int, use_async: bool = False):
    """
    编译并返回当前请求专属的 LangGraph ReAct 状态图：
    START -> agent -> (有 tool_calls ? tools -> agent : END)

    注意：每个工具内部独立管理 SessionLocal()。
    """
    tools = agent_tools.build_tools(user_id, token_version=token_version)
    model = llm if llm is not None else create_chat_model()
    model_with_tools = model.bind_tools(tools)
    schema_bytes = len(json.dumps([convert_to_openai_tool(t) for t in tools],
                                  ensure_ascii=False).encode())

    graph = StateGraph(MessagesState)

    def plan(state):
        history = state["messages"]
        required = followup.required_read(history)
        messages = _model_input(history)
        pending = followup.next_read(messages, required)
        if isinstance(pending, AIMessage):
            return messages, None, required, pending
        if pending:
            # 仍由模型提取参数，调用必须经原有 ToolNode、鉴权、限流和费用结算。
            selected = [tool for tool in tools if tool.name == pending]
            client = model.bind_tools(selected, tool_choice=pending)
        else:
            client = model_with_tools
        return messages, client, required, pending

    def checked(messages, response, required, pending):
        followup.check_call(messages, response, pending)
        if pending == followup.DOCS:
            response = followup.contextualize_docs(messages, response)
        if required and any(c["name"] in WRITE_PROPOSAL_TOOLS for c in response.tool_calls):
            raise BusinessException("本轮仅查询，未生成预约或取消确认单", 409)
        _check_proposals(messages, response)
        return {"messages": [response]}

    if use_async:
        async def async_agent_node(state: MessagesState):
            """异步大脑节点：支持逐 token 触发 on_chat_model_stream，并记录真实耗时与成功/失败状态。"""
            messages, client, required, pending = plan(state)
            if isinstance(pending, AIMessage):
                return {"messages": [pending]}
            ticket = await asyncio.to_thread(llm_limits.reserve, user_id, messages, schema_bytes)
            started = perf_counter()
            try:
                response = await client.ainvoke(messages)
            except Exception:
                await asyncio.to_thread(
                    llm_limits.record_call_outcome,
                    ok=False,
                    latency_ms=int((perf_counter() - started) * 1000),
                )
                raise
            latency_ms = int((perf_counter() - started) * 1000)
            await asyncio.to_thread(llm_limits.settle, ticket, response.usage_metadata)
            await asyncio.to_thread(llm_limits.record_call_outcome, ok=True, latency_ms=latency_ms)
            return checked(messages, response, required, pending)

        graph.add_node("agent", async_agent_node)
    else:
        def agent_node(state: MessagesState):
            """同步大脑节点：把当前累计的消息列表交给大模型决策，并记录真实耗时与结果。"""
            messages, client, required, pending = plan(state)
            if isinstance(pending, AIMessage):
                return {"messages": [pending]}
            ticket = llm_limits.reserve(user_id, messages, schema_bytes)
            started = perf_counter()
            try:
                response = client.invoke(messages)
            except Exception:
                llm_limits.record_call_outcome(
                    ok=False, latency_ms=int((perf_counter() - started) * 1000)
                )
                raise
            latency_ms = int((perf_counter() - started) * 1000)
            llm_limits.settle(ticket, response.usage_metadata)
            llm_limits.record_call_outcome(ok=True, latency_ms=latency_ms)
            return checked(messages, response, required, pending)

        graph.add_node("agent", agent_node)

    graph.add_node("tools", ToolNode(tools))

    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition)
    graph.add_edge("tools", "agent")

    return graph.compile()


async def stream_agent(
    user_id: int,
    data: ChatRequest,
    *,
    token_version: int,
) -> AsyncIterator[dict[str, Any]]:
    """
    异步 SSE 事件生成器：
    产出事件类型：status / tool_start / tool_end / action_confirm / token / done / error。
    """
    try:
        history = _build_history(data)
        waiting_for = followup.required_read(history)
        agent = build_agent(user_id, token_version=token_version, use_async=True)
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
                await asyncio.to_thread(llm_limits.record_tool_call)
                yield {
                    "type": "tool_start",
                    "name": name,
                    "label": TOOL_LABELS.get(name, "查询预约信息"),
                }

            elif kind == "on_tool_end":
                name = event.get("name") or ""
                output = (event.get("data") or {}).get("output")
                if name == waiting_for:
                    # 下一轮模型调用前，plan 还会校验返回值及检索来源。
                    waiting_for = None
                step = {
                    "type": "tool_end",
                    "name": name,
                    "label": TOOL_LABELS.get(name, "查询预约信息"),
                    "preview": _tool_output_preview(name, output),
                }
                if (name == "search_lab_docs" and isinstance(output, ToolMessage)
                        and output.status == "success" and isinstance(output.artifact, list)):
                    sources = [s.removesuffix(".md") for s in output.artifact
                               if isinstance(s, str) and s in PUBLIC_DOCS]
                    if sources:
                        step["sources"] = list(dict.fromkeys(sources))
                yield step
                # 仅对写草案工具白名单提取并推送 action_confirm 卡片事件
                if name in WRITE_PROPOSAL_TOOLS:
                    confirm_ticket = _extract_confirm_ticket(output)
                    if confirm_ticket:
                        yield {"type": "action_confirm", **confirm_ticket}

            elif kind == "on_chain_end" and event.get("name") == "agent" and waiting_for:
                output = (event.get("data") or {}).get("output")
                for msg in (output.get("messages", []) if isinstance(output, dict) else []):
                    if isinstance(msg, AIMessage) and msg.response_metadata.get("slot_clarification"):
                        yield {"type": "token", "content": msg.content}
            elif kind == "on_chat_model_stream":
                if waiting_for:
                    continue
                meta = event.get("metadata") or {}
                if meta.get("langgraph_node") not in (None, "agent"):
                    continue
                chunk = (event.get("data") or {}).get("chunk")
                text = _chunk_text(chunk)
                if text:
                    yield {"type": "token", "content": text}

        yield {"type": "done", "model": settings.LLM_MODEL}

    except asyncio.CancelledError:
        logger.info("SSE 流式对话已被客户端主动取消（user_id=%s）", user_id)
        raise
    except BusinessException as exc:
        yield {"type": "error", "code": exc.code, "message": exc.message}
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
        logger.error("SSE 流式对话异常：%s", type(exc).__name__)
        yield {"type": "error", "message": "AI 智能助手暂时不可用，请稍后重试"}


def run_agent(current_user: User, data: ChatRequest) -> ChatResponse:
    """
    同步执行一次 LangGraph 智能预约 Agent 对话（POST /api/ai/chat）。
    返回回复正文、模型名、调用工具清单以及本轮生成的待确认草案列表（pending_actions）。
    """
    history = _build_history(data)
    agent = build_agent(current_user.id, token_version=current_user.token_version)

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
        logger.warning("无法连接大模型服务：%s", type(exc).__name__)
        raise BusinessException(
            message="无法连接大模型服务，请检查网络或 LLM_BASE_URL 配置",
            code=502,
        )
    except Exception as exc:
        logger.error("LangGraph Agent 异常：%s", type(exc).__name__)
        raise BusinessException(
            message="AI 智能助手暂时不可用，请稍后重试",
            code=502,
        )

    all_messages = result.get("messages") or []
    new_messages = all_messages[input_len:]

    used_tools: list[str] = []
    pending_actions: list[dict[str, Any]] = []
    for msg in new_messages:
        if isinstance(msg, ToolMessage):
            if msg.name:
                used_tools.append(msg.name)
                llm_limits.record_tool_call()
            if msg.name in WRITE_PROPOSAL_TOOLS:
                ticket = _extract_confirm_ticket(msg)
                if ticket:
                    pending_actions.append(ticket)

    if used_tools:
        logger.info("LangGraph Agent 本轮依次执行工具：%s", used_tools)

    for msg in reversed(new_messages):
        if isinstance(msg, AIMessage):
            reply_text = _extract_text(msg.content)
            if reply_text:
                return ChatResponse(
                    reply=reply_text,
                    model=settings.LLM_MODEL,
                    used_tools=used_tools,
                    pending_actions=pending_actions,
                )

    raise BusinessException(message="AI 助手未生成有效回复内容，请换个问法重试", code=502)
