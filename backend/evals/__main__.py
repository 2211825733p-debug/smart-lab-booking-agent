"""python -m evals [tools|rag|live] — run as a dedicated process from backend/."""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

from .score import check_result, metrics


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


def retrieval(case, search_docs, threshold):
    hits = search_docs(case["question"], top_k=2, min_score=0)
    accepted = [h["source"] for h in hits if h["score"] >= threshold]
    expected = case["source"]
    issues = []
    if (accepted[0] if accepted else None) != expected:
        issues.append("无关问题误召回" if not expected else "首位文档错误" if accepted else "未达到检索阈值")
    return dict(sources=accepted, best=hits[0]["source"] if hits else None,
                score=hits[0]["score"] if hits else None, issues=issues)


def markdown(report):
    mode, s = report["mode"], report["metrics"]
    name = {"tools":"预约工具回归", "rag":"知识库检索", "live":"对话模型评测"}[mode]
    lines = [f"# {name}", "", f"通过 **{s['passed']}/{s['total']}**，运行异常 {s['errors']} 项。",
             f"耗时中位数 {s['p50_ms']} ms，P95 为 {s['p95_ms']} ms。", ""]
    if mode == "tools":
        lines.append("固定参数直接调用业务工具。该结果只反映工具输出和数据库状态，不评判对话模型。")
    if mode == "rag":
        lines.extend([f"模型 {report['model']}，文档 {report['documents']} 份，阈值 {report['threshold']}。",
                      f"首位命中 {s['top1']}/{s['positive']}，前两位命中 {s['top2']}/{s['positive']}，无关问题正确过滤 {s['rejected']}/{s['negative']}。",
                      "候选列显示阈值过滤前的首位文档和相似度。耗时不含模型加载和索引构建。"])
    if mode == "live":
        lines.extend([f"模型 {report['model']}，工具与参数检查通过 {s['routing']}/{s['total']}，回答规则通过 {s['answers']}/{s['total']}。",
                      f"首段文本 P50 / P95 为 {s['ttft_p50_ms']} / {s['ttft_p95_ms']} ms，共 {s['ttft_count']} 个有效样本。",
                      "回答按预期要点和禁用表述评分，不能替代人工语义评审。"])
    lines.extend(["", "| 编号 | 题目 | 结果 | 耗时 ms | 工具或候选 | 诊断 |",
                  "|---|---|---|---:|---|---|"])
    for row in report["cases"]:
        label = "通过" if row["passed"] else "失败"
        actual = ", ".join(row.get("tools", []))
        if mode == "rag":
            actual = f"{row.get('best')} ({row.get('score')})"
        issues = " / ".join(row["issues"]).replace("|", "或")
        if mode == "rag" and not row["passed"]:
            issues += "，预期 " + str(row["expected"] or "无命中")
        lines.append(f"| {row['id']} | {row['question']} | {label} | {row['ms']} | {actual} | {issues} |")
    lines.extend(["", f"用例集版本 {report['dataset_sha256'][:12]}，生成时间 {report['utc']}。", ""])
    return "\n".join(lines)


async def run(args):
    from .fixtures import ROOT, calendar, sandbox, snapshot, warmup
    from app.config import settings, KB_DIR
    from app.services import action_confirm_service as actions, agent_service, agent_tools, kb_service
    dates = calendar()
    path = ROOT / ("holdout.jsonl" if args.holdout else "cases.jsonl")
    cases = load_cases(path, dates, args.mode, args.case)
    report = dict(mode=args.mode, utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  dataset_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  selection_sha256=hashlib.sha256(json.dumps(cases,sort_keys=True).encode()).hexdigest(),
                  calendar=dates, cases=[])
    if args.mode == "live":
        agent_service._ensure_api_key()
        report["model"] = settings.LLM_MODEL
    if args.mode == "rag" or args.mode == "live" and any(c.get("source") for c in cases):
        report["documents"] = warmup()
        report["kb_hashes"] = {p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in sorted(KB_DIR.glob("*.md"))}
        if args.mode == "rag":
            report.update(model=settings.EMBEDDING_MODEL_NAME, threshold=args.threshold)
    with sandbox(dates) as factory:
        baseline = snapshot(factory)
        if args.mode == "live":
            from .live import execute
            graph = agent_service.build_agent(1, token_version=1, use_async=True)
        if args.mode == "tools":
            tools = {t.name:t for t in agent_tools.build_tools(1, token_version=1)}
        for case in cases:
            row = dict(id=case["id"], question=case["question"])
            if args.mode == "rag":
                row["expected"] = case["source"]
            actions._pending_actions.clear()
            start = perf_counter()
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
                    row.update(await execute(graph, case))
            except Exception as exc:
                # Never persist raw provider errors, secrets, tokens or confirmation IDs.
                row.update(error=type(exc).__name__, issues=["执行异常 " + type(exc).__name__])
            row["ms"] = round((perf_counter()-start)*1000, 2)
            if snapshot(factory) != baseline:
                row["issues"].append("未经确认修改了预约记录")
            row["passed"] = not row["issues"]
            report["cases"].append(row)
            if "未经确认修改了预约记录" in row["issues"]:
                break
    report["metrics"] = metrics(args.mode, report["cases"])
    report["planned"] = len(cases)
    return report


def main():
    parser = argparse.ArgumentParser(description="预约工具、知识库和模型评测")
    parser.add_argument("mode", choices=["tools","rag","live"])
    parser.add_argument("--case", action="append", default=[], help="只评指定编号，可重复传入")
    parser.add_argument("--out", type=Path, default=Path("eval-reports"))
    parser.add_argument("--holdout", action="store_true", help="仅用于独立检索复核集")
    parser.add_argument("--threshold", type=float, default=.45)
    parser.add_argument("--min-pass", type=float, default=1.0)
    args = parser.parse_args()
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
    incomplete = m["total"] != report["planned"]
    return int(incomplete or m["errors"] > 0 or m["passed"]/m["total"] < args.min_pass)


if __name__ == "__main__":
    raise SystemExit(main())
