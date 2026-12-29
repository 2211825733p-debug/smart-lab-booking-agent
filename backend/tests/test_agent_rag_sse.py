"""
RAG 知识库、LangGraph 并行工具隔离、服务端二次确认闸门与 SSE 流式协议测试（backend/tests/test_agent_rag_sse.py）
覆盖审计项：
1. 8 工具闭包零暴露 user_id（防 Prompt 注入越权）
2. 多线程并发调用同一工具集的 DB 工具：每工具独立 SessionLocal 零冲突（审计 #4）
3. Agent 写操作服务端二次确认闸门（审计 #1）：
   - 调 prepare_lab_reservation 绝不直接写 reservations 表！
   - 跨用户确认返回 403 且不销毁本人确认单！
   - 本人调 /confirm 真正落库，第二次重放同一 Nonce 返回 404！
4. 真实 ASGI SSE 流式输出完整帧序：status -> tool_start -> tool_end -> action_confirm -> token -> done
5. 真实 ChromaDB + 本地 BGE 中文向量召回准确度与闲聊噪声过滤
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
from typing import AsyncIterator
from unittest.mock import patch

import pytest

from chromadb.api.types import EmbeddingFunction
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

from app.database import SessionLocal
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.services import action_confirm_service, agent_service, agent_tools, kb_service
from tests.conftest import asgi_raw_request, asgi_request, login_and_get_token


def _parse_sse_frames(raw_text: str) -> list[dict]:
    frames = []
    for block in raw_text.strip().split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                frames.append(json.loads(line[5:].strip()))
    return frames


def test_agent_tools_zero_user_id_and_parallel_session_isolation():
    """验证 8 工具零暴露 user_id，且多线程并发调用共享工具集各自独立 SessionLocal 零报错。"""
    db = SessionLocal()
    try:
        student = db.query(User).filter(User.username == "student").first()
        lab = db.query(Lab).filter(Lab.status == 1).order_by(Lab.id.asc()).first()
        assert student and lab
        student_id, token_version, lab_id = student.id, student.token_version, lab.id
    finally:
        db.close()

    tools = agent_tools.build_tools(student_id, token_version=token_version)
    assert len(tools) == 8
    tool_map = {t.name: t for t in tools}

    # 1. 安全审计：任何工具都不得暴露 user_id 参数
    for t in tools:
        props = t.args_schema.model_json_schema().get("properties", {}) if t.args_schema else {}
        assert "user_id" not in props, f"工具 {t.name} 不得暴露 user_id"
        assert "token_version" not in props, f"工具 {t.name} 不得暴露 token_version"

    # 2. 模拟 ToolNode 多线程并行执行多个 DB 工具（验证无共享 Session 竞态！）
    def call_labs(_):
        return json.loads(tool_map["list_open_labs"].invoke({"keywords": ""}))

    def call_eqs(_):
        return json.loads(tool_map["list_lab_equipments"].invoke({"lab_id": lab_id}))

    def call_mine(_):
        return json.loads(tool_map["list_my_reservations"].invoke({}))

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [
            pool.submit(call_labs, 1),
            pool.submit(call_eqs, 2),
            pool.submit(call_mine, 3),
            pool.submit(call_labs, 4),
            pool.submit(call_eqs, 5),
            pool.submit(call_mine, 6),
        ]
        outputs = [f.result() for f in futs]

    assert all("error" not in item for item in outputs), outputs
    assert outputs[0]["total"] >= 1


def test_server_side_action_confirmation_gate_and_sse_stream():
    """
    端到端测试服务端二次确认闸门 + 真实 SSE 流式帧协议：
    AI 调 prepare_lab_reservation 只产出 action_confirm 帧（0 写库）->
    他人确认 403 -> 本人确认 200 落库 -> 重放同一 Nonce 404！
    """
    tomorrow = (date.today() + timedelta(days=1)).strftime("%Y-%m-%d")
    db = SessionLocal()
    try:
        lab = db.query(Lab).filter(Lab.status == 1).order_by(Lab.id.asc()).first()
        assert lab
        lab_id = lab.id
    finally:
        db.close()

    stu_token = login_and_get_token("student", "123456")
    adm_token = login_and_get_token("admin", "admin123")
    created_ids: list[int] = []

    class FakeProposalStreamingLLM(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "fake-proposal-streaming"

        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages: list[BaseMessage], stop=None, run_manager: CallbackManagerForLLMRun | None = None, **kwargs) -> ChatResult:
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])

        async def _agenerate(self, messages: list[BaseMessage], stop=None, run_manager: AsyncCallbackManagerForLLMRun | None = None, **kwargs) -> ChatResult:
            chunks = [c async for c in self._astream(messages, stop=stop, run_manager=run_manager, **kwargs)]
            combined = chunks[0].message
            for c in chunks[1:]:
                combined = combined + c.message
            return ChatResult(generations=[ChatGeneration(message=combined)])

        async def _astream(self, messages: list[BaseMessage], stop=None, run_manager: AsyncCallbackManagerForLLMRun | None = None, **kwargs) -> AsyncIterator[ChatGenerationChunk]:
            tool_msgs = [m for m in messages if isinstance(m, ToolMessage)]
            if len(tool_msgs) == 0:
                chunk = ChatGenerationChunk(
                    message=AIMessageChunk(
                        content="",
                        tool_call_chunks=[
                            {
                                "name": "prepare_lab_reservation",
                                "args": json.dumps(
                                    {
                                        "lab_id": lab_id,
                                        "date": tomorrow,
                                        "start_time": "16:00",
                                        "end_time": "17:00",
                                        "remark": "pytest-服务端二次确认测试",
                                    }
                                ),
                                "id": "call_prop_1",
                                "index": 0,
                            }
                        ],
                    )
                )
                if run_manager:
                    await run_manager.on_llm_new_token("", chunk=chunk)
                yield chunk
                return

            for piece in ["已为您生成预约确认单，", "请点击下方卡片中的「确认执行」完成提交。"]:
                chunk = ChatGenerationChunk(message=AIMessageChunk(content=piece))
                if run_manager:
                    await run_manager.on_llm_new_token(piece, chunk=chunk)
                yield chunk

    try:
        with patch.object(agent_service, "create_chat_model", return_value=FakeProposalStreamingLLM()):
            st, hdrs, raw_sse = asgi_raw_request(
                "POST",
                "/api/ai/chat/stream",
                body_bytes=json.dumps(
                    {"messages": [{"role": "user", "content": "帮我约明天 16:00-17:00 的实验室"}]}
                ).encode("utf-8"),
                content_type="application/json",
                token=stu_token,
            )

        assert st == 200 and "text/event-stream" in hdrs.get("content-type", "")
        assert hdrs.get("x-accel-buffering") == "no"

        frames = _parse_sse_frames(raw_sse)
        types = [f["type"] for f in frames]
        assert types[0] == "status"
        assert "tool_start" in types and "tool_end" in types and "action_confirm" in types
        assert types.count("token") >= 2 and types[-1] == "done"

        confirm_evt = next(f for f in frames if f["type"] == "action_confirm")
        action_id = confirm_evt["action_id"]

        # 关键断言 1：仅靠大模型调工具，数据库里绝对还没有这条预约！
        db_chk = SessionLocal()
        try:
            exists_before = (
                db_chk.query(Reservation)
                .filter(Reservation.remark == "pytest-服务端二次确认测试")
                .first()
            )
            assert exists_before is None, "未点击服务端确认接口前绝不允许写入数据库！"
        finally:
            db_chk.close()

        # 关键断言 2：其他用户（admin）试图代点确认 -> 必须返回 403 且不得消耗本人确认单！
        _, _, cross_res = asgi_request("POST", f"/api/ai/actions/{action_id}/confirm", token=adm_token)
        assert cross_res["code"] == 403

        # 关键断言 3：本人并发点击确认，只允许一次写库。
        def confirm():
            return asgi_request("POST", f"/api/ai/actions/{action_id}/confirm", token=stu_token)[2]

        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(confirm) for _ in range(2)]
            responses = [request.result() for request in pending]
        assert sorted(response["code"] for response in responses) == [200, 404], responses
        ok_res = next(response for response in responses if response["code"] == 200)
        res_id = ok_res["data"]["reservation"]["id"]
        created_ids.append(res_id)
        receipt_path = f"/api/ai/actions/{action_id}/receipt"
        own = asgi_request("GET", receipt_path, token=stu_token)[2]["data"]
        assert own["confirmed"] and own["reservation_id"] == res_id
        assert asgi_request("GET", receipt_path, token=adm_token)[2]["data"] == {"confirmed": False}

        # 关键断言 4：重放同一 action_id -> 已被原子消费，返回 404 防止重复提交！
        _, _, replay_res = asgi_request("POST", f"/api/ai/actions/{action_id}/confirm", token=stu_token)
        assert replay_res["code"] == 404
    finally:
        if created_ids:
            db_clean = SessionLocal()
            try:
                db_clean.query(Reservation).filter(Reservation.id.in_(created_ids)).delete(
                    synchronize_session=False
                )
                db_clean.commit()
            finally:
                db_clean.close()


@pytest.mark.rag
def test_rag_chinese_semantic_recall_and_noise_rejection():
    """验证本地 ChromaDB + BGE 中文向量库 4/4 Top-1 召回及闲聊 0 噪声过滤。"""
    kb_service.warmup()
    assert kb_service.get_collection().count() == 4

    domain_cases = [
        ("化学实验室可以带零食进去吃吗？", "安全规范.md"),
        ("周末化学实验室开不开门？几点关门？", "开放时间.md"),
        ("审核通过的预约还能不能自己取消？", "预约规则.md"),
        ("预约了整间实验室，别人还能约里面的显微镜吗？", "设备使用.md"),
    ]
    for query, expected_source in domain_cases:
        hits = kb_service.search_docs(query, top_k=2, min_score=0.45)
        assert hits and hits[0]["source"] == expected_source, (query, hits)

    # 无关闲聊应被 0.45 门槛拦截
    assert kb_service.search("今天中午吃红烧肉还是麻辣烫？") == ""


def test_rag_markdown_chunking_and_source_dedup():
    """验证长 Markdown 按标题语义切分带重叠，短文档保持完整不碎片化。"""
    short_doc = "# 短文档\n内容简短完整。"
    assert kb_service.split_markdown_chunks(short_doc) == [short_doc]

    long_doc = (
        "# 实验室总则\n\n"
        "## 第一章 入室规范\n"
        + ("进入实验室必须穿戴实验服和护目镜。" * 25)
        + "\n\n## 第二章 设备维护\n"
        + ("发现仪器异常应立即停止使用并联系管理员报修。" * 25)
    )
    chunks = kb_service.split_markdown_chunks(long_doc, max_chars=240, overlap_chars=40)
    assert len(chunks) >= 3
    assert any("第一章 入室规范" in c for c in chunks)
    assert any("第二章 设备维护" in c for c in chunks)
    assert all(c.startswith("# 实验室总则") for c in chunks)


def test_rag_rebuilds_for_a_different_embedding_model(tmp_path, monkeypatch):
    class TestEmbedding(EmbeddingFunction):
        def __init__(self, dimension):
            self.dimension = dimension

        def __call__(self, input):
            return [[1.0] + [0.0] * (self.dimension - 1) for _ in input]

        @staticmethod
        def name():
            return "test_embedding"

        def get_config(self):
            return {"dimension": self.dimension}

        @staticmethod
        def build_from_config(config):
            return TestEmbedding(config["dimension"])

    kb_dir = tmp_path / "kb"
    kb_dir.mkdir()
    (kb_dir / "预约.md").write_text("实验室预约规则", encoding="utf-8")
    monkeypatch.setattr(kb_service, "KB_DIR", kb_dir)
    monkeypatch.setattr(kb_service, "CHROMA_DIR", tmp_path / "chroma")
    monkeypatch.setattr(kb_service, "_collection", None)
    monkeypatch.setattr(kb_service.settings, "EMBEDDING_MODEL_NAME", "test-model-a")
    monkeypatch.setattr(kb_service, "_embedding_fn", TestEmbedding(2))
    first = kb_service.get_collection()
    assert len(first.get(include=["embeddings"])["embeddings"][0]) == 2

    # 同一存储目录换模型并重启，原文没变也必须重算向量。
    monkeypatch.setattr(kb_service.settings, "EMBEDDING_MODEL_NAME", "test-model-b")
    monkeypatch.setattr(kb_service, "_collection", None)
    monkeypatch.setattr(kb_service, "_embedding_fn", TestEmbedding(3))
    hits = kb_service.search_docs("预约")
    assert [hit["source"] for hit in hits] == ["预约.md"]
    assert len(kb_service.get_collection().get(include=["embeddings"])["embeddings"][0]) == 3

    for index in range(5):
        (kb_dir / f"规则-{index}.md").write_text(f"实验室规则 {index}", encoding="utf-8")
    monkeypatch.setattr(kb_service, "_collection", None)
    assert len(kb_service.search_docs("预约", top_k=6)) == 6
    assert kb_service.search_docs("预约", top_k=0) == []


@pytest.mark.parametrize("invalidated_by", ["logout", "expiry"])
def test_cancel_confirmation_only_works_for_its_session_and_before_expiry(invalidated_by, monkeypatch):
    date_str = (date.today() + timedelta(days=1)).isoformat()
    token = login_and_get_token("student", "123456")
    with SessionLocal() as db:
        student = db.query(User).filter_by(username="student").one()
        student_id, token_version = student.id, student.token_version
        lab_id = db.query(Lab.id).filter_by(status=1).order_by(Lab.id).first()[0]

    _, _, created = asgi_request(
        "POST", "/api/reservation",
        {"lab_id": lab_id, "date": date_str, "start_time": "15:00", "end_time": "16:00"},
        token=token,
    )
    assert created["code"] == 200, created
    reservation_id = created["data"]["id"]

    def cancellation_tool(version):
        return next(
            tool for tool in agent_tools.build_tools(student_id, token_version=version)
            if tool.name == "prepare_cancel_reservation"
        )

    def cancellation_card(cancel_tool):
        draft = json.loads(cancel_tool.invoke({"reservation_id": reservation_id}))
        assert draft["requires_confirmation"] is True
        return f"/api/ai/actions/{draft['action_id']}/confirm"

    now = 1000.0
    monkeypatch.setattr(action_confirm_service.settings, "REDIS_URL", "")
    monkeypatch.setattr(action_confirm_service, "monotonic", lambda: now)
    try:
        original_tool = cancellation_tool(token_version)
        old_card = cancellation_card(original_tool)
        if invalidated_by == "logout":
            _, _, logged_out = asgi_request("POST", "/api/auth/logout", token=token)
            assert logged_out["code"] == 200
            token = login_and_get_token("student", "123456")
            stale_draft = json.loads(original_tool.invoke({"reservation_id": reservation_id}))
            assert stale_draft["ok"] is False
        else:
            now += action_confirm_service.ACTION_TTL_SECONDS

        _, _, outdated = asgi_request("POST", old_card, token=token)
        assert outdated["code"] == 404
        with SessionLocal() as db:
            assert db.get(Reservation, reservation_id).status == 0
            current_version = db.get(User, student_id).token_version

        new_card = cancellation_card(cancellation_tool(current_version))
        _, _, confirmed = asgi_request("POST", new_card, token=token)
        assert confirmed["code"] == 200, confirmed
        assert confirmed["data"]["reservation"]["status"] == 3
    finally:
        with SessionLocal() as db:
            db.query(Reservation).filter_by(id=reservation_id).delete()
            db.commit()
