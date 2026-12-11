import { useState } from 'react'
import { pl } from '../../i18n/pl'
import { cn } from '../../lib/cn'
import { Spinner } from '../../components/ui/Spinner'
import type { ToolCall } from './queries'

const pretty = (v: unknown) => JSON.stringify(v, null, 2)

/** Short "key: value" summary of the arguments for the collapsed row. */
function shortArgs(args: Record<string, unknown>): string {
  return Object.entries(args)
    .map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`)
    .join(', ')
}

export function ToolCallRow({ call }: { call: ToolCall }) {
  const [open, setOpen] = useState(false)
  const state =
    call.status === 'running' ? pl.advisor.toolRunning : call.status === 'ok' ? pl.advisor.toolOk : pl.advisor.toolError
  return (
    <div data-testid="tool-call" data-status={call.status} className="rounded bg-surface-2 text-sm">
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
            className={call.status === 'ok' ? 'text-positive' : 'text-negative'}
          >
            {call.status === 'ok' ? '✓' : '✗'}
          </span>
        )}
        <span className="font-medium text-text">{call.label}</span>
        <span className="min-w-0 flex-1 truncate font-mono text-xs text-muted">{shortArgs(call.args)}</span>
        {call.duration_ms != null && (
          <span className="shrink-0 font-mono text-xs text-muted">
            {pl.advisor.ms.replace('{n}', String(call.duration_ms))}
          </span>
        )}
      </button>
      {open && (
        <div className="space-y-2 border-t border-border px-3 py-2">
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
        </div>
      )}
    </div>
  )
}
