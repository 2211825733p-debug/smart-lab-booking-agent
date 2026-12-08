"""
首页数据看板聚合统计业务逻辑层（Dashboard Service · 第 26 章）

工程亮点：
1. 后端一次聚合（BFF 思路）：前端首页只需发 1 次 HTTP 请求，无需为了拿 total 连续调 4~5 次分页接口；
2. SQL GROUP BY 分组聚合：预约各状态数量用 1 条 `GROUP BY status` 统计完成，不重复扫描多次预约表；
3. 三表 joinedload：最近 5 条预约动态预加载 user / lab / equipment，彻底杜绝 N+1 查询；
4. 严格角色数据边界：学生只能看到本人预约统计与本人近期记录，绝不暴露全站用户数与他人预约。
"""

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.schemas.dashboard import DashboardStatsResponse
from app.services.reservation_service import _to_response


def get_dashboard_stats(db: Session, current_user: User) -> DashboardStatsResponse:
    """按当前登录用户角色聚合首页统计卡片数据与最近 5 条预约动态。"""
    is_admin = current_user.role == "admin"

    # 1. 实验室总数与开放中数量
    total_lab_count = db.query(func.count(Lab.id)).scalar() or 0
    open_lab_count = db.query(func.count(Lab.id)).filter(Lab.status == 1).scalar() or 0

    # 2. 设备总数与正常可用数量
    total_equipment_count = db.query(func.count(Equipment.id)).scalar() or 0
    normal_equipment_count = (
        db.query(func.count(Equipment.id)).filter(Equipment.status == 1).scalar() or 0
    )

    # 3. 预约按状态分组统计（1 条 GROUP BY 拿到待审核/已通过/总数！）
    res_group_query = db.query(Reservation.status, func.count(Reservation.id))
    if not is_admin:
        res_group_query = res_group_query.filter(Reservation.user_id == current_user.id)
    status_counts = {
        status_val: int(cnt) for status_val, cnt in res_group_query.group_by(Reservation.status).all()
    }

    pending_reservation_count = status_counts.get(0, 0)
    approved_reservation_count = status_counts.get(1, 0)
    total_reservation_count = sum(status_counts.values())

    # 4. 仅管理员可查看全站用户总数
    user_count = (db.query(func.count(User.id)).scalar() or 0) if is_admin else None

    # 5. 最近 5 条预约动态（使用三表 joinedload 消灭 N+1）
    recent_query = db.query(Reservation).options(
        joinedload(Reservation.user),
        joinedload(Reservation.lab),
        joinedload(Reservation.equipment),
    )
    if not is_admin:
        recent_query = recent_query.filter(Reservation.user_id == current_user.id)

    recent_items = recent_query.order_by(Reservation.id.desc()).limit(5).all()
    recent_reservations = [_to_response(item) for item in recent_items]

    # 6. 检查是否已配置真实大模型 API Key
    api_key = (settings.LLM_API_KEY or "").strip()
    ai_configured = bool(api_key and not api_key.startswith("请替换"))

    return DashboardStatsResponse(
        role=current_user.role,
        open_lab_count=open_lab_count,
        total_lab_count=total_lab_count,
        normal_equipment_count=normal_equipment_count,
        total_equipment_count=total_equipment_count,
        pending_reservation_count=pending_reservation_count,
        approved_reservation_count=approved_reservation_count,
        total_reservation_count=total_reservation_count,
        user_count=user_count,
        ai_configured=ai_configured,
        recent_reservations=recent_reservations,
    )
