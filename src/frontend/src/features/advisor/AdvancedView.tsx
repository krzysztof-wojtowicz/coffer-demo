import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Card } from '../../components/ui/Card'
import { pl } from '../../i18n/pl'
import { cn } from '../../lib/cn'
import { useChatAdvanced, type ChatAdvanced, type LlmCallRow } from './queries'

const t = pl.advisor.adv
type Tab = 'overview' | 'timeline' | 'raw'
const pretty = (v: unknown) => JSON.stringify(v, null, 2)
const seconds = (ms: number) => `${(ms / 1000).toFixed(1).replace('.', ',')} s`

function Overview({ data }: { data: ChatAdvanced }) {
  const u = data.usage
  const stats: [string, string][] = [
    [t.models, u.models.join(', ')],
    [t.llmCalls, String(u.llm_calls)],
    [t.promptTokens, String(u.prompt_tokens)],
    [t.completionTokens, String(u.completion_tokens)],
    [t.totalTime, seconds(u.total_ms)],
    [t.tokPerSec, u.tokens_per_second ?? '–'],
  ]
  return (
    <div className="space-y-4">
      <Card>
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
          {stats.map(([k, v]) => (
            <div key={k}>
              <dt className="text-xs text-muted">{k}</dt>
              <dd className="font-mono text-lg">{v}</dd>
            </div>
          ))}
        </dl>
      </Card>
      <Card title={t.tools}>
        {u.tools.length === 0 ? (
          <p className="text-sm text-muted">{t.empty}</p>
        ) : (
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted">
              <tr>
                <th>{t.tool}</th>
                <th>{t.calls}</th>
                <th>{t.failures}</th>
              </tr>
            </thead>
            <tbody>
              {u.tools.map((x) => (
                <tr key={`${x.source}:${x.name}`}>
                  <td className="font-mono">{x.name}</td>
                  <td>{x.calls}</td>
                  <td>{x.failures}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {(u.specialists?.length ?? 0) > 0 && (
        <Card title={t.specialistsTitle}>
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted">
              <tr>
                <th>{t.specialist}</th>
                <th>{t.delegations}</th>
                <th>{t.llmCalls}</th>
              </tr>
            </thead>
            <tbody>
              {u.specialists.map((x) => (
                <tr key={x.name} data-testid="specialist-stat">
                  <td>{pl.advisor.specialists[x.name as 'analyst' | 'explorer'] ?? x.name}</td>
                  <td>{x.delegations}</td>
                  <td>{x.llm_calls}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {(u.servers?.length ?? 0) > 0 && (
        <Card title={t.servers}>
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted">
              <tr>
                <th>{t.server}</th>
                <th>{t.calls}</th>
                <th>{t.failures}</th>
                <th>{t.blocked}</th>
              </tr>
            </thead>
            <tbody>
              {u.servers.map((x) => (
                <tr key={x.name}>
                  <td className="font-mono">{x.name}</td>
                  <td>{x.calls}</td>
                  <td>{x.failed}</td>
                  <td>{x.blocked}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  )
}

// The guard answers {error, reason}; fall back to error when no reason is given.
const blockReason = (r: unknown) => {
  const o = (r ?? {}) as { reason?: string; error?: string }
  return o.reason ?? o.error ?? ''
}

const who = (s: string | null | undefined) =>
  s ? (pl.advisor.specialists[s as 'analyst' | 'explorer'] ?? s) : t.coordinator

function Timeline({ data }: { data: ChatAdvanced }) {
  // LLM call n precedes the tool calls it requested, so tool rows follow their llm_call_id.
  return (
    <ol className="space-y-2">
      {data.llm_calls.map((c) => (
        <li key={c.id} className="space-y-1">
          <div className="rounded bg-surface p-3 text-sm">
            <span className="font-medium">
              {t.llmCall} #{c.seq}
            </span>{' '}
            <span className="font-mono text-xs text-muted">
              {c.model} · {c.prompt_tokens}+{c.completion_tokens} tok · {seconds(c.total_ms)}
            </span>{' '}
            <span className="text-xs text-muted">{who(c.specialist)}</span>
          </div>
          {data.tool_calls
            .filter((tc) => tc.llm_call_id === c.id)
            .map((tc) => (
              <div key={tc.id} className="ml-6 rounded bg-surface-2 p-2 text-sm">
                <span
                  className={tc.status === 'ok' ? 'text-positive' : tc.status === 'blocked' ? 'text-warning' : 'text-negative'}
                  aria-label={tc.status === 'blocked' ? pl.advisor.toolBlocked : undefined}
                >
                  {tc.status === 'ok' ? '✓' : tc.status === 'blocked' ? '🛡' : '✗'}
                </span>{' '}
                <span className="text-xs text-muted">{who(tc.specialist)}</span> {t.toolCall}: <span className="font-mono">{tc.name}</span>{' '}
                {tc.status === 'blocked' && (
                  <>
                    <span className="text-warning">{pl.advisor.toolBlocked}</span>{' '}
                    <span className="font-mono text-xs text-muted">{JSON.stringify(tc.args)}</span>{' '}
                    <span className="text-xs">{blockReason(tc.result)}</span>{' '}
                  </>
                )}
                {tc.duration_ms != null && <span className="font-mono text-xs text-muted">{pl.advisor.ms.replace('{n}', String(tc.duration_ms))}</span>}
              </div>
            ))}
        </li>
      ))}
    </ol>
  )
}

function Json({ title, value }: { title: string; value: unknown }) {
  const [copied, setCopied] = useState(false)
  const text = pretty(value)
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between">
        <h4 className="text-xs font-medium text-muted">{title}</h4>
        <button
          type="button"
          className="text-xs text-accent hover:underline"
          onClick={() => {
            void navigator.clipboard?.writeText(text)
            setCopied(true)
          }}
        >
          {copied ? t.copied : t.copy}
        </button>
      </div>
      <pre className="max-h-96 overflow-auto rounded bg-surface-2 p-3 font-mono text-xs">{text}</pre>
    </div>
  )
}

function Raw({ calls }: { calls: LlmCallRow[] }) {
  return (
    <div className="space-y-3">
      {calls.map((c) => (
        <details key={c.id} className="rounded bg-surface p-3">
          <summary className="cursor-pointer text-sm font-medium">
            {t.llmCall} #{c.seq} <span className="font-mono text-xs text-muted">{c.model}</span>{' '}
            <span className="text-xs text-muted">{who(c.specialist)}</span>
          </summary>
          <div className="mt-3 space-y-3">
            <Json title={t.request} value={c.request} />
            <Json title={t.response} value={c.response} />
          </div>
        </details>
      ))}
    </div>
  )
}

export function AdvancedView() {
  const chatId = Number(useParams().chatId)
  const q = useChatAdvanced(chatId)
  const [tab, setTab] = useState<Tab>('overview')
  const tabs: [Tab, string][] = [
    ['overview', t.tabs.overview],
    ['timeline', t.tabs.timeline],
    ['raw', t.tabs.raw],
  ]
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <h1 className="text-lg font-semibold">{t.title}</h1>
          <Link to={`/doradca/${chatId}`} className="text-sm text-accent hover:underline">
            {pl.advisor.back}
          </Link>
        </div>
        {q.isError ? (
          <p>{pl.advisor.notFound}</p>
        ) : !q.data ? (
          <p>{pl.common.loading}</p>
        ) : (
          <>
            <div role="tablist" className="flex gap-1">
              {tabs.map(([id, label]) => (
                <button
                  key={id}
                  role="tab"
                  type="button"
                  aria-selected={tab === id}
                  onClick={() => setTab(id)}
                  className={cn('rounded px-3 py-1.5 text-sm', tab === id ? 'bg-accent-soft font-semibold text-accent' : 'text-muted hover:bg-surface-2')}
                >
                  {label}
                </button>
              ))}
            </div>
            {tab === 'overview' && <Overview data={q.data} />}
            {tab === 'timeline' && <Timeline data={q.data} />}
            {tab === 'raw' && <Raw calls={q.data.llm_calls} />}
          </>
        )}
      </div>
    </div>
  )
}
