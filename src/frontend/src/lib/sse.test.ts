import { describe, expect, it } from 'vitest'
import { readSse, type SseEvent } from './sse'

function stream(chunks: string[]): ReadableStream<Uint8Array> {
  const enc = new TextEncoder()
  return new ReadableStream({
    start(c) {
      for (const ch of chunks) c.enqueue(enc.encode(ch))
      c.close()
    },
  })
}

async function collect(chunks: string[]): Promise<SseEvent[]> {
  const out: SseEvent[] = []
  for await (const e of readSse(stream(chunks))) out.push(e)
  return out
}

describe('readSse', () => {
  it('parses events with JSON data', async () => {
    const evs = await collect(['event: chat\ndata: {"chat_id":1,"title":"Cześć"}\n\nevent: text\ndata: {"delta":"a"}\n\n'])
    expect(evs).toEqual([
      { event: 'chat', data: { chat_id: 1, title: 'Cześć' } },
      { event: 'text', data: { delta: 'a' } },
    ])
  })

  it('handles events split across chunks at any position', async () => {
    const full = 'event: text\ndata: {"delta":"zażółć"}\n\nevent: done\ndata: {"status":"complete"}\n\n'
    for (let i = 1; i < full.length; i += 7) {
      const evs = await collect([full.slice(0, i), full.slice(i)])
      expect(evs.map((e) => e.event)).toEqual(['text', 'done'])
      expect(evs[0].data).toEqual({ delta: 'zażółć' })
    }
  })

  it('splits multi-byte characters across byte chunks', async () => {
    const bytes = new TextEncoder().encode('event: text\ndata: {"delta":"ł"}\n\n')
    const idx = bytes.indexOf(0xc5) + 1
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(bytes.slice(0, idx))
        c.enqueue(bytes.slice(idx))
        c.close()
      },
    })
    const out: SseEvent[] = []
    for await (const e of readSse(body)) out.push(e)
    expect(out).toEqual([{ event: 'text', data: { delta: 'ł' } }])
  })

  it('ignores keepalive comments', async () => {
    const evs = await collect([': keepalive\n\n', 'event: text\ndata: {"delta":"x"}\n\n', ': keepalive\n\n'])
    expect(evs).toEqual([{ event: 'text', data: { delta: 'x' } }])
  })

  it('supports CRLF line endings', async () => {
    const evs = await collect(['event: text\r\ndata: {"delta":"x"}\r\n\r\n'])
    expect(evs).toEqual([{ event: 'text', data: { delta: 'x' } }])
  })

  it('yields nothing for an empty stream', async () => {
    expect(await collect([])).toEqual([])
  })
})
