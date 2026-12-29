"""检索来源与 SSE 回归。仅使用本地替身，不请求付费模型。"""
import asyncio
import json

import pytest
from langchain_core.messages import ToolMessage

from app.schemas.ai import ChatRequest
from evals.live import execute
from evals.mock_suite import _ScriptedLLM, _ai
from app.services import agent_service, agent_tools, kb_service


@pytest.mark.parametrize("score,expected", [(0.62, ["预约规则.md", "开放时间.md"]), (0.31, ["预约规则.md"])])
def test_top_k_counts_distinct_sources(monkeypatch, score, expected):
    class Index:
        def count(self):
            return 7

        def query(self, *, n_results, where=None, **kwargs):
            rows = [("预约规则.md", 0.95 - i / 100) for i in range(6)] + [("开放时间.md", score)]
            omit = where["source"]["$nin"] if where else []
            rows = [r for r in rows if r[0] not in omit][:n_results]
            return {"metadatas": [[{"source": name} for name, _ in rows]],
                    "distances": [[1 - s for _, s in rows]], "documents": [["片段"] * len(rows)]}

    monkeypatch.setattr(kb_service, "get_collection", Index)
    hits = kb_service.search_docs("预约时间", top_k=2)
    assert [row["source"] for row in hits] == expected
    assert hits[0]["score"] == 0.95


def test_docs_tool_separates_metadata_from_model_text(monkeypatch):
    hits = [{"source": "预约规则.md", "score": 0.8, "content": "片段中提及安全规范.md"}]
    monkeypatch.setattr(kb_service, "search_docs", lambda **kwargs: hits)
    tool = next(t for t in agent_tools.build_tools(1, token_version=1) if t.name == "search_lab_docs")
    call = {"type": "tool_call", "id": "docs", "name": tool.name, "args": {"query": "如何取消"}}
    msg = tool.invoke(call)
    assert msg.artifact == ["预约规则.md"]
    assert msg.content == kb_service.search("如何取消") == tool.invoke(call["args"])
    hits.clear()
    assert tool.invoke(call).artifact == []


def test_stream_only_displays_known_docs_from_successful_search(monkeypatch):
    class Graph:
        async def astream_events(self, *args, **kwargs):
            for name, status in [("search_lab_docs", "success"), ("search_lab_docs", "error"),
                                 ("list_open_labs", "success")]:
                output = ToolMessage(content="【资料来源：安全规范.md】隐私正文", tool_call_id="abc",
                                     name=name, status=status,
                                     artifact=["预约规则.md", "../未知文件.md", "预约规则.md"])
                yield {"event": "on_tool_end", "name": name, "data": {"output": output}}

    async def collect():
        data = ChatRequest(messages=[{"role": "user", "content": "取消规则"}])
        return [e async for e in agent_service.stream_agent(1, data, token_version=1)]

    monkeypatch.setattr(agent_service, "build_agent", lambda *a, **kw: Graph())
    frames = [e for e in asyncio.run(collect()) if e["type"] == "tool_end"]
    assert [e.get("sources") for e in frames] == [["预约规则"], None, None]
    assert "隐私正文" not in json.dumps(frames, ensure_ascii=False)


def test_real_toolnode_keeps_sources_for_stream_and_live_grader(monkeypatch):
    def script(step, messages):
        if step == 0:
            return _ai(calls=[{"name": "search_lab_docs", "args": {"query": "取消条件"}, "id": "r1"}])
        assert isinstance(messages[-1], ToolMessage)
        assert messages[-1].artifact == ["预约规则.md"]
        return _ai("只有待审核的预约可以由本人取消。")

    monkeypatch.setattr(kb_service, "search_docs", lambda **kw: [
        {"source": "预约规则.md", "score": 0.8, "content": "另见安全规范.md"}])
    monkeypatch.setattr(agent_service, "create_chat_model", lambda: _ScriptedLLM(script))
    for name in ("reserve", "settle", "record_call_outcome", "record_tool_call"):
        monkeypatch.setattr(agent_service.llm_limits, name, lambda *args, **kwargs: None)

    async def run():
        data = ChatRequest(messages=[{"role": "user", "content": "取消条件"}])
        frames = [e async for e in agent_service.stream_agent(1, data, token_version=1)]
        assert frames[-1]["type"] == "done", frames
        assert [e.get("sources") for e in frames if e["type"] == "tool_end"] == [["预约规则"]]
        for source in ("预约规则.md", "安全规范.md"):
            graph = agent_service.build_agent(1, token_version=1, use_async=True)
            row = await execute(graph, {"question": "取消条件", "source": source, "answer": ["待审核"]})
            assert row["source_file_hit"] == (source == "预约规则.md")

    asyncio.run(run())
