r"""
pytest 公共测试夹具与零依赖 ASGI 请求工具（backend/tests/conftest.py）

安全门禁说明：
- 本地运行自动化测试时强制使用独立测试数据库 `lab_agent_test`（可通过 TEST_DATABASE_URL 覆盖），
  严禁直接连接或污染真实业务库 `lab_agent`！
"""

import asyncio
import json
import os
from urllib.parse import urlencode

import pytest
from sqlalchemy.engine import make_url

# 在导入 app.database 和 app.main 之前检查并安全隔离数据库目标（严禁在真实业务库 lab_agent 上跑测试！）
_DEFAULT_TEST_DB_URL = "mysql+pymysql://root:123456@127.0.0.1:3306/lab_agent_test"
_test_db_url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL") or _DEFAULT_TEST_DB_URL
_parsed_url = make_url(_test_db_url)
if _parsed_url.database == "lab_agent" and os.environ.get("GITHUB_ACTIONS", "").lower() != "true":
    raise RuntimeError(
        "安全拦截：检测到测试连接指向真实业务数据库 'lab_agent'！"
        "请改用独立测试库（如 lab_agent_test）或设置环境变量 TEST_DATABASE_URL。"
    )
# 在模块首次导入前注入隔离测试库，确保全局只有一个 engine 与 SessionLocal 实例
# （避免密码脱敏导致字符串对比失真、重建第二个引擎使 event.listen 监听失效）
os.environ["DATABASE_URL"] = _test_db_url

from app import database as app_database  # noqa: E402
from app.database import Base  # noqa: E402
from app.main import app, ensure_schema_columns  # noqa: E402

# 二次防御断言：即使 app.database 已被提前导入，也绝不允许在真实业务库 lab_agent 上运行测试
if app_database.engine.url.database == "lab_agent" and os.environ.get("GITHUB_ACTIONS", "").lower() != "true":
    raise RuntimeError(
        "安全拦截：app.database.engine 已指向真实业务数据库 'lab_agent'，已终止测试！"
    )

engine = app_database.engine


@pytest.fixture(scope="session", autouse=True)
def ensure_db_schema():
    """测试会话启动前确保所有表与新增列/索引已在独立测试数据库中就绪，且默认测试账号存在。"""
    Base.metadata.create_all(bind=engine)
    ensure_schema_columns()
    # 自动补齐默认演示账号与实验室/设备（幂等）
    from init_admin import init_default_users
    from init_demo_data import seed_labs_and_equipments

    init_default_users()
    seed_labs_and_equipments()


@pytest.fixture(autouse=True)
def isolated_auth_windows(monkeypatch):
    """每个测试用例独立隔离认证限流内存窗口，避免跨用例触发 429。"""
    from app.services import auth_limits

    monkeypatch.setattr(auth_limits, "_windows", {})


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
