import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { StockyAvatar } from '../../components/Logo'
import { pl } from '../../i18n/pl'
import { ThinkingBlock } from './ThinkingBlock'
import { ChartBlock } from './ChartBlock'
import { ToolCallRow } from './ToolCallRow'
import { LegalSources, Sources } from './Sources'
import { groupByParent, type MessageStatus, type LegalSource, type Source, type ToolCall } from './queries'

export type Part = { kind: 'text'; text: string } | { kind: 'tool'; call: ToolCall }

/** Interleaves the text with tool rows at the offsets where the calls happened. */
export function splitAtOffsets(text: string, calls: ToolCall[]): Part[] {
  const parts: Part[] = []
  let pos = 0
  for (const call of [...calls].sort((a, b) => a.text_offset - b.text_offset)) {
    const at = Math.min(Math.max(call.text_offset, pos), text.length)
    if (at > pos) parts.push({ kind: 'text', text: text.slice(pos, at) })
    parts.push({ kind: 'tool', call })
    pos = at
  }
  if (pos < text.length) parts.push({ kind: 'text', text: text.slice(pos) })
  return parts
}

// Raw HTML stays off (react-markdown default); only styling is added here.
const md =
  'space-y-2 text-sm leading-relaxed [&_a]:text-accent [&_a]:underline [&_code]:rounded [&_code]:bg-surface-2 [&_code]:px-1 [&_code]:font-mono [&_ol]:list-decimal [&_ol]:pl-5 [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-surface-2 [&_pre]:p-2 [&_table]:w-full [&_td]:border [&_td]:border-border [&_td]:px-2 [&_th]:border [&_th]:border-border [&_th]:px-2 [&_ul]:list-disc [&_ul]:pl-5'

export function AssistantMessage({
  text,
  thinking,
  toolCalls = [],
  status = 'complete',
  sources = [],
  legalSources = [],
  working = false,
}: {
  text: string
  thinking?: string | null
  toolCalls?: ToolCall[]
  status?: MessageStatus
  sources?: Source[]
  legalSources?: LegalSource[]
  working?: boolean
}) {
  const { top, children } = groupByParent(toolCalls)
  return (
    <div data-testid="assistant-message" className="flex gap-3">
      <StockyAvatar animated={working} />
      <div className="min-w-0 flex-1 space-y-2 rounded-md bg-surface p-3">
        <p className="text-xs font-semibold text-accent">{pl.advisor.name}</p>
        {thinking && <ThinkingBlock text={thinking} />}
        {splitAtOffsets(text, top).map((p, i) =>
          p.kind === 'tool' ? (
            <ToolCallRow key={p.call.call_id} call={p.call} nested={children.get(p.call.call_id)} />
          ) : (
            <div key={i} className={md}>
              <Markdown
                remarkPlugins={[remarkGfm]}
                // Images would let injected model output make the browser fetch an arbitrary URL carrying user data.
                disallowedElements={['img']}
                components={{
                  a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />,
                }}
              >{p.text}
              </Markdown>
            </div>
          ),
        )}
        {toolCalls
          .filter((c) => c.chart_id != null)
          .map((c) => (
            <ChartBlock key={c.call_id} call={c} />
          ))}
        <Sources sources={sources} />
        <LegalSources sources={legalSources} />
        {status === 'stopped' && <p className="text-xs text-muted">{pl.advisor.stopped}</p>}
        {status === 'failed' && (
          <p role="alert" className="text-sm text-negative">
            {pl.advisor.failed}
          </p>
        )}
      </div>
    </div>
  )
}
