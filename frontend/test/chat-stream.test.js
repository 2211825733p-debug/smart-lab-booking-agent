import assert from 'node:assert/strict'
import { test } from 'node:test'
import { consumeChatEventStream } from '../src/utils/chatStream.js'

function byteStream(frames) {
  return new ReadableStream({
    start(controller) {
      for (const byte of new TextEncoder().encode(frames)) {
        controller.enqueue(Uint8Array.of(byte))
      }
      controller.close()
    }
  })
}

test('decodes split UTF-8 characters and recognizes a complete done frame', async () => {
  const body = byteStream(
    'data: {"type":"token",\r\ndata: "content":"你好"}\r\n\r\n' + 'data: {"type":"done"}\n\n'
  )
  const events = []
  await consumeChatEventStream(body, (event) => events.push(event))
  assert.deepEqual(events, [{ type: 'token', content: '你好' }, { type: 'done' }])
  assert.equal(body.locked, false)
})

test('keeps the partial reply and reports an early close', async () => {
  const body = byteStream('data: {"type":"token","content":"未完成"}\n\ndata: {"type":"done"}')
  const events = []
  await assert.rejects(
    consumeChatEventStream(body, (event) => events.push(event)),
    /连接提前关闭/
  )
  assert.deepEqual(events, [{ type: 'token', content: '未完成' }])
  assert.equal(body.locked, false)
})

test('preserves the server error as a terminal event', async () => {
  const body = byteStream('data: {"type":"error","message":"模型超时"}\n\n')
  const events = []
  await consumeChatEventStream(body, (event) => events.push(event))
  assert.deepEqual(events, [{ type: 'error', message: '模型超时' }])
})
