import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthPage } from './AuthPage'

const h = vi.hoisted(() => ({ handler: null as null | ((req: Request) => Response) }))
vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) => {
  const req =
    input instanceof Request ? input : new Request(new URL(String(input), 'http://localhost'), init)
  return Promise.resolve(h.handler!(req))
})
// openapi-fetch needs an absolute base URL outside the browser.
vi.mock('../../api/client', async () => {
  const { default: createClient } = await import('openapi-fetch')
  return {
    api: createClient({ baseUrl: 'http://localhost', fetch: (r: Request) => globalThis.fetch(r) }),
  }
})
const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })

let calls: Request[]
let postResponse: () => Response

beforeEach(() => {
  calls = []
  postResponse = () => json({ id: 1, email: 'jan@example.com' }, 201)
  h.handler = (req) => {
    if (req.url.endsWith('/api/auth/me')) return json({ detail: 'Wymagane logowanie' }, 401)
    calls.push(req)
    return postResponse()
  }
})
afterEach(cleanup)

function renderPage(mode: 'login' | 'register') {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AuthPage mode={mode} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return userEvent.setup()
}

describe('AuthPage: rejestracja', () => {
  it('pokazuje niespełnione zasady i nie wysyła słabego hasła', async () => {
    const user = renderPage('register')
    await user.type(await screen.findByLabelText('Imię'), 'Jan')
    await user.type(await screen.findByLabelText('E-mail'), 'jan@example.com')
    await user.type(screen.getByLabelText('Hasło'), 'password1234')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Załóż konto' }))
    expect(screen.getByText('To hasło jest zbyt popularne. Wybierz inne.')).toBeTruthy()
    expect(calls).toHaveLength(0)
  })

  it('wymaga akceptacji przechowywania danych', async () => {
    const user = renderPage('register')
    await user.type(await screen.findByLabelText('Imię'), 'Jan')
    await user.type(await screen.findByLabelText('E-mail'), 'jan@example.com')
    await user.type(screen.getByLabelText('Hasło'), 'Kot-w-butach-42')
    await user.click(screen.getByRole('button', { name: 'Załóż konto' }))
    expect(
      screen.getByText('Bez akceptacji przechowywania danych nie możemy założyć konta.'),
    ).toBeTruthy()
    expect(calls).toHaveLength(0)
  })

  it('pokazuje siłę hasła i rejestruje jednym żądaniem', async () => {
    const user = renderPage('register')
    await user.type(await screen.findByLabelText('Imię'), 'Jan')
    await user.type(await screen.findByLabelText('E-mail'), 'jan@example.com')
    await user.type(screen.getByLabelText('Hasło'), 'Kot-w-butach-42-i-pies')
    expect(screen.getByRole('meter').getAttribute('aria-valuetext')).toBe('Silne')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Załóż konto' }))
    await vi.waitFor(() => expect(calls).toHaveLength(1))
    expect(new URL(calls[0].url).pathname).toBe('/api/auth/register')
    expect(await calls[0].clone().json()).toMatchObject({ display_name: 'Jan', email: 'jan@example.com' })
  })
})

describe('AuthPage: logowanie', () => {
  it('pokazuje komunikat 429 z serwera', async () => {
    postResponse = () =>
      json({ detail: 'Zbyt wiele prób. Spróbuj ponownie za 15 min.' }, 429, {
        'Retry-After': '900',
      })
    const user = renderPage('login')
    await user.type(await screen.findByLabelText('E-mail'), 'jan@example.com')
    await user.type(screen.getByLabelText('Hasło'), 'cokolwiek')
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))
    expect(await screen.findByText('Zbyt wiele prób. Spróbuj ponownie za 15 min.')).toBeTruthy()
  })

  it('nie stosuje polityki haseł przy logowaniu (stare konta)', async () => {
    postResponse = () => json({ id: 1, email: 'jan@example.com' })
    const user = renderPage('login')
    await user.type(await screen.findByLabelText('E-mail'), 'jan@example.com')
    await user.type(screen.getByLabelText('Hasło'), 'krotkie')
    await user.click(screen.getByRole('button', { name: 'Zaloguj' }))
    await vi.waitFor(() => expect(calls).toHaveLength(1))
    expect(screen.queryByRole('meter')).toBeNull()
  })
})


const fill = async (
  user: ReturnType<typeof renderPage>,
  email: string,
  password: string,
) => {
  await screen.findByLabelText('E-mail')
  const name = screen.queryByLabelText('Imię')
  if (name) await user.type(name, 'Jan')
  await user.type(await screen.findByLabelText('E-mail'), email);
  await user.type(screen.getByLabelText("Hasło"), password);
};

describe("AuthPage: dodatkowe przypadki", () => {
  // BUG (medium, accounts/front, queries.ts): openapi-fetch returns error=undefined/'' for an
  // empty error body, and `if (res.error)` treats the 429 as success; fail() is unreachable.
  it(
    "429 bez treści pokazuje polski komunikat zamiast ogólnego błędu",
    async () => {
      postResponse = () =>
        new Response(null, {
          status: 429,
          headers: { "Retry-After": "60", "Content-Length": "0" },
        });
      const user = renderPage("login");
      await fill(user, "jan@example.com", "cokolwiek");
      await user.click(screen.getByRole("button", { name: "Zaloguj" }));
      expect(
        await screen.findByText("Zbyt wiele prób. Spróbuj ponownie później."),
      ).toBeTruthy();
    },
  );

  it("429 przy rejestracji też jest pokazany", async () => {
    postResponse = () =>
      json({ detail: "Zbyt wiele prób. Spróbuj ponownie za 60 min." }, 429, {
        "Retry-After": "3600",
      });
    const user = renderPage("register");
    await fill(user, "jan@example.com", "Kot-w-butach-42");
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: "Załóż konto" }));
    expect(
      await screen.findByText("Zbyt wiele prób. Spróbuj ponownie za 60 min."),
    ).toBeTruthy();
  });

  it("zgoda bez dobrego hasła nadal blokuje wysyłkę; 129 znaków też", async () => {
    const user = renderPage("register");
    await fill(user, "jan@example.com", "Ab1-" + "x".repeat(125));
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: "Załóż konto" }));
    expect(
      screen.getByText("Hasło może mieć najwyżej 128 znaków."),
    ).toBeTruthy();
    expect(calls).toHaveLength(0);
  });

  it("hasło równe części e-maila przed @ jest odrzucane na żywo", async () => {
    const user = renderPage("register");
    await fill(user, "jan.kowalski@example.com", "Jan.Kowalski");
    expect(
      screen.getByText("Hasło nie może być takie samo jak adres e-mail."),
    ).toBeTruthy();
    expect(screen.getByRole("meter").getAttribute("aria-valuenow")).toMatch(
      /^[01]$/,
    );
  });

  it("409 przy rejestracji pokazuje komunikat serwera", async () => {
    postResponse = () =>
      json({ detail: "Konto z tym adresem e-mail już istnieje" }, 409);
    const user = renderPage("register");
    await fill(user, "jan@example.com", "Kot-w-butach-42");
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: "Załóż konto" }));
    expect(
      await screen.findByText("Konto z tym adresem e-mail już istnieje"),
    ).toBeTruthy();
  });

  // BUG (low, accounts/front): pydantic 422 for a >128-char login password shows the raw
  // field name ("password: Niepoprawna wartość"); UI messages must be Polish.
  it(
    "422 walidacji przy logowaniu nie pokazuje angielskiej nazwy pola",
    async () => {
      postResponse = () =>
        json(
          {
            detail: [
              {
                type: "string_too_long",
                loc: ["body", "password"],
                msg: "String should have at most 128 characters",
              },
            ],
          },
          422,
        );
      const user = renderPage("login");
      await fill(user, "jan@example.com", "x".repeat(129));
      await user.click(screen.getByRole("button", { name: "Zaloguj" }));
      const alert = await screen.findByText(/Niepoprawna wartość/);
      expect(alert.textContent).not.toMatch(/password/);
    },
  );
});

describe("AuthPage: nazwa produktu", () => {
  it.each(["login", "register"] as const)("strona %s pokazuje Stockatoo, nie Coffer", async (mode) => {
    renderPage(mode);
    await screen.findByLabelText("E-mail");
    expect(screen.getAllByText("Stockatoo").length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/coffer/i);
  });

  it("zgoda przy rejestracji wymienia Stockatoo", async () => {
    renderPage("register");
    await screen.findByLabelText("E-mail");
    expect(
      screen.getByText("Rozumiem, że moje dane finansowe będą przechowywane w aplikacji Stockatoo."),
    ).toBeTruthy();
  });
});
