"""Live mode calls the configured model only when explicitly requested."""
import asyncio
from time import perf_counter

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from app.config import settings
from app.schemas.ai import ChatRequest
from app.services import agent_service as agent, agent_tools, followup
from .budget import EvalBudgetExceeded, PersistentEvalBudget, estimate_worst_case_micro
from .score import grade_live


def _real_schema_bytes() -> int:
    """计算当前真实注册的全部 8 个 OpenAI 工具 Schema UTF-8 字节数（避免硬编码低估预留额）。"""
    tools = agent_tools.build_tools(1, token_version=1)
    import json
    return len(json.dumps([convert_to_openai_tool(t) for t in tools], ensure_ascii=False).encode("utf-8"))


class FirstToken(AsyncCallbackHandler):
    # 关键修复：必须开启 raise_error = True，否则 LangChain 会吞掉回调里抛出的 EvalBudgetExceeded，导致超预算仍发起请求！
    raise_error = True

    def __init__(self, budget: PersistentEvalBudget | None = None, case_id: str = "", schema_bytes: int | None = None):
        self.elapsed = None
        self.requests = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.usage_samples = 0
        self.budget = budget
        self.case_id = case_id
        self.schema_bytes = _real_schema_bytes() if schema_bytes is None else int(schema_bytes)
        self._tickets: list[str] = []
        self.budget_error: str | None = None

    async def on_chat_model_start(self, serialized, messages, **kwargs):
        self.requests += len(messages)
        if self.budget is not None:
            for batch in messages:
                amount = estimate_worst_case_micro(
                    batch,
                    schema_bytes=self.schema_bytes,
                    max_output_tokens=settings.LLM_MAX_OUTPUT_TOKENS,
                    input_yuan_per_m=settings.LLM_INPUT_YUAN_PER_MILLION,
                    output_yuan_per_m=settings.LLM_OUTPUT_YUAN_PER_MILLION,
                )
                try:
                    ticket = self.budget.reserve(amount, label=self.case_id)
                except EvalBudgetExceeded as exc:
                    self.budget_error = str(exc)
                    raise
                self._tickets.append(ticket)

    async def on_llm_end(self, response, **kwargs):
        for batch in response.generations:
            for generation in batch:
                usage = getattr(generation.message, "usage_metadata", None)
                ticket = self._tickets.pop(0) if self._tickets else None
                if usage:
                    in_tok = usage.get("input_tokens")
                    out_tok = usage.get("output_tokens")
                    if type(in_tok) is int and type(out_tok) is int:
                        self.input_tokens += in_tok
                        self.output_tokens += out_tok
                        self.usage_samples += 1
                    if self.budget is not None and ticket is not None:
                        self.budget.settle(ticket, in_tok, out_tok)
                elif self.budget is not None and ticket is not None:
                    self.budget.mark_missing_usage(ticket)

    async def on_llm_error(self, error, **kwargs):
        # 异常/超时时保守保留预留额，避免失败重试绕开预算
        if self.budget is not None:
            while self._tickets:
                self.budget.mark_missing_usage(self._tickets.pop(0))

    async def on_llm_new_token(self, token, **kwargs):
        if self.elapsed is None and isinstance(token, str) and token.strip():
            self.elapsed = round((perf_counter() - self.start) * 1000, 2)


async def execute(graph, case, *, budget: PersistentEvalBudget | None = None,
                  conversation: list[str] | None = None):
    # 仅在内存中保留本组真实对话，不把工具输出、确认凭据或模型原文写入报告。
    previous = conversation if conversation is not None else case.get("history", [])
    history = previous + [case["question"]]
    data = ChatRequest(messages=[dict(role="assistant" if i % 2 else "user", content=t)
                                 for i, t in enumerate(history)])
    inputs = [SystemMessage(content=agent.SYSTEM_PROMPT), *agent._build_history(data)]
    timer = FirstToken(budget=budget, case_id=case.get("id", ""))
    timer.start = perf_counter()
    try:
        result = await asyncio.wait_for(graph.ainvoke(
            {"messages": inputs},
            config={"callbacks": [timer], "recursion_limit": agent.GRAPH_RECURSION_LIMIT},
        ), timeout=120)
    except Exception:
        if budget is not None:
            while timer._tickets:
                budget.mark_missing_usage(timer._tickets.pop(0))
        raise
    messages = result["messages"][len(inputs):]
    outputs = {}
    for msg in messages:
        if not isinstance(msg, ToolMessage):
            continue
        if msg.name == "search_lab_docs":
            sources = msg.artifact if msg.status == "success" and isinstance(msg.artifact, list) else []
            outputs[msg.tool_call_id] = {"sources": sources, "content": msg.content}
        else:
            outputs[msg.tool_call_id] = msg.content
    calls = [(call["name"], call["args"], outputs.get(call["id"], ""))
             for m in messages if isinstance(m, AIMessage) for call in m.tool_calls]
    answer = agent._extract_text(messages[-1].content) if messages and isinstance(messages[-1], AIMessage) else ""
    if conversation is not None and answer.strip():
        conversation.extend([case["question"], answer])
    grade = grade_live(case, calls, answer)
    required = followup.required_read(inputs)
    if required:
        grade.update(evaluation_basis="backend_required_read", required_read=required)
    return dict(first_token_ms=timer.elapsed, requests=timer.requests, usage_samples=timer.usage_samples,
                input_tokens=timer.input_tokens, output_tokens=timer.output_tokens,
                **grade)
