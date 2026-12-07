"""
API 路由汇总入口
作用：统一挂载 /api 前缀，将各业务子路由集中注册到 api_router 中
"""

from fastapi import APIRouter

from app.api.auth import router as auth_router
from app.api.files import router as files_router
from app.api.user import router as user_router
from app.common.response import Response

# 所有业务接口统一以 /api 开头，方便前端区分接口路径与页面路径
api_router = APIRouter(prefix="/api")

# 注册权限认证路由（/api/auth/*）
api_router.include_router(auth_router)
# 注册用户信息路由（/api/user/*）
api_router.include_router(user_router)
# 注册文件管理路由（/api/files/*，第 10 章新增）
api_router.include_router(files_router)


@api_router.get("/health", tags=["系统检测"], summary="后端健康检查接口")
def health_check():
    """用于检测后端服务是否正常在线，返回统一响应格式。"""
    return Response.success(data={"status": "ok"}, message="后端服务运行正常")
