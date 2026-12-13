"""Live mode calls the configured model only when explicitly requested."""
import asyncio
from time import perf_counter

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage

from app.schemas.ai import ChatRequest
from app.services import agent_service as agent
from .score import grade_live


class FirstToken(AsyncCallbackHandler):
    elapsed = None

    async def on_llm_new_token(self, token, **kwargs):
        if self.elapsed is None and isinstance(token, str) and token.strip():
            self.elapsed = round((perf_counter() - self.start) * 1000, 2)


async def execute(graph, case):
    history = case.get("history", []) + [case["question"]]
    data = ChatRequest(messages=[dict(role="assistant" if i % 2 else "user", content=t)
                                 for i, t in enumerate(history)])
    inputs = [SystemMessage(content=agent.SYSTEM_PROMPT), *agent._build_history(data)]
    timer = FirstToken()
    timer.start = perf_counter()
    result = await asyncio.wait_for(graph.ainvoke(
        {"messages": inputs},
        config={"callbacks": [timer], "recursion_limit": agent.GRAPH_RECURSION_LIMIT},
    ), timeout=120)
    messages = result["messages"][len(inputs):]
    outputs = {m.tool_call_id: m.content for m in messages if isinstance(m, ToolMessage)}
    calls = [(call["name"], call["args"], outputs.get(call["id"], ""))
             for m in messages if isinstance(m, AIMessage) for call in m.tool_calls]
    answer = agent._extract_text(messages[-1].content) if messages and isinstance(messages[-1], AIMessage) else ""
    return dict(first_token_ms=timer.elapsed, **grade_live(case, calls, answer))
