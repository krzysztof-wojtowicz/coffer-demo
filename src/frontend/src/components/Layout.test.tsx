import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Layout } from "./Layout";

beforeEach(() => {
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addEventListener: () => {},
    removeEventListener: () => {},
  }) as unknown as typeof window.matchMedia;
});
afterEach(cleanup);

describe("Layout", () => {
  it("renders the outlet content and the nav for a logged-in view", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <Routes>
            <Route element={<Layout name="Ola" />}>
              <Route index element={<p>treść</p>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.queryByRole("radiogroup")).toBeNull();
    expect(screen.getByText("treść")).toBeTruthy();
    expect(screen.getByText("Ola")).toBeTruthy();
  });

  it("shows the Stockatoo wordmark in the navbar and never the former name", () => {
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <Routes>
            <Route element={<Layout name="Ola" />}>
              <Route index element={<p>treść</p>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getAllByText("Stockatoo").length).toBeGreaterThan(0);
    expect(container.textContent).not.toMatch(/coffer/i);
  });

  function renderAt(path: string) {
    return render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route element={<Layout name="Ola" />}>
              <Route path="*" element={<p>treść</p>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it("has a Doradca link to /doradca after Portfel", () => {
    renderAt("/");
    const links = screen.getAllByRole("link");
    const portfel = links.findIndex((l) => l.textContent === "Portfel");
    const doradca = links.findIndex((l) => l.textContent === "Doradca");
    expect(portfel).toBeGreaterThanOrEqual(0);
    expect(doradca).toBe(portfel + 1);
    expect(links[doradca].getAttribute("href")).toBe("/doradca");
  });

  it("highlights Doradca as active on /doradca and its subroutes", () => {
    renderAt("/doradca/5");
    const link = screen.getByRole("link", { name: "Doradca" });
    expect(link.getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Portfel" }).getAttribute("aria-current")).toBeNull();
  });
});
