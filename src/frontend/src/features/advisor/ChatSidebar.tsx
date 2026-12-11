import { useState } from 'react'
import { Link, NavLink, useNavigate } from 'react-router-dom'
import { Card } from '../../components/ui/Card'
import { Button, buttonClass } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import { pl } from '../../i18n/pl'
import { cn } from '../../lib/cn'
import { useChats, useDeleteChat, usePatchChat, type ChatSummary } from './queries'

const DAY = 86_400_000
const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()

/** Buckets chats (already sorted newest first) into the sidebar's date groups. */
export function groupChats(chats: ChatSummary[], now = new Date()): { label: string; chats: ChatSummary[] }[] {
  const today = startOfDay(now)
  const g = pl.advisor.groups
  const buckets = [g.today, g.yesterday, g.week, g.older].map((label) => ({ label, chats: [] as ChatSummary[] }))
  for (const c of chats) {
    const age = (today - startOfDay(new Date(c.updated_at))) / DAY
    buckets[age < 1 ? 0 : age < 2 ? 1 : age < 7 ? 2 : 3].chats.push(c)
  }
  return buckets.filter((b) => b.chats.length)
}

function Entry({ chat, active }: { chat: ChatSummary; active: boolean }) {
  const [menu, setMenu] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [title, setTitle] = useState(chat.title)
  const [confirm, setConfirm] = useState(false)
  const rename = usePatchChat()
  const del = useDeleteChat()
  const navigate = useNavigate()

  if (renaming)
    return (
      <form
        className="flex gap-1 px-1"
        onSubmit={(e) => {
          e.preventDefault()
          rename.mutate({ id: chat.id, title }, { onSuccess: () => setRenaming(false) })
        }}
      >
        <input
          aria-label={pl.advisor.renameLabel}
          value={title}
          maxLength={80}
          autoFocus
          onChange={(e) => setTitle(e.target.value)}
          className="min-w-0 flex-1 rounded bg-surface-2 px-2 py-1 text-sm"
        />
        <Button size="sm" type="submit" loading={rename.isPending}>
          {pl.advisor.save}
        </Button>
      </form>
    )

  return (
    <div className={cn('group relative flex items-center rounded', active ? 'bg-accent-soft' : 'hover:bg-surface-2')}>
      <NavLink to={`/doradca/${chat.id}`} className={cn('min-w-0 flex-1 truncate px-2 py-1.5 text-sm', active && 'font-semibold text-accent')}>
        {chat.title}
      </NavLink>
      <Link
        to={`/doradca/${chat.id}/zaawansowane`}
        aria-label={`${pl.advisor.advanced}: ${chat.title}`}
        title={pl.advisor.advanced}
        className="px-1.5 py-1 text-muted hover:text-text"
      >
        ⚙
      </Link>
      <button
        type="button"
        aria-label={`${pl.advisor.more}: ${chat.title}`}
        aria-expanded={menu}
        onClick={() => setMenu((m) => !m)}
        className="px-1.5 py-1 text-muted hover:text-text"
      >
        …
      </button>
      {menu && (
        <div role="menu" className="absolute right-0 top-full z-10 mt-1 w-40 rounded bg-surface-2 p-1 shadow-xl ring-1 ring-border">
          <button
            role="menuitem"
            type="button"
            className="block w-full rounded px-2 py-1.5 text-left text-sm hover:bg-accent-soft"
            onClick={() => {
              setMenu(false)
              setTitle(chat.title)
              setRenaming(true)
            }}
          >
            {pl.advisor.rename}
          </button>
          <button
            role="menuitem"
            type="button"
            className="block w-full rounded px-2 py-1.5 text-left text-sm text-negative hover:bg-accent-soft"
            onClick={() => {
              setMenu(false)
              setConfirm(true)
            }}
          >
            {pl.common.delete}
          </button>
        </div>
      )}
      <ConfirmDialog
        open={confirm}
        title={pl.advisor.deleteTitle}
        message={pl.advisor.deleteMessage}
        pending={del.isPending}
        onCancel={() => setConfirm(false)}
        onConfirm={() =>
          del.mutate(chat.id, {
            onSuccess: () => {
              setConfirm(false)
              if (active) navigate('/doradca')
            },
          })
        }
      />
    </div>
  )
}

export function ChatSidebar({ activeId }: { activeId?: number }) {
  const chats = useChats()
  return (
    <Card className="flex w-64 shrink-0 flex-col gap-3 overflow-y-auto p-3!">
      <Link to="/doradca" className={buttonClass('secondary')}>
        {pl.advisor.newChat}
      </Link>
      <nav aria-label={pl.advisor.chats} className="space-y-3">
        {groupChats(chats.data ?? []).map((g) => (
          <section key={g.label}>
            <h3 className="px-2 pb-1 text-xs font-medium text-muted">{g.label}</h3>
            {g.chats.map((c) => (
              <Entry key={c.id} chat={c} active={c.id === activeId} />
            ))}
          </section>
        ))}
        {chats.data?.length === 0 && <p className="px-2 text-sm text-muted">{pl.advisor.noChats}</p>}
      </nav>
    </Card>
  )
}
