import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useRef, useState } from 'react'
import { pl } from '../../i18n/pl'
import { apiFetch } from '../../lib/apiFetch'
import { readSse } from '../../lib/sse'
import { chatQuery, stopChat, type MessageStatus, type LegalSource, type Source, type ToolCall } from './queries'

export type LiveAnswer = {
  userText: string
  text: string
  thinking: string
  toolCalls: ToolCall[]
  status: MessageStatus
  sources: Source[]
  legalSources: LegalSource[]
}

export type SendArgs = { chatId: number | null; content: string; model?: string; thinking?: boolean }

type Data = Record<string, any> // eslint-disable-line -- event payloads are validated by the server contract

/** Streams one answer from POST /api/advisor/messages and keeps it in local state until the saved chat is refetched. */
export function useAdvisorStream(onChat?: (chatId: number) => void) {
  const qc = useQueryClient()
  const [live, setLive] = useState<LiveAnswer | null>(null)
  const [error, setError] = useState<string | null>(null)
  const chatIdRef = useRef<number | null>(null)
  const running = useRef(false)
  const [busy, setBusy] = useState(false)

  const patch = (f: (a: LiveAnswer) => Partial<LiveAnswer>) => setLive((a) => (a ? { ...a, ...f(a) } : a))

  const send = useCallback(
    async ({ chatId, content, model, thinking }: SendArgs) => {
      if (running.current) return
      running.current = true
      setBusy(true)
      chatIdRef.current = chatId
      setError(null)
      try {
        const res = await apiFetch('/api/advisor/messages', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
          body: JSON.stringify({ chat_id: chatId, content, model, thinking }),
        })
        if (!res.ok || !res.body) {
          const body = (await res.json().catch(() => null)) as { detail?: unknown } | null
          setError(typeof body?.detail === 'string' ? body.detail : pl.common.genericError)
          return
        }
        setLive({ userText: content, text: '', thinking: '', toolCalls: [], status: 'streaming', sources: [], legalSources: [] })
        let finished = false
        for await (const { event, data } of readSse(res.body)) {
          const d = data as Data
          if (event === 'chat') {
            chatIdRef.current = d.chat_id
            onChat?.(d.chat_id)
          } else if (event === 'thinking') patch((a) => ({ thinking: a.thinking + d.delta }))
          else if (event === 'text') patch((a) => ({ text: a.text + d.delta }))
          else if (event === 'tool_call')
            patch((a) => ({
              toolCalls: [...a.toolCalls, { ...(d as Omit<ToolCall, 'status' | 'text_offset'>), status: 'running', text_offset: a.text.length }],
            }))
          else if (event === 'tool_result')
            patch((a) => ({
              toolCalls: a.toolCalls.map((t) =>
                t.call_id === d.call_id ? { ...t, status: d.status, duration_ms: d.duration_ms, result: d.result, chart_id: d.chart_id } : t,
              ),
            }))
          else if (event === 'done') {
            finished = true
            patch(() => ({ status: d.status, sources: d.sources ?? [], legalSources: d.legal_sources ?? [] }))
          } else if (event === 'error') {
            finished = true
            patch(() => ({ status: 'failed' }))
          }
        }
        if (!finished) patch(() => ({ status: 'failed' }))
      } catch {
        patch(() => ({ status: 'failed' }))
        setError(pl.advisor.failed)
      } finally {
        // Keep the live answer on screen until the saved chat has been refetched, so nothing flickers.
        const id = chatIdRef.current
        if (id !== null) await qc.fetchQuery({ ...chatQuery(id), staleTime: 0 }).catch(() => {})
        await qc.invalidateQueries({ queryKey: ['advisor'] })
        setLive(null)
        running.current = false
        setBusy(false)
      }
    },
    [qc, onChat],
  )

  const stop = useCallback(() => {
    if (chatIdRef.current !== null) void stopChat(chatIdRef.current).catch(() => {})
  }, [])

  return { live, error, send, stop, active: busy }
}
