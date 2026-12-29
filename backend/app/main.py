r"""
FastAPI 后端应用主入口
启动方式（务必在 backend 目录下运行）：
    .\.venv\Scripts\uvicorn.exe app.main:app --reload
接口文档：
    Swagger UI：http://127.0.0.1:8000/docs
    ReDoc：http://127.0.0.1:8000/redoc
"""

import asyncio
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect as sa_inspect, text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import api_router
from app.common.exceptions import (
    BusinessException,
    business_exception_handler,
    global_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from app.common.response import Response
from app.config import UPLOAD_DIR, settings, validate_runtime_security
from app.database import Base, engine

# 必须导入所有 ORM 模型，否则 Base.metadata.create_all 无法感知这些表结构！
from app.models.ai_receipt import AIReceipt  # noqa: F401
from app.models.equipment import Equipment  # noqa: F401
from app.models.lab import Lab  # noqa: F401
from app.models.reservation import Reservation  # noqa: F401
from app.models.user import User  # noqa: F401
from app.services import kb_service
from app.services.reservation_service import run_expire_scan

logger = logging.getLogger("uvicorn.error")


def _ensure_index(inspector, table_name: str, index_name: str, columns: list[str]) -> None:
    """幂等补齐存量表复合索引，避免老版本升级后缺索引导致全表扫描。"""
    existing = {idx["name"] for idx in inspector.get_indexes(table_name)}
    if index_name in existing:
        return
    cols_sql = ", ".join(columns)
    with engine.begin() as conn:
        conn.execute(text(f"CREATE INDEX {index_name} ON {table_name} ({cols_sql})"))
    logger.info("已为存量 %s 表自动补充索引 %s (%s)", table_name, index_name, cols_sql)


def ensure_schema_columns() -> None:
    """
    轻量幂等列与索引补齐：对已存在的老表自动补充新增列与复合索引，
    避免从旧版本升级时因 create_all 不改已有表结构而缺列报错或慢查询。
    """
    inspector = sa_inspect(engine)
    if inspector.has_table("users"):
        user_cols = {col["name"] for col in inspector.get_columns("users")}
        if "token_version" not in user_cols:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN token_version INT NOT NULL DEFAULT 1 COMMENT 'JWT 会话版本号'"
                    )
                )
            logger.info("已为存量 users 表自动补充 token_version 列")

    if inspector.has_table("equipments"):
        _ensure_index(inspector, "equipments", "ix_equipments_lab_status", ["lab_id", "status"])

    if inspector.has_table("reservations"):
        res_cols = {col["name"] for col in inspector.get_columns("reservations")}
        if "audit_remark" not in res_cols:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "ALTER TABLE reservations ADD COLUMN audit_remark VARCHAR(255) NULL COMMENT '管理员审核备注/拒绝原因'"
                    )
                )
            logger.info("已为存量 reservations 表自动补充 audit_remark 列")
        _ensure_index(
            inspector, "reservations", "ix_reservations_lab_date_status", ["lab_id", "date", "status"]
        )
        _ensure_index(
            inspector, "reservations", "ix_reservations_eq_date_status", ["equipment_id", "date", "status"]
        )
        _ensure_index(
            inspector, "reservations", "ix_reservations_user_status", ["user_id", "status"]
        )
        _ensure_index(
            inspector, "reservations", "ix_reservations_status_date_end", ["status", "date", "end_time"]
        )

    if inspector.has_table("ai_action_receipts"):
        _ensure_index(
            inspector, "ai_action_receipts", "ix_ai_receipts_user_tv", ["user_id", "token_version"]
        )


async def _warmup_rag_background() -> None:
    """在后台线程中异步预热 RAG 知识库，避免首次拉取模型阻塞 HTTP 监听与 /api/health 就绪。"""
    try:
        await asyncio.to_thread(kb_service.warmup)
    except Exception as exc:
        logger.warning("RAG 向量知识库后台预热跳过（首次提问时仍会自动尝试加载）：%s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    应用生命周期管理器：
    - 启动阶段：
      0. 生产环境安全配置闸门校验（APP_ENV=prod 时缺强密钥直接拒绝启动）
      1. 自动创建尚不存在的数据库表并补齐存量表新增列（幂等操作）
      2. 按配置启动后台异步 RAG 知识库预热（不阻塞 HTTP 启动）
      3. 启动过期未审核预约的后台定时扫描协程（每 60 秒扫描一次）
    - 关闭阶段：
      优雅取消后台定时任务，防止 uvicorn 热重载或停机时残留后台协程
    """
    validate_runtime_security()

    try:
        Base.metadata.create_all(bind=engine)
        ensure_schema_columns()
        logger.info("数据库表结构检查/自动建表完成")
    except Exception as exc:
        logger.warning(
            "数据库连接/自动建表跳过（请检查 backend/.env 中的 DATABASE_URL 并确认已创建 lab_agent 库）：%s",
            exc,
        )

    # 2. 按配置启动后台异步 RAG 预热，确保传统业务与 /api/health 在无本地模型缓存时也能秒级就绪
    rag_warmup_task: asyncio.Task | None = None
    if settings.RAG_WARMUP_ON_STARTUP:
        rag_warmup_task = asyncio.create_task(_warmup_rag_background())
    else:
        logger.info("已禁用启动期 RAG 预热（RAG_WARMUP_ON_STARTUP=false），将在首次知识库检索时按需加载")

    # 3. 拉起后台定时扫描任务（第 19 章）
    expire_task = asyncio.create_task(run_expire_scan(interval_seconds=60))
    logger.info("过期未审核预约定时扫描任务已启动（周期 60 秒）")

    try:
        yield
    finally:
        # 应用关闭时先发出取消信号，再等待后台协程清理完毕
        for task in (rag_warmup_task, expire_task):
            if task is None or task.done():
                continue
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title="智能实验室预约系统 API",
    description="基于 FastAPI + LangGraph 的智能实验室预约系统后端接口",
    version="0.3.0",
    lifespan=lifespan,
)

origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册四层全局异常处理器
app.add_exception_handler(BusinessException, business_exception_handler)
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)

# 挂载业务 API 路由与静态文件目录
app.include_router(api_router)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


@app.get("/", tags=["系统检测"], summary="根路径连通性测试")
def root():
    """访问 http://127.0.0.1:8000/ 时返回统一格式的欢迎信息。"""
    return Response.success(message="Hello FastAPI - 智能实验室预约系统后端已启动")
