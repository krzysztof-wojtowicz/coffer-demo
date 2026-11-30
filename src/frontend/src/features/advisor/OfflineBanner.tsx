import { pl } from '../../i18n/pl'
import type { AdvisorStatus } from './queries'

export function OfflineBanner({ status }: { status: AdvisorStatus }) {
  if (status.available) return null
  return (
    <p role="alert" className="mx-4 mt-3 rounded bg-surface-2 px-3 py-2 text-sm text-warning">
      {status.error ?? pl.advisor.offline}
    </p>
  )
}
