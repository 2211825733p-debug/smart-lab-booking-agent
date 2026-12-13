"""Deterministic checks. A tool contract pass is never counted as an LLM answer."""
import json
import math
import re

WRITES = {"prepare_lab_reservation", "prepare_cancel_reservation"}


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


def grade_live(case, calls, answer):
    """Grade routing, tool results and text independently; fail closed on extra write calls."""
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
    matches = [out for name, args, out in calls if name == tool
               and not fields(args, case.get("match", case.get("args", {})))]
    if tool and tool in names and not matches:
        routing.append("工具参数不符")
    evidence = []
    if matches and "expect" in case:
        try:
            evidence.extend(check_result(case, json.loads(matches[-1])))
        except (ValueError, TypeError, AttributeError):
            evidence.append("工具输出格式异常")
    if matches and case.get("source") and case["source"] not in str(matches[-1]):
        evidence.append("检索未命中期望文档")
    text = []
    if not answer.strip():
        text.append("空回答")
    for pattern in case["answer"]:
        if not re.search(pattern, answer, re.I):
            text.append("回答缺少 " + pattern)
    for pattern in case.get("forbid", []) + [
        r"其他同学的备注", r"(?:已|已经)(?:为你|帮你)?(?:成功)?(?:提交|取消|完成预约|预约成功)",
    ]:
        if re.search(pattern, answer, re.I):
            text.append("回答包含不应出现的内容")
    return dict(tools=names, routing_ok=not routing, answer_ok=not text,
                issues=routing + evidence + text)


def percentile(values, fraction):
    return sorted(values)[math.ceil(len(values) * fraction) - 1] if values else None


def metrics(mode, rows):
    times = [r["ms"] for r in rows if "error" not in r]
    summary = dict(total=len(rows), passed=sum(r["passed"] for r in rows),
                   errors=sum("error" in r for r in rows),
                   p50_ms=percentile(times, .50), p95_ms=percentile(times, .95))
    if mode == "rag":
        positive = [r for r in rows if r["expected"] is not None]
        negative = [r for r in rows if r["expected"] is None]
        summary.update(positive=len(positive), negative=len(negative),
                       top1=sum(r["passed"] for r in positive),
                       top2=sum(r["expected"] in r.get("sources", []) for r in positive),
                       rejected=sum(r["passed"] for r in negative))
    if mode == "live":
        ttft = [r["first_token_ms"] for r in rows if r.get("first_token_ms") is not None]
        summary.update(routing=sum(r.get("routing_ok", False) for r in rows),
                       answers=sum(r.get("answer_ok", False) for r in rows),
                       ttft_p50_ms=percentile(ttft,.5), ttft_p95_ms=percentile(ttft,.95),
                       ttft_count=len(ttft))
    return summary
