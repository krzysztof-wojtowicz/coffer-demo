export type SseEvent = { event: string; data: unknown }

/** Parses one SSE block ("event: x\ndata: {...}"); comments (keepalives) and blocks without data yield null. */
function parseBlock(block: string): SseEvent | null {
  let event = 'message'
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (line.startsWith(':')) continue
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
  }
  if (!data.length) return null
  const raw = data.join('\n')
  try {
    return { event, data: JSON.parse(raw) }
  } catch {
    return { event, data: raw }
  }
}

/** Reads a fetch body as server-sent events; chunks may split events anywhere. */
export async function* readSse(body: ReadableStream<Uint8Array>): AsyncGenerator<SseEvent> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  try {
    for (;;) {
      const { done, value } = await reader.read()
      buf += decoder.decode(value, { stream: !done }).replace(/\r\n/g, '\n')
      let i: number
      while ((i = buf.indexOf('\n\n')) >= 0) {
        const ev = parseBlock(buf.slice(0, i))
        buf = buf.slice(i + 2)
        if (ev) yield ev
      }
      if (done) break
    }
    const last = parseBlock(buf)
    if (last) yield last
  } finally {
    reader.releaseLock()
  }
}
