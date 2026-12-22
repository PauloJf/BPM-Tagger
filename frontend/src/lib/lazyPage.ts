import { lazy, type ComponentType } from "react";

type Load = () => Promise<{ default: ComponentType }>;
const loaders: Load[] = [];

const RETRY_MS = 1000;

/** A page whose code is fetched when it is first needed. A failed fetch (a
 *  dropped connection) is tried once more before the page's ErrorBoundary shows. */
export function lazyPage(load: Load) {
  loaders.push(load);
  return lazy(() => load().catch(() =>
    new Promise<void>((done) => setTimeout(done, RETRY_MS)).then(load)));
}

const whenIdle = (fn: () => void): (() => void) => {
  if (typeof window.requestIdleCallback === "function") {
    const id = window.requestIdleCallback(fn, { timeout: 5000 });
    return () => window.cancelIdleCallback(id);
  }
  const id = window.setTimeout(fn, 2000);      // Safari
  return () => window.clearTimeout(id);
};

/** Fetch the remaining pages one by one while nothing else is going on, so
 *  opening one is instant, and still works after an upgrade replaced the files
 *  this tab was built from. Skipped when the browser asks to save data. */
export function prefetchPages(pages: Load[] = loaders): () => void {
  const conn = (navigator as { connection?: { saveData?: boolean } }).connection;
  if (conn?.saveData) return () => {};
  let cancel = () => {};
  let stopped = false;
  const next = (i: number) => {
    if (stopped || i >= pages.length) return;
    cancel = whenIdle(() => { void pages[i]().catch(() => {}).then(() => next(i + 1)); });
  };
  next(0);
  return () => { stopped = true; cancel(); };
}
