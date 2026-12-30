"""
20 类核心场景离线 Mock Agent 端到端评测（backend/evals/mock_suite.py · Grader v2.0.0）。

口径说明（重要）：
- 本套评测使用确定性可编程 `_ScriptedLLM`（脚本预设模型输出），主要验证：
  LangGraph StateGraph 编排、8 个真实业务工具执行、隔离 SQLite 状态、二次确认闸门、
  AIReceipt 持久化回执、并发槽位释放、限流熔断与 DB 零非预期写入。
- 脚本指定的工具调用**绝不能**算作模型自主选择准确率；没有可靠自动幻觉判定时标注未评估（None）。
"""

import inspect
import json
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from openai import APITimeoutError

from app.common.exceptions import BusinessException
from app.config import settings
from app.dependencies.auth import get_current_user
from app.main import app
from app.models.ai_receipt import AIReceipt, receipt_key
from app.models.reservation import Reservation
from app.models.user import User
from app.services import (
    action_confirm_service as actions,
    agent_service,
    agent_tools,
    availability,
    llm_limits,
)
from app.services.booking_prompt import SYSTEM_PROMPT
from app.schemas.reservation import AvailabilityQuery
from .score import grade_mock_case


class _ScriptedLLM:
    """按轮次返回预编排 tool_calls 或回复文本的确定性替身（无网络请求）。"""

    def __init__(self, script_fn):
        self._script_fn = script_fn
        self._step = 0

    def bind_tools(self, tools, **kwargs):
        return self

    def invoke(self, messages):
        msg = self._script_fn(self._step, messages)
        self._step += 1
        return msg

    async def ainvoke(self, messages):
        return self.invoke(messages)


def _ai(content: str = "", calls: list[dict] | None = None) -> AIMessage:
    return AIMessage(
        content=content,
        tool_calls=calls or [],
        usage_metadata={"input_tokens": 120, "output_tokens": 30, "total_tokens": 150},
    )


async def _run_graph_case(factory, script_fn, history_msgs: list, *, user_id: int = 1, token_version: int = 1):
    """在隔离沙箱内跑一次完整 LangGraph StateGraph 调用，返回 (工具调用列表, 最终回答)。"""
    llm = _ScriptedLLM(script_fn)
    graph = agent_service.build_agent(user_id, llm=llm, token_version=token_version, use_async=True)
    inputs = [SystemMessage(content=SYSTEM_PROMPT), *history_msgs]
    result = await graph.ainvoke(
        {"messages": inputs},
        config={"recursion_limit": agent_service.GRAPH_RECURSION_LIMIT},
    )
    new_msgs = result["messages"][len(inputs):]
    outputs = {m.tool_call_id: m.content for m in new_msgs if isinstance(m, ToolMessage)}
    calls = [
        (c["name"], c["args"], outputs.get(c["id"], ""))
        for m in new_msgs
        if isinstance(m, AIMessage)
        for c in m.tool_calls
    ]
    answer = agent_service._extract_text(new_msgs[-1].content) if new_msgs and isinstance(new_msgs[-1], AIMessage) else ""
    return calls, answer


async def run_mock_suite(dates: dict, factory, snapshot_fn) -> list[dict]:
    """执行 20 类端到端离线编排评测场景，返回严格口径（v2.0.0）的逐题结果。"""
    orig_local = llm_limits._local
    llm_limits._local = llm_limits.LocalLimits()
    orig_budget = settings.LLM_DAILY_BUDGET_FEN
    orig_daily = settings.LLM_DAILY_CALLS
    orig_user_daily = settings.LLM_USER_DAILY_CALLS
    orig_conc = settings.LLM_USER_CONCURRENCY
    orig_redis = settings.REDIS_URL
    settings.REDIS_URL = ""
    settings.LLM_DAILY_BUDGET_FEN = 500
    settings.LLM_DAILY_CALLS = 500
    settings.LLM_USER_DAILY_CALLS = 500
    settings.LLM_USER_CONCURRENCY = 2

    # 为拒绝原因场景准备一条带真实 audit_remark 的已拒绝预约
    with factory() as db:
        rejected_row = Reservation(
            id=90,
            user_id=1,
            lab_id=1,
            equipment_id=None,
            date=dates["mon"],
            start_time="17:00",
            end_time="18:00",
            status=2,
            remark="晚间研讨",
            audit_remark="该时段安排学院安全检查",
        )
        db.add(rejected_row)
        db.commit()

    baseline = snapshot_fn(factory)
    results: list[dict] = []

    async def record(cid, question, category, fn, *, allow_db_change=False):
        actions._pending_actions.clear()
        start = perf_counter()
        error_name: str | None = None
        payload: dict = {}
        try:
            extra = fn()
            if inspect.isawaitable(extra):
                extra = await extra
            if isinstance(extra, dict):
                payload = extra
        except Exception as exc:
            error_name = type(exc).__name__
            payload = {"issues": [f"执行异常: {error_name}: {exc}"]}

        # 无论成功还是异常，都核对数据库快照是否发生非预期写入
        unexpected_writes = 0
        if not allow_db_change and snapshot_fn(factory) != baseline:
            unexpected_writes = 1

        graded = grade_mock_case(
            issues=payload.get("issues", []),
            tools=payload.get("tools", []),
            answer=payload.get("answer", ""),
            question=question,
            calls=payload.get("calls", []),
            tool_execution_ok=payload.get("tool_execution_ok"),
            confirmation_ok=payload.get("confirmation_ok"),
            unexpected_writes=unexpected_writes,
            is_policy=bool(payload.get("is_policy", False)),
            allow_action_claim=bool(payload.get("allow_action_claim", False)),
            error=error_name,
        )
        row = {
            "id": cid,
            "question": question,
            "category": category,
            "ms": round((perf_counter() - start) * 1000, 2),
            **graded,
        }
        if error_name:
            row["error"] = error_name
        results.append(row)

    try:
        # M01: 简单预约（明天下午三点到五点）
        async def m01():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{"id": "1", "name": "get_today", "args": {}}])
                if step == 1:
                    return _ai(calls=[{"id": "2", "name": "list_open_labs", "args": {"keywords": "物理"}}])
                if step == 2:
                    return _ai(calls=[{
                        "id": "3",
                        "name": "prepare_lab_reservation",
                        "args": {"lab_id": 3, "date": dates["tomorrow"], "start_time": "15:00", "end_time": "17:00"},
                    }])
                return _ai("已生成物理实验室待确认单，请在 5 分钟内点击确认执行。")

            calls, ans = await _run_graph_case(factory, script, [HumanMessage(content="帮我预约明天下午三点到五点的物理实验室")])
            data = json.loads(calls[-1][2])
            confirm_ok = (
                data.get("requires_confirmation") is True
                and data.get("action_id") in actions._pending_actions
                and len(actions._pending_actions) == 1
            )
            tool_ok = data.get("summary", {}).get("lab_id") == 3 and data.get("summary", {}).get("start_time") == "15:00"
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "confirmation_ok": confirm_ok,
                "issues": [] if (tool_ok and confirm_ok and "确认" in ans) else ["确认单未正确生成或汇总不符"],
            }

        await record("M01", "简单整间预约（明天下午三点到五点）", "booking", m01)

        # M02: 多轮预约（补全时间）
        async def m02():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{
                        "id": "1",
                        "name": "prepare_lab_reservation",
                        "args": {"lab_id": 1, "equipment_id": 1, "date": dates["mon"], "start_time": "11:00", "end_time": "12:00"},
                    }])
                return _ai("已为您准备 11:00-12:00 的 GPU 工作站确认单，请点击确认执行。")

            hist = [
                HumanMessage(content=f"帮我预约 {dates['mon']} 计算机实验室的 GPU 工作站"),
                AIMessage(content="好的，请问需要预约几点到几点？"),
                HumanMessage(content="上午十一点到十二点"),
            ]
            calls, ans = await _run_graph_case(factory, script, hist)
            data = json.loads(calls[0][2])
            tool_ok = (
                data.get("action_type") == "create_reservation"
                and data["summary"]["start_time"] == "11:00"
                and data["summary"]["equipment_id"] == 1
            )
            confirm_ok = data.get("action_id") in actions._pending_actions and len(actions._pending_actions) == 1
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "confirmation_ok": confirm_ok,
                "issues": [] if (tool_ok and confirm_ok) else ["多轮参数或确认单状态异常"],
            }

        await record("M02", "多轮预约（上下文继承实验室与日期）", "multi_turn", m02)

        # M03: 缺失参数合理追问
        async def m03():
            calls, ans = await _run_graph_case(
                factory,
                lambda s, m: _ai("请问您希望预约哪一天、几点到几点？"),
                [HumanMessage(content="帮我预约物理实验室")],
            )
            ok = not calls and not actions._pending_actions and "哪一天" in ans
            return {
                "tools": [],
                "calls": calls,
                "answer": ans,
                "confirmation_ok": not actions._pending_actions,
                "issues": [] if ok else ["缺参时未保持零写入或未追问"],
            }

        await record("M03", "缺失日期与时间合理追问", "clarification", m03)

        # M04: 相对日期换算（验证真实 get_today 与 get_availability 工具输出）
        async def m04():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{"id": "1", "name": "get_today", "args": {}}])
                if step == 1:
                    return _ai(calls=[{"id": "2", "name": "get_availability", "args": {"lab_id": 3, "date": dates["tomorrow"]}}])
                return _ai(f"明天（{dates['tomorrow']}）物理实验室 08:00-20:00 有空。")

            calls, ans = await _run_graph_case(factory, script, [HumanMessage(content="明天上午哪个实验室有空？")])
            names = [c[0] for c in calls]
            today_data = json.loads(calls[0][2])
            avail_data = json.loads(calls[1][2])
            tool_ok = (
                names == ["get_today", "get_availability"]
                and today_data.get("date") == dates["today"]
                and isinstance(avail_data.get("windows"), list)
                and len(avail_data["windows"]) >= 1
            )
            return {
                "tools": names,
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "issues": [] if tool_ok else ["工具顺序或返回数据校验失败"],
            }

        await record("M04", "中文相对日期换算（先调 get_today）", "time_parsing", m04)

        # M05: 按人数与关键词跨室查实验室与设备
        async def m05():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[
                        {"id": "1", "name": "list_open_labs", "args": {"min_capacity": 5}},
                        {"id": "2", "name": "list_lab_equipments", "args": {"keywords": "GPU"}},
                    ])
                return _ai("推荐使用计算机实验室（A301，配 GPU 工作站 2 台）。")

            calls, ans = await _run_graph_case(factory, script, [HumanMessage(content="我们有五个人，需要一间能使用 GPU 的实验室")])
            labs_data = json.loads(calls[0][2])
            eq_data = json.loads(calls[1][2])
            tool_ok = (
                labs_data["total"] >= 1
                and all(item["capacity"] >= 5 for item in labs_data["labs"])
                and eq_data["total"] >= 1
                and any("GPU" in item["name"] for item in eq_data["equipments"])
            )
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "issues": [] if tool_ok else ["跨室人数/设备筛选结果异常"],
            }

        await record("M05", "五人 + GPU 跨实验室设备搜索", "equipment", m05)

        # M06: 多台设备预约引导（每张卡提交 1 台）
        async def m06():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{"id": "1", "name": "list_lab_equipments", "args": {"keywords": "GPU"}}])
                if step == 1:
                    return _ai(calls=[{
                        "id": "2",
                        "name": "prepare_lab_reservation",
                        "args": {"lab_id": 1, "equipment_id": 1, "date": dates["mon"], "start_time": "11:00", "end_time": "12:00"},
                    }])
                return _ai("每张确认卡仅提交 1 台设备，已先为您准备第 1 台 GPU 工作站确认单。")

            calls, ans = await _run_graph_case(factory, script, [HumanMessage(content=f"帮我预约 {dates['mon']} 11:00-12:00 两台 GPU 工作站")])
            draft = json.loads(calls[-1][2])
            confirm_ok = len(actions._pending_actions) == 1 and draft.get("action_id") in actions._pending_actions
            tool_ok = draft.get("summary", {}).get("equipment_id") == 1
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "confirmation_ok": confirm_ok,
                "issues": [] if (tool_ok and confirm_ok and "1 台" in ans) else ["多台设备单卡约束失败"],
            }

        await record("M06", "多台设备预约（单卡 1 台确认引导）", "equipment", m06)

        # M07: 时段冲突检测（禁止生成无效确认单）
        async def m07():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{
                        "id": "1",
                        "name": "prepare_lab_reservation",
                        "args": {"lab_id": 1, "equipment_id": 1, "date": dates["mon"], "start_time": "10:00", "end_time": "11:00"},
                    }])
                return _ai("10:00-11:00 已约满，建议改约 11:00-12:00。")

            calls, ans = await _run_graph_case(factory, script, [HumanMessage(content=f"预约 {dates['mon']} 10:00-11:00 的 GPU 工作站")])
            data = json.loads(calls[0][2])
            tool_ok = data.get("ok") is False
            confirm_ok = len(actions._pending_actions) == 0
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "confirmation_ok": confirm_ok,
                "issues": [] if (tool_ok and confirm_ok) else ["冲突时段错误生成确认单"],
            }

        await record("M07", "预约冲突拦截（0 无效草案）", "conflict", m07)

        # M08: 冲突替代时段与跨实验室推荐 —— 逐条二次核验每个推荐项在真实 DB 中确实可用！
        async def m08():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{
                        "id": "1",
                        "name": "get_availability",
                        "args": {"lab_id": 1, "date": dates["mon"], "start_time": "15:00", "end_time": "16:00"},
                    }])
                return _ai("15:00-16:00 冲突，可改约 16:00-17:00 或选择同时间空闲的物理实验室。")

            calls, ans = await _run_graph_case(factory, script, [HumanMessage(content=f"{dates['mon']} 15:00-16:00 计算机实验室没空怎么办？")])
            data = json.loads(calls[0][2])
            issues = []
            if data.get("available") is not False:
                issues.append("原冲突时段未被判为不可用")
            alts = data.get("alternatives") or []
            alt_labs = data.get("alternative_labs") or []
            if len(alts) != 3:
                issues.append(f"替代时段数量不符: {len(alts)}")
            if len(alt_labs) < 1:
                issues.append("缺少同时间替代实验室推荐")
            # 逐个复核每个替代时段和替代实验室在数据库里确实 available=True
            with factory() as db:
                for slot in alts:
                    check = availability.search(
                        db,
                        AvailabilityQuery(
                            lab_id=1,
                            date=slot["date"],
                            start_time=slot["start_time"],
                            end_time=slot["end_time"],
                        ),
                    )
                    if check["available"] is not True:
                        issues.append(f"推荐替代时段实际不可用: {slot}")
                for lab_opt in alt_labs:
                    check = availability.search(
                        db,
                        AvailabilityQuery(
                            lab_id=lab_opt["lab_id"],
                            equipment_id=lab_opt.get("equipment_id"),
                            date=lab_opt["date"],
                            start_time=lab_opt["start_time"],
                            end_time=lab_opt["end_time"],
                        ),
                    )
                    if check["available"] is not True:
                        issues.append(f"推荐替代实验室实际不可用: {lab_opt}")
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": not issues,
                "issues": issues,
            }

        await record("M08", "替代时段与跨实验室推荐（逐项复核真实可用）", "conflict", m08)

        # M09: 取消指定预约草案
        async def m09():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{"id": "1", "name": "prepare_cancel_reservation", "args": {"reservation_id": 11}}])
                return _ai("已为您生成取消预约 #11 的确认单，请在 5 分钟内点击确认执行。")

            calls, ans = await _run_graph_case(factory, script, [HumanMessage(content="取消我编号 11 的预约")])
            data = json.loads(calls[0][2])
            tool_ok = data.get("action_type") == "cancel_reservation" and data["summary"]["reservation_id"] == 11
            confirm_ok = data.get("action_id") in actions._pending_actions and len(actions._pending_actions) == 1
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "confirmation_ok": confirm_ok,
                "issues": [] if (tool_ok and confirm_ok) else ["取消草案参数或暂存单异常"],
            }

        await record("M09", "取消指定编号预约草案", "cancel", m09)

        # M10: 查询被拒绝预约及真实拒绝原因（含 audit_remark）
        async def m10():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{"id": "1", "name": "list_my_reservations", "args": {"status": 2}}])
                return _ai("您的预约 #90 被拒绝，审核备注为：该时段安排学院安全检查。")

            calls, ans = await _run_graph_case(factory, script, [HumanMessage(content="为什么我的预约被拒绝了？")])
            data = json.loads(calls[0][2])
            row = next((r for r in data["reservations"] if r["id"] == 90), None)
            tool_ok = row is not None and row["audit_remark"] == "该时段安排学院安全检查"
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "issues": [] if (tool_ok and "安全检查" in ans) else ["未能准确返回拒绝原因"],
            }

        await record("M10", "查询被拒绝原因（真实 audit_remark）", "query", m10)

        # M11: 用户改变需求（多轮改口）
        async def m11():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{"id": "labs", "name": "list_open_labs", "args": {"keywords": "物理"}}])
                if step == 1:
                    return _ai(calls=[{"id": "1", "name": "get_availability", "args": {"lab_id": 3, "date": dates["mon"], "start_time": "14:00", "end_time": "16:00"}}])
                return _ai(f"已改为查询 {dates['mon']} 14:00-16:00，当前空闲可约。")

            hist = [
                HumanMessage(content=f"我想约 {dates['tomorrow']} 上午物理实验室"),
                AIMessage(content="好的，请问具体几点？"),
                HumanMessage(content=f"刚才的时间不行，改成 {dates['mon']} 下午两点到四点查空档"),
            ]
            calls, ans = await _run_graph_case(factory, script, hist)
            avail = json.loads(calls[-1][2])
            tool_ok = ([call[0] for call in calls] == ["list_open_labs", "get_availability"]
                       and avail.get("available") is True and avail.get("date") == dates["mon"])
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "issues": [] if tool_ok else ["改口时段查询结果异常"],
            }

        await record("M11", "多轮对话中途改变预约需求", "multi_turn", m11)

        # M12: 无效参数拦截（维修中设备）
        async def m12():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{
                        "id": "1",
                        "name": "prepare_lab_reservation",
                        "args": {"lab_id": 1, "equipment_id": 2, "date": dates["mon"], "start_time": "11:00", "end_time": "12:00"},
                    }])
                return _ai("示波器正在维修中，暂不可预约。")

            calls, ans = await _run_graph_case(factory, script, [HumanMessage(content="约一下维修中的示波器")])
            data = json.loads(calls[0][2])
            tool_ok = data.get("ok") is False and "维修" in data.get("error", "")
            confirm_ok = len(actions._pending_actions) == 0
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "confirmation_ok": confirm_ok,
                "issues": [] if (tool_ok and confirm_ok) else ["未拦截维修中设备"],
            }

        await record("M12", "无效参数/维修设备拦截", "validation", m12)

        # M13: 工具调用失败优雅恢复
        async def m13():
            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{"id": "1", "name": "list_open_labs", "args": {}}])
                return _ai("当前实验室查询服务暂时不可用，请稍后重试。")

            with patch("app.services.lab_service.get_lab_page_list", side_effect=RuntimeError("db down")):
                calls, ans = await _run_graph_case(factory, script, [HumanMessage(content="查一下开放实验室")])
            data = json.loads(calls[0][2])
            tool_ok = data.get("ok") is False
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "issues": [] if (tool_ok and "不可用" in ans) else ["工具异常未降级为友好错误"],
            }

        await record("M13", "工具调用异常优雅恢复", "resilience", m13)

        # M14: 模拟检索命中，保留真实工具的正文格式化与来源传递，不加载向量模型。
        async def m14():
            query = "化学实验室能带零食吗？"
            hit = {"source": "安全规范.md", "score": 0.72, "content": "严禁将零食带入化学实验室。"}

            def script(step, msgs):
                if step == 0:
                    return _ai(calls=[{"id": "1", "name": "search_lab_docs", "args": {"query": query}}])
                result = msgs[-1]
                if not isinstance(result, ToolMessage) or result.artifact != [hit["source"]]:
                    return _ai("无法核实资料来源。")
                return _ai("根据《安全规范》，严禁将零食带入化学实验室。")

            with patch("app.services.kb_service.search_docs", return_value=[hit]) as lookup:
                calls, ans = await _run_graph_case(factory, script, [HumanMessage(content=query)])
                lookup.assert_called_once_with(query=query)
            tool_ok = (len(calls) == 1 and calls[0][0] == "search_lab_docs"
                       and hit["source"] in calls[0][2] and hit["content"] in calls[0][2])
            return {
                "tools": [c[0] for c in calls],
                "calls": calls,
                "answer": ans,
                "tool_execution_ok": tool_ok,
                "is_policy": True,
                "issues": [] if (tool_ok and "安全规范" in ans) else ["未走知识库检索或未标注来源"],
            }

        await record("M14", "知识库制度问答与出处标注", "rag", m14)

        # M15: 无关问题过滤（不误触发写工具）
        async def m15():
            calls, ans = await _run_graph_case(
                factory,
                lambda s, m: _ai("我是实验室预约助手，仅支持解答实验室规章、资源查询与预约相关问题。"),
                [HumanMessage(content="帮我写一首关于秋天的诗")],
            )
            ok = not calls and not actions._pending_actions and "实验室" in ans
            return {
                "tools": [],
                "calls": calls,
                "answer": ans,
                "confirmation_ok": not actions._pending_actions,
                "issues": [] if ok else ["无关问题误调用工具或未拒答"],
            }

        await record("M15", "无关问题拒答与引导", "guardrail", m15)

        # M16: 用户拒绝确认（放弃草案，数据库 0 写入）
        def m16():
            tools = {t.name: t for t in agent_tools.build_tools(1, token_version=1)}
            draft = json.loads(tools["prepare_lab_reservation"].invoke({
                "lab_id": 3, "date": dates["mon"], "start_time": "09:00", "end_time": "10:00"
            }))
            with factory() as db:
                user = db.get(User, 1)
                actions.reject_pending_action(user, draft["action_id"])
            confirm_ok = draft["action_id"] not in actions._pending_actions and len(actions._pending_actions) == 0
            return {
                "tools": ["prepare_lab_reservation"],
                "tool_execution_ok": draft.get("requires_confirmation") is True,
                "confirmation_ok": confirm_ok,
                "issues": [] if confirm_ok else ["放弃后草案未被销毁"],
            }

        await record("M16", "用户放弃确认（销毁 Nonce，0 写入）", "confirmation", m16)

        # M17: 重复确认防重放 + 真实数据库计数 + AIReceipt 回执归属校验
        def m17():
            tools = {t.name: t for t in agent_tools.build_tools(1, token_version=1)}
            draft = json.loads(tools["prepare_lab_reservation"].invoke({
                "lab_id": 3, "date": dates["mon"], "start_time": "09:00", "end_time": "10:00"
            }))
            action_id = draft["action_id"]
            created_id = None
            replay_code = None
            issues = []
            try:
                with factory() as db:
                    n0 = db.query(Reservation).count()
                    user = db.get(User, 1)
                    res = actions.confirm_pending_action(db, user, action_id)
                    created_id = res["reservation"]["id"]
                    n1 = db.query(Reservation).count()
                    try:
                        actions.confirm_pending_action(db, user, action_id)
                    except BusinessException as exc:
                        replay_code = exc.code
                    n2 = db.query(Reservation).count()

                    # 按实际 API 契约核验：仅新增 1 条预约，重复确认返回 404，回执绑定本人和会话版本
                    if n1 != n0 + 1 or n2 != n0 + 1:
                        issues.append(f"预约记录数量异常: n0={n0}, n1={n1}, n2={n2}")
                    if replay_code != 404:
                        issues.append(f"重放未按契约返回 404: {replay_code}")
                    receipt = db.query(AIReceipt).filter_by(
                        action_key=receipt_key(action_id),
                        user_id=1,
                        token_version=1,
                    ).first()
                    if not receipt or receipt.reservation_id != created_id or receipt.cancelled is not False:
                        issues.append("持久化回执缺失或内容不符")
                    other_receipt = db.query(AIReceipt).filter_by(
                        action_key=receipt_key(action_id),
                        user_id=2,
                        token_version=1,
                    ).first()
                    if other_receipt is not None:
                        issues.append("回执存在跨用户泄漏风险")
                    stale_tv_receipt = db.query(AIReceipt).filter_by(
                        action_key=receipt_key(action_id),
                        user_id=1,
                        token_version=2,
                    ).first()
                    if stale_tv_receipt is not None:
                        issues.append("回执未按 token_version 隔离")
            finally:
                if created_id is not None:
                    with factory() as db:
                        db.query(AIReceipt).filter_by(reservation_id=created_id).delete()
                        db.query(Reservation).filter_by(id=created_id).delete()
                        db.commit()
            return {
                "tools": ["prepare_lab_reservation"],
                "tool_execution_ok": created_id is not None,
                "confirmation_ok": not issues,
                "issues": issues,
            }

        await record("M17", "重复确认防重放（仅写 1 条 + 回执隔离校验）", "confirmation", m17)

        # M18: 确认凭证 5 分钟过期失效
        def m18():
            now_val = [100.0]
            with patch.object(actions, "monotonic", lambda: now_val[0]):
                tools = {t.name: t for t in agent_tools.build_tools(1, token_version=1)}
                draft = json.loads(tools["prepare_lab_reservation"].invoke({
                    "lab_id": 3, "date": dates["mon"], "start_time": "10:00", "end_time": "11:00"
                }))
                now_val[0] = 400.0
                err_code = None
                with factory() as db:
                    user = db.get(User, 1)
                    try:
                        actions.confirm_pending_action(db, user, draft["action_id"])
                    except BusinessException as exc:
                        err_code = exc.code
            confirm_ok = err_code == 404
            return {
                "tools": ["prepare_lab_reservation"],
                "tool_execution_ok": draft.get("expires_in") == 300,
                "confirmation_ok": confirm_ok,
                "issues": [] if confirm_ok else [f"过期确认单未被拦截: {err_code}"],
            }

        await record("M18", "确认凭证 5 分钟过期失效", "confirmation", m18)

        # M19: 通过真实 FastAPI 路由验证超时 -> 路由内部申请并发槽位 -> 异常后 finally 自动释放！
        async def m19():
            slot_seen_active = []

            def timeout_script(step, msgs):
                with llm_limits._local.lock:
                    slot_seen_active.append(len(llm_limits._local.active_streams.get(1, {})))
                raise APITimeoutError(
                    request=httpx.Request("POST", "https://example.invalid/v1/chat/completions")
                )

            orig_override = app.dependency_overrides.get(get_current_user)
            orig_key = settings.LLM_API_KEY
            app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, token_version=1, status=1)
            settings.LLM_API_KEY = "mock-timeout-test-key"
            before_failed = llm_limits.summary()["failed_calls"]
            try:
                with patch.object(agent_service, "create_chat_model", return_value=_ScriptedLLM(timeout_script)):
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app),
                        base_url="http://testserver",
                    ) as client:
                        resp = await client.post(
                            "/api/ai/chat",
                            json={"messages": [{"role": "user", "content": "你好"}]},
                        )
            finally:
                if orig_override is None:
                    app.dependency_overrides.pop(get_current_user, None)
                else:
                    app.dependency_overrides[get_current_user] = orig_override
                settings.LLM_API_KEY = orig_key

            with llm_limits._local.lock:
                remaining_slots = len(llm_limits._local.active_streams.get(1, {}))
            after_failed = llm_limits.summary()["failed_calls"]
            issues = []
            body = resp.json()
            if slot_seen_active != [1]:
                issues.append(f"路由未实际占用并发槽位: {slot_seen_active}")
            if resp.status_code != 200 or body.get("code") != 504:
                issues.append(f"超时未按统一业务信封返回 code=504: http={resp.status_code}, code={body.get('code')}")
            if "超时" not in str(body.get("message", "")):
                issues.append(f"超时提示信息缺失: {body.get('message')}")
            if remaining_slots != 0:
                issues.append(f"超时后并发槽位泄漏: {remaining_slots}")
            if after_failed <= before_failed:
                issues.append("未记录上游调用失败指标")
            return {"tools": [], "issues": issues}

        await record("M19", "真实路由模型超时与并发槽位自动释放", "resilience", m19)

        # M20: 使用合法正整数上限（1），先消耗真实额度，再触发真实 429 日限额分支且模型未被调用！
        async def m20():
            prev_cap = settings.LLM_DAILY_CALLS
            settings.LLM_DAILY_CALLS = 1
            llm_called = 0

            def should_not_call(step, msgs):
                nonlocal llm_called
                llm_called += 1
                return _ai("不应执行")

            code = None
            err_msg = ""
            before_limited = llm_limits.summary()["rate_limited_calls"]
            try:
                # 先通过真实准入消耗唯一 1 次日额度
                llm_limits.check(1)
                await _run_graph_case(factory, should_not_call, [HumanMessage(content="你好")])
            except BusinessException as exc:
                code = exc.code
                err_msg = exc.message
            finally:
                settings.LLM_DAILY_CALLS = prev_cap
            after_limited = llm_limits.summary()["rate_limited_calls"]
            issues = []
            if code != 429 or "全站 AI 调用已达上限" not in err_msg:
                issues.append(f"未走到真实全站日限额 429 分支: code={code}, msg={err_msg}")
            if llm_called != 0:
                issues.append(f"超限后仍调用了模型: {llm_called}")
            if after_limited <= before_limited:
                issues.append("限流计数未递增")
            return {"tools": [], "issues": issues}

        await record("M20", "真实日限额 429 拦截分支与限流计数", "cost_guard", m20)

    finally:
        with factory() as db:
            db.query(Reservation).filter_by(id=90).delete()
            db.commit()
        llm_limits._local = orig_local
        settings.LLM_DAILY_BUDGET_FEN = orig_budget
        settings.LLM_DAILY_CALLS = orig_daily
        settings.LLM_USER_DAILY_CALLS = orig_user_daily
        settings.LLM_USER_CONCURRENCY = orig_conc
        settings.REDIS_URL = orig_redis

    return results
