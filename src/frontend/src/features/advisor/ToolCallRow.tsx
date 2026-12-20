import { useState } from 'react'
import { pl } from '../../i18n/pl'
import { cn } from '../../lib/cn'
import { Badge } from '../../components/ui/Badge'
import { Spinner } from '../../components/ui/Spinner'
import type { ToolCall } from './queries'

const pretty = (v: unknown) => JSON.stringify(v, null, 2)

/** Short "key: value" summary of the arguments for the collapsed row. */
function shortArgs(args: Record<string, unknown>): string {
  return Object.entries(args)
    .map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`)
    .join(', ')
}

function ShieldIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-3.5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <path d="M12 3l8 3v6c0 4.5-3.2 8.3-8 9-4.8-.7-8-4.5-8-9V6l8-3z" />
    </svg>
  )
}

export function ToolCallRow({ call, nested = [] }: { call: ToolCall; nested?: ToolCall[] }) {
  const delegation = call.source === 'specialist'
  // A delegation starts expanded so the specialist's own calls are visible while it works.
  const [open, setOpen] = useState(delegation)
  const specialist = delegation ? pl.advisor.specialists[call.name.replace(/^ask_/, '') as 'analyst' | 'explorer'] : undefined
  const blocked = call.status === 'blocked'
  const server = call.source.startsWith('mcp:') ? call.source.slice(4) : null
  const reason = blocked ? (call.result as { reason?: string } | undefined)?.reason : undefined
  const state = blocked
    ? pl.advisor.toolBlocked
    : call.status === 'running'
      ? pl.advisor.toolRunning
      : call.status === 'ok'
        ? pl.advisor.toolOk
        : pl.advisor.toolError
  return (
    <div data-testid={delegation ? 'delegation' : 'tool-call'} data-status={call.status} className="rounded bg-surface-2 text-sm">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left"
      >
        {call.status === 'running' ? (
          <Spinner className="size-3.5 text-accent" />
        ) : (
          <span
            aria-label={state}
            role="img"
            className={call.status === 'ok' ? 'text-positive' : blocked ? 'text-warning' : 'text-negative'}
          >
            {call.status === 'ok' ? '✓' : blocked ? <ShieldIcon /> : '✗'}
          </span>
        )}
        <span className="font-medium text-text">{delegation ? (specialist ?? call.label) : call.label}</span>
        {delegation && call.status === 'running' && <span className="text-xs text-muted">{call.label}</span>}
        {server && <Badge>{pl.advisor.mcpBadge.replace('{server}', server)}</Badge>}
        {blocked && <Badge tone="warning">{pl.advisor.toolBlocked}</Badge>}
        <span className="min-w-0 flex-1 truncate font-mono text-xs text-muted">{delegation && typeof call.args.task === 'string' ? call.args.task : shortArgs(call.args)}</span>
        {call.duration_ms != null && (
          <span className="shrink-0 font-mono text-xs text-muted">
            {pl.advisor.ms.replace('{n}', String(call.duration_ms))}
          </span>
        )}
      </button>
      {open && (
        <div className="space-y-2 border-t border-border px-3 py-2">
          {reason && (
            <p className="text-xs text-warning">
              {pl.advisor.reason}: {reason}
            </p>
          )}
          <p className="text-xs text-muted">{pl.advisor.args}</p>
          <pre className="overflow-x-auto font-mono text-xs">{pretty(call.args)}</pre>
          {call.result !== undefined && (
            <>
              <p className="text-xs text-muted">{pl.advisor.result}</p>
              <pre className={cn('max-h-64 overflow-auto font-mono text-xs', call.status === 'error' && 'text-negative')}>
                {pretty(call.result)}
              </pre>
            </>
          )}
          {nested.length > 0 && (
            <div className="space-y-1">
              {nested.map((n) => (
                <ToolCallRow key={n.call_id} call={n} />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
