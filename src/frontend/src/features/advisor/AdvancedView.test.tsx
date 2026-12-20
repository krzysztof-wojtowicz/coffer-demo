import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AdvancedView } from './AdvancedView'

const h = vi.hoisted(() => ({ handler: null as null | ((path: string) => Response) }))
vi.stubGlobal('fetch', async (input: RequestInfo | URL) => h.handler!(String(input)))

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const request1 = {
  model: 'qwen3:8b',
  messages: [
    { role: 'system', content: 'Jesteś Stocky.\n\nDzisiejsza data: 2026-11-30' },
    { role: 'user', content: 'Ile wydałem?' },
  ],
  stream: true,
}
const call = (id: number, seq: number, model: string, p: number, c: number, ms: number, extra = {}) => ({
  id,
  message_id: 2,
  seq,
  model,
  prompt_version: '1',
  request: id === 1 ? request1 : { model, messages: [{ role: 'user', content: 'druga' }] },
  response: { text: `odpowiedź ${id}`, tool_calls: [] },
  prompt_tokens: p,
  completion_tokens: c,
  total_ms: ms,
  load_ms: 0,
  eval_ms: ms / 2,
  status: 'ok',
  created_at: '2026-11-30T10:00:00Z',
  ...extra,
})
const advanced = {
  usage: {
    llm_calls: 2,
    prompt_tokens: 250,
    completion_tokens: 30,
    total_ms: 3000,
    eval_ms: 1500,
    tokens_per_second: '20.0',
    models: ['qwen3:8b', 'qwen3.5:9b'],
    tools: [{ name: 'calculate', source: 'builtin', calls: 1, failures: 0 }],
    servers: [],
  },
  llm_calls: [call(1, 1, 'qwen3:8b', 100, 10, 1000), call(2, 2, 'qwen3.5:9b', 150, 20, 2000)],
  tool_calls: [
    {
      id: 1,
      message_id: 2,
      llm_call_id: 1,
      call_id: 'c1',
      name: 'calculate',
      label: 'Liczę',
      source: 'builtin',
      args: { expression: '2+2' },
      result: { result: '4.00' },
      status: 'ok',
      duration_ms: 3,
      text_offset: 0,
      created_at: '2026-11-30T10:00:01Z',
    },
  ],
}

function renderView(chatId = 5) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/doradca/${chatId}/zaawansowane`]}>
        <Routes>
          <Route path="/doradca/:chatId/zaawansowane" element={<AdvancedView />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  h.handler = (path) => (path === '/api/advisor/chats/5/advanced' ? json(advanced) : json({}, 404))
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('AdvancedView', () => {
  it('overview shows 2 LLM calls, summed tokens, the models and the tool with 1 call', async () => {
    renderView()
    expect(await screen.findByText('Wywołania LLM')).toBeTruthy()
    const stat = (label: string) => screen.getByText(label).parentElement!.textContent!
    expect(stat('Wywołania LLM')).toContain('2')
    expect(stat('Tokeny promptu')).toContain('250')
    expect(stat('Tokeny odpowiedzi')).toContain('30')
    expect(stat('Modele')).toContain('qwen3:8b')
    expect(stat('Modele')).toContain('qwen3.5:9b')
    expect(stat('Tokeny na sekundę')).toContain('20.0')
    const row = screen.getByText('calculate').closest('tr')!
    expect(within(row).getAllByRole('cell').map((c) => c.textContent)).toEqual(['calculate', '1', '0'])
  })

  it('shows tool failures in the overview', async () => {
    h.handler = () =>
      json({
        ...advanced,
        usage: { ...advanced.usage, tools: [{ name: 'calculate', source: 'builtin', calls: 3, failures: 2 }] },
      })
    renderView()
    const row = (await screen.findByText('calculate')).closest('tr')!
    expect(within(row).getAllByRole('cell').map((c) => c.textContent)).toEqual(['calculate', '3', '2'])
  })

  it('timeline lists the LLM calls and the tool call in order', async () => {
    renderView()
    await userEvent.click(await screen.findByRole('tab', { name: 'Oś czasu' }))
    const items = screen.getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(items[0].textContent).toContain('qwen3:8b')
    expect(items[0].textContent).toContain('calculate')
    expect(items[1].textContent).toContain('qwen3.5:9b')
    expect(items[1].textContent).not.toContain('calculate')
  })

  it('raw tab shows the exact request, including the system prompt with the snapshot', async () => {
    renderView()
    await userEvent.click(await screen.findByRole('tab', { name: 'Surowe' }))
    const summaries = screen.getAllByText(/Wywołanie LLM/)
    await userEvent.click(summaries[0])
    const pres = document.querySelectorAll('pre')
    expect(pres.length).toBeGreaterThanOrEqual(2)
    const requestText = pres[0].textContent!
    expect(JSON.parse(requestText)).toEqual(request1)
    expect(requestText).toContain('Dzisiejsza data: 2026-11-30')
    expect(JSON.parse(pres[1].textContent!)).toEqual(advanced.llm_calls[0].response)
  })

  it('the copy button copies the raw request JSON to the clipboard', async () => {
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    renderView()
    await user.click(await screen.findByRole('tab', { name: 'Surowe' }))
    await user.click(screen.getAllByText(/Wywołanie LLM/)[0])
    await user.click(screen.getAllByRole('button', { name: 'Kopiuj' })[0])
    expect(writeText).toHaveBeenCalledTimes(1)
    expect(JSON.parse(writeText.mock.calls[0][0])).toEqual(request1)
    expect(await screen.findByText('Skopiowano')).toBeTruthy()
  })

  it('shows "Nie znaleziono czatu." for a chat that is not the user\'s', async () => {
    h.handler = () => json({ detail: 'Nie znaleziono czatu.' }, 404)
    renderView(77)
    expect(await screen.findByText('Nie znaleziono czatu.')).toBeTruthy()
  })

  it('links back to the chat', async () => {
    renderView()
    const back = await screen.findByRole('link', { name: 'Wróć do czatu' })
    expect(back.getAttribute('href')).toBe('/doradca/5')
  })
  it('Stats with MCP calls: lists each server with calls, failures and blocked calls', async () => {
    h.handler = () =>
      json({
        ...advanced,
        usage: {
          ...advanced.usage,
          servers: [
            { name: 'stockatoo-market', calls: 3, failed: 0, blocked: 0 },
            { name: 'fetch', calls: 1, failed: 0, blocked: 1 },
          ],
        },
      })
    renderView()
    const market = (await screen.findByText('stockatoo-market')).closest('tr')!
    expect(within(market).getAllByRole('cell').map((c) => c.textContent)).toEqual(['stockatoo-market', '3', '0', '0'])
    const fetchRow = screen.getByText('fetch').closest('tr')!
    expect(within(fetchRow).getAllByRole('cell').map((c) => c.textContent)).toEqual(['fetch', '1', '0', '1'])
  })

  it('timeline shows a blocked call with its arguments and reason', async () => {
    h.handler = () =>
      json({
        ...advanced,
        usage: { ...advanced.usage, servers: [{ name: 'fetch', calls: 1, failed: 0, blocked: 1 }] },
        tool_calls: [
          {
            ...advanced.tool_calls[0],
            name: 'fetch__fetch',
            label: 'Czytam stronę internetową',
            source: 'mcp:fetch',
            args: { url: 'http://192.168.1.1/' },
            result: { error: 'Adres sieci lokalnej' },
            status: 'blocked',
          },
        ],
      })
    renderView()
    await userEvent.click(await screen.findByRole('tab', { name: 'Oś czasu' }))
    const text = screen.getAllByRole('listitem')[0].textContent!
    expect(text).toContain('http://192.168.1.1/')
    expect(text).toContain('Adres sieci lokalnej')
  })

  it('without MCP calls the overview still renders', async () => {
    h.handler = () => json({ ...advanced, usage: { ...advanced.usage, servers: [] } })
    renderView()
    expect(await screen.findByText('Wywołania LLM')).toBeTruthy()
    expect(screen.queryByText('stockatoo-market')).toBeNull()
  })

  describe('with specialists', () => {
    const delegated = {
      ...advanced,
      usage: {
        ...advanced.usage,
        llm_calls: 4,
        specialists: [
          { name: 'analyst', delegations: 1, llm_calls: 2 },
          { name: 'explorer', delegations: 2, llm_calls: 3 },
        ],
      },
      llm_calls: [
        call(1, 1, 'qwen3.5:9b', 100, 10, 1000, { specialist: null, parent_call_id: null }),
        call(2, 2, 'qwen3.5:9b', 50, 5, 500, { specialist: 'analyst', parent_call_id: 'd1' }),
      ],
      tool_calls: [
        { ...advanced.tool_calls[0], id: 1, call_id: 'd1', name: 'ask_analyst', source: 'specialist', specialist: null, parent_call_id: null },
        { ...advanced.tool_calls[0], id: 2, llm_call_id: 2, call_id: 'a1', specialist: 'analyst', parent_call_id: 'd1' },
      ],
    }

    it('Stats with a delegation: the overview lists each specialist with delegations and LLM calls', async () => {
      h.handler = () => json(delegated)
      renderView()
      const rows = await screen.findAllByTestId('specialist-stat')
      expect(screen.getByText('Specjaliści')).toBeTruthy()
      expect(rows.map((r) => within(r).getAllByRole('cell').map((c) => c.textContent))).toEqual([
        ['Analityk', '1', '2'],
        ['Eksplorator', '2', '3'],
      ])
    })

    it('timeline and raw view label each call with its specialist or "Koordynator"', async () => {
      h.handler = () => json(delegated)
      renderView()
      await userEvent.click(await screen.findByRole('tab', { name: 'Oś czasu' }))
      const items = screen.getAllByRole('listitem')
      expect(items[0].textContent).toContain('Koordynator')
      expect(items[1].textContent).toContain('Analityk')
      await userEvent.click(screen.getByRole('tab', { name: 'Surowe' }))
      const summaries = screen.getAllByText(/Wywołanie LLM/).map((e) => e.closest('summary')!.textContent!)
      expect(summaries[0]).toContain('Koordynator')
      expect(summaries[1]).toContain('Analityk')
    })

    it('an old chat without specialist fields has no specialist table and labels calls as coordinator', async () => {
      renderView()
      expect(await screen.findByText('Wywołania LLM')).toBeTruthy()
      expect(screen.queryByTestId('specialist-stat')).toBeNull()
      expect(screen.queryByText('Specjaliści')).toBeNull()
      await userEvent.click(screen.getByRole('tab', { name: 'Oś czasu' }))
      expect(screen.getAllByRole('listitem')[0].textContent).toContain('Koordynator')
    })
  })
})
