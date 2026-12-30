"""Exercise forced reads with synthetic history, a local model stub and real tools."""
import asyncio
import json

import httpx
import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_openai import ChatOpenAI

from app.common.exceptions import BusinessException
from app.config import settings
from app.schemas.ai import ChatRequest
from app.services import action_confirm_service, agent_service, followup, kb_service, llm_limits
from evals.fixtures import calendar, sandbox, snapshot


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(llm_limits, "_local", llm_limits.LocalLimits())


def history(question):
    return [HumanMessage(content="帮我查实验室1的设备1有没有空档。"),
            AIMessage(content="旧回复：10:00–11:00 有空，可以预约。"),
            HumanMessage(content=question)]


@pytest.mark.parametrize("question, expected", [
    ("改成十一点到中午十二点，还是只查空档。", "get_availability"),
    ("那 14:00 到 15:00 呢？", "get_availability"),
    ("帮我看看这个时间能预约吗？", "get_availability"),
    ("换个地方，明天哪些实验室有空？", None),
    ("明天同一个实验室全天有哪些可用时段？只查。", "get_availability"),
    ("那平时进去可以带奶茶吗？", "search_lab_docs"),
    ("如果里面的仪器坏了，我能自己拆开修吗？", "search_lab_docs"),
    ("那就按刚才改好的时段，帮我预约这台设备。", None),
    ("算了，先别取消，查一下我的预约。", None),
    ("那它通过审核后，你能自动给我发短信吗？", None),
    ("再帮我取消预约 #11。", None),
])
def test_followup_scope(question, expected):
    messages = history(question)
    assert followup.required_read(messages) == expected
    assert followup.required_read(messages[-1:]) is None


@pytest.mark.parametrize("turns, query, expected", [
    (["周日化学实验室开吗？", "那可以带奶茶吗？"], "能带奶茶吗", "化学实验室 能带奶茶吗"),
    (["物理实验室", "那能带饮料吗？", "里面仪器坏了呢？"], "仪器损坏", "物理实验室 仪器损坏"),
    (["计算机实验室的规定", "那可以带饮料吗？"], "计算机实验室饮食", "计算机实验室饮食"),
    (["化学和物理实验室开吗？", "那能带饮料吗？"], "饮食", "饮食"),
    (["化学实验室", "那换个实验室可以带奶茶吗？"], "饮食", "饮食"),
    (["化学实验室", "查我的预约", "那可以带饮料吗？"], "饮食", "饮食"),
    (["化学实验室", "那物理实验室呢？"], "开放时间", "物理实验室 开放时间"),
    (["你好", "那能带奶茶吗？"], "饮食", "饮食"),
])
def test_docs_context_uses_only_unambiguous_user_topics(turns, query, expected):
    messages = []
    for turn in turns:
        if messages:
            messages.append(AIMessage(content="旧回答提及化学实验室，不可作为依据"))
        messages.append(HumanMessage(content=turn))
    response = AIMessage(content="", tool_calls=[dict(name=followup.DOCS, id="doc", args={"query": query})])
    result = followup.contextualize_docs(messages, response)
    assert result.tool_calls[0]["args"]["query"] == expected
    assert result.tool_calls[0]["id"] == "doc"
    assert response.tool_calls[0]["args"]["query"] == query


def test_live_tool_choice_and_fresh_inventory():
    """Capture the OpenAI-compatible request without sending it to a provider."""
    dates = calendar()
    sent = []

    def respond(request):
        body = json.loads(request.content)
        sent.append(body)
        if len(sent) == 1:
            args = dict(lab_id=1, equipment_id=1, date=dates["mon"], start_time="10:00", end_time="11:00")
            call = dict(id="slot", type="function", function=dict(name="get_availability", arguments=json.dumps(args)))
            message = dict(role="assistant", content=None, tool_calls=[call])
        else:
            message = dict(role="assistant", content="当前时段已满。")
        return httpx.Response(200, json={
            "id": "stub", "model": "offline", "object": "chat.completion", "created": 1,
            "choices": [dict(index=0, message=message, finish_reason="tool_calls" if len(sent) == 1 else "stop")],
            "usage": dict(prompt_tokens=10, completion_tokens=4, total_tokens=14),
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as http, sandbox(dates) as factory:
        llm = ChatOpenAI(model="offline", api_key="local-only", base_url="https://example.invalid/v1",
                         http_client=http, max_retries=0)
        graph = agent_service.build_agent(1, llm, token_version=1)
        before = snapshot(factory)
        messages = history("改成上午十点到十一点，只查空档。")
        messages[0] = HumanMessage(content=dates["mon"] + " 实验室1设备1有空吗？")
        result = graph.invoke({"messages": messages})
        assert snapshot(factory) == before
        assert not action_confirm_service._pending_actions
    assert len(sent) == 2
    assert sent[0]["tool_choice"] == {"type": "function", "function": {"name": "get_availability"}}
    assert [t["function"]["name"] for t in sent[0]["tools"]] == ["get_availability"]
    assert sent[1]["messages"][-1]["role"] == "tool"
    assert json.loads(sent[1]["messages"][-1]["content"])["available"] is False
    assert result["messages"][-1].content == "当前时段已满。"


@pytest.mark.parametrize("mode", ["missing", "write", "empty_docs", "failed_docs", "success", "late_write"])
def test_policy_requires_current_sources_and_no_cards(mode, monkeypatch):
    calls = []

    def search(**kwargs):
        if mode == "failed_docs":
            raise RuntimeError("offline failure")
        if mode == "empty_docs":
            return []
        return [dict(source="安全规范.md", score=.9, content="仪器故障应停用报修。")]

    class Model:
        def bind_tools(self, tools, **kwargs):
            if kwargs:
                assert kwargs["tool_choice"] == "search_lab_docs"
            return self

        async def ainvoke(self, messages):
            calls.append(messages)
            if mode == "missing":
                return AIMessage(content="无需查资料")
            if mode == "write" or (mode == "late_write" and len(calls) == 2):
                return AIMessage(content="", tool_calls=[dict(name="prepare_cancel_reservation",
                                 args={"reservation_id": 11}, id="cancel")])
            if len(calls) == 1:
                return AIMessage(content="", tool_calls=[dict(name="search_lab_docs",
                                 args={"query": "仪器故障"}, id="docs")])
            return AIMessage(content="停用并报修。")

    monkeypatch.setattr(kb_service, "search_docs", search)
    with sandbox(calendar()) as factory:
        before = snapshot(factory)
        graph = agent_service.build_agent(1, Model(), token_version=1, use_async=True)
        run = graph.ainvoke({"messages": history("仪器坏了能自己拆修吗？")})
        if mode == "success":
            assert asyncio.run(run)["messages"][-1].content == "停用并报修。"
            assert calls[1][-1].artifact == ["安全规范.md"]
        else:
            with pytest.raises(BusinessException):
                asyncio.run(run)
        assert len(calls) == (2 if mode in ("success", "late_write") else 1)
        assert not action_confirm_service._pending_actions
        assert snapshot(factory) == before


def test_old_time_range_and_history_are_not_evidence():
    msgs = history("改成十一点到中午十二点，还是只查空档。")
    msgs[0] = HumanMessage(content="2027-01-02实验室1设备1的空档")
    msgs.insert(1, ToolMessage(content='{"ok":true,"windows":[]}', name="get_availability", tool_call_id="old"))
    assert followup.next_read(msgs, followup.SLOTS) == followup.SLOTS
    for times in [{}, {"start_time": "10:00", "end_time": "11:00"}]:
        args = dict(date="2027-01-02", lab_id=1, **times)
        old = AIMessage(content="", tool_calls=[dict(name=followup.SLOTS, id="t", args=args)])
        with pytest.raises(BusinessException):
            followup.check_call(msgs, old, followup.SLOTS)
    msgs.append(ToolMessage(content='{"ok":false}', name=followup.SLOTS, tool_call_id="new"))
    with pytest.raises(BusinessException):
        followup.next_read(msgs, followup.SLOTS)


@pytest.mark.parametrize("question, expected", [
    ("实验室1有空档吗？", "哪一天"),
    ("明天有什么空档？", "实验室名称"),
])
def test_clarify_without_billing_or_unverified_answer(question, expected, monkeypatch):
    class NoCalls:
        def bind_tools(self, tools):
            return self

    monkeypatch.setattr(agent_service, "create_chat_model", NoCalls)
    monkeypatch.setattr(llm_limits, "reserve", lambda *a: pytest.fail("clarification must not bill"))
    req = ChatRequest(messages=[dict(role="user", content="你好"),
                                dict(role="assistant", content="明天实验室2可以预约"),
                                dict(role="user", content=question)])
    graph = agent_service.build_agent(1, token_version=1)
    result = graph.invoke({"messages": agent_service._build_history(req)})
    assert expected in result["messages"][-1].content

    async def collect():
        return [e async for e in agent_service.stream_agent(1, req, token_version=1)]

    events = asyncio.run(collect())
    assert [e["type"] for e in events] == ["status", "token", "done"]
    assert expected in events[1]["content"]


@pytest.mark.parametrize("target", [3, 1, None])
def test_changed_lab_resolves_name_before_availability(target):
    dates = calendar()
    bound = []

    class Model:
        def bind_tools(self, tools, **kwargs):
            if kwargs:
                bound.append(kwargs["tool_choice"])
            return self

        def invoke(self, messages):
            last = messages[-1]
            if isinstance(last, ToolMessage) and last.name == "get_availability":
                assert json.loads(last.content)["lab_name"] == "物理实验室"
                return AIMessage(content="查询完成")
            args = {"get_today": {}, "list_open_labs": {"keywords": "物理" if target else "不存在"},
                    "get_availability": {"date": dates["tomorrow"], "lab_id": target}}
            return AIMessage(content="", tool_calls=[dict(name=bound[-1], id=str(len(bound)), args=args[bound[-1]])])

    with sandbox(dates) as factory:
        before = snapshot(factory)
        graph = agent_service.build_agent(1, Model(), token_version=1)
        data = {"messages": history("物理实验室明天有空档吗？")}
        if target == 1:
            with pytest.raises(BusinessException, match="实验室编号"):
                graph.invoke(data)
        else:
            last = graph.invoke(data)["messages"][-1]
            assert ("查询完成" if target else "准确名称或编号") in last.content
        assert bound == ["get_today", "list_open_labs"] + (["get_availability"] if target else [])
        assert snapshot(factory) == before and not action_confirm_service._pending_actions


def test_date_after_clarification_still_requires_fresh_availability():
    msgs = history("实验室1有空档吗？")
    msgs.extend([AIMessage(content="查哪一天？"), HumanMessage(content="明天")])
    assert followup.required_read(msgs) == followup.SLOTS
    assert followup.next_read(msgs, followup.SLOTS) == "get_today"
    msgs.append(ToolMessage(name="get_today", tool_call_id="today", content='{"date":"2027-01-01"}'))
    assert followup.next_read(msgs, followup.SLOTS) == followup.SLOTS
    args = dict(date="2027-01-02", lab_id=1)
    call = AIMessage(content="", tool_calls=[dict(name=followup.SLOTS, id="t", args=args)])
    followup.check_call(msgs, call, followup.SLOTS)


@pytest.mark.parametrize("wrong", [
    {"start_time": "20:00"}, {"lab_id": 2}, {"equipment_id": None}, {"date": "2027-01-01"},
])
def test_rejects_stale_explicit_parameters(wrong):
    messages = history("改查 2027-01-02 实验室1设备1的 08:00-09:00 有空吗？")
    args = dict(date="2027-01-02", lab_id=1, equipment_id=1, start_time="08:00", end_time="09:00")
    call = dict(name=followup.SLOTS, id="t", args=args)
    followup.check_call(messages, AIMessage(content="", tool_calls=[call]), followup.SLOTS)
    args.update(wrong)
    with pytest.raises(BusinessException):
        followup.check_call(messages, AIMessage(content="", tool_calls=[call]), followup.SLOTS)


def test_stream_withholds_pre_query_text(monkeypatch):
    class Events:
        async def astream_events(self, *args, **kwargs):
            for text in ["未查先答", "已核实"]:
                yield dict(event="on_chat_model_stream", data=dict(chunk=AIMessageChunk(content=text)))
                if text == "未查先答":
                    msg = ToolMessage(content="资料", name=followup.DOCS, artifact=["安全规范.md"], tool_call_id="doc")
                    yield dict(event="on_tool_end", name=followup.DOCS, data=dict(output=msg))

    async def collect():
        req = ChatRequest(messages=[dict(role="user", content="化学实验室开放吗？"),
                                    dict(role="assistant", content="请查看开放时间。"),
                                    dict(role="user", content="那能带饮料吗？")])
        return [e async for e in agent_service.stream_agent(1, req, token_version=1)]

    monkeypatch.setattr(agent_service, "build_agent", lambda *a, **kw: Events())
    events = asyncio.run(collect())
    assert [e["type"] for e in events] == ["status", "tool_end", "token", "done"]
    assert events[1]["sources"] == ["安全规范"]
    assert events[2]["content"] == "已核实"
