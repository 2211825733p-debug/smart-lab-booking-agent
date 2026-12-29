/**
 * AI 智能助手相关 API 接口封装（第 21 & 25 章）
 *
 * 🔥 第 25 章面试高频考点：为什么 SSE 流式接口用原生 fetch + ReadableStream，而不用 EventSource 或 Axios？
 * 1. 浏览器原生 `EventSource` 只支持 GET 请求，既不能发 POST JSON 的多轮 messages，也无法自定义
 *    `Authorization: Bearer <token>` 请求头！
 * 2. Axios 底层走 XHR，不适合浏览器端逐块流式消费；
 * 3. 原生 `fetch()` + `response.body.getReader()` + `TextDecoder` + `AbortController` 完美支持：
 *    POST JSON + JWT 请求头 + 逐字节实时读取 + 随时点击「停止生成」瞬间断开连接！
 */
import { ElMessage } from 'element-plus'
import router from '@/router'
import { getToken } from '@/utils/auth'
import { consumeChatEventStream } from '@/utils/chatStream'
import request from '@/utils/request'
import { useUser } from '@/utils/user'

/**
 * 同步整段对话接口（POST /api/ai/chat，保留兼容）
 * @param {{ messages: Array<{ role: 'user' | 'assistant', content: string }> }} data
 */
export function aiChatApi(data) {
  return request({
    url: '/api/ai/chat',
    method: 'post',
    data,
    timeout: 65000
  })
}

// Read-only reconciliation after a timeout. Never resend a confirmation.
export function getAiReceiptApi(actionId) {
  return request.get(`/api/ai/actions/${encodeURIComponent(actionId)}/receipt`)
}

/**
 * 查询当前登录用户本人的今日 AI 调用配额（GET /api/ai/quota）
 */
export function getAiQuotaApi() {
  return request.get('/api/ai/quota')
}

/**
 * 确认执行 AI 生成的待确认写操作草案（POST /api/ai/actions/{actionId}/confirm）
 * 服务端重新校验 JWT、核对归属并原子消费一次性 Nonce 后才真正写数据库！
 * @param {string} actionId 服务端签发的一次性确认单 ID
 */
export function confirmAiActionApi(actionId) {
  return request({
    url: `/api/ai/actions/${actionId}/confirm`,
    method: 'post'
  })
}

/**
 * 放弃/销毁 AI 生成的待确认草案（POST /api/ai/actions/{actionId}/reject）
 * @param {string} actionId 服务端签发的一次性确认单 ID
 */
export function rejectAiActionApi(actionId) {
  return request({
    url: `/api/ai/actions/${actionId}/reject`,
    method: 'post'
  })
}

/**
 * 流式对话接口（POST /api/ai/chat/stream · 第 25 章核心）
 *
 * @param {Array<{ role: 'user' | 'assistant', content: string }>} messages 多轮对话历史
 * @param {{ onEvent: (event: object) => void, signal?: AbortSignal }} options 回调与取消信号
 */
export async function aiChatStreamApi(messages, { onEvent, signal } = {}) {
  const baseUrl = import.meta.env.VITE_API_BASE_URL || ''
  const token = getToken()

  // GitHub Pages 纯前端交互演示模式：拦截流式对话，改走浏览器本地 SSE 模拟器（不请求真实后端或大模型 API）
  if (import.meta.env.VITE_DEMO_MODE === 'true') {
    const { handleDemoChatStream } = await import('@/demo/mockServer')
    await handleDemoChatStream(messages, {
      onEvent,
      signal,
      headers: token ? { Authorization: `Bearer ${token}` } : {}
    })
    return
  }

  const headers = {
    'Content-Type': 'application/json',
    Accept: 'text/event-stream'
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const response = await fetch(`${baseUrl}/api/ai/chat/stream`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ messages }),
    signal
  })

  // 处理非 2xx 错误响应（例如 401 登录过期、422 参数校验失败、500 服务未启动）
  if (!response.ok) {
    let errMsg = `请求失败（状态码 ${response.status}）`
    try {
      const errJson = await response.json()
      errMsg = errJson?.message || errJson?.detail || errMsg
    } catch {
      // 非 JSON 响应体时保留默认错误提示
    }

    if (response.status === 401) {
      const { clearLoginData } = useUser()
      clearLoginData()
      ElMessage.error(errMsg || '登录已失效，请重新登录')
      if (router.currentRoute.value.path !== '/login') {
        router.push('/login')
      }
    }
    throw new Error(errMsg)
  }

  if (!response.body) {
    throw new Error('当前浏览器不支持流式响应读取')
  }

  await consumeChatEventStream(response.body, onEvent)
}
