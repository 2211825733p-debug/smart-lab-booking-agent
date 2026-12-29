/**
 * AI 对话上下文构建、回执判定与按用户隔离的多会话持久化工具模块。
 *
 * 设计要点：
 * 1. 多轮请求仅携带完整问答轮次（排除报错、中断或超长气泡），防止脏数据污染下次推理；
 * 2. 不同用户（userId）的会话历史通过独立 sessionStorage 键严格隔离，退出登录时立即清理；
 * 3. 页面切换返回时自动恢复对话与未过期确认单，已超 5 分钟有效期的卡片自动标记为已过期。
 */

export const MAX_MESSAGE_CHARS = 4000
export const tooLong = (text) => [...text].length > MAX_MESSAGE_CHARS

/**
 * 仅保留最近的完整问答轮次（最多 9 组历史 + 1 条最新提问 = 19 条），确保失败请求不会重放。
 * @param {Array<{ role: string, content: string, isError?: boolean, stopped?: boolean, streaming?: boolean }>} messages
 * @param {string} text
 */
export function chatPayload(messages, text) {
  const history = []
  for (let i = messages.length - 1; i > 0 && history.length < 18; i--) {
    const answer = messages[i]
    const question = messages[i - 1]
    if (answer.role !== 'assistant' || question.role !== 'user') continue
    if (answer.isError || answer.stopped || answer.streaming || question.isError) continue
    if (!question.content?.trim() || !answer.content?.trim()) continue
    if (tooLong(question.content) || tooLong(answer.content)) continue
    history.unshift(
      { role: 'user', content: question.content },
      { role: 'assistant', content: answer.content }
    )
  }
  return [...history, { role: 'user', content: text }]
}

/**
 * 判断确认请求报错后是否需要走只读回执核实（网络超时/5xx/404 均无法排除数据库已提交）。
 */
export function needsReceipt(err) {
  const status = err?.response?.status ?? err?.code
  return ![400, 401, 403, 409, 422].includes(status)
}

const SESSION_KEY_PREFIX = 'lab_ai_sessions_v1_u_'
const MAX_SAVED_SESSIONS = 10

function sessionStorageSafe() {
  try {
    return typeof globalThis.sessionStorage !== 'undefined' ? globalThis.sessionStorage : null
  } catch {
    return null
  }
}

function makeSessionKey(userId) {
  return `${SESSION_KEY_PREFIX}${userId}`
}

/** 创建一个空会话对象 */
export function createEmptySession(title = '新对话') {
  return {
    id: `sess_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
    title,
    updatedAt: Date.now(),
    messages: []
  }
}

/**
 * 读取指定用户的全部本地会话列表，并剥离瞬态流状态、自动标记过期确认卡。
 * @param {number | string | null | undefined} userId 当前登录用户 ID
 */
export function loadUserSessions(userId) {
  const storage = sessionStorageSafe()
  if (!storage || userId == null) {
    const first = createEmptySession()
    return { sessions: [first], activeId: first.id }
  }
  try {
    const raw = storage.getItem(makeSessionKey(userId))
    if (!raw) {
      const first = createEmptySession()
      return { sessions: [first], activeId: first.id }
    }
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed?.sessions) || parsed.sessions.length === 0) {
      const first = createEmptySession()
      return { sessions: [first], activeId: first.id }
    }
    const nowTs = Date.now()
    const sessions = parsed.sessions.slice(0, MAX_SAVED_SESSIONS).map((sess) => ({
      id: String(sess.id),
      title: String(sess.title || '新对话').slice(0, 24),
      updatedAt: Number(sess.updatedAt || nowTs),
      messages: Array.isArray(sess.messages)
        ? sess.messages.map((msg) => ({
            ...msg,
            streaming: false,
            pendingActions: Array.isArray(msg.pendingActions)
              ? msg.pendingActions.map((act) => {
                  const expired = act.status === 'pending' && act.deadline <= nowTs
                  return {
                    ...act,
                    submitting: false,
                    status: expired ? 'expired' : act.status,
                    resultMessage: expired
                      ? '确认单已过期，请重新生成。'
                      : act.resultMessage || ''
                  }
                })
              : []
          }))
        : []
    }))
    const validActive = sessions.some((s) => s.id === parsed.activeId)
      ? parsed.activeId
      : sessions[0].id
    return { sessions, activeId: validActive }
  } catch {
    const first = createEmptySession()
    return { sessions: [first], activeId: first.id }
  }
}

/**
 * 持久化指定用户的会话列表（按用户 ID 分键存储，避免串号）。
 */
export function saveUserSessions(userId, sessions, activeId) {
  const storage = sessionStorageSafe()
  if (!storage || userId == null || !Array.isArray(sessions)) return
  try {
    const trimmed = sessions.slice(0, MAX_SAVED_SESSIONS).map((sess) => ({
      id: sess.id,
      title: String(sess.title || '新对话').slice(0, 24),
      updatedAt: sess.updatedAt || Date.now(),
      messages: (sess.messages || []).slice(-60).map((msg) => ({
        role: msg.role,
        content: msg.content,
        model: msg.model || '',
        statusText: '',
        sources: Array.isArray(msg.sources) ? msg.sources : [],
        steps: Array.isArray(msg.steps)
          ? msg.steps.map((s) => ({ ...s, status: s.status === 'running' ? 'done' : s.status }))
          : [],
        stepsExpanded: false,
        pendingActions: Array.isArray(msg.pendingActions)
          ? msg.pendingActions.map((act) => ({ ...act, submitting: false }))
          : [],
        streaming: false,
        isError: Boolean(msg.isError),
        stopped: Boolean(msg.stopped)
      }))
    }))
    storage.setItem(makeSessionKey(userId), JSON.stringify({ activeId, sessions: trimmed }))
  } catch {
    // 忽略存储空间满或无痕模式禁用异常，不影响实时对话
  }
}

/**
 * 退出登录时清理指定用户的全部 AI 会话缓存，防止共用电脑时泄露历史对话。
 */
export function clearUserSessions(userId) {
  const storage = sessionStorageSafe()
  if (!storage || userId == null) return
  try {
    storage.removeItem(makeSessionKey(userId))
  } catch {
    // 忽略异常
  }
}
