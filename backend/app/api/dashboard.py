"""
首页统计看板 API 路由模块（第 26 章）
接口前缀：/api/dashboard
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_user_for_role_read
from app.models.user import User
from app.services import dashboard_service

router = APIRouter(prefix="/dashboard", tags=["首页统计看板"])


@router.get("/stats", summary="获取首页聚合统计卡片与近期预约动态（需登录）")
def get_dashboard_stats(
    current_user: User = Depends(get_current_user_for_role_read),
    db: Session = Depends(get_db),
):
    """一次请求返回实验室/设备/预约统计与最近 5 条预约动态（按管理员/学生自动区分统计口径）。"""
    result = dashboard_service.get_dashboard_stats(db, current_user)
    return Response.success(data=result)
