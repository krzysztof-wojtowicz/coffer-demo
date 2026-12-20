import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { components } from '../../api/schema'
import { apiFetch } from '../../lib/apiFetch'

type S = components['schemas']
export type ChatSummary = S['ChatOut']
export type ChatDetail = S['ChatDetailOut']
export type AdvisorStatus = S['StatusOut']
export type ModelInfo = S['ModelOut']
export type LlmCallRow = S['LlmCallOut']
export type ChatAdvanced = S['AdvancedOut']
export type AdvisorMessage = S['MessageOut']
export type Source = S['SourceOut']
export type LegalSource = S['LegalSourceOut']
export type MessageStatus = string // complete | streaming | stopped | failed
/** Saved calls (ToolCallOut) and live ones (status "running") share this shape in the UI. */
export type ToolCall = {
  call_id: string
  name: string
  label: string
  source: string
  args: Record<string, unknown>
  result?: unknown
  status: string
  duration_ms?: number | null
  text_offset: number
  specialist?: string | null
  parent_call_id?: string | null
  chart_id?: number | null
}

/** Top-level calls plus the nested ones keyed by their delegation; old chats have no parents and stay flat. */
export function groupByParent(calls: ToolCall[]) {
  const children = new Map<string, ToolCall[]>()
  const top: ToolCall[] = []
  for (const c of calls) {
    if (c.parent_call_id) children.set(c.parent_call_id, [...(children.get(c.parent_call_id) ?? []), c])
    else top.push(c)
  }
  return { top, children }
}

export class HttpError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function advisorFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(`/api/advisor${path}`, init)
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null
    throw new HttpError(res.status, typeof body?.detail === 'string' ? body.detail : '')
  }
  return (res.status === 204 ? undefined : await res.json()) as T
}

export const useAdvisorStatus = () =>
  useQuery({ queryKey: ['advisor', 'status'], queryFn: () => advisorFetch<AdvisorStatus>('/status') })

export const useChats = () =>
  useQuery({ queryKey: ['advisor', 'chats'], queryFn: () => advisorFetch<ChatSummary[]>('/chats') })

export const chatQuery = (id: number | undefined) => ({
  queryKey: ['advisor', 'chat', id],
  queryFn: () => advisorFetch<ChatDetail>(`/chats/${id}`),
})

export const useChat = (id: number | undefined, enabled = true) =>
  useQuery({
    ...chatQuery(id),
    enabled: id !== undefined && enabled,
    retry: false,
  })

export const useChatAdvanced = (id: number | undefined) =>
  useQuery({
    queryKey: ['advisor', 'advanced', id],
    queryFn: () => advisorFetch<ChatAdvanced>(`/chats/${id}/advanced`),
    enabled: id !== undefined,
    retry: false,
  })

export function usePatchChat() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number } & S['ChatPatch']) =>
      advisorFetch<ChatSummary>(`/chats/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['advisor'] }),
  })
}

export function useDeleteChat() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => advisorFetch<void>(`/chats/${id}`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['advisor'] }),
  })
}

export const stopChat = (id: number) => advisorFetch<void>(`/chats/${id}/stop`, { method: 'POST' })
