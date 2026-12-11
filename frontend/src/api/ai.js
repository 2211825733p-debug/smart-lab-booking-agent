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
 * 解析并分发单条完整 SSE 事件块（兼容 \r\n 与多行 data: 拼接）
 * @param {string} rawBlock 以双换行分隔出的单条 SSE 原始文本块
 * @param {(evt: object) => void} onEvent 事件回调函数
 */
function dispatchSseBlock(rawBlock, onEvent) {
  const dataLines = []
  for (const line of rawBlock.split(/\r?\n/)) {
    if (line.startsWith('data:')) {
      // 去掉 "data:" 前缀（含标准可选的单空格）
      dataLines.push(line.slice(5).trimStart())
    }
  }
  if (dataLines.length === 0) return

  const jsonStr = dataLines.join('\n').trim()
  if (!jsonStr) return

  try {
    const parsed = JSON.parse(jsonStr)
    onEvent?.(parsed)
  } catch (err) {
    console.warn('跳过无法解析的 SSE 帧：', jsonStr, err)
  }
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

  // 核心流式读取循环：使用 buffer 缓存解决 TCP 分包导致的“半截 JSON 断包”与“多帧粘包”！
  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      // stream: true 防止一个多字节中文 UTF-8 字符恰好被拆在两个网络包边界时出现乱码！
      buffer += decoder.decode(value, { stream: true })

      // 标准 SSE 帧以空行（\n\n 或 \r\n\r\n）作为分隔符
      const blocks = buffer.split(/\r?\n\r?\n/)
      // 最后一段可能是还没收完的半截帧，放回 buffer 等下一块拼齐
      buffer = blocks.pop() || ''

      for (const block of blocks) {
        if (block.trim()) {
          dispatchSseBlock(block, onEvent)
        }
      }
    }

    // 流正常结束后，把 decoder 与 buffer 中残留的尾部内容冲刷干净
    buffer += decoder.decode()
    if (buffer.trim()) {
      dispatchSseBlock(buffer, onEvent)
    }
  } finally {
    reader.releaseLock()
  }
}
