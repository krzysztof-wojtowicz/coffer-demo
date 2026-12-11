import { pl } from '../../i18n/pl'

export function ThinkingBlock({ text }: { text: string }) {
  return (
    <details className="rounded bg-surface-2 px-3 py-2 text-sm text-muted">
      <summary className="cursor-pointer select-none">{pl.advisor.thinking}</summary>
      <p className="mt-2 whitespace-pre-wrap">{text}</p>
    </details>
  )
}
