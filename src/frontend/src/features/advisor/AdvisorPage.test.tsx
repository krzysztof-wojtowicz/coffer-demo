import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { pl } from '../../i18n/pl'
import { splitAtOffsets } from './AssistantMessage'
import { AdvisorPage } from './AdvisorPage'
import { groupChats } from './ChatSidebar'

type Call = { method: string; path: string; body: unknown }
const h = vi.hoisted(() => ({
  routes: {} as Record<string, (call: Call) => Response | Promise<Response>>,
  calls: [] as Call[],
}))

vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
  const url = new URL(String(input), 'http://localhost')
  const call: Call = {
    method: (init?.method ?? 'GET').toUpperCase(),
    path: url.pathname,
    body: init?.body ? JSON.parse(String(init.body)) : undefined,
  }
  h.calls.push(call)
  const route = h.routes[`${call.method} ${call.path}`]
  if (!route) return new Response('{}', { status: 404 })
  return route(call)
})

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const M8 = { name: 'qwen3:8b', thinking: true }
const PLAIN = { name: 'plain:7b', thinking: false }
const online = (models = [M8], default_model = models[0].name) => ({
  available: true,
  error: null,
  models,
  default_model,
  mcp_servers: [],
  builtin_tools: [],
})

const now = new Date().toISOString()
const summary = (id: number, title: string, updated_at = now) => ({
  id,
  title,
  model: 'qwen3:8b',
  thinking: false,
  created_at: updated_at,
  updated_at,
  running: false,
})
const userMsg = (id: number, seq: number, content: string) => ({
  id,
  seq,
  role: 'user',
  content,
  thinking: null,
  status: 'complete',
  created_at: now,
  tool_calls: [],
})
const botMsg = (id: number, seq: number, content: string, extra: Record<string, unknown> = {}) => ({
  id,
  seq,
  role: 'assistant',
  content,
  thinking: null,
  status: 'complete',
  created_at: now,
  tool_calls: [],
  ...extra,
})
const savedCall = (extra: Record<string, unknown> = {}) => ({
  id: 1,
  message_id: 2,
  llm_call_id: 1,
  call_id: 'c1',
  name: 'spending_by_category',
  label: 'Liczę wydatki według kategorii',
  source: 'builtin',
  args: { from_month: '2026-08', to_month: '2026-10' },
  result: { total_expenses: '390.42', currency: 'PLN' },
  status: 'ok',
  duration_ms: 42,
  text_offset: 0,
  created_at: now,
  ...extra,
})
const detail = (id: number, messages: unknown[], title = 'Czat') => ({
  ...summary(id, title),
  messages,
})

function sseBody(events: [string, unknown][]) {
  return events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join('')
}
const streamResponse = (events: [string, unknown][]) =>
  new Response(sseBody(events), { status: 200, headers: { 'Content-Type': 'text/event-stream' } })

/** A stream the test feeds by hand, so intermediate states can be inspected. */
function controlled() {
  const enc = new TextEncoder()
  let ctrl!: ReadableStreamDefaultController<Uint8Array>
  const body = new ReadableStream<Uint8Array>({ start: (c) => void (ctrl = c) })
  return {
    response: () => new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } }),
    push: (events: [string, unknown][]) => ctrl.enqueue(enc.encode(sseBody(events))),
    close: () => ctrl.close(),
  }
}

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>
}

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Where />
        <Routes>
          <Route path="/doradca/:chatId?" element={<AdvisorPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function setup({
  status = online(),
  chats = [] as unknown[],
  chat,
}: { status?: unknown; chats?: unknown[]; chat?: unknown } = {}) {
  h.routes['GET /api/advisor/status'] = () => json(status)
  h.routes['GET /api/advisor/chats'] = () => json(chats)
  if (chat) h.routes[`GET /api/advisor/chats/${(chat as { id: number }).id}`] = () => json(chat)
}

beforeEach(() => {
  h.routes = {}
  h.calls = []
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addEventListener: () => {},
    removeEventListener: () => {},
  }) as unknown as typeof window.matchMedia
  Element.prototype.scrollIntoView = vi.fn()
})
afterEach(cleanup)

const input = () => screen.findByLabelText(pl.advisor.inputLabel)

describe('new chat', () => {
  it('shows greeting, the six presets, the disclaimer and the sidebar', async () => {
    setup({ chats: [summary(1, 'Stary czat')] })
    renderAt('/doradca')
    expect(await screen.findByText(pl.advisor.greeting)).toBeTruthy()
    for (const q of [
      'Gdzie mogę zaoszczędzić?',
      'Podsumuj mój ostatni miesiąc',
      'Jakie są 3 najlepsze opcje inwestycyjne dla mnie teraz?',
      'Jak mój portfel wypada względem mojego profilu?',
      'Na co wydaję najwięcej i jak to się zmienia?',
      'Ile muszę odkładać, żeby uzbierać 20 000 zł w 2 lata?',
    ])
      expect(screen.getByRole('button', { name: q })).toBeTruthy()
    expect(screen.getByText('Stocky może się mylić. To nie jest porada inwestycyjna.')).toBeTruthy()
    expect(await screen.findByText('Stary czat')).toBeTruthy()
  })

  it('a preset sends itself as the first message in a new chat and streams the answer', async () => {
    setup()
    h.routes['POST /api/advisor/messages'] = () =>
      streamResponse([
        ['chat', { chat_id: 7, title: 'Gdzie mogę zaoszczędzić?' }],
        ['user_message', { id: 1 }],
        ['text', { delta: 'Zacznij od ' }],
        ['text', { delta: 'subskrypcji.' }],
        ['done', { message_id: 2, status: 'complete', usage: { prompt_tokens: 1, completion_tokens: 1 } }],
      ])
    h.routes['GET /api/advisor/chats/7'] = () =>
      json(
        detail(7, [
          userMsg(1, 1, 'Gdzie mogę zaoszczędzić?'),
          botMsg(2, 2, 'Zacznij od subskrypcji.'),
        ]),
      )
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: 'Gdzie mogę zaoszczędzić?' }))
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/doradca/7'))
    const post = h.calls.find((c) => c.method === 'POST' && c.path === '/api/advisor/messages')!
    expect(post.body).toMatchObject({ chat_id: null, content: 'Gdzie mogę zaoszczędzić?' })
    expect(await screen.findByText('Zacznij od subskrypcji.')).toBeTruthy()
  })

  it('opens with an empty input and typed text is sent with Enter, not with Shift+Enter', async () => {
    setup()
    h.routes['POST /api/advisor/messages'] = () =>
      streamResponse([
        ['chat', { chat_id: 3, title: 'x' }],
        ['done', { message_id: 2, status: 'complete', usage: {} }],
      ])
    h.routes['GET /api/advisor/chats/3'] = () => json(detail(3, [userMsg(1, 1, 'cześć'), botMsg(2, 2, 'hej')]))
    renderAt('/doradca')
    const box = await input()
    await userEvent.type(box, 'pierwsza{Shift>}{Enter}{/Shift}druga')
    expect((box as HTMLTextAreaElement).value).toBe('pierwsza\ndruga')
    expect(h.calls.some((c) => c.method === 'POST')).toBe(false)
    await userEvent.type(box, '{Enter}')
    await waitFor(() => expect(h.calls.some((c) => c.method === 'POST')).toBe(true))
    expect(h.calls.find((c) => c.method === 'POST')!.body).toMatchObject({ content: 'pierwsza\ndruga' })
  })
})

describe('saved chat', () => {
  it('shows the Stocky avatar and name on assistant messages, and no presets', async () => {
    setup({ chat: detail(5, [userMsg(1, 1, 'Cześć'), botMsg(2, 2, 'Witaj!')]) })
    renderAt('/doradca/5')
    expect(await screen.findByText('Witaj!')).toBeTruthy()
    const msg = screen.getByTestId('assistant-message')
    expect(within(msg).getByText('Stocky')).toBeTruthy()
    expect(within(msg).getByTestId('stocky-avatar')).toBeTruthy()
    expect(screen.getByText(pl.advisor.disclaimer)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Gdzie mogę zaoszczędzić?' })).toBeNull()
    expect(screen.getByTestId('stocky-avatar').getAttribute('data-animated')).toBe('false')
  })

  it('renders Markdown but never raw HTML', async () => {
    setup({
      chat: detail(5, [
        userMsg(1, 1, 'x'),
        botMsg(2, 2, 'To jest **ważne**\n\n<script>window.__pwned = 1</script><img src=x onerror="alert(1)">'),
      ]),
    })
    const { container } = renderAt('/doradca/5')
    const strong = await screen.findByText('ważne')
    expect(strong.tagName).toBe('STRONG')
    expect(container.querySelector('script')).toBeNull()
    expect(container.querySelector('img')).toBeNull()
  })

  it('labels a stopped answer "Zatrzymano" and keeps the partial text', async () => {
    setup({ chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'Częściowa odpowiedź', { status: 'stopped' })]) })
    renderAt('/doradca/5')
    expect(await screen.findByText('Częściowa odpowiedź')).toBeTruthy()
    expect(screen.getByText('Zatrzymano')).toBeTruthy()
  })

  it('shows the error text under a failed answer and keeps both messages', async () => {
    setup({ chat: detail(5, [userMsg(1, 1, 'pytanie'), botMsg(2, 2, 'Zaczynam', { status: 'failed' })]) })
    renderAt('/doradca/5')
    expect(await screen.findByText('pytanie')).toBeTruthy()
    expect(screen.getByText('Zaczynam')).toBeTruthy()
    expect(screen.getByText('Stocky nie mógł dokończyć odpowiedzi. Spróbuj ponownie.')).toBeTruthy()
  })

  it('shows tool-call rows in place and expands arguments and result', async () => {
    setup({
      chat: detail(5, [
        userMsg(1, 1, 'Ile wydałem?'),
        botMsg(2, 2, 'Sprawdzam. Wydałeś 390,42 zł.', { tool_calls: [savedCall({ text_offset: 11 })] }),
      ]),
    })
    renderAt('/doradca/5')
    const row = await screen.findByTestId('tool-call')
    expect(within(row).getByText('Liczę wydatki według kategorii')).toBeTruthy()
    expect(row.textContent).toContain('2026-08')
    expect(row.textContent).toContain('42 ms')
    expect(row.getAttribute('data-status')).toBe('ok')
    // the row sits between the two parts of the text
    const text = screen.getByTestId('assistant-message').textContent!
    expect(text.indexOf('Sprawdzam.')).toBeLessThan(text.indexOf('Liczę wydatki'))
    expect(text.indexOf('Liczę wydatki')).toBeLessThan(text.indexOf('Wydałeś'))
    expect(within(row).queryByText(pl.advisor.result)).toBeNull()
    await userEvent.click(within(row).getByRole('button'))
    expect(within(row).getByText(pl.advisor.args)).toBeTruthy()
    expect(within(row).getByText(pl.advisor.result)).toBeTruthy()
    expect(row.textContent).toContain('"total_expenses": "390.42"')
    await userEvent.click(within(row).getByRole('button'))
    expect(within(row).queryByText(pl.advisor.result)).toBeNull()
  })

  it('shows a failed tool call as failed', async () => {
    setup({
      chat: detail(5, [
        userMsg(1, 1, 'x'),
        botMsg(2, 2, 'ok', {
          tool_calls: [savedCall({ status: 'error', result: { error: 'Nieprawidłowy miesiąc' } })],
        }),
      ]),
    })
    renderAt('/doradca/5')
    const row = await screen.findByTestId('tool-call')
    expect(row.getAttribute('data-status')).toBe('error')
    expect(within(row).getByRole('img', { name: pl.advisor.toolError })).toBeTruthy()
  })

  it('thinking block is collapsed and expands to the stored reasoning', async () => {
    setup({
      chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'Odpowiedź', { thinking: 'Rozważam opcje' })]),
    })
    const { container } = renderAt('/doradca/5')
    expect(await screen.findByText('Stocky się zastanawia…')).toBeTruthy()
    const details = container.querySelector('details')!
    expect(details.open).toBe(false)
    await userEvent.click(screen.getByText('Stocky się zastanawia…'))
    expect(details.open).toBe(true)
    expect(screen.getByText('Rozważam opcje')).toBeTruthy()
  })

  it('shows no reasoning block when the message has no thinking', async () => {
    setup({ chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'Odpowiedź')]) })
    renderAt('/doradca/5')
    await screen.findByText('Odpowiedź')
    expect(screen.queryByText('Stocky się zastanawia…')).toBeNull()
  })

  it('links to the advanced view from the chat header and the sidebar entry', async () => {
    setup({ chats: [summary(5, 'Czat')], chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'y')]) })
    renderAt('/doradca/5')
    await screen.findByText('y')
    const links = screen.getAllByRole('link').filter((l) => l.getAttribute('href') === '/doradca/5/zaawansowane')
    expect(links.length).toBe(2)
  })
})

describe('streaming', () => {
  it('animates the avatar while the answer is written and a tool runs, then stops', async () => {
    setup()
    const s = controlled()
    h.routes['POST /api/advisor/messages'] = () => s.response()
    h.routes['GET /api/advisor/chats/9'] = () =>
      json(detail(9, [userMsg(1, 1, 'Pytanie'), botMsg(2, 2, 'Koniec.', { tool_calls: [savedCall()] })]))
    renderAt('/doradca')
    await userEvent.type(await input(), 'Pytanie{Enter}')
    s.push([
      ['chat', { chat_id: 9, title: 'Pytanie' }],
      ['user_message', { id: 1 }],
      ['text', { delta: 'Sprawdzam. ' }],
    ])
    expect(await screen.findByText('Sprawdzam.')).toBeTruthy()
    const avatar = within(screen.getByTestId('assistant-message')).getByTestId('stocky-avatar')
    expect(avatar.getAttribute('data-animated')).toBe('true')

    s.push([['tool_call', { call_id: 'c1', name: 'spending_by_category', label: 'Liczę wydatki według kategorii', args: { from_month: '2026-08' }, source: 'builtin' }]])
    const row = await screen.findByTestId('tool-call')
    expect(row.getAttribute('data-status')).toBe('running')
    expect(row.textContent).toContain('Liczę wydatki według kategorii')
    expect(within(row).getByRole('status')).toBeTruthy() // spinner
    expect(screen.getByTestId('assistant-message').textContent!.indexOf('Sprawdzam.')).toBeLessThan(
      screen.getByTestId('assistant-message').textContent!.indexOf('Liczę wydatki'),
    )

    s.push([['tool_result', { call_id: 'c1', status: 'ok', duration_ms: 12, result: { total_expenses: '1.00' } }]])
    await waitFor(() => expect(screen.getByTestId('tool-call').getAttribute('data-status')).toBe('ok'))
    expect(screen.getByTestId('tool-call').textContent).toContain('12 ms')

    s.push([['done', { message_id: 2, status: 'complete', usage: {} }]])
    s.close()
    await screen.findByText('Koniec.')
    await waitFor(() =>
      expect(screen.getByTestId('assistant-message').querySelector('[data-animated="true"]')).toBeNull(),
    )
  })

  it('disables the input while answering, offers "Zatrzymaj" and posts the stop request', async () => {
    setup()
    const s = controlled()
    h.routes['POST /api/advisor/messages'] = () => s.response()
    h.routes['POST /api/advisor/chats/4/stop'] = () => new Response(null, { status: 204 })
    h.routes['GET /api/advisor/chats/4'] = () =>
      json(detail(4, [userMsg(1, 1, 'długo'), botMsg(2, 2, 'Pół', { status: 'stopped' })]))
    renderAt('/doradca')
    await userEvent.type(await input(), 'długo{Enter}')
    s.push([['chat', { chat_id: 4, title: 'długo' }], ['text', { delta: 'Pół' }]])
    await screen.findByText('Pół')
    expect((await input()) as HTMLTextAreaElement).toHaveProperty('disabled', true)
    await userEvent.click(screen.getByRole('button', { name: pl.advisor.stop }))
    await waitFor(() =>
      expect(h.calls.some((c) => c.method === 'POST' && c.path === '/api/advisor/chats/4/stop')).toBe(true),
    )
    s.push([['done', { message_id: 2, status: 'stopped', usage: {} }]])
    s.close()
    expect(await screen.findByText('Zatrzymano')).toBeTruthy()
    await waitFor(() => expect((screen.getByLabelText(pl.advisor.inputLabel) as HTMLTextAreaElement).disabled).toBe(false))
  })

  it('shows the Polish server error when sending is refused (409)', async () => {
    setup()
    h.routes['POST /api/advisor/messages'] = () =>
      json({ detail: 'Stocky wciąż odpowiada. Poczekaj albo zatrzymaj odpowiedź.' }, 409)
    renderAt('/doradca')
    await userEvent.type(await input(), 'hej{Enter}')
    expect(await screen.findByText('Stocky wciąż odpowiada. Poczekaj albo zatrzymaj odpowiedź.')).toBeTruthy()
  })

  it('shows the error under a failed live answer and keeps the partial text', async () => {
    setup()
    h.routes['POST /api/advisor/messages'] = () =>
      streamResponse([
        ['chat', { chat_id: 6, title: 'x' }],
        ['text', { delta: 'Zaczynam' }],
        ['error', { message: 'Stocky nie mógł dokończyć odpowiedzi. Spróbuj ponownie.' }],
      ])
    h.routes['GET /api/advisor/chats/6'] = () =>
      json(detail(6, [userMsg(1, 1, 'x'), botMsg(2, 2, 'Zaczynam', { status: 'failed' })]))
    renderAt('/doradca')
    await userEvent.type(await input(), 'x{Enter}')
    expect(await screen.findByText('Zaczynam')).toBeTruthy()
    expect(await screen.findByText('Stocky nie mógł dokończyć odpowiedzi. Spróbuj ponownie.')).toBeTruthy()
  })

  it('sends the chosen model and thinking flag with the first message', async () => {
    setup({ status: online([M8, { name: 'qwen3.5:9b', thinking: true }]) })
    h.routes['POST /api/advisor/messages'] = () =>
      streamResponse([
        ['chat', { chat_id: 8, title: 'x' }],
        ['done', { message_id: 2, status: 'complete', usage: {} }],
      ])
    h.routes['GET /api/advisor/chats/8'] = () => json(detail(8, [userMsg(1, 1, 'x'), botMsg(2, 2, 'y')]))
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('combobox', { name: pl.advisor.model }))
    await userEvent.click(await screen.findByRole('option', { name: 'qwen3.5:9b' }))
    await userEvent.click(screen.getByLabelText(pl.advisor.thinkingToggle))
    await userEvent.type(await input(), 'x{Enter}')
    await waitFor(() => expect(h.calls.some((c) => c.method === 'POST')).toBe(true))
    expect(h.calls.find((c) => c.method === 'POST')!.body).toMatchObject({
      model: 'qwen3.5:9b',
      thinking: true,
    })
  })
})

describe('model picker and thinking toggle', () => {
  it('shows the thinking toggle, off by default, for a thinking model', async () => {
    setup({ status: online([M8]) })
    renderAt('/doradca')
    const toggle = (await screen.findByLabelText(pl.advisor.thinkingToggle)) as HTMLInputElement
    expect(toggle.checked).toBe(false)
  })

  it('hides the thinking toggle for a model without thinking support', async () => {
    setup({ status: online([PLAIN]) })
    renderAt('/doradca')
    await screen.findByRole('combobox', { name: pl.advisor.model })
    expect(screen.queryByLabelText(pl.advisor.thinkingToggle)).toBeNull()
  })

  it('offers exactly the models the API lists (tool-capable ones)', async () => {
    setup({ status: online([M8, { name: 'qwen3.5:9b', thinking: true }]) })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('combobox', { name: pl.advisor.model }))
    const options = await screen.findAllByRole('option')
    expect(options.map((o) => o.textContent?.replace('✓', ''))).toEqual(['qwen3:8b', 'qwen3.5:9b'])
  })

  it('a saved chat PATCHes the model when it is changed', async () => {
    setup({
      status: online([M8, { name: 'qwen3.5:9b', thinking: true }]),
      chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'y')]),
    })
    h.routes['PATCH /api/advisor/chats/5'] = () => json(summary(5, 'Czat'))
    renderAt('/doradca/5')
    await userEvent.click(await screen.findByRole('combobox', { name: pl.advisor.model }))
    await userEvent.click(await screen.findByRole('option', { name: 'qwen3.5:9b' }))
    await waitFor(() => expect(h.calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(h.calls.find((c) => c.method === 'PATCH')!.body).toMatchObject({ model: 'qwen3.5:9b' })
  })
})

describe('offline', () => {
  it('shows the offline message, disables sending, and keeps saved chats openable', async () => {
    setup({
      status: {
        available: false,
        error: 'Stocky jest offline. Uruchom Ollamę (`ollama serve`) i odśwież stronę.',
        models: [],
        default_model: null,
        mcp_servers: [],
        builtin_tools: [],
      },
      chats: [summary(1, 'Zapisany czat')],
    })
    renderAt('/doradca')
    expect(await screen.findByText(/Stocky jest offline\./)).toBeTruthy()
    expect(((await input()) as HTMLTextAreaElement).disabled).toBe(true)
    expect(screen.getByRole('button', { name: pl.advisor.send })).toHaveProperty('disabled', true)
    for (const b of screen.getAllByRole('button').filter((b) => pl.advisor.presets.includes(b.textContent ?? '')))
      expect((b as HTMLButtonElement).disabled).toBe(true)
    const link = await screen.findByRole('link', { name: 'Zapisany czat' })
    expect(link.getAttribute('href')).toBe('/doradca/1')
  })

  it('a saved chat stays readable while offline', async () => {
    setup({
      status: { available: false, error: pl.advisor.offline, models: [], default_model: null, mcp_servers: [], builtin_tools: [] },
      chat: detail(5, [userMsg(1, 1, 'stare pytanie'), botMsg(2, 2, 'stara odpowiedź')]),
    })
    renderAt('/doradca/5')
    expect(await screen.findByText('stara odpowiedź')).toBeTruthy()
    expect(screen.getByText(/Stocky jest offline\./)).toBeTruthy()
  })

  it('shows the no-tool-model message and disables sending', async () => {
    setup({
      status: {
        available: false,
        error: 'Brak modelu obsługującego narzędzia. Zainstaluj np. `ollama pull qwen3:8b`.',
        models: [],
        default_model: null,
        mcp_servers: [],
        builtin_tools: [],
      },
    })
    renderAt('/doradca')
    expect(await screen.findByText(/Brak modelu obsługującego narzędzia\./)).toBeTruthy()
    expect(((await input()) as HTMLTextAreaElement).disabled).toBe(true)
  })
})

describe('not found', () => {
  it('another user\'s or missing chat shows "Nie znaleziono czatu." with a link to a new chat', async () => {
    setup()
    h.routes['GET /api/advisor/chats/99'] = () => json({ detail: 'Nie znaleziono czatu.' }, 404)
    renderAt('/doradca/99')
    expect(await screen.findByText('Nie znaleziono czatu.')).toBeTruthy()
    const links = screen.getAllByRole('link', { name: 'Nowy czat' })
    expect(links.every((l) => l.getAttribute('href') === '/doradca')).toBe(true)
    expect(screen.queryByLabelText(pl.advisor.inputLabel)).toBeNull()
  })
})

describe('sidebar', () => {
  it('groups chats as Dzisiaj, Wczoraj, Ostatnie 7 dni and Starsze', () => {
    const now = new Date(2026, 10, 30, 12, 0, 0)
    const at = (daysAgo: number) => new Date(2026, 10, 30 - daysAgo, 9, 0, 0).toISOString()
    const groups = groupChats(
      [summary(1, 'a', at(0)), summary(2, 'b', at(1)), summary(3, 'c', at(4)), summary(4, 'd', at(6)), summary(5, 'e', at(7)), summary(6, 'f', at(40))],
      now,
    )
    expect(groups.map((g) => [g.label, g.chats.map((c) => c.id)])).toEqual([
      ['Dzisiaj', [1]],
      ['Wczoraj', [2]],
      ['Ostatnie 7 dni', [3, 4]],
      ['Starsze', [5, 6]],
    ])
  })

  it('lists the new chat under "Dzisiaj" at the top', async () => {
    setup({ chats: [summary(2, 'Nowszy'), summary(1, 'Starszy')] })
    renderAt('/doradca')
    expect(await screen.findByText('Dzisiaj')).toBeTruthy()
    const titles = screen.getAllByRole('link').map((l) => l.textContent).filter((t) => t === 'Nowszy' || t === 'Starszy')
    expect(titles).toEqual(['Nowszy', 'Starszy'])
  })

  it('renames a chat from its menu', async () => {
    setup({ chats: [summary(1, 'Stara nazwa')] })
    h.routes['PATCH /api/advisor/chats/1'] = () => json(summary(1, 'Wakacje 2027'))
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: /Więcej: Stara nazwa/ }))
    await userEvent.click(screen.getByRole('menuitem', { name: pl.advisor.rename }))
    const field = screen.getByLabelText(pl.advisor.renameLabel)
    await userEvent.clear(field)
    await userEvent.type(field, 'Wakacje 2027')
    await userEvent.click(screen.getByRole('button', { name: pl.advisor.save }))
    await waitFor(() => expect(h.calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(h.calls.find((c) => c.method === 'PATCH')!.body).toEqual({ title: 'Wakacje 2027' })
  })

  it('deletes a chat only after confirmation', async () => {
    setup({ chats: [summary(1, 'Do usunięcia')] })
    h.routes['DELETE /api/advisor/chats/1'] = () => new Response(null, { status: 204 })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: /Więcej: Do usunięcia/ }))
    await userEvent.click(screen.getByRole('menuitem', { name: pl.common.delete }))
    expect(h.calls.some((c) => c.method === 'DELETE')).toBe(false)
    expect(await screen.findByText(pl.advisor.deleteMessage)).toBeTruthy()
    const dialog = screen.getByRole('dialog')
    await userEvent.click(within(dialog).getByRole('button', { name: pl.common.delete }))
    await waitFor(() => expect(h.calls.some((c) => c.method === 'DELETE' && c.path === '/api/advisor/chats/1')).toBe(true))
  })

  it('cancelling the confirmation deletes nothing', async () => {
    setup({ chats: [summary(1, 'Zostaje')] })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: /Więcej: Zostaje/ }))
    await userEvent.click(screen.getByRole('menuitem', { name: pl.common.delete }))
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: pl.common.cancel }))
    expect(h.calls.some((c) => c.method === 'DELETE')).toBe(false)
  })
})

describe('splitAtOffsets', () => {
  const call = (id: string, text_offset: number) =>
    ({ call_id: id, name: 'n', label: 'L', source: 'builtin', args: {}, status: 'ok', text_offset }) as never

  it('puts a tool row where the call happened', () => {
    const parts = splitAtOffsets('abcdef', [call('x', 3)])
    expect(parts.map((p) => (p.kind === 'text' ? p.text : `[${p.call.call_id}]`))).toEqual(['abc', '[x]', 'def'])
  })

  it('handles calls at the start, the end, several at one offset, and unsorted input', () => {
    const parts = splitAtOffsets('abc', [call('b', 3), call('a', 0), call('c', 3)])
    expect(parts.map((p) => (p.kind === 'text' ? p.text : `[${p.call.call_id}]`))).toEqual(['[a]', 'abc', '[b]', '[c]'])
  })

  it('clamps an offset beyond the text and keeps text without calls whole', () => {
    expect(splitAtOffsets('ab', [call('x', 99)]).map((p) => p.kind)).toEqual(['text', 'tool'])
    expect(splitAtOffsets('ab', [])).toEqual([{ kind: 'text', text: 'ab' }])
    expect(splitAtOffsets('', [])).toEqual([])
  })
})

describe('MCP tools', () => {
  const mcpCall = (extra: Record<string, unknown> = {}) =>
    savedCall({
      name: 'stockatoo_market__news',
      label: 'Szukam wiadomości o spółce',
      source: 'mcp:stockatoo-market',
      args: { symbol: 'PKN.WA' },
      result: { items: [] },
      ...extra,
    })
  const mcpStatus = (market = 'available', fetch = 'available') => ({
    ...online(),
    builtin_tools: [{ name: 'spending_by_category', label: 'Liczę wydatki według kategorii' }],
    mcp_servers: [
      { name: 'stockatoo-market', status: market, tools: [{ name: 'news', label: 'Szukam wiadomości o spółce' }] },
      { name: 'fetch', status: fetch, tools: [{ name: 'fetch', label: 'Czytam stronę internetową' }] },
    ],
  })

  it('MCP badge: the row shows the label, the server badge and the exact arguments on expand', async () => {
    setup({ chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'ok', { tool_calls: [mcpCall()] })]) })
    renderAt('/doradca/5')
    const row = await screen.findByTestId('tool-call')
    expect(within(row).getByText('Szukam wiadomości o spółce')).toBeTruthy()
    expect(within(row).getByText('MCP · stockatoo-market')).toBeTruthy()
    await userEvent.click(within(row).getByRole('button'))
    expect(row.textContent).toContain('"symbol": "PKN.WA"')
  })

  it('a built-in call has no MCP badge', async () => {
    setup({ chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'ok', { tool_calls: [savedCall()] })]) })
    renderAt('/doradca/5')
    const row = await screen.findByTestId('tool-call')
    expect(row.textContent).not.toContain('MCP ·')
  })

  it('a blocked call shows "Zablokowano (prywatność)" and the reason', async () => {
    const blocked = mcpCall({
      name: 'fetch__fetch',
      label: 'Czytam stronę internetową',
      source: 'mcp:fetch',
      args: { url: 'http://localhost:11434/api/tags' },
      status: 'blocked',
      result: { error: 'Adres sieci lokalnej' },
    })
    setup({ chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'ok', { tool_calls: [blocked] })]) })
    renderAt('/doradca/5')
    const row = await screen.findByTestId('tool-call')
    expect(row.getAttribute('data-status')).toBe('blocked')
    expect(row.textContent).toContain('Zablokowano (prywatność)')
    expect(row.textContent).toContain('MCP · fetch')
    await userEvent.click(within(row).getByRole('button'))
    expect(row.textContent).toContain('Adres sieci lokalnej')
    expect(row.textContent).toContain('http://localhost:11434/api/tags')
  })

  it('Answer with news: sources are listed with their domain and date', async () => {
    const sources = [
      { url: 'https://www.bankier.pl/wiadomosc/orlen-1', fetched_at: '2026-12-11' },
      { url: 'https://stooq.pl/n/?f=2', fetched_at: '2026-12-11' },
    ]
    setup({
      chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'Orlen rośnie.', { tool_calls: [mcpCall()], sources })]),
    })
    renderAt('/doradca/5')
    const msg = await screen.findByTestId('assistant-message')
    expect(await within(msg).findByText('Źródła')).toBeTruthy()
    expect(msg.textContent).toContain('bankier.pl')
    expect(msg.textContent).toContain('stooq.pl')
    expect(msg.textContent).toMatch(/11\.12\.2026|2026-12-11|11 gru/)
    const links = within(msg).getAllByRole('link')
    expect(links.map((l) => l.getAttribute('href'))).toEqual(sources.map((s) => s.url))
  })

  it('No internet tools: no "Źródła" list', async () => {
    setup({
      chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'Wydałeś 390,42 zł.', { tool_calls: [savedCall()], sources: [] })]),
    })
    renderAt('/doradca/5')
    const msg = await screen.findByTestId('assistant-message')
    expect(msg.textContent).toContain('Wydałeś')
    expect(screen.queryByText('Źródła')).toBeNull()
  })

  it('streamed sources from the done event appear under the answer', async () => {
    setup()
    h.routes['POST /api/advisor/messages'] = () =>
      streamResponse([
        ['chat', { chat_id: 7, title: 'Wiadomości' }],
        ['user_message', { id: 1 }],
        ['text', { delta: 'Są nowe wiadomości.' }],
        [
          'done',
          {
            message_id: 2,
            status: 'complete',
            usage: {},
            sources: [{ url: 'https://www.bankier.pl/a', fetched_at: '2026-12-11' }],
          },
        ],
      ])
    h.routes['GET /api/advisor/chats/7'] = () =>
      json(
        detail(7, [
          userMsg(1, 1, 'Wiadomości'),
          botMsg(2, 2, 'Są nowe wiadomości.', { sources: [{ url: 'https://www.bankier.pl/a', fetched_at: '2026-12-11' }] }),
        ]),
      )
    renderAt('/doradca')
    await userEvent.type(await input(), 'Wiadomości{Enter}')
    expect(await screen.findByText('Źródła')).toBeTruthy()
    expect(screen.getByTestId('assistant-message').textContent).toContain('bankier.pl')
  })

  it('Open the panel: built-in tools and each server with status and tools', async () => {
    setup({ status: mcpStatus('available', 'unavailable') })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: 'Co potrafi Stocky?' }))
    expect(await screen.findByText('Wbudowane')).toBeTruthy()
    expect(screen.getByText('Liczę wydatki według kategorii')).toBeTruthy()
    expect(screen.getByText('stockatoo-market')).toBeTruthy()
    expect(screen.getByText('Szukam wiadomości o spółce')).toBeTruthy()
    expect(screen.getByText('fetch')).toBeTruthy()
    expect(screen.getByText('Czytam stronę internetową')).toBeTruthy()
    expect(screen.getByText('dostępny')).toBeTruthy()
    expect(screen.getByText('niedostępny')).toBeTruthy()
  })

  it('Preset shown: the news preset is offered when the market server is available', async () => {
    setup({ status: mcpStatus('available') })
    renderAt('/doradca')
    expect(await screen.findByRole('button', { name: 'Co słychać w wiadomościach o moich spółkach?' })).toBeTruthy()
  })

  it('the news preset is hidden when the market server is unavailable', async () => {
    setup({ status: mcpStatus('unavailable') })
    renderAt('/doradca')
    await screen.findByText(pl.advisor.greeting)
    await screen.findByRole('button', { name: 'Gdzie mogę zaoszczędzić?' })
    expect(screen.queryByRole('button', { name: 'Co słychać w wiadomościach o moich spółkach?' })).toBeNull()
  })

  it('the news preset is hidden when no MCP servers are reported', async () => {
    setup()
    renderAt('/doradca')
    await screen.findByRole('button', { name: 'Gdzie mogę zaoszczędzić?' })
    expect(screen.queryByRole('button', { name: 'Co słychać w wiadomościach o moich spółkach?' })).toBeNull()
  })
})

describe('specialists (delegation)', () => {
  const delegationCall = (extra: Record<string, unknown> = {}) =>
    savedCall({
      id: 10,
      call_id: 'd1',
      name: 'ask_analyst',
      label: 'Analityk analizuje dane…',
      source: 'specialist',
      args: { task: 'Wydatki według kategorii' },
      result: { report: 'Jedzenie: 350,42 zł' },
      specialist: null,
      parent_call_id: null,
      ...extra,
    })
  const nestedCall = (extra: Record<string, unknown> = {}) =>
    savedCall({ id: 11, call_id: 'a1', specialist: 'analyst', parent_call_id: 'd1', ...extra })

  it('Running delegation: the row shows the running label and the specialist calls appear inside it', async () => {
    setup()
    const stream = controlled()
    h.routes['POST /api/advisor/messages'] = () => stream.response()
    h.routes['GET /api/advisor/chats/7'] = () =>
      json(detail(7, [userMsg(1, 1, 'Ile wydałem?'), botMsg(2, 2, 'Wydałeś 350,42 zł.')]))
    renderAt('/doradca')
    await userEvent.type(await input(), 'Ile wydałem?{Enter}')
    stream.push([
      ['chat', { chat_id: 7, title: 'Ile wydałem?' }],
      ['user_message', { id: 1 }],
      [
        'tool_call',
        {
          call_id: 'd1',
          name: 'ask_analyst',
          label: 'Analityk analizuje dane…',
          source: 'specialist',
          args: { task: 'Wydatki według kategorii' },
          specialist: null,
          parent_call_id: null,
        },
      ],
    ])
    const row = await screen.findByTestId('delegation')
    expect(row.getAttribute('data-status')).toBe('running')
    expect(row.textContent).toContain('Analityk')
    expect(row.textContent).toContain('Analityk analizuje dane…')
    expect(row.textContent).toContain('Wydatki według kategorii')
    expect(within(row).queryByTestId('tool-call')).toBeNull()

    stream.push([
      [
        'tool_call',
        {
          call_id: 'a1',
          name: 'spending_by_category',
          label: 'Liczę wydatki według kategorii',
          source: 'builtin',
          args: { from_month: '2026-08', to_month: '2026-10' },
          specialist: 'analyst',
          parent_call_id: 'd1',
        },
      ],
    ])
    const inner = await within(row).findByTestId('tool-call')
    expect(inner.textContent).toContain('Liczę wydatki według kategorii')
    expect(screen.getAllByTestId('tool-call')).toHaveLength(1)

    stream.push([
      ['tool_result', { call_id: 'a1', status: 'ok', duration_ms: 5, result: {} }],
      ['tool_result', { call_id: 'd1', status: 'ok', duration_ms: 50, result: { report: 'r' } }],
      ['text', { delta: 'Wydałeś 350,42 zł.' }],
      ['done', { message_id: 2, status: 'complete', usage: {} }],
    ])
    stream.close()
    expect(await screen.findByText('Wydałeś 350,42 zł.')).toBeTruthy()
  })

  it('a saved chat shows the delegation row with its nested tool calls', async () => {
    setup({
      chat: detail(5, [
        userMsg(1, 1, 'x'),
        botMsg(2, 2, 'ok', { tool_calls: [delegationCall(), nestedCall()] }),
      ]),
    })
    renderAt('/doradca/5')
    const row = await screen.findByTestId('delegation')
    expect(row.getAttribute('data-status')).toBe('ok')
    expect(row.textContent).toContain('Analityk')
    expect(within(row).getByTestId('tool-call').textContent).toContain('Liczę wydatki według kategorii')
    expect(screen.getAllByTestId('tool-call')).toHaveLength(1)
  })

  it('a blocked delegation shows "Zablokowano (prywatność)" and the reason', async () => {
    const blocked = delegationCall({
      name: 'ask_explorer',
      label: 'Eksplorator szuka w internecie…',
      args: { task: 'znajdź ETF za 4321.50 zł' },
      status: 'blocked',
      result: { error: 'blocked', reason: 'Zapytanie zawiera kwotę z Twoich danych' },
    })
    setup({ chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'ok', { tool_calls: [blocked] })]) })
    renderAt('/doradca/5')
    const row = await screen.findByTestId('delegation')
    expect(row.getAttribute('data-status')).toBe('blocked')
    expect(row.textContent).toContain('Eksplorator')
    expect(row.textContent).toContain('Zablokowano (prywatność)')
    await userEvent.click(within(row).getAllByRole('button')[0])
    await userEvent.click(within(row).getAllByRole('button')[0])
    expect(row.textContent).toContain('Zapytanie zawiera kwotę z Twoich danych')
  })

  it('an old chat without specialist fields renders its calls flat', async () => {
    const old = savedCall()
    delete (old as Record<string, unknown>).specialist
    delete (old as Record<string, unknown>).parent_call_id
    setup({ chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'ok', { tool_calls: [old] })]) })
    renderAt('/doradca/5')
    expect((await screen.findByTestId('tool-call')).textContent).toContain('Liczę wydatki według kategorii')
    expect(screen.queryByTestId('delegation')).toBeNull()
  })

  it('Open the panel: tools are grouped by specialist', async () => {
    setup({
      status: {
        ...online(),
        specialists: [
          {
            name: 'analyst',
            label: 'Analityk',
            tools: [
              { name: 'spending_by_category', label: 'Liczę wydatki według kategorii' },
              { name: 'portfolio_insights', label: 'Analizuję portfel' },
            ],
          },
          {
            name: 'explorer',
            label: 'Eksplorator',
            tools: [{ name: 'stockatoo-market__news', label: 'Szukam wiadomości o spółce' }],
          },
        ],
        mcp_servers: [
          { name: 'stockatoo-market', status: 'available', tools: [{ name: 'news', label: 'Szukam wiadomości o spółce' }] },
        ],
      },
    })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: 'Co potrafi Stocky?' }))
    const sections = await screen.findAllByTestId('specialist')
    expect(sections.map((s) => within(s).getByRole('heading', { level: 4 }).textContent)).toEqual([
      'Analityk',
      'Eksplorator',
    ])
    expect(sections[0].textContent).toContain('Liczę wydatki według kategorii')
    expect(sections[0].textContent).toContain('Analizuję portfel')
    expect(sections[0].textContent).not.toContain('Szukam wiadomości o spółce')
    expect(sections[1].textContent).toContain('Szukam wiadomości o spółce')
    expect(screen.getByText('stockatoo-market')).toBeTruthy()
    expect(screen.getByText('dostępny')).toBeTruthy()
  })
})

describe('legal knowledge (Podstawa prawna)', () => {
  const legalSources = [
    {
      act: 'Ustawa o IKE i IKZE',
      dz_u_ref: 'Dz.U. 2025 poz. 1',
      unit: 'art. 30a ust. 1',
      version_date: '2025-02-13',
      source_url: 'https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=WDU20250000001',
    },
    {
      act: 'Ustawa o IKE i IKZE',
      dz_u_ref: 'Dz.U. 2025 poz. 1',
      unit: 'art. 31',
      version_date: '2025-02-13',
      source_url: 'https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=WDU20250000001',
    },
  ]
  const DISCLAIMER = 'To nie jest porada prawna ani podatkowa.'
  const legalStatus = (status: string, reason: string | null) => ({
    ...online(),
    specialists: [
      { name: 'analyst', label: 'Analityk', status: 'available', reason: null, tools: [] },
      { name: 'legal', label: 'Doradca prawny', status, reason, tools: [
        { name: 'search_law', label: 'Szukanie w ustawach' },
      ] },
    ],
  })

  it('Cited passages listed: both units, version date, ISAP links and the disclaimer (saved chat)', async () => {
    setup({
      chat: detail(5, [
        userMsg(1, 1, 'Ile mogę wpłacić na IKE?'),
        botMsg(2, 2, 'Limit wynika z ustawy.', { legal_sources: legalSources }),
      ]),
    })
    renderAt('/doradca/5')
    const msg = await screen.findByTestId('assistant-message')
    expect(await within(msg).findByText('Podstawa prawna')).toBeTruthy()
    expect(msg.textContent).toContain('Ustawa o IKE i IKZE')
    expect(msg.textContent).toContain('art. 30a ust. 1')
    expect(msg.textContent).toContain('art. 31')
    expect(msg.textContent).toMatch(/13\.02\.2025|2025-02-13|13 lut/)
    const hrefs = within(msg).getAllByRole('link').map((l) => l.getAttribute('href'))
    expect(hrefs).toEqual(legalSources.map((s) => s.source_url))
    expect(screen.getByText(DISCLAIMER)).toBeTruthy()
  })

  it('streamed legal_sources from the done event show the block and the disclaimer', async () => {
    setup()
    h.routes['POST /api/advisor/messages'] = () =>
      streamResponse([
        ['chat', { chat_id: 7, title: 'IKE' }],
        ['user_message', { id: 1 }],
        ['text', { delta: 'Limit wynika z ustawy.' }],
        ['done', { message_id: 2, status: 'complete', usage: {}, sources: [], legal_sources: legalSources }],
      ])
    h.routes['GET /api/advisor/chats/7'] = () =>
      json(detail(7, [userMsg(1, 1, 'IKE'), botMsg(2, 2, 'Limit wynika z ustawy.', { legal_sources: legalSources })]))
    renderAt('/doradca')
    await userEvent.type(await input(), 'IKE{Enter}')
    expect(await screen.findByText('Podstawa prawna')).toBeTruthy()
    expect(screen.getByTestId('assistant-message').textContent).toContain('art. 31')
    expect(screen.getByText(DISCLAIMER)).toBeTruthy()
  })

  it('No knowledge base used: no "Podstawa prawna" and no disclaimer', async () => {
    setup({
      chat: detail(5, [
        userMsg(1, 1, 'x'),
        botMsg(2, 2, 'Wydałeś 390,42 zł.', { tool_calls: [savedCall()], legal_sources: [] }),
      ]),
    })
    renderAt('/doradca/5')
    const msg = await screen.findByTestId('assistant-message')
    expect(msg.textContent).toContain('Wydałeś')
    expect(screen.queryByText('Podstawa prawna')).toBeNull()
    expect(screen.queryByText(DISCLAIMER)).toBeNull()
  })

  it('an old message without the legal_sources field shows no block', async () => {
    setup({ chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'Odpowiedź.')]) })
    renderAt('/doradca/5')
    await screen.findByTestId('assistant-message')
    expect(screen.queryByText('Podstawa prawna')).toBeNull()
    expect(screen.queryByText(DISCLAIMER)).toBeNull()
  })

  it('Embedding model missing: the panel shows the legal advisor as niedostępny with the reason', async () => {
    setup({ status: legalStatus('unavailable', 'Zainstaluj model `bge-m3`') })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: 'Co potrafi Stocky?' }))
    const sections = await screen.findAllByTestId('specialist')
    const legal = sections.find((s) => s.textContent?.includes('Doradca prawny'))!
    expect(legal.textContent).toContain('niedostępny')
    expect(legal.textContent).toContain('Zainstaluj model `bge-m3`')
    expect(legal.textContent).toContain('Szukanie w ustawach')
  })

  it('Empty knowledge base: the panel shows "Uruchom `make knowledge`"', async () => {
    setup({ status: legalStatus('unavailable', 'Uruchom `make knowledge`') })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: 'Co potrafi Stocky?' }))
    const sections = await screen.findAllByTestId('specialist')
    const legal = sections.find((s) => s.textContent?.includes('Doradca prawny'))!
    expect(legal.textContent).toContain('niedostępny')
    expect(legal.textContent).toContain('Uruchom `make knowledge`')
  })

  it('an available legal advisor shows "dostępny" and no reason', async () => {
    setup({ status: legalStatus('available', null) })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: 'Co potrafi Stocky?' }))
    const sections = await screen.findAllByTestId('specialist')
    const legal = sections.find((s) => s.textContent?.includes('Doradca prawny'))!
    expect(legal.textContent).toContain('dostępny')
    expect(legal.textContent).not.toContain('niedostępny')
  })

  it('the IKE/IKZE/OKI preset is offered and sends itself', async () => {
    setup()
    h.routes['POST /api/advisor/messages'] = () =>
      streamResponse([
        ['chat', { chat_id: 7, title: 'IKE' }],
        ['user_message', { id: 1 }],
        ['text', { delta: 'Różnice.' }],
        ['done', { message_id: 2, status: 'complete', usage: {} }],
      ])
    h.routes['GET /api/advisor/chats/7'] = () =>
      json(detail(7, [userMsg(1, 1, 'Czym różni się IKE od IKZE i OKI?'), botMsg(2, 2, 'Różnice.')]))
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: 'Czym różni się IKE od IKZE i OKI?' }))
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/doradca/7'))
    const post = h.calls.find((c) => c.method === 'POST' && c.path === '/api/advisor/messages')!
    expect(post.body).toMatchObject({ chat_id: null, content: 'Czym różni się IKE od IKZE i OKI?' })
  })
})

describe('charts from code (Wykres z kodu)', () => {
  const CODE = "from stocky import chart\nchart.line([1, 2], [3, 4])\nchart.save()"
  const delegationCall = (extra: Record<string, unknown> = {}) =>
    savedCall({
      id: 10,
      call_id: 'd1',
      name: 'ask_analyst',
      label: 'Analityk analizuje dane…',
      source: 'specialist',
      args: { task: 'Wykres wydatków' },
      result: { report: 'Gotowe' },
      specialist: null,
      parent_call_id: null,
      ...extra,
    })
  const chartCall = (id: number, chart_id: number | null, extra: Record<string, unknown> = {}) =>
    savedCall({
      id,
      call_id: `p${id}`,
      name: 'run_python',
      label: 'Wykres z kodu',
      source: 'sandbox',
      args: { code: CODE },
      result: { text: '', error: null, chart: chart_id !== null },
      specialist: 'analyst',
      parent_call_id: 'd1',
      chart_id,
      ...extra,
    })
  const chartMessage = (calls: unknown[]) =>
    detail(5, [userMsg(1, 1, 'Wykres'), botMsg(2, 2, 'Oto wykres.', { tool_calls: calls })])

  const toolStatus = (tool: Record<string, unknown>) => ({
    ...online(),
    specialists: [
      {
        name: 'analyst',
        label: 'Analityk',
        status: 'available',
        reason: null,
        tools: [{ name: 'spending_by_category', label: 'Liczę wydatki według kategorii' }, tool],
      },
    ],
  })

  it('a saved chat shows the chart under the answer with the caption, the image from the chart endpoint', async () => {
    setup({ chat: chartMessage([delegationCall(), chartCall(11, 77)]) })
    renderAt('/doradca/5')
    const img = (await screen.findByAltText(pl.advisor.chartAlt)) as HTMLImageElement
    expect(img.getAttribute('src')).toContain('/api/advisor/charts/77')
    expect(screen.getByText(pl.advisor.chartCaption)).toBeTruthy()
    expect(screen.getAllByRole('img', { name: pl.advisor.chartAlt })).toHaveLength(1)
  })

  it('shows every chart of the message, nested ones included', async () => {
    setup({ chat: chartMessage([delegationCall(), chartCall(11, 77), chartCall(12, 78)]) })
    renderAt('/doradca/5')
    await screen.findAllByAltText(pl.advisor.chartAlt)
    const srcs = screen
      .getAllByAltText(pl.advisor.chartAlt)
      .map((i) => i.getAttribute('src') ?? '')
    expect(srcs).toHaveLength(2)
    expect(srcs[0]).toContain('/api/advisor/charts/77')
    expect(srcs[1]).toContain('/api/advisor/charts/78')
    expect(screen.getAllByText(pl.advisor.chartCaption)).toHaveLength(2)
  })

  it('a failed program shows no chart', async () => {
    const failed = chartCall(11, null, {
      status: 'error',
      result: { text: '', error: 'NameError: x', chart: false },
    })
    setup({ chat: chartMessage([delegationCall(), failed]) })
    renderAt('/doradca/5')
    await screen.findByTestId('delegation')
    expect(screen.queryByAltText(pl.advisor.chartAlt)).toBeNull()
    expect(screen.queryByText(pl.advisor.chartCaption)).toBeNull()
  })

  it('the code toggle shows the program and hides it again', async () => {
    setup({ chat: chartMessage([delegationCall(), chartCall(11, 77)]) })
    renderAt('/doradca/5')
    await screen.findByAltText(pl.advisor.chartAlt)
    const shown = () => screen.queryAllByText(/chart\.save\(\)/).length // the tool row preview may also show it
    const before = shown()
    await userEvent.click(screen.getByRole('button', { name: pl.advisor.showCode }))
    await waitFor(() => expect(shown()).toBeGreaterThan(before))
    expect(screen.getAllByText(/from stocky import chart/).length).toBeGreaterThan(0)
    await userEvent.click(screen.getByRole('button', { name: pl.advisor.hideCode }))
    await waitFor(() => expect(shown()).toBe(before))
  })

  it('a message without charts shows no caption and no code toggle', async () => {
    setup({ chat: detail(5, [userMsg(1, 1, 'x'), botMsg(2, 2, 'ok', { tool_calls: [savedCall()] })]) })
    renderAt('/doradca/5')
    await screen.findByText('ok')
    expect(screen.queryByText(pl.advisor.chartCaption)).toBeNull()
    expect(screen.queryByRole('button', { name: pl.advisor.showCode })).toBeNull()
  })

  it('a live answer shows the chart as soon as the tool result carries a chart_id', async () => {
    setup()
    const stream = controlled()
    h.routes['POST /api/advisor/messages'] = () => stream.response()
    h.routes['GET /api/advisor/chats/7'] = () =>
      json(
        detail(7, [
          userMsg(1, 1, 'Wykres'),
          botMsg(2, 2, 'Oto wykres.', { tool_calls: [delegationCall(), chartCall(11, 90)] }),
        ]),
      )
    renderAt('/doradca')
    await userEvent.type(await input(), 'Wykres{Enter}')
    stream.push([
      ['chat', { chat_id: 7, title: 'Wykres' }],
      ['user_message', { id: 1 }],
      ['tool_call', { call_id: 'd1', name: 'ask_analyst', label: 'Analityk analizuje dane…', source: 'specialist', args: { task: 'Wykres' }, specialist: null, parent_call_id: null }],
      ['tool_call', { call_id: 'p11', name: 'run_python', label: 'Wykres z kodu', source: 'sandbox', args: { code: CODE }, specialist: 'analyst', parent_call_id: 'd1' }],
    ])
    await screen.findByTestId('delegation')
    expect(screen.queryByAltText(pl.advisor.chartAlt)).toBeNull()
    stream.push([
      ['tool_result', { call_id: 'p11', status: 'ok', duration_ms: 900, result: { text: '', error: null, chart: true }, chart_id: 90 }],
    ])
    const img = (await screen.findByAltText(pl.advisor.chartAlt)) as HTMLImageElement
    expect(img.getAttribute('src')).toContain('/api/advisor/charts/90')
    expect(screen.getByText(pl.advisor.chartCaption)).toBeTruthy()
    stream.push([
      ['tool_result', { call_id: 'd1', status: 'ok', duration_ms: 1000, result: { report: 'r' } }],
      ['text', { delta: 'Oto wykres.' }],
      ['done', { message_id: 2, status: 'complete', usage: {} }],
    ])
    stream.close()
    expect(await screen.findByText('Oto wykres.')).toBeTruthy()
    await waitFor(() => expect(screen.getAllByAltText(pl.advisor.chartAlt)).toHaveLength(1))
  })

  it('Docker not running: the panel shows the tool as niedostępny with "Uruchom Dockera"', async () => {
    setup({
      status: toolStatus({ name: 'run_python', label: 'Wykres z kodu', status: 'unavailable', reason: 'Uruchom Dockera' }),
    })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: 'Co potrafi Stocky?' }))
    const analyst = (await screen.findAllByTestId('specialist')).find((s) =>
      s.textContent?.includes('Analityk'),
    )!
    expect(analyst.textContent).toContain('Wykres z kodu')
    expect(analyst.textContent).toContain('niedostępny')
    expect(analyst.textContent).toContain('Uruchom Dockera')
    expect(analyst.textContent).toContain('Liczę wydatki według kategorii')
  })

  it('Image missing: the panel shows the build hint', async () => {
    setup({
      status: toolStatus({
        name: 'run_python',
        label: 'Wykres z kodu',
        status: 'unavailable',
        reason: 'Zbuduj obraz: `make sandbox-image`',
      }),
    })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: 'Co potrafi Stocky?' }))
    const analyst = (await screen.findAllByTestId('specialist'))[0]
    expect(analyst.textContent).toContain('niedostępny')
    expect(analyst.textContent).toContain('Zbuduj obraz: `make sandbox-image`')
  })

  it('an available tool and tools without a status show no "niedostępny"', async () => {
    setup({
      status: toolStatus({ name: 'run_python', label: 'Wykres z kodu', status: 'available', reason: null }),
    })
    renderAt('/doradca')
    await userEvent.click(await screen.findByRole('button', { name: 'Co potrafi Stocky?' }))
    const analyst = (await screen.findAllByTestId('specialist'))[0]
    expect(analyst.textContent).toContain('Wykres z kodu')
    expect(analyst.textContent).not.toContain('niedostępny')
  })
})
