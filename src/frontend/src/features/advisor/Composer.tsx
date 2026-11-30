import { useState } from 'react'
import { Button } from '../../components/ui/Button'
import { pl } from '../../i18n/pl'

export function Composer({
  disabled,
  running,
  onSend,
  onStop,
}: {
  disabled: boolean
  running: boolean
  onSend: (text: string) => void
  onStop: () => void
}) {
  const [text, setText] = useState('')
  const submit = () => {
    const t = text.trim()
    if (!t || disabled || running) return
    onSend(t)
    setText('')
  }
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-2">
        <textarea
          aria-label={pl.advisor.inputLabel}
          placeholder={pl.advisor.inputPlaceholder}
          value={text}
          rows={2}
          maxLength={4000}
          disabled={disabled || running}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              submit()
            }
          }}
          className="min-w-0 flex-1 resize-none rounded bg-surface-2 px-3 py-2 text-sm text-text placeholder:text-muted focus:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
        />
        {running ? (
          <Button variant="secondary" onClick={onStop}>
            {pl.advisor.stop}
          </Button>
        ) : (
          <Button disabled={disabled || !text.trim()} onClick={submit}>
            {pl.advisor.send}
          </Button>
        )}
      </div>
      <p className="text-xs text-muted">{pl.advisor.disclaimer}</p>
    </div>
  )
}
