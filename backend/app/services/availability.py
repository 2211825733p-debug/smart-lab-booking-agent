"""按天汇总可用区间，不返回占用者或其他人的预约明细。"""
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.schemas.reservation import AvailabilityQuery
from app.services.booking_rules import opening_hours


def minutes(clock: str) -> int:
    return int(clock[:2]) * 60 + int(clock[3:])


def clock(value: int) -> str:
    return f"{value // 60:02d}:{value % 60:02d}"


def free_ranges(rows, quantity: int, first: int, last: int):
    """对端点增量求和，包场占用全部库存。相邻可用区间合并并保留最低余量。"""
    if first >= last:
        return []
    changes = {first: 0, last: 0}
    for row in rows:
        start, end = max(first, minutes(row.start_time)), min(last, minutes(row.end_time))
        if start >= end:
            continue
        units = quantity if row.equipment_id is None else 1
        changes[start] = changes.get(start, 0) + units
        changes[end] = changes.get(end, 0) - units
    free = []
    used, prev = 0, first
    for t, delta in sorted(changes.items()):
        if t > prev and used < quantity:
            if free and free[-1][1] == prev:
                free[-1][1] = t
                free[-1][2] = min(free[-1][2], quantity - used)
            else:
                free.append([prev, t, quantity - used])
        used += delta
        prev = t
    return free


def _find_alternative_labs(
    db: Session,
    target_lab: Lab,
    target_equipment: Equipment | None,
    day: str,
    start_time: str,
    end_time: str,
    *,
    limit: int = 2,
) -> list[dict]:
    """
    跨实验室替代推荐（确定性数据库实时查询，绝不凭空编造）：
    - 若原请求为设备预约：查找其他开放中且拥有同名正常设备、在同时段有余量的实验室；
    - 若原请求为整间实验室预约：查找其他开放中且在同时段整间空闲的实验室（优先容量相近或更大）。
    """
    other_labs = (
        db.query(Lab)
        .filter(Lab.id != target_lab.id, Lab.status == 1)
        .order_by((Lab.capacity >= target_lab.capacity).desc(), Lab.capacity.desc(), Lab.id.asc())
        .all()
    )
    if not other_labs:
        return []

    req_start, req_end = minutes(start_time), minutes(end_time)
    suggestions: list[dict] = []

    for alt_lab in other_labs:
        alt_hours = opening_hours(alt_lab, day)
        if not alt_hours:
            continue
        open_m, close_m = map(minutes, alt_hours)
        if req_start < open_m or req_end > min(close_m, 1439):
            continue

        if target_equipment is not None:
            alt_eq = (
                db.query(Equipment)
                .filter(
                    Equipment.lab_id == alt_lab.id,
                    Equipment.status == 1,
                    Equipment.name == target_equipment.name,
                )
                .first()
            )
            if not alt_eq:
                continue
            rows = (
                db.query(
                    Reservation.date,
                    Reservation.start_time,
                    Reservation.end_time,
                    Reservation.equipment_id,
                )
                .filter(
                    Reservation.lab_id == alt_lab.id,
                    Reservation.date == day,
                    Reservation.status.in_([0, 1]),
                    (Reservation.equipment_id == alt_eq.id) | (Reservation.equipment_id.is_(None)),
                )
                .all()
            )
            free = free_ranges(rows, alt_eq.quantity, req_start, req_end)
            if any(a <= req_start and req_end <= b for a, b, _ in free):
                suggestions.append(
                    {
                        "lab_id": alt_lab.id,
                        "lab_name": alt_lab.name,
                        "equipment_id": alt_eq.id,
                        "equipment_name": alt_eq.name,
                        "capacity": alt_lab.capacity,
                        "date": day,
                        "start_time": start_time,
                        "end_time": end_time,
                        "reason": f"同一时段有同名可用设备「{alt_eq.name}」（共 {alt_eq.quantity} 台）",
                    }
                )
        else:
            rows = (
                db.query(
                    Reservation.date,
                    Reservation.start_time,
                    Reservation.end_time,
                    Reservation.equipment_id,
                )
                .filter(
                    Reservation.lab_id == alt_lab.id,
                    Reservation.date == day,
                    Reservation.status.in_([0, 1]),
                )
                .all()
            )
            free = free_ranges(rows, 1, req_start, req_end)
            if any(a <= req_start and req_end <= b for a, b, _ in free):
                cap_note = f"容量 {alt_lab.capacity} 人"
                suggestions.append(
                    {
                        "lab_id": alt_lab.id,
                        "lab_name": alt_lab.name,
                        "equipment_id": None,
                        "equipment_name": None,
                        "capacity": alt_lab.capacity,
                        "date": day,
                        "start_time": start_time,
                        "end_time": end_time,
                        "reason": f"同一时段整间空闲（{cap_note}）",
                    }
                )

        if len(suggestions) >= limit:
            break

    return suggestions


def search(db: Session, data: AvailabilityQuery, *, now: datetime | None = None):
    now = now or datetime.now()
    day = date.fromisoformat(data.date)
    if day < now.date():
        raise BusinessException("请选择今天或未来日期")
    lab = db.get(Lab, data.lab_id)
    if not lab or lab.status != 1:
        raise BusinessException("实验室不存在或未开放")
    equipment = None
    if data.equipment_id is not None:
        equipment = db.get(Equipment, data.equipment_id)
        if not equipment or equipment.lab_id != lab.id or equipment.status != 1:
            raise BusinessException("设备不属于该实验室或正在维修")
    quantity = equipment.quantity if equipment else 1
    result = dict(
        date=data.date,
        lab_name=lab.name,
        equipment_name=equipment.name if equipment else None,
        windows=[],
        available=None,
        alternatives=[],
        alternative_labs=[],
    )
    requested = data.start_time is not None
    days = min(7, (date.max - day).days + 1) if requested else 1
    query = db.query(Reservation.date, Reservation.start_time, Reservation.end_time,
                     Reservation.equipment_id).filter(
        Reservation.lab_id == lab.id, Reservation.status.in_([0, 1]),
        Reservation.date.between(data.date, (day + timedelta(days=days-1)).isoformat()),
    )
    if equipment:
        query = query.filter((Reservation.equipment_id == equipment.id) | Reservation.equipment_id.is_(None))
    by_day = defaultdict(list)
    for row in query:
        by_day[row.date].append(row)
    if requested:
        start, end = minutes(data.start_time), minutes(data.end_time)
        duration = end - start
    for offset in range(days):
        current = day + timedelta(days=offset)
        key = current.isoformat()
        hours = opening_hours(lab, key)
        free = []
        if hours:
            opening, closing = map(minutes, hours)
            first = max(opening, now.hour * 60 + now.minute) if current == now.date() else opening
            free = free_ranges(by_day[key], quantity, first, min(closing, 1439))
        if not offset:
            result["windows"] = [dict(start_time=clock(a), end_time=clock(b), min_remaining=n)
                                 for a, b, n in free]
            if not requested:
                break
            result["available"] = any(a <= start and end <= b for a, b, _ in free)
            if result["available"]:
                break
            # 当前时段不可约时，同步计算同一时段的跨实验室/同设备替代推荐
            result["alternative_labs"] = _find_alternative_labs(
                db, lab, equipment, data.date, data.start_time, data.end_time
            )
        candidates = set()
        for a, b, _ in free:
            if b - a < duration:
                continue
            # 保留不足半小时的边界，避免漏掉恰好能容纳原时长的窗口。
            candidates.update([a, b - duration])
            candidates.update(range(a + (opening - a) % 30, b - duration + 1, 30))
        order = (lambda t: (abs(t - start), t < start)) if not offset else int
        for t in sorted(candidates, key=order):
            result["alternatives"].append(dict(date=key, start_time=clock(t), end_time=clock(t+duration)))
            if len(result["alternatives"]) == 3:
                return result
    return result


def recommendation_text(result):
    parts = []
    slots = result.get("alternatives") or []
    if slots:
        parts.append("可改约 " + "、".join(f"{s['date']} {s['start_time']}–{s['end_time']}" for s in slots))
    alt_labs = result.get("alternative_labs") or []
    if alt_labs:
        parts.append(
            "同时间替代实验室：" + "、".join(f"{item['lab_name']}（{item['reason']}）" for item in alt_labs)
        )
    return "；".join(parts) if parts else "所选日期起七天内没有同等时长的空档"
