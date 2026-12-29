"""
Playwright E2E 专用确定性 OpenAI 兼容模型替身服务（backend/tests/e2e_mock_llm_server.py）。

设计目的：
- 零外部网络请求、零付费 API 费用。
- 仅在模型 HTTP 接口（/v1/chat/completions）做确定性替身，保留真实前端 Vue、真实 FastAPI、
  真实 LangGraph StateGraph、真实 8 个业务工具、真实 MySQL（lab_agent_test）、
  真实二次确认闸门、真实 AIReceipt 回执与真实 llm_limits 限流统计！
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _last_user_text(messages: list[dict]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            c = m.get("content", "")
            return c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
    return ""


def _tool_results(messages: list[dict]) -> list[dict]:
    """收集最后一轮 user 消息之后的全部 tool 返回结果。"""
    last_user_idx = -1
    for i, m in enumerate(messages):
        if m.get("role") == "user":
            last_user_idx = i
    return [m for m in messages[last_user_idx + 1 :] if m.get("role") == "tool"]


def _decide(messages: list[dict]) -> dict:
    """根据当前消息历史确定性返回 tool_calls 或最终中文回复。"""
    q = _last_user_text(messages)
    tools_done = _tool_results(messages)

    # 1. 缺失时间 -> 追问，绝不调写工具
    if "物理实验室" in q and "点" not in q and ":" not in q and "：" not in q and "空" not in q:
        return {"content": "请问您希望预约哪一天、几点到几点？"}

    # 2. 查拒绝原因 -> 调 list_my_reservations(status=2) 并原样引用工具返回的 audit_remark
    if "拒绝" in q or "被拒" in q:
        if not tools_done:
            return {
                "tool_calls": [
                    {
                        "id": "call_list_rej",
                        "name": "list_my_reservations",
                        "args": {"status": 2},
                    }
                ]
            }
        data = json.loads(tools_done[-1]["content"])
        rejected = [r for r in (data.get("reservations") or []) if r.get("status") == 2]
        if not rejected:
            return {"content": "暂未查到您有被拒绝的预约记录。"}
        row = rejected[0]
        remark = row.get("audit_remark") or "未填写审核备注"
        return {
            "content": f"查到您的预约 #{row['id']} 已被拒绝，审核备注为：{remark}。"
        }

    # 3. 明确预约日期和时段 -> 支持可选 [run=<run_id>]、lab_id=<N>、HH:MM-HH:MM，便于隔离复跑与精确对账
    if "E2E确认" in q or ("预约" in q and "物理实验室" in q and "09:00" in q):
        import re
        date_m = re.search(r"(\d{4}-\d{2}-\d{2})", q)
        if not date_m:
            return {"content": "请提供 YYYY-MM-DD 格式的预约日期。"}
        target_date = date_m.group(1)
        # 解析可选的 run_id / nonce / tag（用于精确备注和隔离库所有权对账）
        run_m = re.search(r"\[run=([A-Za-z0-9-]+)\]", q)
        nonce_m = re.search(r"\[nonce=([A-Fa-f0-9]{16,64})\]", q)
        tag_m = re.search(r"\[tag=([A-Za-z0-9-]+)\]", q)
        if run_m and nonce_m:
            # 与 frontend/e2e/db-guard.mjs 的 buildOwnedRemark 格式严格一致
            tag_part = f";tag={tag_m.group(1)}" if tag_m else ""
            remark = f"E2E确认测试 [e2e_run={run_m.group(1)};nonce={nonce_m.group(1).lower()}{tag_part}]"
        else:
            # 兼容历史未携带 nonce 的调用
            remark = f"E2E确认测试-{run_m.group(1)}" if run_m else "E2E确认测试"
            if tag_m:
                remark = f"{remark}-{tag_m.group(1)}"
        # 解析可选的 lab_id（避免硬编码）与起止时段
        lab_m = re.search(r"lab_id=(\d+)", q)
        lab_id = int(lab_m.group(1)) if lab_m else 3
        slot_m = re.search(r"(\d{2}:\d{2})-(\d{2}:\d{2})", q)
        start_time = slot_m.group(1) if slot_m else "09:00"
        end_time = slot_m.group(2) if slot_m else "10:00"
        if not tools_done:
            return {
                "tool_calls": [
                    {
                        "id": "call_prep_lab",
                        "name": "prepare_lab_reservation",
                        "args": {
                            "lab_id": lab_id,
                            "date": target_date,
                            "start_time": start_time,
                            "end_time": end_time,
                            "remark": remark,
                        },
                    }
                ]
            }
        draft = json.loads(tools_done[-1]["content"])
        if draft.get("requires_confirmation"):
            return {
                "content": (
                    f"已为您准备物理实验室 {target_date} {start_time}-{end_time} 的待确认预约单，"
                    "请在 5 分钟内点击「确认执行」按钮完成提交（此时尚未写入数据库）。"
                )
            }
        return {"content": f"无法生成预约确认单：{draft.get('error', '该时段不可约')}。"}

    # 4. 默认查空档 / 问候
    return {"content": "你好！我是确定性 E2E 替身助手。请提供需要查询或预约的实验室、日期与时段。"}


def _sse_chunk(delta: dict, finish_reason: str | None = None, usage: dict | None = None) -> bytes:
    payload: dict = {
        "id": "chatcmpl-e2e-stub",
        "object": "chat.completion.chunk",
        "created": 1700000000,
        "model": "e2e-deterministic-stub",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }
    if usage is not None:
        payload["usage"] = usage
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return  # 保持测试输出整洁

    def do_GET(self):
        # 提供健康检查接口供 E2E 受控启动脚本轮询就绪
        if self.path.rstrip("/") in ("/health", "/v1/health"):
            raw = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        if not self.path.endswith("/chat/completions"):
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        messages = body.get("messages") or []
        stream = bool(body.get("stream"))
        decision = _decide(messages)
        usage = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}

        if not stream:
            msg: dict = {"role": "assistant", "content": decision.get("content", "")}
            finish = "stop"
            if decision.get("tool_calls"):
                msg["tool_calls"] = [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": json.dumps(tc["args"], ensure_ascii=False),
                        },
                    }
                    for tc in decision["tool_calls"]
                ]
                finish = "tool_calls"
            resp = {
                "id": "chatcmpl-e2e-stub",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "e2e-deterministic-stub",
                "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                "usage": usage,
            }
            raw = json.dumps(resp, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        # SSE 流式响应
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        if decision.get("tool_calls"):
            for idx, tc in enumerate(decision["tool_calls"]):
                self.wfile.write(
                    _sse_chunk(
                        {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "index": idx,
                                    "id": tc["id"],
                                    "type": "function",
                                    "function": {
                                        "name": tc["name"],
                                        "arguments": json.dumps(tc["args"], ensure_ascii=False),
                                    },
                                }
                            ],
                        }
                    )
                )
            self.wfile.write(_sse_chunk({}, finish_reason="tool_calls", usage=usage))
        else:
            content = decision.get("content", "")
            mid = max(1, len(content) // 2)
            self.wfile.write(_sse_chunk({"role": "assistant", "content": content[:mid]}))
            self.wfile.write(_sse_chunk({"content": content[mid:]}))
            self.wfile.write(_sse_chunk({}, finish_reason="stop", usage=usage))
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18099
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"E2E deterministic LLM stub listening on http://127.0.0.1:{port}/v1", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
