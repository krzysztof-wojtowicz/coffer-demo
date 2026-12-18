import { StockyAvatar } from '../../components/Logo'
import { pl } from '../../i18n/pl'

export function PresetQuestions({
  onPick,
  disabled,
  news,
}: {
  onPick: (q: string) => void
  disabled?: boolean
  news?: boolean
}) {
  const presets = news ? [...pl.advisor.presets, pl.advisor.newsPreset] : pl.advisor.presets
  return (
    <div className="mx-auto flex min-h-0 flex-1 flex-col items-center justify-center gap-5 overflow-y-auto p-4 text-center">
      <StockyAvatar className="size-14" />
      <p className="max-w-md text-sm text-muted">{pl.advisor.greeting}</p>
      <div className="flex max-w-2xl flex-wrap justify-center gap-2">
        {presets.map((q) => (
          <button
            key={q}
            type="button"
            disabled={disabled}
            onClick={() => onPick(q)}
            className="rounded-md bg-surface-2 px-3 py-2 text-left text-sm hover:bg-accent-soft hover:text-accent disabled:opacity-60"
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  )
}
