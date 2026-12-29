import test from 'node:test'
import assert from 'node:assert/strict'
import {
  chatPayload,
  clearUserSessions,
  createEmptySession,
  loadUserSessions,
  needsReceipt,
  saveUserSessions,
  tooLong
} from '../src/utils/chatHistory.js'

const q = (content) => ({ role: 'user', content })
const a = (content) => ({ role: 'assistant', content })

test('overlong and interrupted turns never break the next question', () => {
  const history = [
    q('一'), a('二'),
    q('x'.repeat(4001)), { ...a('拒绝'), isError: true },
    q('中断'), { ...a('已收到一半'), stopped: true },
    q('断网'), { ...a('只有一半'), isError: true },
    q('过长回复'), a('y'.repeat(4001))
  ]
  assert.deepEqual(chatPayload(history, '继续'), [q('一'), a('二'), q('继续')])
  assert.equal(tooLong('𠮷'.repeat(4000)), false)
  assert.equal(tooLong('𠮷'.repeat(4001)), true)
})

test('bound history by whole turns', () => {
  const history = Array.from({ length: 40 }, (_, i) => [q(String(i)), a('ok')]).flat()
  const payload = chatPayload(history, 'new')
  assert.equal(payload.length, 19)
  assert.deepEqual(payload[0], q('31'))
  assert.deepEqual(payload.at(-1), q('new'))
})

test('transport errors and consumed tickets use read-only reconciliation', () => {
  for (const error of [{ code: 'ECONNABORTED' }, { response: { status: 502 } }, { code: 404 }]) {
    assert.equal(needsReceipt(error), true)
  }
  assert.equal(needsReceipt({ code: 400 }), false)
  assert.equal(needsReceipt({ response: { status: 403 } }), false)
})

test('saved chat sessions are isolated per user and expire stale pending cards', () => {
  const store = new Map()
  Object.defineProperty(globalThis, 'sessionStorage', {
    configurable: true,
    value: {
      getItem: (k) => store.get(k) ?? null,
      setItem: (k, v) => store.set(k, v),
      removeItem: (k) => store.delete(k)
    }
  })

  const s1 = createEmptySession('学生对话')
  s1.messages = [
    q('你好'),
    {
      ...a('请确认'),
      sources: ['预约规则'],
      streaming: true,
      pendingActions: [
        { action_id: 'a1', status: 'pending', deadline: Date.now() - 1000 },
        { action_id: 'a2', status: 'pending', deadline: Date.now() + 60000 }
      ]
    }
  ]
  saveUserSessions(2, [s1], s1.id)

  // 其他用户（admin=1）完全看不到学生（2）的会话
  const adminLoaded = loadUserSessions(1)
  assert.equal(adminLoaded.sessions.length, 1)
  assert.equal(adminLoaded.sessions[0].messages.length, 0)

  // 本人恢复后：streaming 被清理，过期卡片自动标 expired，未过期卡片保持 pending
  const studentLoaded = loadUserSessions(2)
  assert.equal(studentLoaded.sessions[0].title, '学生对话')
  assert.equal(studentLoaded.sessions[0].messages[1].streaming, false)
  assert.deepEqual(studentLoaded.sessions[0].messages[1].sources, ['预约规则'])
  assert.deepEqual(chatPayload(studentLoaded.sessions[0].messages, '继续'), [q('你好'), a('请确认'), q('继续')])
  assert.equal(studentLoaded.sessions[0].messages[1].pendingActions[0].status, 'expired')
  assert.equal(studentLoaded.sessions[0].messages[1].pendingActions[1].status, 'pending')

  // 退出登录清理后彻底清空
  clearUserSessions(2)
  assert.equal(loadUserSessions(2).sessions[0].messages.length, 0)
})

test('unknown receipt status persists across reload and never downgrades to pending', () => {
  const store = new Map()
  Object.defineProperty(globalThis, 'sessionStorage', {
    configurable: true,
    value: {
      getItem: (k) => store.get(k) ?? null,
      setItem: (k, v) => store.set(k, v),
      removeItem: (k) => store.delete(k)
    }
  })

  const s = createEmptySession('断网核实')
  s.messages = [
    q('帮我预约'),
    {
      ...a('请确认'),
      pendingActions: [
        {
          action_id: 'act-unknown-1',
          status: 'unknown',
          deadline: Date.now() + 60000,
          resultMessage: '暂未确认执行结果，请先核对我的预约，避免重复提交。'
        },
        {
          action_id: 'act-confirmed-1',
          status: 'confirmed',
          deadline: Date.now() - 5000,
          resultMessage: '已核实，预约 #9 已提交。'
        }
      ]
    }
  ]
  saveUserSessions(2, [s], s.id)

  // 本人重载后：unknown 保持 unknown（绝不回退为 pending），confirmed 即使过 deadline 也保持 confirmed
  const reloaded = loadUserSessions(2)
  const actions = reloaded.sessions[0].messages[1].pendingActions
  assert.equal(actions[0].status, 'unknown')
  assert.equal(actions[1].status, 'confirmed')

  // 反例：其他用户（userId=1）加载时绝对看不到 userId=2 的待核实或已确认回执
  const other = loadUserSessions(1)
  assert.equal(other.sessions[0].messages.length, 0)
})

test('counterexample: omitting saveUserSessions causes reload state loss to be detected', () => {
  const store = new Map()
  Object.defineProperty(globalThis, 'sessionStorage', {
    configurable: true,
    value: {
      getItem: (k) => store.get(k) ?? null,
      setItem: (k, v) => store.set(k, v),
      removeItem: (k) => store.delete(k)
    }
  })

  const s = createEmptySession('未持久化反例')
  s.messages = [
    q('帮我预约'),
    { ...a('请确认'), pendingActions: [{ action_id: 'act-1', status: 'pending', deadline: Date.now() + 60000 }] }
  ]
  saveUserSessions(2, [s], s.id)

  // 模拟回归缺陷：内存中改成了 confirmed 但忘记调用 saveUserSessions
  s.messages[1].pendingActions[0].status = 'confirmed'
  const reloaded = loadUserSessions(2)
  assert.notEqual(reloaded.sessions[0].messages[1].pendingActions[0].status, 'confirmed')
})
