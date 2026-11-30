import { Checkbox } from '../../components/ui/Checkbox'
import { Select } from '../../components/ui/Select'
import { pl } from '../../i18n/pl'
import type { ModelInfo } from './queries'

export function ModelPicker({
  models,
  model,
  thinking,
  disabled,
  onModel,
  onThinking,
}: {
  models: ModelInfo[]
  model: string
  thinking: boolean
  disabled?: boolean
  onModel: (m: string) => void
  onThinking: (t: boolean) => void
}) {
  const current = models.find((m) => m.name === model)
  const options = current ? models : [{ name: model, thinking: false }, ...models]
  return (
    <div className="flex items-center gap-3 text-xs">
      <Select aria-label={pl.advisor.model} value={model} disabled={disabled} onChange={(e) => onModel(e.target.value)} className="w-auto! gap-1! bg-transparent! px-1.5! py-0.5! font-mono text-xs text-muted hover:text-text">
        {options.map((m) => (
          <option key={m.name} value={m.name}>
            {m.name}
          </option>
        ))}
      </Select>
      {current?.thinking && (
        <Checkbox
          label={pl.advisor.thinkingToggle}
          checked={thinking}
          disabled={disabled}
          onChange={(e) => onThinking(e.target.checked)}
          className="text-xs text-muted"
        />
      )}
    </div>
  )
}
