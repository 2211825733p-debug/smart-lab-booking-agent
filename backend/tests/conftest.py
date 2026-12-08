r"""
pytest 公共测试夹具与零依赖 ASGI 请求工具（backend/tests/conftest.py）
运行方式（在 backend 目录下）：
    .\.venv\Scripts\pytest.exe -v
"""

import asyncio
import json
from urllib.parse import urlencode

import pytest

from app.database import Base, engine
from app.main import app, ensure_schema_columns


@pytest.fixture(scope="session", autouse=True)
def ensure_db_schema():
    """测试会话启动前确保所有表与新增列（如 users.token_version）已在真实 MySQL 中就绪。"""
    Base.metadata.create_all(bind=engine)
    ensure_schema_columns()


def asgi_request(
    method: str,
    path: str,
    payload: dict | None = None,
    query: dict | None = None,
    token: str | None = None,
) -> tuple[int, dict[str, str], dict]:
    """直调 FastAPI ASGI 应用并返回 (http_status, headers, json_body)。"""
    status_code, headers, raw_text = asgi_raw_request(
        method=method,
        path=path,
        body_bytes=json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else b"",
        content_type="application/json" if payload is not None else None,
        query=query,
        token=token,
    )
    return status_code, headers, json.loads(raw_text)


def asgi_raw_request(
    method: str,
    path: str,
    body_bytes: bytes = b"",
    content_type: str | None = None,
    query: dict | None = None,
    token: str | None = None,
) -> tuple[int, dict[str, str], str]:
    """支持普通 JSON、multipart 上传与 SSE StreamingResponse 的通用 ASGI 调用器。"""
    headers: list[tuple[bytes, bytes]] = []
    if content_type:
        headers.append((b"content-type", content_type.encode("ascii")))
    if body_bytes:
        headers.append((b"content-length", str(len(body_bytes)).encode("ascii")))
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode("ascii")))

    qs = urlencode(query).encode("ascii") if query else b""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": qs,
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }

    async def run():
        sent = False
        done_event = asyncio.Event()
        status_code = 0
        resp_headers: dict[str, str] = {}
        chunks: list[bytes] = []

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            # 保持连接直到流式响应结束，避免 Starlette 误判客户端提前断开
            await done_event.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                for k, v in message.get("headers", []):
                    resp_headers[k.decode("latin1").lower()] = v.decode("latin1")
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
                if not message.get("more_body", False):
                    done_event.set()

        await app(scope, receive, send)
        return status_code, resp_headers, b"".join(chunks).decode("utf-8")

    return asyncio.run(run())


def login_and_get_token(username: str, password: str) -> str:
    """登录指定账号并返回有效 JWT Token。"""
    st, _, body = asgi_request("POST", "/api/auth/login", {"username": username, "password": password})
    assert st == 200 and body["code"] == 200, f"登录失败：{body}"
    return body["data"]["token"]
