import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { pl } from '../../i18n/pl'
import { ChatSidebar } from './ChatSidebar'
import { ChatView } from './ChatView'
import { HttpError, useAdvisorStatus, useChat, usePatchChat } from './queries'
import { useAdvisorStream } from './useAdvisorStream'

export function AdvisorPage() {
  const params = useParams()
  const chatId = params.chatId ? Number(params.chatId) : undefined
  const navigate = useNavigate()
  const status = useAdvisorStatus()
  // The route element is shared by /doradca and /doradca/:chatId, so navigating to the new chat keeps the stream alive.
  const stream = useAdvisorStream((id) => navigate(`/doradca/${id}`, { replace: true }))
  const chat = useChat(chatId, !stream.active)
  const patch = usePatchChat()
  const [override, setOverride] = useState<{ chatId?: number; model?: string; thinking?: boolean }>({})

  // A saved chat stores its own model/thinking (PATCH); a new chat keeps them locally until the first message.
  const saved = chat.data
  const mine = override.chatId === chatId ? override : {}
  const model = saved?.model ?? mine.model ?? status.data?.default_model ?? ''
  const thinking = saved?.thinking ?? mine.thinking ?? false
  const set = (p: { model?: string; thinking?: boolean }) =>
    chatId !== undefined ? patch.mutate({ id: chatId, ...p }) : setOverride({ chatId, ...mine, ...p })

  const notFound = chat.error instanceof HttpError && chat.error.status === 404 && !stream.active
  if (Number.isNaN(chatId) || notFound)
    return (
      <div className="flex min-h-0 flex-1 gap-4">
        <ChatSidebar />
        <div className="flex flex-1 flex-col items-center justify-center gap-3">
          <p>{pl.advisor.notFound}</p>
          <Link to="/doradca" className="text-accent underline">
            {pl.advisor.toNewChat}
          </Link>
        </div>
      </div>
    )

  const canThink = status.data?.models.find((m) => m.name === model)?.thinking ?? false
  return (
    <div className="flex min-h-0 flex-1 gap-4">
      <ChatSidebar activeId={chatId} />
      <ChatView
        chatId={chatId}
        title={chat.data?.title}
        messages={chat.data?.messages ?? []}
        live={stream.live}
        status={status.data}
        model={model}
        thinking={thinking}
        error={stream.error ?? (status.isError || (chat.isError && !notFound) ? pl.common.genericError : null)}
        running={stream.active}
        onModel={(m) => set({ model: m })}
        onThinking={(t) => set({ thinking: t })}
        onSend={(content) => stream.send({ chatId: chatId ?? null, content, model, thinking: canThink && thinking })}
        onStop={stream.stop}
      />
    </div>
  )
}
