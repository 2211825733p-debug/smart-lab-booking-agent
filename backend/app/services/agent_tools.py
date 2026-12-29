"""
LangGraph 智能预约 Agent 工具工厂（Agent Tools · 生产级并发与安全加固版！）

🔥 两大核心安全/并发架构铁律（修复审计发现 #1 与 #4）：
1. **每工具独立 `SessionLocal()`（彻底消灭 ToolNode 并行共享 Session 竞态！）**：
   - `build_tools` 只捕获用户 ID 和会话版本，绝不共享外部 `db: Session` 或 detached ORM 对象！
   - 当大模型一轮同时并发吐出多个 `tool_calls`、LangGraph `ToolNode` 多线程并行执行时，
     每个工具自己 `with SessionLocal() as tool_db:` 短借短还（仅占连接几毫秒），100% 线程安全且不耗尽连接池！
2. **写操作服务端二次确认闸门（彻底封死 Prompt 注入越权写库！）**：
   - 8 个工具依然零暴露 `user_id` 参数；
   - 两个写工具升级为 **只生成服务端待确认草案**（`prepare_lab_reservation` / `prepare_cancel_reservation`），
     返回带一次性 Nonce 的 `action_id` 供前端渲染确认按钮；**大模型物理上无法绕过用户点击直接写 MySQL！**
"""

from datetime import datetime
import json
import logging

from langchain_core.tools import tool
from pydantic import ValidationError

from app.common.exceptions import BusinessException
from app.services.booking_rules import hours_error
from app.database import SessionLocal
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.schemas.reservation import AvailabilityQuery, ReservationCreateRequest
from app.services import (
    action_confirm_service,
    availability,
    equipment_service,
    kb_service,
    lab_service,
    reservation_service,
)

logger = logging.getLogger("uvicorn.error")

RESERVATION_STATUS_MAP = {
    0: "待审核",
    1: "已通过",
    2: "已拒绝",
    3: "已取消",
}

WEEKDAY_CN = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


def _get_active_user(db, user_id: int, token_version: int) -> User:
    """在工具独立会话中检查账号状态及发起对话的会话版本。"""
    user = db.get(User, user_id)
    if user is None or user.status != 1:
        raise BusinessException(message="当前账号不存在或已被禁用，请重新登录", code=401)
    if user.token_version != token_version:
        raise BusinessException(message="当前登录会话已失效，请重新登录", code=401)
    return user


def build_tools(user_id: int, *, token_version: int) -> list:
    """
    为指定登录用户构建 8 个线程安全、闭包鉴权的业务工具：
    - 只读工具（6 个）：get_availability / get_today / search_lab_docs / list_open_labs / list_lab_equipments / list_my_reservations
    - 写草案工具（2 个，只产出服务端待确认 Nonce，不直接写库）：prepare_lab_reservation / prepare_cancel_reservation
    """

    @tool
    def get_today() -> str:
        """获取服务器当前真实日期、星期几与当前时刻（用于换算今天/明天/后天/周末）。"""
        now = datetime.now()
        return json.dumps(
            {
                "date": now.strftime("%Y-%m-%d"),
                "time": now.strftime("%H:%M"),
                "weekday": WEEKDAY_CN[now.weekday()],
            },
            ensure_ascii=False,
        )

    @tool(response_format="content_and_artifact")
    def search_lab_docs(query: str) -> tuple[str, list[str]]:
        """仅检索实验室规章、开放时间、安全规范和设备使用说明。询问助手自身功能或能否代办时不要调用。"""
        try:
            hits = kb_service.search_docs(query=query)
            content = kb_service.format_hits(hits) or "知识库中未检索到与该问题直接相关的规章资料"
            return content, [hit["source"] for hit in hits]
        except Exception:
            logger.exception("Agent 工具 search_lab_docs 执行异常")
            return json.dumps({"ok": False, "error": "知识库检索暂时不可用，请稍后重试"}, ensure_ascii=False), []

    @tool
    def list_open_labs(keywords: str = "", min_capacity: int | None = None) -> str:
        """按名称/位置/简介关键字或最低容纳人数（min_capacity）查询开放实验室。"""
        try:
            kw = (keywords or "").strip() or None
            if min_capacity is not None and int(min_capacity) < 1:
                return json.dumps({"ok": False, "error": "容纳人数必须大于等于 1"}, ensure_ascii=False)
            with SessionLocal() as tool_db:
                page = lab_service.get_lab_page_list(
                    db=tool_db,
                    page=1,
                    page_size=20,
                    keywords=kw,
                    status=1,
                    min_capacity=int(min_capacity) if min_capacity is not None else None,
                )
                rows = [
                    {
                        "id": item.id,
                        "name": item.name,
                        "location": item.location,
                        "capacity": item.capacity,
                        "open_time": item.open_time,
                        "close_time": item.close_time,
                        "description": item.description,
                    }
                    for item in page.list
                ]
                return json.dumps({"total": page.total, "labs": rows}, ensure_ascii=False)
        except Exception:
            logger.exception("Agent 工具 list_open_labs 执行异常")
            return json.dumps({"ok": False, "error": "查询开放实验室失败，请稍后重试"}, ensure_ascii=False)

    @tool
    def list_lab_equipments(lab_id: int | None = None, keywords: str = "") -> str:
        """查询设备数量、清单与状态。指定实验室时必传整数 lab_id，只有室名时先等 list_open_labs 返回编号。keywords 用于筛选设备，仅跨实验室查找时可省略 lab_id。"""
        try:
            kw = (keywords or "").strip() or None
            with SessionLocal() as tool_db:
                page = equipment_service.get_equipment_page_list(
                    db=tool_db,
                    page=1,
                    page_size=20,
                    lab_id=int(lab_id) if lab_id is not None else None,
                    keywords=kw,
                )
                rows = [
                    {
                        "id": item.id,
                        "name": item.name,
                        "lab_id": item.lab_id,
                        "lab_name": item.lab_name,
                        "spec": item.spec,
                        "quantity": item.quantity,
                        "status": item.status,
                        "status_label": "正常（需检查时段余量）" if item.status == 1 else "维修中（不可预约）",
                    }
                    for item in page.list
                ]
                return json.dumps({"total": page.total, "equipments": rows}, ensure_ascii=False)
        except Exception:
            logger.exception("Agent 工具 list_lab_equipments 执行异常")
            return json.dumps({"ok": False, "error": "查询实验室设备失败，请稍后重试"}, ensure_ascii=False)

    @tool
    def list_my_reservations(status: int | None = None) -> str:
        """
        查询当前登录用户本人的预约记录（最近 20 条，含审核备注/拒绝原因）。核实操作结果或重试前先查，若总数更多，不能用本页缺失推断旧预约不存在。
        可选参数 status：0-待审核，1-已通过，2-已拒绝，3-已取消；不传则查全部状态。
        """
        try:
            if status is not None and int(status) not in RESERVATION_STATUS_MAP:
                return json.dumps(
                    {"ok": False, "error": "状态参数无效，仅支持 0-待审核、1-已通过、2-已拒绝、3-已取消"},
                    ensure_ascii=False,
                )
            with SessionLocal() as tool_db:
                current_user = _get_active_user(tool_db, user_id, token_version)
                page = reservation_service.get_reservation_page_list(
                    db=tool_db,
                    current_user=current_user,
                    page=1,
                    page_size=20,
                    status=int(status) if status is not None else None,
                    only_mine=True,
                )
                rows = [
                    {
                        "id": item.id,
                        "type": item.type,
                        "lab_id": item.lab_id,
                        "lab_name": item.lab_name,
                        "equipment_id": item.equipment_id,
                        "equipment_name": item.equipment_name,
                        "date": item.date,
                        "start_time": item.start_time,
                        "end_time": item.end_time,
                        "remark": item.remark,
                        "audit_remark": item.audit_remark,
                        "status": item.status,
                        "status_label": RESERVATION_STATUS_MAP.get(item.status, str(item.status)),
                    }
                    for item in page.list
                ]
                return json.dumps({"total": page.total, "reservations": rows}, ensure_ascii=False)
        except BusinessException as exc:
            return json.dumps({"ok": False, "error": exc.message}, ensure_ascii=False)
        except Exception:
            logger.exception("Agent 工具 list_my_reservations 执行异常")
            return json.dumps({"ok": False, "error": "查询我的预约记录失败，请稍后重试"}, ensure_ascii=False)

    @tool
    def get_availability(
        lab_id: int, date: str, equipment_id: int | None = None,
        start_time: str | None = None, end_time: str | None = None,
    ) -> str:
        """查询 YYYY-MM-DD 当天的可用区间。查设备时传其 ID。可同时传入 HH:MM 起止时间，冲突时返回最多三个等长备选。"""
        try:
            query = AvailabilityQuery(lab_id=lab_id, date=date, equipment_id=equipment_id,
                                      start_time=start_time, end_time=end_time)
            with SessionLocal() as db:
                _get_active_user(db, user_id, token_version)
                return json.dumps({"ok": True, **availability.search(db, query)}, ensure_ascii=False)
        except ValidationError:
            return json.dumps({"ok": False, "error": "请检查日期和起止时间"}, ensure_ascii=False)
        except BusinessException as exc:
            return json.dumps({"ok": False, "error": exc.message}, ensure_ascii=False)

    @tool
    def prepare_lab_reservation(
        lab_id: int,
        date: str,
        start_time: str,
        end_time: str,
        equipment_id: int | None = None,
        remark: str | None = None,
    ) -> str:
        """
        仅在用户明确要求新预约且信息齐全时调用。校验开放时间、设备归属、状态及库存，冲突时返回备选，成功才生成待确认草案。仅咨询时查空档，重试前先核实本人记录。
        系统会在聊天区自动弹出确认卡片，只有用户亲自点击「确认执行」后才会真正提交落库。
        参数：
        - lab_id: 实验室数字 ID（必填，若未知请先调 list_open_labs）
        - date: 预约日期，严格格式 YYYY-MM-DD（如 2026-12-09）
        - start_time: 开始时间，严格格式 HH:MM（如 09:00）
        - end_time: 结束时间，严格格式 HH:MM（如 10:00）
        - equipment_id: 设备数字 ID（可选；不传表示预约整间实验室）
        - remark: 预约用途备注（可选）
        """
        try:
            # 1. 先过 Pydantic 严格格式与真实日历检验
            req_data = ReservationCreateRequest(
                lab_id=lab_id,
                equipment_id=equipment_id,
                date=date,
                start_time=start_time,
                end_time=end_time,
                remark=remark,
            )

            # 2. 预检时间合法性与目标实验室/设备状态（纯只读预检，绝不写库！）
            now = datetime.now()
            today = now.strftime("%Y-%m-%d")
            now_time = now.strftime("%H:%M")
            if req_data.date < today:
                return json.dumps({"ok": False, "error": "预约日期不能早于今天"}, ensure_ascii=False)
            if req_data.end_time <= req_data.start_time:
                return json.dumps({"ok": False, "error": "预约结束时间必须晚于开始时间"}, ensure_ascii=False)
            if req_data.date == today and req_data.start_time < now_time:
                return json.dumps({"ok": False, "error": "当天的预约开始时间不能早于当前时刻"}, ensure_ascii=False)

            with SessionLocal() as tool_db:
                _get_active_user(tool_db, user_id, token_version)
                lab = tool_db.query(Lab).filter(Lab.id == req_data.lab_id).first()
                if not lab:
                    return json.dumps({"ok": False, "error": "实验室不存在"}, ensure_ascii=False)
                if lab.status != 1:
                    return json.dumps({"ok": False, "error": f"实验室「{lab.name}」当前已关闭，无法预约"}, ensure_ascii=False)
                reason = hours_error(lab, req_data.date, req_data.start_time, req_data.end_time)

                eq = None
                equipment_name = None
                if req_data.equipment_id is not None:
                    eq = tool_db.query(Equipment).filter(Equipment.id == req_data.equipment_id).first()
                    if not eq:
                        return json.dumps({"ok": False, "error": "所选实验室设备不存在"}, ensure_ascii=False)
                    if eq.lab_id != req_data.lab_id:
                        return json.dumps(
                            {"ok": False, "error": f"设备「{eq.name}」不属于实验室「{lab.name}」"},
                            ensure_ascii=False,
                        )
                    if eq.status != 1:
                        return json.dumps(
                            {"ok": False, "error": f"设备「{eq.name}」正在维修中，暂不可预约"},
                            ensure_ascii=False,
                        )
                    equipment_name = eq.name

                # 2.5 只读时段冲突预检（避免给已占用时段弹出注定失败的确认卡片；最终落库仍走悲观锁二次严检）
                if not reason:
                    try:
                        reservation_service.check_capacity(tool_db, req_data, eq, lock=False)
                    except reservation_service.BookingConflict as exc:
                        reason = exc.message
                if reason:
                    options = availability.search(tool_db, AvailabilityQuery(**req_data.model_dump(exclude={"remark"})))
                    return json.dumps(
                        {
                            "ok": False,
                            "error": reason,
                            "alternatives": options["alternatives"],
                            "alternative_labs": options.get("alternative_labs", []),
                        },
                        ensure_ascii=False,
                    )

                # 3. 写入服务端待确认草案表（生成一次性 Nonce，有效期 5 分钟）
                ticket = action_confirm_service.create_pending_action(
                    user_id=user_id,
                    token_version=token_version,
                    action_type="create_reservation",
                    payload=req_data.model_dump(),
                    summary={
                        "title": "确认提交实验室预约" if not equipment_name else "确认提交设备预约",
                        "type": "设备" if equipment_name else "实验室",
                        "lab_id": lab.id,
                        "lab_name": lab.name,
                        "equipment_id": req_data.equipment_id,
                        "equipment_name": equipment_name,
                        "date": req_data.date,
                        "start_time": req_data.start_time,
                        "end_time": req_data.end_time,
                        "remark": (req_data.remark or "").strip() or None,
                    },
                )

            return json.dumps(
                {
                    "ok": True,
                    "requires_confirmation": True,
                    "message": "已生成预约确认单（尚未写入数据库），请引导用户点击下方卡片中的「确认执行」按钮完成提交",
                    **ticket,
                },
                ensure_ascii=False,
            )
        except ValidationError as exc:
            first_err = exc.errors()[0]
            return json.dumps(
                {"ok": False, "error": f"预约参数格式错误：{first_err.get('msg', '校验失败')}"},
                ensure_ascii=False,
            )
        except BusinessException as exc:
            return json.dumps({"ok": False, "error": exc.message}, ensure_ascii=False)
        except Exception:
            logger.exception("Agent 工具 prepare_lab_reservation 执行异常")
            return json.dumps({"ok": False, "error": "生成预约确认单失败，请稍后重试"}, ensure_ascii=False)

    @tool
    def prepare_cancel_reservation(reservation_id: int) -> str:
        """
        用户首次明确要求取消指定编号时直接调用，按编号核验本人预约，仅待审核记录可生成草案。询问取消规则、核实状态或目标不明时不要调用。
        系统会在聊天区自动弹出确认卡片，只有用户亲自点击「确认执行」后才会真正取消。
        参数：
        - reservation_id: 用户指定的预约记录数字编号
        """
        try:
            with SessionLocal() as tool_db:
                _get_active_user(tool_db, user_id, token_version)
                item = tool_db.query(Reservation).filter(
                    Reservation.id == int(reservation_id), Reservation.user_id == user_id
                ).first()
                if not item:
                    return json.dumps({"ok": False, "error": "你的预约中不存在该编号"}, ensure_ascii=False)
                if item.status != 0:
                    label = RESERVATION_STATUS_MAP.get(item.status, str(item.status))
                    return json.dumps(
                        {"ok": False, "error": f"当前预约状态为「{label}」，仅待审核状态的预约可以取消"},
                        ensure_ascii=False,
                    )

                ticket = action_confirm_service.create_pending_action(
                    user_id=user_id,
                    token_version=token_version,
                    action_type="cancel_reservation",
                    payload={"reservation_id": item.id},
                    summary={
                        "title": f"确认取消预约（编号 #{item.id}）",
                        "reservation_id": item.id,
                        "lab_name": item.lab.name if item.lab else f"实验室#{item.lab_id}",
                        "equipment_name": item.equipment.name if item.equipment else None,
                        "date": item.date,
                        "start_time": item.start_time,
                        "end_time": item.end_time,
                    },
                )

            return json.dumps(
                {
                    "ok": True,
                    "requires_confirmation": True,
                    "message": "已生成取消预约确认单（尚未修改数据库），请引导用户点击下方卡片中的「确认执行」按钮完成取消",
                    **ticket,
                },
                ensure_ascii=False,
            )
        except BusinessException as exc:
            return json.dumps({"ok": False, "error": exc.message}, ensure_ascii=False)
        except Exception:
            logger.exception("Agent 工具 prepare_cancel_reservation 执行异常")
            return json.dumps({"ok": False, "error": "生成取消确认单失败，请稍后重试"}, ensure_ascii=False)

    return [
        get_today,
        search_lab_docs,
        list_open_labs,
        list_lab_equipments,
        list_my_reservations,
        get_availability,
        prepare_lab_reservation,
        prepare_cancel_reservation,
    ]
