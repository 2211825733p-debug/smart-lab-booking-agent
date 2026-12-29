/**
 * SSE（Server-Sent Events）流式响应解析工具。
 *
 * 工程重点：
 * - 使用 TextDecoder({ stream: true }) 处理跨 TCP 分片被截断的多字节 UTF-8 中文字符，避免乱码；
 * - 按标准双换行（\r?\n\r?\n）切帧，末尾未收齐的半帧留在缓冲区等待下一次 chunk；
 * - 若连接未收到终态事件（done 或 error）即提前关闭，主动抛错提示用户重试。
 */

function parseSseBlock(block) {
  const data = block
    .split(/\r?\n/)
    .filter((line) => line.startsWith('data:'))
    .map((line) => line.slice(5).replace(/^ /, ''))
    .join('\n')
  if (!data.trim()) return null

  try {
    return JSON.parse(data)
  } catch (error) {
    console.warn('跳过无法解析的 SSE 帧', error)
    return null
  }
}

/**
 * 读取 Fetch ReadableStream 并逐帧派发解析后的事件对象。
 * @param {ReadableStream<Uint8Array>} body 响应流
 * @param {(event: object) => void} [onEvent] 单帧回调
 */
export async function consumeChatEventStream(body, onEvent) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let receivedTerminalEvent = false

  try {
    while (true) {
      const { done, value } = await reader.read()
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })

      // 保留未完整接收的帧，直到下一段数据补齐结束空行
      const blocks = buffer.split(/\r?\n\r?\n/)
      buffer = blocks.pop()
      for (const block of blocks) {
        const event = parseSseBlock(block)
        if (!event) continue
        if (event.type === 'done' || event.type === 'error') receivedTerminalEvent = true
        onEvent?.(event)
      }
      if (done) break
    }

    if (!receivedTerminalEvent) {
      throw new Error('AI 回复连接提前关闭，请重试')
    }
  } finally {
    reader.releaseLock()
  }
}
