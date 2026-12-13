import { bookingHours } from '../utils/bookingHours.js'

function minutes(time) {
  return Number(time.slice(0, 2)) * 60 + Number(time.slice(3))
}
function clock(t) {
  return String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(t % 60).padStart(2, '0')
}

// 端点相接的预约不会重复占用设备。整间预约占用所有可用台数。
function freeRanges(rows, quantity, first, last) {
  if (first >= last) return []
  const changes = new Map([
    [first, 0],
    [last, 0]
  ])
  for (const r of rows) {
    const a = Math.max(first, minutes(r.start_time))
    const b = Math.min(last, minutes(r.end_time))
    if (a >= b) continue
    const count = r.equipment_id == null ? quantity : 1
    changes.set(a, (changes.get(a) || 0) + count)
    changes.set(b, (changes.get(b) || 0) - count)
  }
  let used = 0,
    prev = first
  const free = []
  for (const [t, delta] of [...changes].sort(([a], [b]) => a - b)) {
    if (t > prev && used < quantity) {
      const tail = free.at(-1)
      if (tail && tail[1] === prev) {
        tail[1] = t
        tail[2] = Math.min(tail[2], quantity - used)
      } else free.push([prev, t, quantity - used])
    }
    used += delta
    prev = t
  }
  return free
}

export function availability(db, params, now) {
  const { date, start_time: start, end_time: end } = params
  const day = new Date(date + 'T00:00:00Z')
  if (
    !/^\d{4}-\d\d-\d\d$/.test(date) ||
    !Number.isFinite(+day) ||
    day.toISOString().slice(0, 10) !== date ||
    date < now.slice(0, 10)
  )
    return { error: '请选择有效的今天或未来日期' }
  const lab = db.labs.find((l) => l.id === Number(params.lab_id))
  if (lab?.status !== 1) return { error: '实验室不存在或未开放' }
  const eq =
    params.equipment_id == null
      ? null
      : db.equipments.find((e) => e.id === Number(params.equipment_id))
  if (params.equipment_id != null && (eq?.status !== 1 || eq.lab_id !== lab.id))
    return { error: '设备不属于该实验室或正在维修' }
  const requested = start != null || end != null
  const time = /^(?:[01]\d|2[0-3]):[0-5]\d$/
  if (requested && (!time.test(start) || !time.test(end) || start >= end))
    return { error: '请核对起止时间' }
  const goal = requested ? minutes(start) : 0
  const duration = requested ? minutes(end) - goal : 0
  const result = {
    date,
    lab_name: lab.name,
    equipment_name: eq?.name ?? null,
    windows: [],
    available: null,
    alternatives: []
  }
  const active = db.reservations.filter(
    (r) =>
      r.lab_id === lab.id &&
      [0, 1].includes(r.status) &&
      (!eq || r.equipment_id == null || r.equipment_id === eq.id)
  )
  for (
    let offset = 0;
    offset < (requested ? 7 : 1);
    offset++, day.setUTCDate(day.getUTCDate() + 1)
  ) {
    if (day.getUTCFullYear() > 9999) break
    const key = day.toISOString().slice(0, 10)
    const hours = bookingHours(
      lab.name,
      lab.open_time || '00:00',
      lab.close_time || '24:00',
      day.getUTCDay()
    )
    const opening = hours ? minutes(hours.open) : 0
    const first = key === now.slice(0, 10) ? Math.max(opening, minutes(now.slice(11, 16))) : opening
    const free = hours
      ? freeRanges(
          active.filter((r) => r.date === key),
          eq?.quantity ?? 1,
          first,
          Math.min(1439, minutes(hours.close))
        )
      : []
    if (offset === 0) {
      result.windows = free.map(([a, b, n]) => ({
        start_time: clock(a),
        end_time: clock(b),
        min_remaining: n
      }))
      if (!requested) break
      result.available = free.some(([a, b]) => a <= goal && goal + duration <= b)
      if (result.available) break
    }
    const candidates = new Set()
    for (const [a, b] of free) {
      if (b - a < duration) continue
      candidates.add(a).add(b - duration)
      for (let t = opening + Math.ceil((a - opening) / 30) * 30; t + duration <= b; t += 30)
        candidates.add(t)
    }
    const order = (a, b) => (offset ? a - b : Math.abs(a - goal) - Math.abs(b - goal) || b - a)
    for (const t of [...candidates].sort(order)) {
      result.alternatives.push({ date: key, start_time: clock(t), end_time: clock(t + duration) })
      if (result.alternatives.length === 3) return result
    }
  }
  return result
}

export function describeOptions(result) {
  if (result.error) return result.error
  if (result.available === true) return '所选时段目前可约，提交时会再次核对。'
  if (result.available === false) {
    return result.alternatives.length
      ? '可改约 ' +
          result.alternatives.map((s) => s.date + ' ' + s.start_time + '–' + s.end_time).join('、')
      : '所选日期起七天内没有同等时长的空档。'
  }
  const ranges = result.windows.map(
    (w) =>
      w.start_time +
      '–' +
      w.end_time +
      (result.equipment_name ? '（至少剩 ' + w.min_remaining + ' 台）' : '')
  )
  return (
    result.date +
    ' ' +
    result.lab_name +
    ' ' +
    (result.equipment_name || '整间') +
    ' ' +
    (ranges.join('、') || '当天暂无可用时段')
  )
}
