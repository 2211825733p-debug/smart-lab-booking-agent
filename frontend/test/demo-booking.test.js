import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'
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
  await handleDemoChatStream([{ role: 'user', content: prompt }], {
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
    if (event.type === 'tool_start' && event.name === 'prepare_lab_reservation') {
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
})

test('a cancellation card follows the requested ID and expires after five minutes', async () => {
  const date = readDatabase().reservations[0].date
  assert.equal((await createManualReservation(date)).code, 200)
  let card
  await chat('帮我取消预约 #1', (event) => {
    if (event.type === 'action_confirm') card = event
  })

  assert.equal(card.summary.title, '确认取消预约 #1')
  assert.equal(card.expires_in, 300)
  const db = readDatabase()
  assert.equal(db.pendingActions[card.action_id].payload.reservation_id, 1)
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

test('the lab rules shortcut shows rules instead of listing labs', async () => {
  const tools = []
  await chat('化学实验室周末开不开门？能不能带零食进去？', (event) => {
    if (event.type === 'tool_start') tools.push(event.name)
  })
  assert.deepEqual(tools, ['search_lab_kb'])
})
