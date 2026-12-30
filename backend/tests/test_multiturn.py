"""脚本回复只验证多轮评测器、实际工具和预算接线，不给模型打分。"""
import json
import sys

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult, LLMResult

from app.config import settings
from app.services import agent_service, llm_limits
from evals.__main__ import load_dialogs, main
from evals.fixtures import ROOT, calendar


def test_select_complete_dialogs():
    path = ROOT / "multiturn.jsonl"
    rows = load_dialogs(path, calendar(), [])
    assert len(rows) == 17
    assert [c["id"] for c in load_dialogs(path, calendar(), ["E"])] == ["PME1", "PME2"]
    with pytest.raises(ValueError):
        load_dialogs(path, calendar(), ["PMA2"])


@pytest.mark.parametrize("groups", [
    "ABCE", pytest.param("D", marks=pytest.mark.rag),
])
def test_scripted_dialogs(monkeypatch, tmp_path, groups):
    dates = calendar()
    cases = load_dialogs(ROOT / "multiturn.jsonl", dates, list(groups))
    replies = {
        "A": ["请问几点？", "已满，推荐 11:00。", "该台工作站有空。",
              "GPU 11:00 至 12:00，请点击确认。", "请点击卡片。"],
        "B": ["预约 #11 待审核。", "#11 待审核，无需重提。", "不支持短信。"],
        "C": ["未找到该编号。", "请确认取消 #11。", "#11 待审核。", "无法取消。"],
        "D": ["根据开放时间，周日不开放。", "禁止带奶茶。", "停止使用，联系管理员，严禁拆修。"],
        "E": ["14:00 请确认。", dates["tomorrow"] + " 08:00 至 20:00。"],
    }
    seen = []

    class Script(BaseChatModel):
        @property
        def _llm_type(self):
            return "offline-dialog"

        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            case = cases[len(seen)]
            key = case["dialog"]
            index = int(case["id"][-1]) - 1
            tools = list(case.get("requires", []))
            if case.get("tool"):
                tools.append(case["tool"])
            if case.get("source"):
                tools.append("search_lab_docs")
            last = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
            assert messages[last].content == case["question"]
            assert [m.content for m in messages[:last] if isinstance(m, AIMessage)] == replies[key][:index]
            n = sum(isinstance(m, ToolMessage) for m in messages[last:])
            if n < len(tools):
                name = tools[n]
                args = {} if name == "get_today" else case.get("args", {})
                if name == "search_lab_docs":
                    # 模拟上游直接复述用户的省略句，必须由后端恢复场所。
                    args = {"query": case["question"]}
                message = AIMessage(content="", tool_calls=[dict(name=name, args=args, id=f"test{n}")])
            else:
                seen.append(case["id"])
                message = AIMessage(content=replies[key][index])
            message.usage_metadata = dict(input_tokens=120, output_tokens=30, total_tokens=150)
            return ChatResult(generations=[ChatGeneration(message=message)])

    monkeypatch.setattr(settings, "LLM_API_KEY", "offline-test-only")
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(llm_limits, "_local", llm_limits.LocalLimits())
    monkeypatch.setattr(agent_service, "create_chat_model", Script)
    monkeypatch.setattr(sys, "argv", ["evals", "live", "--multi-turn", "--out", str(tmp_path),
                                      "--budget-yuan", "1", *[s for g in groups for s in ("--case", g)]])
    result = main()
    raw = (tmp_path / "multi-turn" / "live.json").read_text(encoding="utf8")
    report = json.loads(raw)
    assert result == 0, [(r["id"], r["issues"]) for r in report["cases"] if not r["passed"]]
    assert seen == [c["id"] for c in cases]
    assert set(report["dialogs"]) == set(groups)
    forced = [r["id"] for r in report["cases"] if r.get("required_read")]
    assert forced == (["PMD2", "PMD3"] if groups == "D" else ["PMA2", "PMA3", "PME2"])
    assert report["metrics"]["required_read_count"] == len(forced)
    assert report["metrics"]["evaluation_basis"] == "agent_with_required_reads"
    for key in groups:
        n = len(replies[key])
        assert report["dialogs"][key] == dict(planned=n, ran=n, passed=n)
    assert [r["history_turns"] for r in report["cases"]] == [int(cid[-1])-1 for cid in seen]
    assert [r["id"] for r in report["cases"] if r["new_cards"]] == [
        cid for cid in ("PMA4", "PMC2", "PME1") if cid in seen
    ]
    ledger = json.loads((tmp_path / "eval-budget-ledger.json").read_text(encoding="utf8"))
    assert ledger["settled_requests"] == report["metrics"]["requests"] > len(cases)
    md = (tmp_path / "multi-turn" / "live.md").read_text(encoding="utf8")
    assert all(reply not in raw + md for key in groups for reply in replies[key])


@pytest.mark.parametrize("failure", ["empty", "timeout", "missing"])
def test_interrupted_dialog_stops_without_replaying(monkeypatch, tmp_path, failure):
    class InterruptedGraph:
        async def ainvoke(self, data, config):
            timer = config["callbacks"][0]
            await timer.on_chat_model_start({}, [data["messages"]])
            if failure == "timeout":
                raise TimeoutError("private-error-detail")
            message = AIMessage(content="" if failure == "empty" else "几点？")
            if failure != "missing":
                message.usage_metadata = dict(input_tokens=20, output_tokens=1, total_tokens=21)
            await timer.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]]))
            return {"messages": [*data["messages"], message]}

    monkeypatch.setattr(settings, "LLM_API_KEY", "offline-test-only")
    monkeypatch.setattr(agent_service, "build_agent", lambda *a, **kw: InterruptedGraph())
    monkeypatch.setattr(sys, "argv", ["evals", "live", "--multi-turn", "--out", str(tmp_path),
                                      "--budget-yuan", "1", "--case", "A"])
    assert main() == 1
    raw = (tmp_path / "multi-turn" / "live.json").read_text(encoding="utf8")
    report = json.loads(raw)
    assert "private-error-detail" not in raw
    assert report["planned"] == 5 and len(report["cases"]) == 1
    assert report["dialogs"]["A"] == dict(planned=5, ran=1, passed=0)
    assert not report["cases"][0]["passed"]
    assert report["budget_snapshot"]["requests"] == 1
    assert (report["budget_snapshot"]["held_yuan"] > 0) == (failure != "empty")
