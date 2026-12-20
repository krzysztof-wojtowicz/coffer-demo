import { useState } from 'react'
import { pl } from '../../i18n/pl'
import type { ToolCall } from './queries'

/** A chart the analyst drew from code; the image comes from the owner-only chart endpoint. */
export function ChartBlock({ call }: { call: ToolCall }) {
  const [open, setOpen] = useState(false)
  const code = typeof call.args.code === 'string' ? call.args.code : ''
  return (
    <figure data-testid="chart-block" className="space-y-1">
      <img
        src={`/api/advisor/charts/${call.chart_id}`}
        alt={pl.advisor.chartAlt}
        className="max-w-full rounded bg-surface-2"
      />
      <figcaption className="flex items-center gap-3 text-xs text-muted">
        {pl.advisor.chartCaption}
        <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="text-accent underline">
          {open ? pl.advisor.hideCode : pl.advisor.showCode}
        </button>
      </figcaption>
      {open && <pre className="overflow-x-auto rounded bg-surface-2 p-2 font-mono text-xs">{code}</pre>}
    </figure>
  )
}
