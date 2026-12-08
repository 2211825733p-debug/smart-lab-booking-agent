"""
API 路由汇总入口
作用：统一挂载 /api 前缀，将各业务子路由集中注册到 api_router 中
"""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.ai import router as ai_router
from app.api.auth import router as auth_router
from app.api.dashboard import router as dashboard_router
from app.api.equipment import router as equipment_router
from app.api.files import router as files_router
from app.api.lab import router as lab_router
from app.api.reservation import router as reservation_router
from app.api.user import router as user_router
from app.common.exceptions import BusinessException
from app.common.response import Response
from app.database import get_db

# 所有业务接口统一以 /api 开头
api_router = APIRouter(prefix="/api")

# 注册各业务模块子路由
api_router.include_router(auth_router)  # /api/auth/*
api_router.include_router(user_router)  # /api/user/*
api_router.include_router(files_router)  # /api/files/*
api_router.include_router(lab_router)  # /api/lab/*（第 15 章新增）
api_router.include_router(equipment_router)  # /api/equipment/*（第 16 章新增）
api_router.include_router(reservation_router)  # /api/reservation/*（第 18 章新增）
api_router.include_router(ai_router)  # /api/ai/*（第 20 章新增）
api_router.include_router(dashboard_router)  # /api/dashboard/*（第 26 章新增）


@api_router.get("/health", tags=["系统检测"], summary="后端健康检查接口（含真实数据库探活）")
def health_check(db: Session = Depends(get_db)):
    """执行真实 MySQL `SELECT 1` 探活，避免数据库断连时仍假报健康 200。"""
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        raise BusinessException(message="数据库连接异常，服务暂不可用", code=503)
    return Response.success(data={"status": "ok", "database": "connected"}, message="后端服务运行正常")
