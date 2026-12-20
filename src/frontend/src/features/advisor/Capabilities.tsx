import { useRef, useState } from 'react'
import { Popover } from '../../components/ui/popover'
import { pl } from '../../i18n/pl'
import type { AdvisorStatus } from './queries'

const c = pl.advisor.capabilities

/** "Co potrafi Stocky?": the tools he has, grouped by built-in and external server. */
export function Capabilities({ status }: { status: AdvisorStatus }) {
  const [open, setOpen] = useState(false)
  const anchor = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const label = { available: c.available, unavailable: c.unavailable, connecting: c.connecting } as Record<string, string>
  return (
    <>
      <button
        ref={anchor}
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="text-xs text-muted hover:text-text"
      >
        {c.button}
      </button>
      {open && (
        <Popover anchor={anchor} panelRef={panel} onClose={() => setOpen(false)}>
          <div role="dialog" aria-label={c.button} className="max-w-sm space-y-3 p-2 text-xs">
            {(status.specialists ?? []).length > 0 ? (
              status.specialists.map((s) => (
                <section key={s.label} data-testid="specialist">
                  <h4 className="flex items-center gap-2 font-semibold">
                    {s.label}
                    <span className={s.status === 'available' ? 'font-normal text-positive' : 'font-normal text-muted'}>{label[s.status] ?? s.status}</span>
                  </h4>
                  {s.status === 'unavailable' && s.reason && <p className="mt-1 text-muted">{s.reason}</p>}
                  <ul className="mt-1 list-disc pl-4 text-muted">
                    {s.tools.map((t) => (
                      <li key={t.name}>
                        {t.label}
                        {t.status === 'unavailable' && (
                          <span className="ml-1">
                            ({c.unavailable}
                            {t.reason ? `: ${t.reason}` : ''})
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              ))
            ) : (
              <section>
                <h4 className="font-semibold">{c.builtin}</h4>
                <ul className="mt-1 list-disc pl-4 text-muted">
                  {(status.builtin_tools ?? []).map((t) => (
                    <li key={t.name}>{t.label}</li>
                  ))}
                </ul>
              </section>
            )}
            {(status.mcp_servers ?? []).map((s) => (
              <section key={s.name} data-testid="mcp-server">
                <h4 className="flex items-center gap-2 font-semibold">
                  <span className="font-mono">{s.name}</span>
                  <span className={s.status === 'available' ? 'text-positive' : 'text-muted'}>{label[s.status] ?? s.status}</span>
                </h4>
                <ul className="mt-1 list-disc pl-4 text-muted">
                  {s.tools.map((t) => (
                    <li key={t.name}>{t.label}</li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        </Popover>
      )}
    </>
  )
}
