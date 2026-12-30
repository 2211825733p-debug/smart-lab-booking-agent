/**
 * 演示模式回归测试（整合自 GitHub PR #1: codex/fix-demo-booking）
 * 验证：
 * 1. AI 流式对话生成草案期间并行提交手动预约不会被旧数据覆盖
 * 2. 取消草案严格按指定编号生成且 5 分钟后过期
 * 3. 已过期未审核预约自动释放；有关联预约的设备受保护不可停用/迁移/删除
 * 4. 规章快捷问题正确命中知识库检索而非实验室列表
 */
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'
import { demoPolicyAnswer } from '../src/demo/policyAnswers.js'
import {
  handleDemoAxiosRequest,
  handleDemoChatStream,
  resetDemoDatabase
} from '../src/demo/mockServer.js'

const storageKey = 'smart_lab_booking_demo_db_v1'
const studentHeaders = { Authorization: 'Bearer demo-2-1' }
const adminHeaders = { Authorization: 'Bearer demo-1-1' }

beforeEach(() => {
  const storage = new Map()
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: (key) => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, value)
    }
  })
  resetDemoDatabase()
})

async function request(method, url, data, headers = studentHeaders) {
  return (await handleDemoAxiosRequest({ method, url, data, headers })).data
}

function readDatabase() {
  return JSON.parse(localStorage.getItem(storageKey))
}

async function chat(prompt, onEvent) {
  const controller = new AbortController()
  const messages = Array.isArray(prompt) ? prompt : [{ role: 'user', content: prompt }]
  await handleDemoChatStream(messages, {
    headers: studentHeaders,
    signal: controller.signal,
    onEvent(event) {
      onEvent(event)
      if (event.type === 'action_confirm') controller.abort()
    }
  }).catch((error) => {
    if (error.name !== 'AbortError' || !controller.signal.aborted) throw error
  })
}

test('time-only availability follow-ups keep the user-selected lab and never create drafts', async () => {
  const events = []
  await chat([
    { role: 'user', content: '明天 09:00-10:00 的物理实验室能预约吗？' },
    { role: 'assistant', content: '建议改去化学实验室。' },
    { role: 'user', content: '改成十一点到中午十二点，还是只查空档。' }
  ], e => events.push(e))
  assert.match(events.filter(e => e.type === 'token').map(e => e.content).join(''), /物理实验室 11:00–12:00/)
  assert.deepEqual(events.filter(e => e.type === 'tool_start').map(e => e.name), ['get_availability'])
  assert.ok(!events.some(e => e.type === 'action_confirm'))
})

const createManualReservation = (date) =>
  request('post', '/api/reservation', {
    lab_id: 1,
    date,
    start_time: '11:00',
    end_time: '12:00'
  })

test('saving a streamed draft preserves a reservation submitted during the stream', async () => {
  const date = readDatabase().reservations[0].date
  let manualBooking
  let card
  await chat(`帮我预约 ${date} 09:00-10:00 的物理实验室`, (event) => {
    if (event.type === 'tool_start' && event.name === 'list_open_labs') {
      manualBooking = createManualReservation(date)
    }
    if (event.type === 'action_confirm') card = event
  })
  const manual = await manualBooking
  assert.equal(manual.code, 200)
  assert.ok(readDatabase().reservations.some((r) => r.id === manual.data.id))
  assert.equal(readDatabase().reservations.length, 3)
  assert.equal(card.summary.title, '确认提交实验室预约')

  const url = `/api/ai/actions/${card.action_id}/confirm`
  assert.equal((await request('post', url)).code, 200)
  assert.equal((await request('post', url)).code, 404)
  assert.equal(readDatabase().reservations.length, 4)

  // 回执核实应返回已提交记录且他人不可读取
  const receipt = await request('get', `/api/ai/actions/${card.action_id}/receipt`)
  assert.equal(receipt.data.confirmed, true)
  const otherReceipt = await request(
    'get',
    `/api/ai/actions/${card.action_id}/receipt`,
    undefined,
    adminHeaders
  )
  assert.equal(otherReceipt.data.confirmed, false)
})

test('a cancellation card follows the requested ID and expires after five minutes', async () => {
  const date = readDatabase().reservations[0].date
  assert.equal((await createManualReservation(date)).code, 200)
  let card
  await chat('帮我取消预约 #1', (event) => {
    if (event.type === 'action_confirm') card = event
  })

  const db = readDatabase()
  assert.equal(db.pendingActions[card.action_id].payload.reservation_id, 1)
  assert.equal(card.summary.title, '确认取消预约 #1')
  assert.equal(card.expires_in, 300)
  db.pendingActions[card.action_id].expires_at = Date.now() - 1
  localStorage.setItem(storageKey, JSON.stringify(db))

  const response = await request('post', `/api/ai/actions/${card.action_id}/confirm`)
  assert.equal(response.code, 404)
  assert.equal(readDatabase().reservations.find((r) => r.id === 1).status, 0)
})

test('past bookings are released while equipment with bookings is protected', async () => {
  const db = readDatabase()
  db.reservations[0].date = '2000-01-01'
  localStorage.setItem(storageKey, JSON.stringify(db))

  const audit = await request('put', '/api/reservation/1/audit', { status: 1 }, adminHeaders)
  assert.equal(audit.code, 400)
  assert.equal(readDatabase().reservations.find((r) => r.id === 1).status, 3)
  assert.equal((await request('put', '/api/equipment/5', { status: 0 }, adminHeaders)).code, 409)
  assert.equal((await request('put', '/api/equipment/5', { lab_id: 2 }, adminHeaders)).code, 409)
  assert.equal((await request('delete', '/api/equipment/5', undefined, adminHeaders)).code, 400)
})

test('the rules shortcut answers both topics with their own sources', async () => {
  const events = []
  await chat('化学实验室周末开不开门？能不能带零食进去？', (event) => events.push(event))
  const text = events
    .filter((e) => e.type === 'token')
    .map((e) => e.content)
    .join('')
  assert.deepEqual(
    events.filter((e) => e.type === 'tool_start').map((e) => e.name),
    ['search_lab_docs']
  )
  assert.deepEqual(events.find((e) => e.type === 'tool_end').sources, ['安全规范', '开放时间'])
  assert.match(text, /周末不开放/)
  assert.match(text, /禁止带入零食/)
  assert.doesNotMatch(text, /精密光学|待审核|取消/)
})

test('a cancellation policy question never generates a cancellation draft', async () => {
  const events = []
  const before = readDatabase()
  await chat('我的预约审核通过后还能自己取消吗？', (event) => events.push(event))
  const text = events
    .filter((e) => e.type === 'token')
    .map((e) => e.content)
    .join('')
  assert.match(text, /审核通过后不能自行取消/)
  assert.doesNotMatch(text, /零食|周末/)
  assert.deepEqual(events.find((e) => e.type === 'tool_end').sources, ['预约规则'])
  assert.ok(!events.some((e) => e.type === 'action_confirm'))
  assert.deepEqual(readDatabase().pendingActions, before.pendingActions)
})

test('negative requests and questions never create a pending action', async () => {
  const before = readDatabase()
  for (const prompt of [
    '我不想取消预约 #1',
    '请不要帮我取消预约 #1',
    '我想了解取消预约 #1',
    '我只是问问，先别帮我预约明天 09:00-10:00 的物理实验室',
    '预约明天 09:00-10:00 的物理实验室，先别提交'
  ]) {
    const events = []
    await chat(prompt, (event) => events.push(event))
    assert.ok(
      !events.some((e) => e.name?.startsWith('prepare_') || e.type === 'action_confirm'),
      prompt
    )
    assert.ok(
      events.some((e) => e.type === 'token'),
      prompt
    )
  }
  assert.deepEqual(readDatabase().pendingActions, before.pendingActions)
  assert.deepEqual(readDatabase().reservations, before.reservations)
})

test('questions about a complete time range only query availability', async () => {
  const before = readDatabase().pendingActions
  for (const prompt of [
    '明天 09:00-10:00 的物理实验室能预约吗？',
    '只查一下明天 09:00-10:00 的物理实验室能不能预约，暂时不要提交'
  ]) {
    const tools = []
    await chat(prompt, (event) => {
      if (event.type === 'tool_start') tools.push(event.name)
    })
    assert.deepEqual(tools, ['get_availability'], prompt)
  }
  assert.deepEqual(readDatabase().pendingActions, before)
})

test('demo rules separate known topics, unknown policy and normal actions', () => {
  assert.deepEqual(demoPolicyAnswer('设备坏了怎么报修？要戴手套吗？').sources, ['安全规范'])
  assert.match(demoPolicyAnswer('维修中的设备能约吗？').text, /暂不可预约/)
  assert.match(demoPolicyAnswer('周六计算机实验室几点关门？').text, /17:00/)
  assert.match(demoPolicyAnswer('待审核过期怎么办？').text, /自动取消/)
  assert.deepEqual(demoPolicyAnswer('实验室停车规则是什么？').sources, [])
  assert.match(demoPolicyAnswer('包场后别人还能约设备吗？').text, /不能单独预约/)
  assert.deepEqual(demoPolicyAnswer('不要取消预约 #1，只问规则').sources, ['预约规则'])
  assert.equal(demoPolicyAnswer('帮我取消预约 #1'), null)
  assert.equal(demoPolicyAnswer('物理实验室周末有空档吗？'), null)
})

test('audit rejection records optional audit_remark and blocks approving disabled equipment', async () => {
  const date = readDatabase().reservations[0].date
  const res = await request('post', '/api/reservation', {
    lab_id: 3,
    equipment_id: 6,
    date,
    start_time: '09:00',
    end_time: '10:00'
  })
  assert.equal(res.code, 200)
  const rid = res.data.id

  // 直接改库模拟历史数据中设备已维修
  const db = readDatabase()
  db.equipments.find((e) => e.id === 6).status = 0
  localStorage.setItem(storageKey, JSON.stringify(db))

  const blocked = await request('put', `/api/reservation/${rid}/audit`, { status: 1 }, adminHeaders)
  assert.equal(blocked.code, 400)

  const rejected = await request(
    'put',
    `/api/reservation/${rid}/audit`,
    { status: 2, audit_remark: '示波器校准中' },
    adminHeaders
  )
  assert.equal(rejected.code, 200)
  assert.equal(rejected.data.status, 2)
  assert.equal(rejected.data.audit_remark, '示波器校准中')
})
