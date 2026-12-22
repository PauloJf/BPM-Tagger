import { Suspense } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import ErrorBoundary from "../components/ErrorBoundary";
import { lazyPage, prefetchPages } from "./lazyPage";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const show = (Page: React.ComponentType, resetKey = "/a") => (
  <ErrorBoundary resetKey={resetKey}><Suspense fallback="loading"><Page /></Suspense></ErrorBoundary>
);

describe("lazyPage", () => {
  it("tries a failed fetch once more", async () => {
    const load = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValue({ default: () => <p>page</p> });
    render(show(lazyPage(load)));
    expect(await screen.findByText("page", {}, { timeout: 3000 })).toBeTruthy();
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("a page that can't be loaded shows a reload button, and going elsewhere clears it", async () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { rerender } = render(show(lazyPage(vi.fn().mockRejectedValue(new Error("gone")))));
    expect(await screen.findByRole("button", { name: /reload/i }, { timeout: 3000 })).toBeTruthy();
    rerender(show(() => <p>elsewhere</p>, "/b"));
    expect(await screen.findByText("elsewhere")).toBeTruthy();
    spy.mockRestore();
  });
});

describe("prefetchPages", () => {
  it("fetches the pages one after another, carrying on past a failure", async () => {
    vi.stubGlobal("requestIdleCallback", (fn: () => void) => { fn(); return 1; });
    vi.stubGlobal("cancelIdleCallback", () => {});
    const pages = [vi.fn().mockRejectedValue(new Error("x")), vi.fn().mockResolvedValue({ default: () => null })];
    prefetchPages(pages);
    expect(pages[1]).not.toHaveBeenCalled();
    await waitFor(() => expect(pages[1]).toHaveBeenCalledTimes(1));
  });

  it("does nothing when the browser asks to save data", () => {
    Object.defineProperty(navigator, "connection", { value: { saveData: true }, configurable: true });
    const page = vi.fn();
    vi.stubGlobal("requestIdleCallback", (fn: () => void) => { fn(); return 1; });
    prefetchPages([page]);
    expect(page).not.toHaveBeenCalled();
    Reflect.deleteProperty(navigator, "connection");
  });
});
