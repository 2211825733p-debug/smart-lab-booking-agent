"""预约时段、周末开放策略与并发容量峰值的统一纯函数规则（供预检、加锁写入与审核复用）。"""

from datetime import date


def opening_hours(lab, day: str) -> tuple[str, str] | None:
    """
    计算指定实验室在某个日期（YYYY-MM-DD）的实际开放起止时段。
    若当天不开放返回 None；否则返回 (open_hhmm, close_hhmm)。
    """
    opening, closing = lab.open_time or "00:00", lab.close_time or "24:00"
    if date.fromisoformat(day).weekday() >= 5:
        if lab.name == "化学实验室":
            return None
        if lab.name == "计算机实验室":
            opening, closing = max(opening, "09:00"), min(closing, "17:00")
    return (opening, closing) if opening < closing else None


def hours_error(lab, day: str, start: str, end: str) -> str | None:
    """校验 [start, end) 是否完全落在实验室当天开放时段内，不合规时返回中文原因。"""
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
    """
    使用扫描线算法按天统计同时占用峰值，判断是否已达到或超过设备总量。
    注意：Tuple 排序时 -1（释放）自然排在 +1（占用）之前，确保端点相接（如 10:00 结束与 10:00 开始）不误判冲突！
    """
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
