import type { ReactNode } from 'react'
import { ErrorMessage } from '../../components/ErrorMessage'
import { Money } from '../../components/Money'
import { Signed } from '../../components/Signed'
import { Badge } from '../../components/ui/Badge'
import { Bar } from '../../components/ui/Bar'
import { Card } from '../../components/ui/Card'
import { Spinner } from '../../components/ui/Spinner'
import { Stat } from '../../components/ui/Stat'
import { pl } from '../../i18n/pl'
import { formatPct } from '../../lib/format'
import { formatAsOf, usePortfolioInsights } from './queries'

const TOP_COMPANIES = 15

const t = pl.portfolio.insights
const fmtDate = (iso: string) => new Date(iso).toLocaleDateString('pl-PL')
// Country names arrive as English from the market source; unknown ones show as received.
const sector = (n: string) => t.sectorNames[n] ?? n
const country = (n: string) => t.countries[n] ?? n

type Row = { key: string; name: string; pct: string | null; estimated?: boolean; note?: string }

/** Rows with a share bar. A missing share renders "–", never 0. */
function BarList({ rows, label }: { rows: Row[]; label: string }) {
  return (
    <ul aria-label={label} className="space-y-3 text-sm">
      {rows.map((r) => (
        <li key={r.key} className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="flex-1">
              {r.name}
              {r.note && <span className="ml-2 text-muted">{r.note}</span>}
            </span>
            {r.estimated && <Badge tone="info">{t.estimated}</Badge>}
            <span className="tabular-nums">{formatPct(r.pct)}</span>
          </div>
          {r.pct !== null && <Bar pct={Number(r.pct)} label={`${r.name} ${formatPct(r.pct)}`} />}
        </li>
      ))}
    </ul>
  )
}

// Unknown parts render a dash, never 0.
const Part = ({ v }: { v: string | null }) => (v === null ? <span>–</span> : <Signed value={v} signed />)

const Caption = ({ children }: { children: ReactNode }) => <p className="mt-3 text-xs text-muted">{children}</p>

export function InsightsSection({ onAdd }: { onAdd: () => void }) {
  const q = usePortfolioInsights()
  const d = q.data
  return (
    <section aria-label={t.title} data-testid="portfolio-insights" className="space-y-4">
      <h2 className="text-xl font-semibold text-text">{t.title}</h2>
      {q.isLoading && <Spinner />}
      {q.error && <ErrorMessage message={pl.common.genericError} />}
      {d?.empty && (
        <Card>
          <p className="text-sm text-muted">{t.empty}</p>
          <button type="button" onClick={onAdd} className="mt-2 text-sm font-medium text-accent hover:underline">
            {t.emptyLink}
          </button>
        </Card>
      )}
      {d && !d.empty && <Cards d={d} />}
    </section>
  )
}

function Cards({ d }: { d: NonNullable<ReturnType<typeof usePortfolioInsights>['data']> }) {
  const ce = d.currency_effect
  const skipped = ce.undated_holding_ids.length + ce.no_rate_holding_ids.length
  const lt = d.look_through
  const marketEstimated = d.market_exposure.countries.some((c) => c.estimated)
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title={t.currencyEffect}>
        {ce.positions.length === 0 && skipped === 0 ? (
          <p className="text-sm text-muted">{t.noForeign}</p>
        ) : (
          <>
        <div className="grid grid-cols-3 gap-3">
          <Stat label={t.pricePart} value={<Part v={ce.price_part} />} />
          <Stat label={t.currencyPart} value={<Part v={ce.currency_part} />} />
          <Stat label={t.totalGain} value={<Part v={ce.total_gain} />} />
        </div>
        {ce.positions.length > 0 && (
          <ul className="mt-3 space-y-1 text-sm">
            {ce.positions.map((p) => (
              <li key={p.key} className="flex items-center gap-2">
                <span className="flex-1">
                  {p.name} <span className="text-muted">{p.currency}</span>
                </span>
                <Part v={p.price_part} />
                <Part v={p.currency_part} />
              </li>
            ))}
          </ul>
        )}
          </>
        )}
        {ce.undated_holding_ids.length > 0 && (
          <Caption>
            {t.undated}: <Money value={ce.undated_value} />
          </Caption>
        )}
        {ce.no_rate_holding_ids.length > 0 && (
          <Caption>
            {t.noRate}: {ce.no_rate_holding_ids.length}
          </Caption>
        )}
        {skipped > 0 && <Caption>{t.positionsCount(skipped)}</Caption>}
        {d.fx_missing.length > 0 && <Caption>{t.fxMissing(d.fx_missing.join(', '))}</Caption>}
        {d.prices_as_of && <Caption>{t.pricesAsOf(formatAsOf(d.prices_as_of))}</Caption>}
      </Card>

      <Card title={t.currencyExposure}>
        <BarList
          label={t.currencyExposure}
          rows={d.currency_exposure.map((c) => ({ key: c.name, name: c.name, pct: c.share_pct, estimated: c.estimated }))}
        />
      </Card>

      <Card title={t.marketExposure}>
        {d.market_exposure.dominant && (
          <div className="mb-3">
            <Stat label={t.dominant} value={country(d.market_exposure.dominant)} />
          </div>
        )}
        <BarList
          label={t.marketExposure}
          rows={d.market_exposure.countries.map((c) => ({
            key: c.name,
            name: country(c.name),
            pct: c.share_pct,
            estimated: c.estimated,
          }))}
        />
        {marketEstimated && <Caption>{t.tableAsOf(fmtDate(d.market_exposure.as_of))}</Caption>}
      </Card>

      <Card title={t.lookThrough}>
        {lt.companies.length === 0 && lt.no_data.length === 0 && <p className="text-sm text-muted">{t.noLookThrough}</p>}
        <BarList
          label={t.lookThrough}
          rows={lt.companies.slice(0, TOP_COMPANIES).map((c) => ({
            key: `${c.symbol ?? ''}${c.name}`,
            name: c.name,
            pct: c.weight_pct,
            note: c.direct && c.fund_count === 0 ? t.direct : t.throughFunds(c.fund_count),
          }))}
        />
        {lt.sectors.length > 0 && (
          <div className="mt-4">
            <h3 className="mb-2 text-sm font-medium text-muted">{t.sectors}</h3>
            <BarList
              label={t.sectors}
              rows={lt.sectors.map((s) => ({ key: s.name, name: sector(s.name), pct: s.share_pct }))}
            />
          </div>
        )}
        {lt.companies.length > 0 && (
          <Caption>
            {t.topNote(Math.min(lt.companies.length, TOP_COMPANIES), lt.companies.length)} {t.otherInFunds}: {formatPct(lt.other_in_funds_pct)}
          </Caption>
        )}
        {Number(lt.no_data_pct) > 0 && (
          <Caption>
            {t.noDataPct}: {formatPct(lt.no_data_pct)}
          </Caption>
        )}
        {Number(lt.other_assets_pct) > 0 && (
          <Caption>
            {t.otherAssets}: {formatPct(lt.other_assets_pct)}
          </Caption>
        )}
        {lt.no_data.length > 0 && (
          <Caption>
            {t.noData}: {lt.no_data.join(', ')}
          </Caption>
        )}
        {d.fund_data_as_of && <Caption>{t.fundsAsOf(fmtDate(d.fund_data_as_of))}</Caption>}
      </Card>
    </div>
  )
}
