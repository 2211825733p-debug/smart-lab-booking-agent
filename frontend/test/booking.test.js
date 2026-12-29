import { test, beforeEach, afterEach } from 'node:test'
import assert from 'node:assert/strict'
import {
  handleDemoAxiosRequest as request,
  handleDemoChatStream,
  resetDemoDatabase
} from '../src/demo/mockServer.js'

let headers
let day
const realStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')

beforeEach(async (t) => {
  const storage = new Map()
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: (key) => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, value)
    }
  })
  t.mock.method(globalThis, 'setTimeout', (callback) => setImmediate(callback))
  const seed = resetDemoDatabase()
  const { username, password } = seed.users[1]
  const login = await request({
    method: 'post',
    url: '/api/auth/login',
    data: { username, password }
  })
  headers = { Authorization: 'Bearer ' + login.data.data.token }
  day = seed.reservations[0].date
})

afterEach(() => {
  if (realStorage) Object.defineProperty(globalThis, 'localStorage', realStorage)
  else delete globalThis.localStorage
})

async function chat(content) {
  const messages = []
  await handleDemoChatStream([{ role: 'user', content }], {
    headers,
    onEvent: (e) => messages.push(e)
  })
  return messages.find((e) => e.type === 'action_confirm')
}

async function confirm(card) {
  return (
    await request({
      method: 'post',
      url: '/api/ai/actions/' + card.action_id + '/confirm',
      headers
    })
  ).data
}

async function book(fields = {}) {
  const data = {
    lab_id: 1,
    equipment_id: 1,
    date: day,
    start_time: '10:00',
    end_time: '11:00',
    ...fields
  }
  return (await request({ method: 'post', url: '/api/reservation', data, headers })).data
}

test('日期在前的明确请求仍能生成草案，引用同一句话时不生成', async () => {
  const text = '明天帮我预约 09:00-10:00 的物理实验室，备注图像识别'
  assert.equal(await chat('示例：“' + text + '”'), undefined)
  const card = await chat(text)
  assert.equal(card.action_type, 'create_reservation')
  assert.equal(card.summary.remark, '图像识别')
})

test('取消只匹配明确的待审核编号，不替换成最后一单', async () => {
  assert.equal((await book()).data.id, 3)
  assert.equal(await chat('取消预约'), undefined)
  assert.equal(await chat('取消预约 #2'), undefined)
  assert.equal(await chat('取消预约 #99'), undefined)
  const card = await chat('取消预约 #1')
  assert.equal(card.summary.reservation_id, 1)
  assert.equal((await confirm(card)).data.id, 1)
  assert.equal((await confirm(card)).code, 404)
  assert.equal((await chat('取消预约 #3')).summary.reservation_id, 3)
})

test('中文下午和设备别名解析到正确时段、正确设备，确认后保留设备编号', async () => {
  const card = await chat('帮我预约后天下午两点到三点的 GPU 工作站')
  assert.equal(card.summary.start_time, '14:00')
  assert.equal(card.summary.end_time, '15:00')
  assert.equal(card.summary.equipment_id, 1)
  assert.equal((await confirm(card)).data.equipment_id, 1)
  const physics = await chat('预约明天 09:00-10:00 的物理实验室，备注做光学实验')
  assert.equal(physics.summary.lab_id, 3)
  assert.equal(physics.summary.equipment_id, null)
})

test('缺时间、对象不清楚、设备归属错误或日期不存在时不生成确认单', async () => {
  for (const q of [
    '预约物理实验室',
    '预约明天的计算机实验室',
    '预约明天 09:00-10:00',
    '预约明天 09:00-10:00 的物理实验室 GPU 工作站',
    '预约 2099-02-31 10:00-11:00 的化学实验室',
    '预约明天 10:00-11:00 的物理实验室树莓派',
    '预约明天 10:66-11:00 的物理实验室'
  ])
    assert.equal(await chat(q), undefined, q)
  assert.notEqual((await book({ date: '2099-02-31' })).code, 200)
  assert.notEqual((await book({ start_time: '10:60' })).code, 200)
})

test('周末限制同时约束表单和演示助手', async () => {
  const sat = new Date(day)
  sat.setUTCDate(sat.getUTCDate() + (6 - sat.getUTCDay()))
  const date = sat.toISOString().slice(0, 10)
  assert.notEqual((await book({ lab_id: 2, equipment_id: null, date })).code, 200)
  assert.equal(await chat('预约 ' + date + ' 10:00-11:00 的化学实验室'), undefined)
  assert.notEqual((await book({ date, start_time: '16:00', end_time: '17:01' })).code, 200)
  assert.equal((await book({ date, start_time: '09:00', end_time: '17:00' })).code, 200)
})

test('四台设备限制、整间互斥、确认重检、端点相接', async () => {
  const draft = await chat('预约 ' + day + ' 10:00-11:00 GPU 工作站')
  for (let i = 0; i < 4; i++) assert.equal((await book()).code, 200)
  assert.equal((await book()).code, 409)
  assert.equal((await confirm(draft)).code, 409)
  assert.equal((await book({ equipment_id: null })).code, 409)
  assert.equal((await book({ start_time: '11:00', end_time: '12:00' })).code, 200)
})

test('创建和取消草案在第 300 秒失效，299 秒时仍可使用', async (t) => {
  const start = Date.now()
  const now = t.mock.method(Date, 'now', () => start)
  const early = await chat('预约明天 10:00-11:00 的物理实验室')
  const late = await chat('预约明天 11:00-12:00 的物理实验室')
  const cancel = await chat('取消预约 #1')
  now.mock.mockImplementation(() => start + 299000)
  assert.equal((await confirm(early)).code, 200)
  now.mock.mockImplementation(() => start + 300000)
  assert.equal((await confirm(late)).code, 404)
  assert.equal((await confirm(cancel)).code, 404)
})

async function querySlots(params) {
  return (
    await request({
      method: 'get',
      url: '/api/reservation/availability',
      headers,
      params: { lab_id: 1, date: day, ...params }
    })
  ).data
}
test('查询整间与设备余量，冲突推荐三个等长时间，取消后释放', async () => {
  const params = { equipment_id: 1, start_time: '10:00', end_time: '11:00' }
  const first = await book()
  assert.equal((await querySlots({ ...params, equipment_id: null })).data.available, false)
  assert.equal((await querySlots(params)).data.windows[0].min_remaining, 3)
  for (let i = 0; i < 3; i++) await book()
  const blocked = (await querySlots(params)).data
  assert.equal(blocked.available, false)
  assert.deepEqual(
    blocked.alternatives.map((s) => s.start_time),
    ['11:00', '09:00', '11:30']
  )
  for (const option of blocked.alternatives) {
    assert.equal((await querySlots({ ...params, ...option })).data.available, true)
  }
  await request({ method: 'put', url: '/api/reservation/' + first.data.id + '/cancel', headers })
  assert.equal((await querySlots(params)).data.available, true)
})
test('周末闭馆向工作日推荐，忽略维修或错误归属的设备', async () => {
  const date = new Date(day)
  date.setUTCDate(date.getUTCDate() + 6 - date.getUTCDay())
  const saturday = date.toISOString().slice(0, 10)
  const result = await querySlots({
    lab_id: 2,
    date: saturday,
    start_time: '09:30',
    end_time: '11:00'
  })
  assert.deepEqual(result.data.windows, [])
  assert.equal(result.data.alternatives.length, 3)
  assert.ok(result.data.alternatives.every((s) => new Date(s.date).getUTCDay() === 1))
  assert.notEqual((await querySlots({ equipment_id: 5 })).code, 200)
  assert.notEqual((await querySlots({ date: '2099-02-31' })).code, 200)
  assert.notEqual((await querySlots({ start_time: '10:00' })).code, 200)
})
test('演示助手区分查询与提交，没有余量时只推荐，不创建草案', async () => {
  async function ask(content) {
    const events = []
    await handleDemoChatStream([{ role: 'user', content }], {
      headers,
      onEvent: (e) => events.push(e)
    })
    assert.ok(!events.some((e) => e.type === 'action_confirm'))
    return events
      .filter((e) => e.type === 'token')
      .map((e) => e.content)
      .join('')
  }
  assert.match(await ask('明天的物理实验室有哪些空闲时段？'), /08:00–14:00/)
  assert.match(await ask('明天的 GPU 工作站有哪些空闲时段？'), /剩 4 台/)
  assert.match(await ask('预约明天 14:00-15:00 的物理实验室'), /可改约/)
})
