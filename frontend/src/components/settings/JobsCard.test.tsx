import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const get = vi.fn();
const post = vi.fn();
vi.mock("../../lib/api", () => ({ api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) } }));

import { JobsCard, jobSummary, type Job } from "./JobsCard";
import { IsrcCard } from "./LibraryCards";

const job = (over: Partial<Job> = {}): Job => ({
  name: "isrc-fill", label: "Fill missing ISRCs", running: false, schedule: "off", next_run: null,
  progress: { total: 0, done: 0 }, last_run: null, ...over,
});
const ran = (status: string, over = {}) => ({
  started_at: "2026-12-10T03:00:00+00:00", finished_at: null, started_by: "schedule", status,
  result: { total: 9, filled: 5, not_found: 3, ambiguous: 1, failed: 0, ...over },
});
const show = (ui: JSX.Element) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

beforeEach(() => { get.mockReset(); post.mockReset(); post.mockResolvedValue({ ok: true }); });
afterEach(cleanup);

describe("jobSummary", () => {
  it("says what the last run did and when the next one is", () => {
    const now = Date.parse("2026-12-12T00:00:00Z");
    expect(jobSummary(job())).toBe("Never run.");
    const s = jobSummary(job({ last_run: ran("done"), next_run: "2026-12-17T03:00:00+00:00" }), now);
    expect(s).toContain("5 filled, 3 not found, 1 to review.");
    expect(s).toMatch(/Next: .*17/);
    expect(jobSummary(job({ next_run: "2026-12-11T00:00:00+00:00" }), now)).toContain("within a minute");
    expect(jobSummary(job({ last_run: ran("done", { total: 0 }) }))).toContain("nothing to do");
    expect(jobSummary(job({ last_run: ran("stopped") }))).toContain("wasn't answering");
    // A job that asks nobody counts other things, and says nothing about misses.
    const loud = { ...ran("done"), result: { total: 4, measured: 0, tagged: 3, failed: 1 } };
    expect(jobSummary(job({ last_run: loud }))).toContain("0 measured, 3 read from tags, 1 failed.");
    expect(jobSummary(job({ running: true, progress: { total: 10, done: 4 } }))).toBe("Running now: 4 of 10.");
  });
});

describe("JobsCard", () => {
  it("saves the schedules, and shows the extras only once one is on", async () => {
    get.mockImplementation(async (p: string) => p === "/api/jobs" ? { jobs: [job()] }
      : { settings: { lyrics_fill_schedule: "monthly", isrc_fill_schedule: "off", fill_retry_days: 45, fill_notify: false } });
    show(<JobsCard />);
    expect((await screen.findByTestId("job-isrc-fill")).textContent).toBe("Never run.");
    const lyrics = screen.getByLabelText("Fetch missing lyrics") as HTMLSelectElement;
    await waitFor(() => expect(lyrics.value).toBe("monthly"));
    fireEvent.change(lyrics, { target: { value: "off" } });
    expect(screen.queryByLabelText("Look again for misses")).toBeNull();
    fireEvent.change(screen.getByLabelText("Fill missing ISRCs"), { target: { value: "weekly" } });
    // A value set by env var that isn't one of the choices stays selectable.
    expect((screen.getByLabelText("Look again for misses") as HTMLSelectElement).value).toBe("45");
    fireEvent.click(screen.getByText("Save Schedules"));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/settings/jobs", {
      lyrics_fill_schedule: "off", isrc_fill_schedule: "weekly",
      loudness_fill_schedule: "off", waveform_fill_schedule: "off", fill_retry_days: 45, fill_notify: false }));
  });
});

describe("IsrcCard", () => {
  const cand = { source: "deezer", isrc: "USAAA0000001", title: "Stride", artist: "Night Runners", url: "" };
  it("lists what earlier runs left to review and applies a choice", async () => {
    get.mockImplementation(async (p: string) => p.startsWith("/api/isrc/review")
      ? { tracks: [{ file_path: "/m/a.flac", title: "Stride", artist: "Night Runners", candidates: [cand] }] }
      : { running: false, total: 0, done: 0, filled: 0, not_found: 0, ambiguous: 0, failed: 0, to_review: 1, known_misses: 7 });
    show(<IsrcCard />);
    fireEvent.click(await screen.findByText("USAAA0000001"));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/track/isrc", { file_path: "/m/a.flac", isrc: "USAAA0000001" }));
    expect(screen.getByText(/7 tracks were looked up before and not found/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/Look again/));
    fireEvent.click(screen.getByRole("button", { name: "Fill missing ISRCs" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/isrc/fill/start", { retry_not_found: true }));
  });
});
