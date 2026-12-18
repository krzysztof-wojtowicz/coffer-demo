import { pl } from '../../i18n/pl'
import type { Source } from './queries'

const host = (url: string) => {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

/** Pages the answer was based on; the date is when Stocky fetched them. */
export function Sources({ sources }: { sources: Source[] }) {
  if (sources.length === 0) return null
  return (
    <div data-testid="sources" className="border-t border-border pt-2 text-xs">
      <p className="font-medium text-muted">{pl.advisor.sources}</p>
      <ul className="mt-1 space-y-0.5">
        {sources.map((s) => (
          <li key={s.url}>
            <a href={s.url} target="_blank" rel="noopener noreferrer" className="text-accent hover:underline">
              {host(s.url)}
            </a>{' '}
            <span className="text-muted">· {new Date(s.fetched_at).toLocaleDateString('pl-PL')}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
