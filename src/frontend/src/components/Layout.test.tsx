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
});
