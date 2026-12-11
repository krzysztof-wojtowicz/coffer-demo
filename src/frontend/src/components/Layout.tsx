import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useLogout } from '../features/auth/queries'
import { pl } from '../i18n/pl'
import { cn } from '../lib/cn'
import { Logo } from './Logo'
import { Button } from './ui/Button'

const links = [
  { to: '/', label: pl.nav.summary, end: true },
  { to: '/transactions', label: pl.nav.transactions, end: false },
  { to: '/portfolio', label: pl.nav.portfolio, end: false },
  { to: '/doradca', label: pl.nav.advisor, end: false },
  { to: '/account', label: pl.nav.account, end: false },
]

export function Layout({ name }: { name: string }) {
  const logout = useLogout()
  // The advisor keeps the normal width but fills the viewport height.
  const wide = useLocation().pathname.startsWith('/doradca')
  return (
    <div className={cn('text-text', wide ? 'flex h-screen flex-col' : 'min-h-screen')}>
      <header className="sticky top-0 z-30 border-b border-border bg-bg/70 text-text backdrop-blur">
        <div className={'mx-auto flex max-w-5xl items-center gap-x-4 px-4 py-3'}>
          <span className="flex shrink-0 items-center gap-2">
            <Logo />
            <strong className="text-lg tracking-tight text-white">{pl.appName}</strong>
          </span>
          <nav className="flex min-w-0 flex-1 gap-1 overflow-x-auto whitespace-nowrap">
            {links.map((l) => (
              <NavLink
                key={l.to}
                to={l.to}
                end={l.end}
                className={({ isActive }) =>
                  cn(
                    'rounded px-3 py-1.5 text-sm',
                    isActive ? 'bg-accent-soft font-semibold text-accent' : 'text-muted hover:bg-surface-2 hover:text-text',
                  )
                }
              >
                {l.label}
              </NavLink>
            ))}
          </nav>
          <div className="flex shrink-0 items-center gap-3">
            <span className="hidden max-w-[12rem] truncate text-sm text-muted sm:inline">{name}</span>
            <Button variant="secondary" size="sm" onClick={() => logout.mutate()}>
              {pl.nav.logout}
            </Button>
          </div>
        </div>
      </header>
      <main className={cn('mx-auto w-full max-w-5xl px-4 py-6', wide ? 'flex min-h-0 flex-1 flex-col' : 'space-y-4')}>
        <Outlet />
      </main>
    </div>
  )
}
