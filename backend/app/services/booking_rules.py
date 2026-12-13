"""Shared policy for booking previews, locked writes and approvals."""
from datetime import date


def opening_hours(lab, day: str) -> tuple[str, str] | None:
    opening, closing = lab.open_time or "00:00", lab.close_time or "24:00"
    if date.fromisoformat(day).weekday() >= 5:
        if lab.name == "化学实验室":
            return None
        if lab.name == "计算机实验室":
            opening, closing = max(opening, "09:00"), min(closing, "17:00")
    return (opening, closing) if opening < closing else None


def hours_error(lab, day: str, start: str, end: str) -> str | None:
    hours = opening_hours(lab, day)
    if not hours:
        if lab.name == "化学实验室" and date.fromisoformat(day).weekday() >= 5:
            return "化学实验室周末不开放，请选择工作日"
        return "该实验室当天不开放，请选择其他日期"
    opening, closing = hours
    if start < opening:
        return f"预约开始时间不能早于实验室开放时间（{opening}）"
    if end > closing:
        return f"预约结束时间不能晚于实验室关闭时间（{closing}）"
    return None


def at_capacity(rows, quantity: int) -> bool:
    """Count concurrent units by day. End events sort first at shared endpoints."""
    changes = []
    for row in rows:
        changes.append((row.date, row.start_time, 1))
        changes.append((row.date, row.end_time, -1))
    used = 0
    for _, _, delta in sorted(changes):
        used += delta
        if used >= quantity:
            return True
    return False
