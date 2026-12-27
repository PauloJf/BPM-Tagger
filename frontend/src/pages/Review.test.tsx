import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Track } from "../lib/types";

const h = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), play: vi.fn(), refresh: vi.fn(() => Promise.resolve()) }));
vi.mock("../lib/api", () => ({ api: { get: h.get, post: h.post } }));
vi.mock("../lib/auth", () => ({ useAuth: () => ({ refresh: h.refresh }) }));
vi.mock("../lib/player", () => ({ usePlayer: () => ({ isCurrent: () => false, playing: false, play: h.play, toggle() {} }) }));
vi.mock("../components/Artwork", () => ({ Cover: () => null }));

import Review, { tempoChoices } from "./Review";

const track = (over: Partial<Track> = {}): Track => ({
  file_path: "/music/a.mp3", title: "Half Speed", artist: "Ann", album: "", status: "done",
  bpm: 80, bpm_dr: null, bpm_es: 80, bpm_lb: 160.3, bpm_confidence: 0.3, needs_review: 1, ...over,
}) as Track;

beforeEach(() => {
  cleanup();
  [h.get, h.post, h.play].forEach((f) => f.mockReset());
  h.get.mockResolvedValue({ tracks: [track()], total: 1, page: 1, pages: 1, conf_threshold: 0.5 });
  h.post.mockResolvedValue({ ok: true });
});

const show = () => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter><Review /></MemoryRouter>
  </QueryClientProvider>);

describe("tempoChoices", () => {
  it("offers what the detectors heard, then half and double, each tempo once", () => {
    expect(tempoChoices(track())).toEqual([
      { bpm: 160.3, from: "librosa and double time" },
      { bpm: 40, from: "half time" },
    ]);
  });

  it("leaves out tempos nothing plays at", () => {
    expect(tempoChoices(track({ bpm: 130, bpm_es: null, bpm_lb: null })).map((c) => c.bpm)).toEqual([65]);
  });
});

describe("Review", () => {
  it("keeps the current BPM without rewriting the file", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Keep this one/ }));
    await waitFor(() => expect(h.post).toHaveBeenCalledWith("/api/approve", { file_path: "/music/a.mp3" }));
  });

  it("saves another tempo when that is the right one", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Use 160.3 BPM, librosa and double time" }));
    await waitFor(() => expect(h.post).toHaveBeenCalledWith("/api/save_bpm", { file_path: "/music/a.mp3", bpm: 160.3 }));
  });

  it("plays the track, so the choice can be made by ear", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Play Half Speed" }));
    expect(h.play).toHaveBeenCalledWith(expect.objectContaining({ path: "/music/a.mp3" }));
  });
});
