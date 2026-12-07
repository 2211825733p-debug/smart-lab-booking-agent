r"""
FastAPI 后端应用主入口
启动方式（务必在 backend 目录下运行）：
    .\.venv\Scripts\uvicorn.exe app.main:app --reload
接口文档：
    Swagger UI：http://127.0.0.1:8000/docs
    ReDoc：http://127.0.0.1:8000/redoc
"""

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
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
from app.config import UPLOAD_DIR
from app.database import Base, engine

# 必须导入所有 ORM 模型，否则 Base.metadata.create_all 无法感知这些表结构
from app.models.user import User  # noqa: F401

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    应用生命周期管理器：
    - 启动阶段：自动创建尚不存在的数据库表（幂等操作，已存在的表不会重复覆盖）
    - 关闭阶段：执行资源释放
    """
    try:
        Base.metadata.create_all(bind=engine)
        logger.info("数据库表结构检查/自动建表完成")
    except Exception as exc:
        logger.warning(
            "数据库连接/自动建表跳过（请检查 backend/.env 中的 DATABASE_URL 并确认已创建 lab_agent 库）：%s",
            exc,
        )
    yield


# 创建 FastAPI 应用实例，并挂载生命周期管理器
app = FastAPI(
    title="智能实验室预约系统 API",
    description="基于 FastAPI + LangGraph 的智能实验室预约系统后端接口",
    version="0.1.0",
    lifespan=lifespan,
)

# 允许跨域访问的前端地址白名单（Vue 本地开发默认运行在 5173 端口）
origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]

# 注册 CORS 跨域中间件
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

# 挂载业务 API 路由（统一带 /api 前缀）
app.include_router(api_router)

# 挂载静态文件目录（第 10 章新增）：
# 把磁盘上的 backend/uploads/ 文件夹映射成 http://127.0.0.1:8000/uploads/<文件名>，
# 这样前端写 <img src="/uploads/xxx.png">（经 Vite 代理）就能直接把上传的头像显示出来！
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


@app.get("/", tags=["系统检测"], summary="根路径连通性测试")
def root():
    """访问 http://127.0.0.1:8000/ 时返回统一格式的欢迎信息。"""
    return Response.success(message="Hello FastAPI - 智能实验室预约系统后端已启动")
