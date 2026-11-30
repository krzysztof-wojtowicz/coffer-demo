import { cn } from '../lib/cn'

/** Cockatoo head whose crest feathers rise like a bar chart. Multi-coloured on purpose: it ignores the text colour. */
export function Logo({ className, animated = false }: { className?: string; animated?: boolean }) {
  return (
    <svg viewBox="0 0 120 120" aria-hidden="true" focusable="false" className={cn('size-7 shrink-0', className)}>
      {animated && (
        // Scoped here so the logo stays one self-contained file; motion is opt-in via the media query.
        <style>{`@media (prefers-reduced-motion: no-preference) {
          .crest-bob { transform-box: fill-box; transform-origin: bottom; animation: crest-bob 0.9s ease-in-out infinite; }
          @keyframes crest-bob { 0%, 100% { transform: scaleY(1); } 50% { transform: scaleY(0.7); } }
        }`}</style>
      )}
      {/* Crest is drawn first so the head overlaps the feather bases. */}
      <g transform="rotate(-18 50 52)">
        <rect x="32" className={animated ? 'crest-bob' : undefined} style={animated ? { animationDelay: '0s' } : undefined} y="32" width="10" height="24" rx="5" fill="#E0707A" />
        <rect x="45" className={animated ? 'crest-bob' : undefined} style={animated ? { animationDelay: '0.15s' } : undefined} y="20" width="10" height="36" rx="5" fill="#F5B800" />
        <rect x="58" className={animated ? 'crest-bob' : undefined} style={animated ? { animationDelay: '0.3s' } : undefined} y="6" width="10" height="50" rx="5" fill="#36AB78" />
      </g>
      <circle cx="58" cy="74" r="31" fill="#FFFFFF" />
      <path d="M84 60 C96 59 103 67 102 79 C101 84 98 87 95 88 C95 83 93 80 89 79 L85 79 Z" fill="#5A6577" />
      <circle cx="70" cy="66" r="5" fill="#0B0C10" />
    </svg>
  )
}

/** Stocky's avatar; the crest bobs while he is answering. */
export function StockyAvatar({ animated = false, className }: { animated?: boolean; className?: string }) {
  return (
    <span data-testid="stocky-avatar" data-animated={animated} className="inline-flex shrink-0 rounded-full bg-surface-2 p-1">
      <Logo animated={animated} className={className} />
    </span>
  )
}
