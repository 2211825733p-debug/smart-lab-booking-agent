import { bookingHours } from '../utils/bookingHours.js'

// 演示版与后端 booking_rules.py 使用相同的日历、时段和库存规则。
export function hoursError(lab, day, start, end) {
  const date = new Date(day + 'T00:00:00Z')
  if (
    !/^\d{4}-\d{2}-\d{2}$/.test(day) ||
    day.startsWith('0000') ||
    !Number.isFinite(+date) ||
    date.toISOString().slice(0, 10) !== day
  ) {
    return '预约日期无效，请填写真实日期（YYYY-MM-DD）'
  }
  const clock = /^(?:[01]\d|2[0-3]):[0-5]\d$/
  if (!clock.test(start) || !clock.test(end) || start >= end) return '预约时段无效，请检查起止时间'
  const hours = bookingHours(
    lab.name,
    lab.open_time || '00:00',
    lab.close_time || '24:00',
    date.getUTCDay()
  )
  if (!hours) return '该实验室当天不开放，请选择其他日期'
  const { open, close } = hours
  if (start < open || end > close) return '预约时段须在当天开放时间 ' + open + '~' + close + ' 之内'
  return null
}

export function peakUsage(rows) {
  const events = rows.flatMap((r) => [
    [r.date + r.start_time, 1],
    [r.date + r.end_time, -1]
  ])
  events.sort(([a, x], [b, y]) => a.localeCompare(b) || x - y)
  let used = 0
  let peak = 0
  for (const [, delta] of events) {
    used += delta
    peak = Math.max(peak, used)
  }
  return peak
}

function numberOf(raw) {
  if (/^\d+$/.test(raw)) return Number(raw)
  const digits = '零一二三四五六七八九'
  const s = raw.replace('两', '二')
  if (s.length === 1 && digits.includes(s)) return digits.indexOf(s)
  if (!/^[一二三四五]?十[一二三四五六七八九]?$/.test(s)) return NaN
  const [tens, ones] = s.split('十')
  return (tens ? digits.indexOf(tens) : 1) * 10 + (ones ? digits.indexOf(ones) : 0)
}

function parseClock(text, priorPeriod) {
  const pattern =
    /^(上午|早上|中午|下午|晚上|凌晨)?([零一二两三四五六七八九十\d]{1,3})(?:[:：](\d{2})|[点时](半|[零一二两三四五六七八九十\d]{1,3}分?)?)$/
  const match = text.match(pattern)
  if (!match) return null
  const period = match[1] || priorPeriod
  let hour = numberOf(match[2])
  const minute = match[4] === '半' ? 30 : numberOf(match[3] || match[4]?.replace('分', '') || '0')
  if (period && (hour < 1 || hour > 12)) return null
  const pm = period === '下午' || period === '晚上' || (period === '中午' && hour < 11)
  if (pm && hour < 12) hour += 12
  if (period === '凌晨' && hour === 12) hour = 0
  if (!(hour >= 0 && hour < 24 && minute >= 0 && minute < 60)) return null
  return { period, time: String(hour).padStart(2, '0') + ':' + String(minute).padStart(2, '0') }
}

// 演示版只为明确的操作请求生成确认卡。即使日期、时段或编号完整，也不能据此推断用户要提交。
export function requestedDraft(prompt) {
  const text = prompt.replace(/\s/g, '')
  const [request] = text.split(/备注|用途/, 1)
  const optOut =
    /(?:别|不|不要|不用|不想|不必|不需要|不打算)(?:再|直接|帮我|替我|给我)*(?:预约|约|预订|取消|提交|执行|操作|生成|办理)/
  const hypothetical = /仅查|只查|问问|咨询|了解|假如|如果|是否|只是看看|吗|[?？]/
  if (optOut.test(text) || hypothetical.test(request)) return null

  const directive = request.match(
    /^(?:今天|明天|后天|\d{4}-\d{2}-\d{2})?[，,]?(?:麻烦|请)?(?:现在|直接)?(?:帮我|替我|给我|我要|我想|想)?(取消|预约)/
  )
  if (directive?.[1] === '取消') return 'cancel'
  if (directive?.[1] === '预约') return 'create'
  return null
}

export function parseBookingIntent(db, prompt, offsetDate, queryOnly = false) {
  const [request, remark] = prompt.split(/(?:备注|用途)[：:是写为 ]*/, 2)
  const q = request.toLowerCase().replace(/\s/g, '')
  const dates = q.match(/\d{4}-\d{2}-\d{2}|今天|明天|后天/g) || []
  if (dates.length !== 1 || /大后天|明天后/.test(q))
    return { error: '请明确一个预约日期，例如明天或 YYYY-MM-DD。' }
  const offset = ['今天', '明天', '后天'].indexOf(dates[0])
  const date = offset < 0 ? dates[0] : offsetDate(offset)
  const text = q.replace(dates[0], '')
  const clock =
    /(?:上午|早上|中午|下午|晚上|凌晨)?[零一二两三四五六七八九十\d]+(?:[:：]\d+|[点时](?:半|[零一二两三四五六七八九十\d]+分?)?)/g
  const clocks = text.match(clock) || []
  const a = clocks.length === 2 && parseClock(clocks[0])
  const b = a && parseClock(clocks[1], a.period)
  const between = text.split(clock)[1]
  const wholeDay =
    queryOnly &&
    !clocks.length &&
    !/[点时刻:：]/.test(text.replaceAll('时段', '').replaceAll('时间', ''))
  if (!wholeDay && (!a || !b || !/^[-~～到至—–]$/.test(between) || /[刻差]/.test(text))) {
    return { error: '请明确起止时间，例如 14:00-15:00 或下午两点到三点。' }
  }
  const labs = db.labs.filter((l) => q.includes(l.name.toLowerCase().replace(/\s/g, '')))
  const aliases = ['GPU工作站', '树莓派', '分光光度计', '分析天平', '电子显微镜', '示波器']
  const candidates = db.equipments.filter((e) => {
    const name = e.name.toLowerCase().replace(/\s/g, '')
    return (
      q.includes(name) ||
      aliases.some((alias) => {
        const word = alias.toLowerCase()
        return name.includes(word) && q.includes(word)
      })
    )
  })
  const equipmentMatches = candidates.filter((e) => !labs.length || e.lab_id === labs[0].id)
  if (
    labs.length > 1 ||
    equipmentMatches.length > 1 ||
    /(?:[2-9]|[一二两三四五六七八九十\d]{2,}|[二两三四五六七八九十])台/.test(q)
  ) {
    return { error: '请一次只预约一间实验室或一台设备，并指定所属实验室。' }
  }
  const equipment = equipmentMatches[0]
  const lab = equipment ? db.labs.find((l) => l.id === equipment.lab_id) : labs[0]
  if (
    !lab ||
    (candidates.length && !equipment) ||
    (!equipment && /设备|仪器|工作站|显微镜|天平|套件|示波器|光度计|gpu|一台/.test(q))
  ) {
    return { error: '未能确定预约对象，请填写准确的实验室或设备全名。' }
  }
  return {
    payload: {
      lab_id: lab.id,
      equipment_id: equipment?.id ?? null,
      date,
      ...(wholeDay ? {} : { start_time: a.time, end_time: b.time }),
      remark: remark?.trim() || '在线演示预约实验'
    }
  }
}

export function cancellationTarget(pending, prompt) {
  if (!pending.length) return { error: '当前没有待审核的预约可取消。' }
  const id = prompt.match(
    /(?:#|＃|编号(?:为|是)?|预约(?:单)?)[：: ]*(\d+)\s*(?:号)?(?:的预约)?[。！!]?$/u
  )
  const ids = prompt.match(/\d+/g) || []
  if (id && ids.length === 1) {
    const target = pending.find((r) => r.id === Number(id[1]))
    return target ? { target } : { error: '未找到你名下对应编号的待审核预约，请核对编号。' }
  }
  if (
    !ids.length &&
    pending.length === 1 &&
    /^(?:帮我|请)?取消(?:我的)?预约[。！!]?$/u.test(prompt)
  ) {
    return { target: pending[0] }
  }
  return {
    error:
      '请明确要取消的预约编号，例如“取消预约 #' +
      pending[0].id +
      '”。待审核编号为 ' +
      pending.map((r) => '#' + r.id).join('、')
  }
}
