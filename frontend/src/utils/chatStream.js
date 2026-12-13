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

export async function consumeChatEventStream(body, onEvent) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let receivedTerminalEvent = false

  try {
    while (true) {
      const { done, value } = await reader.read()
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })

      // 保留未完整接收的帧，直到下一段数据补齐结束空行。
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
