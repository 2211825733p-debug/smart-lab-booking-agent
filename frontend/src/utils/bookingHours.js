// 闭馆日期返回 null。周末限制和管理员设置取交集。
export function bookingHours(name, open, close, weekday) {
  if (weekday === 0 || weekday === 6) {
    if (name === '化学实验室') return null
    if (name === '计算机实验室') {
      if (open < '09:00') open = '09:00'
      if (close > '17:00') close = '17:00'
    }
  }
  return open < close ? { open, close } : null
}
