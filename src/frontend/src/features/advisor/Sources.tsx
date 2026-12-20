import { pl } from '../../i18n/pl'
import type { LegalSource, Source } from './queries'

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

/** Statutes the legal answer relied on, with the disclaimer; links go to the ISAP text. */
export function LegalSources({ sources }: { sources: LegalSource[] }) {
  if (sources.length === 0) return null
  return (
    <div data-testid="legal-sources" className="border-t border-border pt-2 text-xs">
      <p className="font-medium text-muted">{pl.advisor.legalSources}</p>
      <ul className="mt-1 space-y-0.5">
        {sources.map((s) => (
          <li key={`${s.act}|${s.unit}|${s.version_date}`}>
            <a href={s.source_url} target="_blank" rel="noopener noreferrer" className="text-accent hover:underline">
              {s.act}, {s.unit}
            </a>{' '}
            <span className="text-muted">· {s.dz_u_ref} · {new Date(s.version_date).toLocaleDateString('pl-PL')}</span>
          </li>
        ))}
      </ul>
      <p className="mt-1 text-muted">{pl.advisor.legalDisclaimer}</p>
    </div>
  )
}
