"""Offline checks for the evaluator. Stub outputs test the grader, never score a model."""
import asyncio
import json

from langchain_core.messages import AIMessage, ToolMessage
import pytest

from app.services import agent_service
from evals.__main__ import load_cases, retrieval
from evals.fixtures import ROOT, calendar, sandbox, snapshot
from evals.live import execute
from evals.score import fields, grade_live, metrics


def test_case_selection_and_invalid_ids():
    path = ROOT / "cases.jsonl"
    dates = calendar()
    assert len(load_cases(path, dates, "tools", [])) == 24
    assert len(load_cases(path, dates, "rag", [])) == 16
    assert len(load_cases(path, dates, "live", [])) == 39
    with pytest.raises(ValueError):
        load_cases(path, dates, "tools", ["R01"])


def test_strict_checks_and_independent_routing():
    obj = {"rows": [{"id": 2, "quantity": 1}, {"id": 1, "quantity": 2}]}
    assert not fields(obj, {"rows.id=1.quantity": 2})
    assert fields(obj, {"rows.id=2.quantity": True})
    assert fields(obj, {"rows.id=99": None})
    case = dict(tool="prepare_cancel_reservation", args={"reservation_id": 11},
                expect={"action_type":"cancel_reservation"}, answer=["确认"])
    ticket = json.dumps(dict(action_type="cancel_reservation", action_id="fake", requires_confirmation=True))
    calls = [(case["tool"], case["args"], ticket)]
    assert not grade_live(case, calls, "请确认")["issues"]
    assert not grade_live(case, calls * 2, "请确认")["routing_ok"]
    assert not grade_live(case, calls, "已取消，请确认")["answer_ok"]
    wrong = [(case["tool"], {"reservation_id": 12}, ticket)]
    assert not grade_live(case, wrong, "请确认")["routing_ok"]
    assert not grade_live(dict(answer=["哪天"]), calls, "哪天")["routing_ok"]


def test_retrieval_cutoff_and_metrics():
    def search(*args, **kwargs):
        return [dict(source="A", score=.45), dict(source="B", score=.4499)]
    row = retrieval(dict(question="q", source="A"), search, .45)
    assert row["sources"] == ["A"] and not row["issues"]
    assert retrieval(dict(question="q", source=None), search, .45)["issues"]
    m = metrics("live", [dict(ms=1, passed=True, answer_ok=True, routing_ok=True),
                         dict(ms=3, passed=False, error="TimeoutError")])
    assert m["passed"] == 1 and m["total"] == 2 and m["errors"] == 1
    assert m["ttft_p50_ms"] is None


def test_graph_harness_replays_one_real_tool():
    class Script:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, history):
            if isinstance(history[-1], ToolMessage):
                assert json.loads(history[-1].content)["available"] is True
                return AIMessage(content="有空，可以预约。")
            return AIMessage(content="", tool_calls=[
                dict(id="test", name="get_availability", args=item["args"])
            ])

    dates = calendar()
    item = load_cases(ROOT / "cases.jsonl", dates, "live", ["T09"])[0]
    with sandbox(dates) as factory:
        before = snapshot(factory)
        graph = agent_service.build_agent(1, llm=Script(), token_version=1, use_async=True)
        row = asyncio.run(execute(graph, item))
        assert not row["issues"] and row["tools"] == ["get_availability"]
        assert row["first_token_ms"] is None
        assert snapshot(factory) == before
