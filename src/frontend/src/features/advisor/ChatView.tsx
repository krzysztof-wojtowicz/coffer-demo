import { Card } from '../../components/ui/Card'
import { Link } from 'react-router-dom'
import { pl } from '../../i18n/pl'
import { Capabilities } from './Capabilities'
import { Composer } from './Composer'
import { MessageList } from './MessageList'
import { ModelPicker } from './ModelPicker'
import { OfflineBanner } from './OfflineBanner'
import { PresetQuestions } from './PresetQuestions'
import type { AdvisorMessage, AdvisorStatus } from './queries'
import type { LiveAnswer } from './useAdvisorStream'

export function ChatView({
  chatId,
  title,
  messages,
  live,
  status,
  model,
  thinking,
  error,
  running,
  onModel,
  onThinking,
  onSend,
  onStop,
}: {
  chatId?: number
  title?: string
  messages: AdvisorMessage[]
  live: LiveAnswer | null
  status: AdvisorStatus | undefined
  model: string
  thinking: boolean
  error: string | null
  running: boolean
  onModel: (m: string) => void
  onThinking: (t: boolean) => void
  onSend: (text: string) => void
  onStop: () => void
}) {
  const offline = status ? !status.available : false
  const empty = messages.length === 0 && !live
  return (
    <Card className="flex min-w-0 flex-1 flex-col p-0!">
      <header className="flex items-center justify-between gap-3 border-b border-border px-4 py-2">
        <h1 className="min-w-0 truncate text-sm font-semibold">{title ?? pl.advisor.newChat}</h1>
        {chatId !== undefined && (
          <Link to={`/doradca/${chatId}/zaawansowane`} className="shrink-0 text-sm text-muted hover:text-text">
            {pl.advisor.advanced}
          </Link>
        )}
      </header>
      {status && <OfflineBanner status={status} />}
      {empty ? <PresetQuestions
          onPick={onSend}
          disabled={offline || running}
          news={status?.mcp_servers?.some((s) => s.name === 'stockatoo-market' && s.status === 'available')}
        /> : <MessageList messages={messages} live={live} />}
      <div className="space-y-2 border-t border-border p-4">
        {error && (
          <p role="alert" className="text-sm text-negative">
            {error}
          </p>
        )}
        {status && (
          <div className="flex flex-wrap items-center gap-3">
            <ModelPicker
              models={status.models}
              model={model}
              thinking={thinking}
              disabled={running || offline}
              onModel={onModel}
              onThinking={onThinking}
            />
            <Capabilities status={status} />
          </div>
        )}
        <Composer disabled={offline} running={running} onSend={onSend} onStop={onStop} />
      </div>
    </Card>
  )
}
