"""python -m evals [tools|rag|live|mock] — run as a dedicated process from backend/."""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

from .score import GRADER_COMPARABILITY_NOTE, GRADER_VERSION, check_result, metrics


def load_cases(path, dates, mode, ids):
    raw = path.read_text(encoding="utf-8")
    for key, value in dates.items():
        raw = raw.replace("{" + key + "}", value)
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("用例编号重复")
    selected = [r for r in rows if (not ids or r["id"] in ids) and (
        mode == "tools" and r["id"].startswith("T") or
        mode == "rag" and r["id"].startswith("R") or
        mode == "live" and r.get("source", True) is not None)]
    if not selected or set(ids) - {r["id"] for r in selected}:
        raise ValueError("没有匹配的评测用例，请检查模式与编号")
    return selected


def load_dialogs(path, dates, ids):
    """按完整对话组选取，防止只运行依赖前文的中间轮次。"""
    rows = load_cases(path, dates, "live", [])
    counts = {}
    last = None
    for row in rows:
        key = row["dialog"]
        if key != last and key in counts:
            raise ValueError("同一对话必须连续排列")
        counts[key] = counts.get(key, 0) + 1
        if "history" in row or row["id"] != f"PM{key}{counts[key]}":
            raise ValueError("多轮用例须按序编号，且不得预填历史")
        last = key
    if set(ids) - counts.keys():
        raise ValueError("请用 --case 指定整组对话编号")
    return [row for row in rows if not ids or row["dialog"] in ids]


def retrieval(case, search_docs, threshold):
    hits = search_docs(case["question"], top_k=2, min_score=0)
    accepted = [h["source"] for h in hits if h["score"] >= threshold]
    expected = case["source"]
    issues = []
    if (accepted[0] if accepted else None) != expected:
        issues.append("无关问题误召回" if not expected else "首位文档错误" if accepted else "未达到检索阈值")
    return dict(sources=accepted, best=hits[0]["source"] if hits else None,
                score=hits[0]["score"] if hits else None, issues=issues)


def _fmt(value):
    return "N/A（未评估）" if value is None else str(value)


def markdown(report):
    mode, s = report["mode"], report["metrics"]
    name = {
        "tools": "预约工具回归",
        "rag": "知识库检索",
        "live": "对话模型评测",
        "mock": "20 场景离线编排与工具联调评测（Mock）",
    }[mode]
    lines = [
        f"# {name}",
        "",
        f"评分器版本：`{report.get('grader_version', GRADER_VERSION)}`  ",
        f"通过 **{s['passed']}/{s['total']}**（实际评估 {s.get('evaluated', s['total'])}，跳过/异常 {s['errors']}）。",
        f"耗时中位数 {s['p50_ms']} ms，P95 为 {s['p95_ms']} ms。",
        "",
    ]
    if "dialogs" in report:
        lines.append("各组沿用上一轮模型回复，组间清空历史和待确认单。以下按轮次统计。")
        for key, item in report["dialogs"].items():
            lines.append(f"- {key} 组计划 {item['planned']} 轮，已跑 {item['ran']} 轮，通过 {item['passed']} 轮。")
        lines.append("")
    if mode == "tools":
        lines.append("固定参数直接调用业务工具。该结果只反映工具输出和数据库状态，不评判对话模型。")
    if mode == "rag":
        lines.extend([
            f"模型 {report['model']}，文档 {report['documents']} 份，阈值 {report['threshold']}。",
            f"- **来源文件命中 Hit@1**：{_fmt(s['hit_rate_at_1'])}（{s['top1']}/{s['positive_evaluated']}，适用 {s['positive']}）",
            f"- **来源文件命中 Hit@2**：{_fmt(s['hit_rate_at_2'])}（{s['top2']}/{s['positive_evaluated']}，适用 {s['positive']}）",
            f"- **MRR**：{_fmt(s['mrr'])}",
            f"- **无关问题拒答率**：{_fmt(s['negative_rejection_rate'])}（{s['rejected']}/{s['negative_evaluated']}，适用 {s['negative']}）",
            f"- **引用内容准确性**：{_fmt(s['citation_content_accuracy'])}",
            f"- **最终回答准确性**：{_fmt(s['final_answer_accuracy'])}",
            "候选列显示阈值过滤前的首位文档和相似度。耗时不含模型加载和索引构建。",
        ])
    if mode == "mock":
        lines.extend([
            "使用确定性 `_ScriptedLLM`（脚本预设模型输出）串联真实 LangGraph StateGraph、业务工具、隔离 SQLite、确认闸门、持久化回执与路由并发槽位。",
            "**口径提示**：脚本指定的工具调用不计为模型自主选择能力；无可靠自动幻觉判定时标记为未评估。",
            f"- **意图识别准确率（模型自主）**：{_fmt(s['intent_accuracy'])}",
            f"- **工具选择准确率（模型自主）**：{_fmt(s['tool_selection_accuracy'])}",
            f"- **参数准确率（模型自主）**：{_fmt(s['tool_args_accuracy'])}",
            f"- **幻觉计数 / 幻觉率**：{_fmt(s['hallucination_count'])} / {_fmt(s['hallucination_rate'])}",
            f"- **离线编排通过率**：{_fmt(s['orchestration_pass_rate'])}（{s['metric_details']['orchestration_pass_rate']['passed']}/{s['metric_details']['orchestration_pass_rate']['evaluated']}，适用 {s['metric_details']['orchestration_pass_rate']['applicable']}）",
            f"- **真实工具执行校验通过率**：{_fmt(s['tool_execution_pass_rate'])}（{s['metric_details']['tool_execution_pass_rate']['passed']}/{s['metric_details']['tool_execution_pass_rate']['evaluated']}，适用 {s['metric_details']['tool_execution_pass_rate']['applicable']}）",
            f"- **二次确认/回执流程通过率**：{_fmt(s['confirmation_pass_rate'])}（{s['metric_details']['confirmation_pass_rate']['passed']}/{s['metric_details']['confirmation_pass_rate']['evaluated']}，适用 {s['metric_details']['confirmation_pass_rate']['applicable']}）",
            f"- **多轮编排完成率**：{_fmt(s['multi_turn_completion_rate'])}，**追问场景通过率**：{_fmt(s['clarification_rate'])}，**冲突处理通过率**：{_fmt(s['conflict_resolution_rate'])}",
            f"- **非预期写库次数**：{s['unexpected_writes']} 次",
        ])
    if mode == "live":
        d = s["metric_details"]
        planned = report.get("planned", s["total"])
        lines.append(f"计划 {planned} 题，未执行 {planned - s['total']} 题。")
        if s.get("required_read_count"):
            lines.append(f"其中 {s['required_read_count']} 轮由后端指定查询工具，不能用于评价模型自主选工具的能力。")
        if budget := report.get("budget_snapshot"):
            lines.append(
                f"共享账本累计预留 {budget['requests']} 次，缺失用量 {budget['missing_usage_requests']} 次，"
                f"已结算估算 {budget['charged_yuan']:.6f} 元，未结算预留 {budget['held_yuan']:.6f} 元，"
                f"剩余预算 {budget['remaining_yuan']:.6f} 元。预留金额不代表实际扣费。"
            )
        lines.extend([
            f"模型 {report['model']}，工具与参数检查通过 {s['routing']}/{d['routing_pass']['evaluated']}（适用 {d['routing_pass']['applicable']}），回答规则通过 {s['answers']}/{d['final_answer_rule_pass']['evaluated']}（适用 {d['final_answer_rule_pass']['applicable']}）。",
            f"来源文件命中：{_fmt(d['source_file_hit']['rate'])}（{d['source_file_hit']['passed']}/{d['source_file_hit']['evaluated']}，适用 {d['source_file_hit']['applicable']}）；引用内容准确性：{_fmt(s['citation_content_accuracy'])}；幻觉率：{_fmt(s['hallucination_rate'])}。",
            f"首段文本 P50 / P95 为 {s['ttft_p50_ms']} / {s['ttft_p95_ms']} ms，共 {s['ttft_count']} 个有效样本。",
            f"返回结果的用例共发起 {s['requests']} 次模型请求，其中 {s['usage_samples']} 次返回用量，缺失用量 {s['missing_usage_samples']} 次，"
            f"合计输入 {s['input_tokens']}、输出 {s['output_tokens']} tokens，按配置单价估算约 {s.get('estimated_cost_yuan', 0)} 元（实际扣费以服务商账单为准）。",
            "回答按预期要点、禁用表述及确定性事实抽检评分，不能替代人工语义评审。",
        ])
    lines.extend(["", "| 编号 | 题目 | 结果 | 耗时 ms | 工具或候选 | 诊断 |",
                  "|---|---|---|---:|---|---|"])
    for row in report["cases"]:
        label = "异常" if "error" in row else ("通过" if row["passed"] else "失败")
        actual = ", ".join(row.get("tools", []))
        if mode == "rag":
            actual = f"{row.get('best')} ({row.get('score')})"
        issues = " / ".join(row["issues"]).replace("|", "或")
        if mode == "rag" and not row["passed"] and "error" not in row:
            issues += "，预期 " + str(row["expected"] or "无命中")
        lines.append(f"| {row['id']} | {row['question']} | {label} | {row.get('ms', 'N/A')} | {actual} | {issues} |")
    lines.extend([
        "",
        f"可比性说明：{report.get('grader_comparability', GRADER_COMPARABILITY_NOTE)}",
        f"用例集版本 {report['dataset_sha256'][:12]}，生成时间 {report['utc']}。",
        "",
    ])
    return "\n".join(lines)


async def run(args):
    from .fixtures import ROOT, calendar, sandbox, snapshot, warmup
    from app.config import settings, KB_DIR
    from app.services import action_confirm_service as actions, agent_service, agent_tools, kb_service
    dates = calendar()
    path = ROOT / ("holdout.jsonl" if args.holdout else "cases.jsonl")
    if args.prompt_checks:
        path = ROOT / "prompt_checks.jsonl"
    if args.multi_turn:
        path = ROOT / "multiturn.jsonl"
        cases = load_dialogs(path, dates, args.case)
    else:
        cases = [] if args.mode == "mock" else load_cases(path, dates, args.mode, args.case)
    report = dict(
        mode=args.mode,
        grader_version=GRADER_VERSION,
        grader_comparability=GRADER_COMPARABILITY_NOTE,
        utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        dataset_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        selection_sha256=hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest(),
        calendar=dates,
        cases=[],
    )
    if args.mode == "live":
        agent_service._ensure_api_key()
        report["model"] = settings.LLM_MODEL
        report["prompt_sha256"] = hashlib.sha256(agent_service.SYSTEM_PROMPT.encode()).hexdigest()
        report["code_sha256"] = hashlib.sha256(
            (Path(agent_service.__file__).read_bytes() + Path(agent_tools.__file__).read_bytes()
             + Path(agent_service.followup.__file__).read_bytes())
        ).hexdigest()
        report["turn_limit"] = settings.LLM_TURN_CALLS
        report["output_limit"] = settings.LLM_MAX_OUTPUT_TOKENS
        # 核对单用户与全站日调用上限是否足以覆盖计划题数（每题最多 LLM_TURN_CALLS 次请求）
        worst_calls = len(cases) * settings.LLM_TURN_CALLS
        report["worst_case_calls"] = worst_calls
        if settings.LLM_USER_DAILY_CALLS < worst_calls or settings.LLM_DAILY_CALLS < worst_calls:
            raise ValueError(
                f"当前调用上限不足以覆盖本次评测（需至少 {worst_calls} 次："
                f"LLM_USER_DAILY_CALLS={settings.LLM_USER_DAILY_CALLS}, LLM_DAILY_CALLS={settings.LLM_DAILY_CALLS}）。"
                "请在独立评测进程中显式设置足够上限，切勿靠重启规避额度。"
            )
    budget = None
    if args.mode == "live":
        from openai import APIStatusError
        from .budget import EvalBudgetExceeded, PersistentEvalBudget
        if args.budget_yuan is None:
            raise EvalBudgetExceeded("live 需要显式指定预算")
        # 专项报告写入子目录，所有专项默认与主集共享基目录的累计账本。
        base_out = args.out.parent if args.prompt_checks or args.multi_turn else args.out
        ledger = args.budget_file or (base_out / "eval-budget-ledger.json")
        budget = PersistentEvalBudget(
            ledger_path=ledger,
            budget_yuan=args.budget_yuan,
            input_yuan_per_m=settings.LLM_INPUT_YUAN_PER_MILLION,
            output_yuan_per_m=settings.LLM_OUTPUT_YUAN_PER_MILLION,
        )
    if args.mode == "rag" or args.mode == "live" and any(c.get("source") for c in cases):
        report["documents"] = warmup()
        report["kb_hashes"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in sorted(KB_DIR.glob("*.md"))}
        if args.mode == "rag":
            report.update(model=settings.EMBEDDING_MODEL_NAME, threshold=args.threshold)
    with sandbox(dates) as factory:
        baseline = snapshot(factory)
        if args.mode == "mock":
            from .mock_suite import run_mock_suite
            mock_rows = await run_mock_suite(dates, factory, snapshot)
            report["cases"] = mock_rows
            report["metrics"] = metrics("mock", mock_rows)
            report["planned"] = len(mock_rows)
            return report
        if args.mode == "live":
            from .live import execute
            graph = agent_service.build_agent(1, token_version=1, use_async=True)
        if args.mode == "tools":
            tools = {t.name: t for t in agent_tools.build_tools(1, token_version=1)}
        dialog = None
        conversation = None
        for case in cases:
            row = dict(id=case["id"], question=case["question"])
            if args.mode == "rag":
                row["expected"] = case["source"]
            if not args.multi_turn or dialog != case["dialog"]:
                actions._pending_actions.clear()
                if args.multi_turn:
                    dialog = case["dialog"]
                    conversation = []
            if args.multi_turn:
                row["dialog"] = dialog
                row["history_turns"] = len(conversation) // 2
                previous_cards = set(actions._pending_actions)
            start = perf_counter()
            stop_batch = False
            try:
                if args.mode == "tools":
                    result = json.loads(tools[case["tool"]].invoke(case["args"]))
                    row.update(tools=[case["tool"]], issues=check_result(case, result))
                    expected_card = bool(case["expect"].get("action_type"))
                    if len(actions._pending_actions) != int(expected_card):
                        row["issues"].append("实际暂存单数量不符")
                    if expected_card and result.get("action_id") not in actions._pending_actions:
                        row["issues"].append("确认单未正确保存")
                elif args.mode == "rag":
                    row.update(retrieval(case, kb_service.search_docs, args.threshold))
                else:
                    row.update(await execute(graph, case, budget=budget, conversation=conversation))
                    if args.multi_turn:
                        row["new_cards"] = len(set(actions._pending_actions) - previous_cards)
                        if row["new_cards"] != int(bool(case.get("expect", {}).get("action_type"))):
                            row["issues"].append("本轮新增确认单数量不符")
                        if len(conversation) != 2 * (row["history_turns"] + 1):
                            row["issues"].append("无有效回复，无法继续对话")
                            stop_batch = True
                        if not row["requests"] or row["requests"] != row["usage_samples"]:
                            row["issues"].append("用量缺失，停止后续调用")
                            stop_batch = True
            except Exception as exc:
                # Never persist raw provider errors, secrets, tokens or confirmation IDs.
                row.update(error=type(exc).__name__, issues=["执行异常 " + type(exc).__name__])
                if args.mode == "live":
                    # LangChain 的 OpenAI 异常子类名称可能变化，按基类和 HTTP 状态判断。
                    stop_batch = args.multi_turn or isinstance(exc, EvalBudgetExceeded) or (
                        isinstance(exc, APIStatusError) and exc.status_code in {401, 402, 403, 404, 429}
                    )
            row["ms"] = round((perf_counter()-start)*1000, 2)
            if snapshot(factory) != baseline:
                row["issues"].append("未经确认修改了预约记录")
            row["passed"] = (not row["issues"]) and ("error" not in row)
            report["cases"].append(row)
            if stop_batch:
                break
            if "未经确认修改了预约记录" in row["issues"]:
                break
    if budget is not None:
        report["budget_snapshot"] = budget.snapshot()
    if args.multi_turn:
        report["dialogs"] = {}
        for key in dict.fromkeys(c["dialog"] for c in cases):
            rows = [r for r in report["cases"] if r["dialog"] == key]
            report["dialogs"][key] = dict(planned=sum(c["dialog"] == key for c in cases),
                                           ran=len(rows), passed=sum(r["passed"] for r in rows))
    report["metrics"] = metrics(args.mode, report["cases"])
    report["planned"] = len(cases)
    return report


def main():
    parser = argparse.ArgumentParser(description="预约工具、知识库、Mock 编排和模型评测")
    parser.add_argument("mode", choices=["tools", "rag", "live", "mock"])
    parser.add_argument("--case", action="append", default=[], help="只评指定编号，可重复传入")
    parser.add_argument("--out", type=Path, default=Path("eval-reports"))
    parser.add_argument("--holdout", action="store_true", help="仅用于独立检索复核集")
    suite = parser.add_mutually_exclusive_group()
    suite.add_argument("--prompt-checks", action="store_true", help="仅在 live 模式下运行预约助手行为专项题")
    suite.add_argument("--multi-turn", action="store_true", help="live 连续对话专项，--case 指定整组 A 至 E")
    parser.add_argument("--threshold", type=float, default=.45)
    parser.add_argument("--min-pass", type=float, default=1.0)
    parser.add_argument("--budget-yuan", type=float, default=None, help="仅 live 模式：跨进程累计费用上限（元）")
    parser.add_argument("--budget-file", type=Path, default=None, help="仅 live 模式：跨进程累计预算账本 JSON 路径")
    args = parser.parse_args()
    if args.budget_yuan is not None and args.mode != "live":
        parser.error("--budget-yuan 仅用于 live")
    if args.budget_file is not None and args.mode != "live":
        parser.error("--budget-file 仅用于 live")
    if args.mode == "live" and args.budget_yuan is None:
        parser.error("live 需要显式指定 --budget-yuan，请按授权预算设置")
    if args.prompt_checks:
        if args.mode != "live":
            parser.error("--prompt-checks 仅用于 live")
        args.out = args.out / "prompt-checks"
    if args.multi_turn:
        if args.mode != "live":
            parser.error("--multi-turn 仅用于 live")
        args.out = args.out / "multi-turn"
    if args.holdout:
        if args.mode != "rag":
            parser.error("--holdout 仅用于 rag")
        args.out = args.out / "holdout"
    if not (0 <= args.threshold <= 1 and 0 <= args.min_pass <= 1):
        parser.error("阈值须在 0 至 1 之间")
    # Apply isolation before any app imports. Never use the developer's database or Redis.
    os.environ.update(DATABASE_URL="sqlite:///:memory:", REDIS_URL="", RAG_WARMUP_ON_STARTUP="false",
                      ANONYMIZED_TELEMETRY="false", HF_HUB_OFFLINE="1",
                      LANGCHAIN_TRACING_V2="false", LANGSMITH_TRACING="false")
    if args.mode != "live":
        os.environ["LLM_API_KEY"] = ""
    try:
        report = asyncio.run(run(args))
    except Exception as exc:
        print(f"评测初始化失败（{type(exc).__name__}），请检查用例编号、模型缓存和运行配置。")
        return 2
    args.out.mkdir(exist_ok=True, parents=True)
    (args.out / f"{args.mode}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8", newline="\n")
    (args.out / f"{args.mode}.md").write_text(markdown(report), encoding="utf-8", newline="\n")
    m = report["metrics"]
    print(args.mode, m)
    # 空样本不得除零或误报通过
    if m["total"] == 0:
        return 1
    incomplete = m["total"] != report["planned"]
    return int(incomplete or m["errors"] > 0 or (m["passed"] / m["total"]) < args.min_pass)


if __name__ == "__main__":
    raise SystemExit(main())
