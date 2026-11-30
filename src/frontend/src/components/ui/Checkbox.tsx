import type { InputHTMLAttributes, ReactNode } from 'react'
import { cn } from '../../lib/cn'

/** Themed checkbox: a real (visually hidden) input drives the state, the box is drawn beside it. */
export function Checkbox({
  label,
  className,
  ...rest
}: Omit<InputHTMLAttributes<HTMLInputElement>, 'type' | 'children'> & { label: ReactNode }) {
  return (
    <label className={cn('inline-flex items-center gap-1.5 text-sm has-disabled:opacity-60', className)}>
      <input type="checkbox" {...rest} className="peer sr-only" />
      <span
        aria-hidden
        className="flex size-3.5 shrink-0 items-center justify-center rounded-sm border border-muted bg-transparent text-bg peer-checked:border-accent-strong peer-checked:bg-accent-strong peer-focus-visible:ring-2 peer-focus-visible:ring-accent peer-[:not(:checked)]:*:hidden"
      >
        <svg viewBox="0 0 16 16" className="size-2.5" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="m3.5 8.5 3 3 6-7" />
        </svg>
      </span>
      {label}
    </label>
  )
}
