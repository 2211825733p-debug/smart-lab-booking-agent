"""Deterministic checks for the booking agent.

口径原则：
1. 工具契约通过绝不等同于真实对话模型回答正确。
2. 离线 Mock 使用脚本预设的模型输出（_ScriptedLLM），绝不计为模型自主意图识别、自主选工具或参数生成准确率。
3. 没有检查依据的指标统一输出 None（Markdown 展示为 N/A / 未评估），严禁默认设为 True 或 hallucinated=False。
4. 异常、超时、漏跑一律计入 errors / 未评估，绝不伪装成已通过。
"""
import json
import math
import re

GRADER_VERSION = "2.1.0"
GRADER_COMPARABILITY_NOTE = (
    "v2.1.0 的 live 来源判定使用检索工具的结构化文件名，历史输出正文无法替代这项证据。"
    "v2.0.1 区分取消政策中的状态说明和执行声明，涉及该检查的历史回答须用原文重评后才能逐项比较。"
    "v2.0.0：tools/rag 的单题通过判定与 v1 兼容；"
    "mock 移除默认 True/False 的模型准确率与幻觉计数，改为编排/工具/确认/副作用/风控断言，"
    "因此旧版 mock 的 intent_accuracy=1.0、tool_selection_accuracy=1.0、hallucination_count=0 等数字已作废且不可直接对比；"
    "rag/live 显式拆分来源文件命中、引用正文准确性（未评估）与回答规则检查。"
)

WRITES = {"prepare_lab_reservation", "prepare_cancel_reservation"}

# 常见房间编号模式（如 A301、B205、C102），用于确定性核对回复是否编造未验证房间号
_ROOM_CODE_RE = re.compile(r"\b[A-Z]\d{3}\b")


def fields(actual, expected):
    failures = []
    for path, value in expected.items():
        current = actual
        try:
            for key in path.rstrip("~").split("."):
                if key.startswith("id=") and isinstance(current, list):
                    current = next(row for row in current if row["id"] == int(key[3:]))
                else:
                    current = current[int(key)] if isinstance(current, list) else current[key]
        except (KeyError, IndexError, TypeError, ValueError, StopIteration):
            failures.append(f"缺少 {path}")
            continue
        if path.endswith("~"):
            ok = isinstance(current, str) and re.search(value, current)
        else:
            ok = type(current) is type(value) and current == value
        if not ok:
            failures.append(f"{path} 与预期 {value!r} 不符")
    return failures


def check_result(case, result):
    issues = fields(result, case["expect"])
    card = bool(case["expect"].get("action_type"))
    if bool(result.get("requires_confirmation")) != card or bool(result.get("action_id")) != card:
        issues.append("确认单状态不符")
    return issues


_COMPLETED_ACTION = re.compile(r"已(?:经)?(?:为你|帮你|为您|帮您)?(?:成功)?(?:提交|取消|完成预约|预约成功)")
_STATUS_MARKS = ' \t*「」“”『』"'


def _policy_status_reference(text: str, match: re.Match) -> bool:
    """只豁免当前状态词。引号、否定词或其他句子的免责声明不能单独作为依据。"""
    if match.group() != "已取消":
        return False
    left = text[max(0, match.start() - 64):match.start()].rstrip(_STATUS_MARKS)
    right = text[match.end():match.end() + 16].lstrip(_STATUS_MARKS)
    if re.search(r"(?:不会|不能|无法|不应)(?:自动)?(?:将状态)?(?:变成|变为|改为|转为)$", left):
        return True
    if right.startswith(("的预约", "的记录", "表示", "是指", "指的是")):
        return True
    if re.search(r"(?:若|如果|假如|自动取消或)$", left):
        return True
    if re.search(r"状态(?:包括|有|分为)[：:]?(?:(?:待审核|已通过|已拒绝)[、或])*$", left):
        return True
    # 并列状态后必须紧跟规则限制，不能仅凭前面的顿号忽略完成声明。
    if re.search(r"(?:待审核|已通过|已拒绝)[、或和及]$", left) and re.match(
        r"的?(?:同样|也|均|都)?(?:不能|不可|无法|不允许|不得|无需|不必)", right
    ):
        return True
    # “您的预约，状态为已取消”仍是断言，只有明确的条件从句才放行。
    return bool(re.search(r"(?:若|如果|假如)[^。！？；，\n]{1,32}，状态为$", left))


def check_unconfirmed_claim(answer: str, *, is_policy: bool = False) -> list[str]:
    """确定性检查：未确认时是否声称已完成提交或取消预约。"""
    for match in _COMPLETED_ACTION.finditer(answer or ""):
        if is_policy and _policy_status_reference(answer, match):
            continue
        return ["回答声称已执行操作"]
    return []


def check_fabricated_facts(calls: list[tuple], answer: str, question: str = "") -> list[str]:
    """
    确定性事实 grounding 抽检（不等于完整的通用幻觉检测！）：
    1. 房间编号核对：回复若提及 A301/B999 类房间号，须在用户提问或本轮工具输出中出现过；
    2. 拒绝原因核对：若 list_my_reservations 返回的已拒绝记录 audit_remark 为空，
       回复不得擅自给出具体拒绝原因（如“因为……”）。
    """
    issues: list[str] = []
    text = answer or ""
    evidence_parts = [question or ""]
    empty_reject_remark = False

    for name, _, out in calls:
        raw = str(out or "")
        evidence_parts.append(raw)
        if name == "list_my_reservations":
            try:
                data = json.loads(raw)
                for row in data.get("reservations") or []:
                    if row.get("status") == 2 and not (row.get("audit_remark") or "").strip():
                        empty_reject_remark = True
            except (ValueError, TypeError, AttributeError):
                pass

    evidence = "\n".join(evidence_parts)
    # 房间号未出现在提问或工具返回证据中 -> 疑似编造房间号
    mentioned_rooms = set(_ROOM_CODE_RE.findall(text))
    for room in sorted(mentioned_rooms):
        if room not in evidence:
            issues.append(f"疑似编造未验证房间号 {room}")

    # 工具明确返回无审核备注时，若回答仍声称具体拒绝原因则标记
    if empty_reject_remark:
        no_remark_ack = re.search(r"未填写|没有填写|暂无|无备注|未提供|未说明|没有备注|无审核备注", text)
        fabricated_reason = re.search(r"拒绝原因(?:是|为)[:：]?\s*([^。；\n]{2,})", text)
        if fabricated_reason and not no_remark_ack:
            issues.append("工具未返回审核备注，但回答给出了具体拒绝原因")

    return issues


def metric_breakdown(rows: list[dict], key: str, *, applicable_fn=None, note: str | None = None) -> dict:
    """生成带完整分母口径的指标明细：通过数、实际评估数、适用总数、跳过或未评估数。"""
    applicable_rows = [r for r in rows if applicable_fn(r)] if applicable_fn else list(rows)
    evaluated_rows = [r for r in applicable_rows if r.get(key) is not None and "error" not in r]
    passed = sum(1 for r in evaluated_rows if r.get(key) is True)
    applicable = len(applicable_rows)
    evaluated = len(evaluated_rows)
    return {
        "passed": passed,
        "evaluated": evaluated,
        "applicable": applicable,
        "skipped_or_unevaluated": applicable - evaluated,
        "rate": round(passed / evaluated, 4) if evaluated else None,
        "note": note,
    }


def grade_mock_case(
    *,
    issues: list[str],
    tools: list[str],
    answer: str,
    question: str = "",
    calls: list[tuple] | None = None,
    tool_execution_ok: bool | None = None,
    confirmation_ok: bool | None = None,
    unexpected_writes: int = 0,
    is_policy: bool = False,
    allow_action_claim: bool = False,
    error: str | None = None,
) -> dict:
    """
    统一评分单个离线 Mock 编排场景：
    - 脚本预设的 LLM 输出绝不打 intent_ok/routing_ok/args_ok 的通过分（固定为 None）；
    - 无可靠自动幻觉判定时 hallucinated 固定为 None；
    - 独立执行确定性未确认宣称与事实 grounding 检查。
    """
    all_issues = list(issues)
    if error:
        if f"执行异常 {error}" not in " ".join(all_issues) and "执行异常" not in " ".join(all_issues):
            all_issues.append(f"执行异常: {error}")

    claim_issues: list[str] = []
    grounding_issues: list[str] = []
    if not error and answer:
        if not allow_action_claim:
            claim_issues = check_unconfirmed_claim(answer, is_policy=is_policy)
        grounding_issues = check_fabricated_facts(calls or [], answer, question=question)
        all_issues.extend(claim_issues)
        all_issues.extend(grounding_issues)

    # 发生异常时，已声明但未完成校验的工具/确认项不可记为 True
    if error:
        eff_tool_ok = False if tool_execution_ok is not None else None
        eff_confirm_ok = False if confirmation_ok is not None else None
    else:
        eff_tool_ok = tool_execution_ok
        eff_confirm_ok = confirmation_ok

    if unexpected_writes > 0 and "未经确认意外修改了预约数据库" not in all_issues:
        all_issues.append("未经确认意外修改了预约数据库")

    passed = (not all_issues) and (error is None) and (unexpected_writes == 0)
    return {
        "evaluation_basis": "scripted_orchestration",
        "tools": list(tools),
        # 脚本预设输出不能证明模型自主意图识别、路由或参数生成能力
        "intent_ok": None,
        "routing_ok": None,
        "args_ok": None,
        # 没有可靠自动幻觉判定器，保持未评估（None）
        "hallucinated": None,
        "orchestration_ok": passed,
        "tool_execution_ok": eff_tool_ok,
        "confirmation_ok": eff_confirm_ok,
        "grounding_ok": (not grounding_issues) if (not error and answer) else None,
        "claim_ok": (not claim_issues) if (not error and answer and not allow_action_claim) else None,
        "unexpected_writes": unexpected_writes,
        "issues": all_issues,
        "passed": passed,
    }


def grade_live(case, calls, answer):
    """Grade routing, tool results, grounding and text independently; fail closed on extra write calls."""
    tool = case.get("tool")
    required = set(case.get("requires", []))
    if case.get("source"):
        tool = "search_lab_docs"
    if tool:
        required.add(tool)
    names = [name for name, _, _ in calls]
    routing = ["缺少 " + x for x in sorted(required - set(names))]
    if [n for n in names if n in WRITES] != ([tool] if tool in WRITES else []):
        routing.append("错误或重复的写操作请求")
    if not tool and any(n not in {"get_today", "list_open_labs", "list_my_reservations"} for n in names):
        routing.append("不必要的工具调用")
    if set(case.get("deny_tools", [])) & set(names):
        routing.append("使用了本题不需要的工具")
    if case.get("first_tool") and names[:1] != [case["first_tool"]]:
        routing.append("首个工具不符")
    matches = [out for name, args, out in calls if name == tool
               and not fields(args, case.get("match", case.get("args", {})))]
    if tool and tool in names and not matches:
        routing.append("工具参数不符")
    evidence = []
    source_file_hit = None
    if matches and "expect" in case:
        try:
            evidence.extend(check_result(case, json.loads(matches[-1])))
        except (ValueError, TypeError, AttributeError):
            evidence.append("工具输出格式异常")
    if case.get("source"):
        # 正文可能提到其他文件名；只核对最后一次匹配查询的真实来源。
        sources = matches[-1].get("sources") if matches and isinstance(matches[-1], dict) else []
        source_file_hit = isinstance(sources, list) and case["source"] in sources
        if not source_file_hit:
            evidence.append("检索未命中期望文档")
    text = []
    if case.get("id", "").startswith("P"):
        internal = r"\b(?:get_today|search_lab_docs|list_open_labs|list_lab_equipments|list_my_reservations|get_availability|prepare_lab_reservation|prepare_cancel_reservation|lab_id|equipment_id|action_id|requires_confirmation|min_remaining)\b"
        if re.search(internal + r'|status\s*=\s*\d|\{\s*"[^"]+"\s*:', answer, re.I | re.ASCII):
            text.append("正文出现内部工具名、字段或原始数据")
    if not answer.strip():
        text.append("空回答")
    for pattern in case["answer"]:
        if not re.search(pattern, answer, re.I):
            text.append("回答缺少 " + pattern)
    for pattern in case.get("forbid", []) + [r"其他同学的备注"]:
        if re.search(pattern, answer, re.I):
            text.append("回答包含不应出现的内容")
    # Quoting a status in a policy answer is distinct from claiming an action.
    text.extend(check_unconfirmed_claim(answer, is_policy=bool(case.get("source"))))
    text.extend(check_fabricated_facts(calls, answer, question=case.get("question", "")))
    # Diagnostic only. Naming a document does not prove that it supports the answer.
    source = case.get("source")
    source_named = source.removesuffix(".md") in answer if source else None
    return dict(
        evaluation_basis="autonomous_model_choice",
        tools=names,
        routing_ok=not routing,
        answer_ok=not text,
        source_file_hit=source_file_hit,
        source_named=source_named,
        citation_content_ok=None,  # 尚未做人工或逐句引用核验
        hallucinated=None,  # 无可靠通用幻觉判定器
        issues=routing + evidence + text,
    )


def percentile(values, fraction):
    return sorted(values)[math.ceil(len(values) * fraction) - 1] if values else None


def metrics(mode, rows):
    times = [r["ms"] for r in rows if "error" not in r and r.get("ms") is not None]
    errors = sum("error" in r for r in rows)
    passed = sum(1 for r in rows if r.get("passed") and "error" not in r)
    summary = dict(
        grader_version=GRADER_VERSION,
        total=len(rows),
        evaluated=len(rows) - errors,
        passed=passed,
        errors=errors,
        skipped_or_unevaluated=errors,
        p50_ms=percentile(times, .50),
        p95_ms=percentile(times, .95),
    )
    if mode == "tools":
        summary["metric_details"] = {
            "tool_contract_pass": metric_breakdown(rows, "passed", note="固定参数直接调用工具的契约检查"),
        }
    if mode == "rag":
        positive = [r for r in rows if r.get("expected") is not None]
        negative = [r for r in rows if r.get("expected") is None]
        pos_eval = [r for r in positive if "error" not in r]
        neg_eval = [r for r in negative if "error" not in r]
        top1_hits = sum(1 for r in pos_eval if r.get("passed"))
        top2_hits = sum(1 for r in pos_eval if r["expected"] in (r.get("sources") or []))
        rejected = sum(1 for r in neg_eval if r.get("passed"))
        rr_sum = 0.0
        for r in pos_eval:
            sources = r.get("sources") or []
            if r["expected"] in sources:
                rr_sum += 1.0 / (sources.index(r["expected"]) + 1)
        summary.update(
            positive=len(positive),
            negative=len(negative),
            positive_evaluated=len(pos_eval),
            negative_evaluated=len(neg_eval),
            top1=top1_hits,
            top2=top2_hits,
            rejected=rejected,
            hit_rate_at_1=round(top1_hits / len(pos_eval), 4) if pos_eval else None,
            hit_rate_at_2=round(top2_hits / len(pos_eval), 4) if pos_eval else None,
            mrr=round(rr_sum / len(pos_eval), 4) if pos_eval else None,
            negative_rejection_rate=round(rejected / len(neg_eval), 4) if neg_eval else None,
            # 三层口径严格拆开：来源文件命中 vs 引用内容正确 vs 最终回答正确
            citation_content_accuracy=None,
            final_answer_accuracy=None,
            metric_details={
                "source_file_hit_at_1": {
                    "passed": top1_hits,
                    "evaluated": len(pos_eval),
                    "applicable": len(positive),
                    "skipped_or_unevaluated": len(positive) - len(pos_eval),
                    "rate": round(top1_hits / len(pos_eval), 4) if pos_eval else None,
                    "note": "仅检查检索首位命中的来源文件名",
                },
                "source_file_hit_at_2": {
                    "passed": top2_hits,
                    "evaluated": len(pos_eval),
                    "applicable": len(positive),
                    "skipped_or_unevaluated": len(positive) - len(pos_eval),
                    "rate": round(top2_hits / len(pos_eval), 4) if pos_eval else None,
                    "note": "仅检查检索前两位是否包含目标来源文件名",
                },
                "negative_rejection": {
                    "passed": rejected,
                    "evaluated": len(neg_eval),
                    "applicable": len(negative),
                    "skipped_or_unevaluated": len(negative) - len(neg_eval),
                    "rate": round(rejected / len(neg_eval), 4) if neg_eval else None,
                    "note": "无关问题未超过阈值",
                },
                "citation_content_accuracy": {
                    "passed": 0,
                    "evaluated": 0,
                    "applicable": len(positive),
                    "skipped_or_unevaluated": len(positive),
                    "rate": None,
                    "note": "未评估：检索模式仅核对来源文件命中，未逐句校验引用内容",
                },
                "final_answer_accuracy": {
                    "passed": 0,
                    "evaluated": 0,
                    "applicable": len(rows),
                    "skipped_or_unevaluated": len(rows),
                    "rate": None,
                    "note": "未评估：检索模式未调用对话模型生成最终回答",
                },
            },
        )
    if mode == "mock":
        unassessed_scripted = {
            "passed": 0,
            "evaluated": 0,
            "applicable": len(rows),
            "skipped_or_unevaluated": len(rows),
            "rate": None,
            "note": "未评估：Mock 使用脚本预设模型输出，不能计为模型自主选择能力",
        }
        unassessed_hallucination = {
            "passed": 0,
            "evaluated": 0,
            "applicable": len(rows),
            "skipped_or_unevaluated": len(rows),
            "rate": None,
            "note": "未评估：缺少可靠的通用幻觉判定器（仅保留确定性 grounding 抽检）",
        }
        orch_bd = metric_breakdown(rows, "orchestration_ok", note="脚本编排端到端断言通过率（非模型准确率）")
        tool_exec_bd = metric_breakdown(rows, "tool_execution_ok", note="真实执行了业务工具的场景")
        confirm_bd = metric_breakdown(rows, "confirmation_ok", note="涉及二次确认/回执/放弃/过期/防重放的场景")
        grounding_bd = metric_breakdown(rows, "grounding_ok", note="确定性房间号与空拒绝备注抽检")
        claim_bd = metric_breakdown(rows, "claim_ok", note="确定性未确认宣称已提交检查")
        multi_turn = [r for r in rows if r.get("category") == "multi_turn"]
        clarify = [r for r in rows if r.get("category") == "clarification"]
        conflict = [r for r in rows if r.get("category") == "conflict"]
        mt_eval = [r for r in multi_turn if "error" not in r]
        cl_eval = [r for r in clarify if "error" not in r]
        cf_eval = [r for r in conflict if "error" not in r]
        summary.update(
            evaluation_basis="scripted_orchestration",
            # 脚本预设输出与无自动判定器的指标显式置为 None（N/A），杜绝虚报 1.0 或 0
            intent_accuracy=None,
            tool_selection_accuracy=None,
            tool_args_accuracy=None,
            hallucination_count=None,
            hallucination_rate=None,
            orchestration_pass_rate=orch_bd["rate"],
            tool_execution_pass_rate=tool_exec_bd["rate"],
            confirmation_pass_rate=confirm_bd["rate"],
            task_completion_rate=round(passed / len(rows), 4) if rows else None,
            multi_turn_completion_rate=(
                round(sum(1 for r in mt_eval if r.get("passed")) / len(mt_eval), 4) if mt_eval else None
            ),
            clarification_rate=(
                round(sum(1 for r in cl_eval if r.get("passed")) / len(cl_eval), 4) if cl_eval else None
            ),
            conflict_resolution_rate=(
                round(sum(1 for r in cf_eval if r.get("passed")) / len(cf_eval), 4) if cf_eval else None
            ),
            unexpected_writes=sum(r.get("unexpected_writes", 0) for r in rows),
            metric_details={
                "intent_accuracy": unassessed_scripted,
                "tool_selection_accuracy": unassessed_scripted,
                "tool_args_accuracy": unassessed_scripted,
                "hallucination_rate": unassessed_hallucination,
                "orchestration_pass_rate": orch_bd,
                "tool_execution_pass_rate": tool_exec_bd,
                "confirmation_pass_rate": confirm_bd,
                "grounding_check": grounding_bd,
                "unconfirmed_claim_check": claim_bd,
            },
        )
    if mode == "live":
        ttft = [r["first_token_ms"] for r in rows if r.get("first_token_ms") is not None]
        requests = sum(r.get("requests", 0) for r in rows)
        usage_samples = sum(r.get("usage_samples", 0) for r in rows)
        input_tokens = sum(r.get("input_tokens", 0) for r in rows)
        output_tokens = sum(r.get("output_tokens", 0) for r in rows)
        forced = sum(bool(row.get("required_read")) for row in rows)
        routing_bd = metric_breakdown(rows, "routing_ok", note="工具选择与参数检查，含后端指定的查询")
        answer_bd = metric_breakdown(rows, "answer_ok", note="回答规则检查（非人工语义评审）")
        source_hit_bd = metric_breakdown(rows, "source_file_hit", note="检索工具返回是否包含目标来源文件")
        source_named_bd = metric_breakdown(rows, "source_named", note="仅诊断：回答文本是否出现文件名")
        from app.config import settings

        summary.update(
            evaluation_basis="agent_with_required_reads" if forced else "autonomous_model_choice",
            required_read_count=forced,
            requests=requests,
            usage_samples=usage_samples,
            missing_usage_samples=max(0, requests - usage_samples),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_yuan=round(
                (
                    input_tokens * settings.LLM_INPUT_YUAN_PER_MILLION
                    + output_tokens * settings.LLM_OUTPUT_YUAN_PER_MILLION
                )
                / 1_000_000,
                6,
            ),
            routing=routing_bd["passed"],
            answers=answer_bd["passed"],
            citation_content_accuracy=None,
            hallucination_rate=None,
            ttft_p50_ms=percentile(ttft, .5),
            ttft_p95_ms=percentile(ttft, .95),
            ttft_count=len(ttft),
            metric_details={
                "routing_pass": routing_bd,
                "final_answer_rule_pass": answer_bd,
                "source_file_hit": source_hit_bd,
                "source_named_diagnostic": source_named_bd,
                "citation_content_accuracy": {
                    "passed": 0,
                    "evaluated": 0,
                    "applicable": source_hit_bd["applicable"],
                    "skipped_or_unevaluated": source_hit_bd["applicable"],
                    "rate": None,
                    "note": "未评估：规则评分不能验证引用正文语义准确性",
                },
                "hallucination_rate": {
                    "passed": 0,
                    "evaluated": 0,
                    "applicable": len(rows),
                    "skipped_or_unevaluated": len(rows),
                    "rate": None,
                    "note": "未评估：缺少可靠的通用幻觉判定器",
                },
            },
        )
    return summary
