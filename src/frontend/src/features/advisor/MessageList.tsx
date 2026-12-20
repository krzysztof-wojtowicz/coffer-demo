import { useEffect, useRef } from 'react'
import { AssistantMessage } from './AssistantMessage'
import type { AdvisorMessage } from './queries'
import type { LiveAnswer } from './useAdvisorStream'

function UserBubble({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <p data-testid="user-message" className="max-w-[80%] whitespace-pre-wrap rounded-md bg-accent-soft px-3 py-2 text-sm">
        {text}
      </p>
    </div>
  )
}

export function MessageList({ messages, live }: { messages: AdvisorMessage[]; live: LiveAnswer | null }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = ref.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages, live])
  return (
    <div ref={ref} className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
      {messages.map((m) =>
        m.role === 'user' ? (
          <UserBubble key={m.id} text={m.content} />
        ) : (
          <AssistantMessage key={m.id} text={m.content} thinking={m.thinking} toolCalls={m.tool_calls} status={m.status} sources={m.sources} legalSources={m.legal_sources} />
        ),
      )}
      {live && (
        <>
          <UserBubble text={live.userText} />
          <AssistantMessage
            text={live.text}
            thinking={live.thinking}
            toolCalls={live.toolCalls}
            status={live.status}
            sources={live.sources}
            legalSources={live.legalSources}
            working={live.status === 'streaming'}
          />
        </>
      )}
    </div>
  )
}
