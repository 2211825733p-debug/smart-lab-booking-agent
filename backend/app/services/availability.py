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
    result = dict(date=data.date, lab_name=lab.name, equipment_name=equipment.name if equipment else None,
                  windows=[], available=None, alternatives=[])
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
    slots = result["alternatives"]
    if not slots:
        return "所选日期起七天内没有同等时长的空档"
    return "可改约 " + "、".join(f"{s['date']} {s['start_time']}–{s['end_time']}" for s in slots)
