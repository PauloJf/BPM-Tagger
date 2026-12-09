import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor } from "@testing-library/react";

const get = vi.fn();
const post = vi.fn();
vi.mock("../lib/api", () => ({ api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) } }));
vi.mock("../lib/offline", () => ({ setCacheCapMb: vi.fn() }));

import AccountPrefs from "./AccountPrefs";

const defaults = {
  run_presets: [{ name: "Warmup", bpm: 120 }, { name: "Easy", bpm: 155 }, { name: "Steady", bpm: 165 }, { name: "Tempo", bpm: 175 }],
  run_stretch_limit_pct: 15, run_octave_fold: true, pick_use_ratings: true,
  normalize_playback: true, loudness_target_lufs: -14, can_request: true,
};
const view = (values = {}) => ({ owner: "player:2", values, defaults, effective: { ...defaults, ...values },
  device_defaults: { preload_ahead: 5, preload_cache_mb: 500, run_preload_tracks: 10 } });

describe("AccountPrefs", () => {
  beforeEach(() => { get.mockReset(); post.mockReset(); });
  afterEach(cleanup);

  it("saves only what differs from the default; the rest inherits", async () => {
    get.mockResolvedValue(view({ run_stretch_limit_pct: 25 }));
    post.mockImplementation((_u: string, body: { values: Record<string, unknown> }) => Promise.resolve(view()));
    render(<AccountPrefs />);
    const stretch = (await screen.findByLabelText("Max stretch")) as HTMLInputElement;
    expect(stretch.value).toBe("25");
    fireEvent.click(screen.getByText("use default"));
    fireEvent.change(screen.getByLabelText("Preset 2 BPM"), { target: { value: "160" } });
    fireEvent.click(screen.getByText("Save preferences"));
    await waitFor(() => expect(post).toHaveBeenCalled());
    const { values } = post.mock.calls[0][1];
    expect(values.run_stretch_limit_pct).toBeNull();
    expect(values.normalize_playback).toBeNull();
    expect(values.run_presets[1]).toEqual({ name: "Easy", bpm: 160 });
    expect("can_request" in values).toBe(false);
  });

  it("shows Can request music only to the admin, for a member", async () => {
    get.mockResolvedValue(view());
    render(<AccountPrefs owner="player:2" admin member />);
    expect(await screen.findByText("Can request music")).toBeTruthy();
    expect(screen.queryByText("This device")).toBeNull();   // device sizes are the browser's own
    cleanup();
    render(<AccountPrefs owner="player:3" admin member={false} />);
    await screen.findByText("Save preferences");
    expect(screen.queryByText("Can request music")).toBeNull();
  });
});
