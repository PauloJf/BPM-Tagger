import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import type { Track, TrackDetailResponse } from "../lib/types";

// The page's heavy chrome (player, waveform, artwork, related) is irrelevant to
// the header and the review-queue navigation under test.
const h = vi.hoisted(() => ({
  detail: {} as Record<string, unknown>,
  get: vi.fn(),
  post: vi.fn(),
  refresh: vi.fn(() => Promise.resolve()),
}));
vi.mock("../lib/auth", () => ({ useAuth: () => ({ role: "admin", isGuest: false, refresh: h.refresh }) }));
vi.mock("../lib/api", () => ({ api: { get: h.get, post: h.post, put: vi.fn() }, apiUpload: vi.fn() }));
vi.mock("../lib/player", () => ({
  // Any method the page calls is a no-op; plain fields read as empty.
  usePlayer: () => new Proxy({ audioRef: { current: null }, current: null, playing: false } as Record<string, unknown>,
    { get: (o, k: string) => (k in o ? o[k] : () => false) }),
}));
vi.mock("../hooks/useWaveform", () => ({ useWaveform: () => ({ loading: false }) }));
vi.mock("../hooks/useTitle", () => ({ useTitle: () => {} }));
vi.mock("../components/Artwork", () => ({ useArtwork: () => [false, () => {}], Cover: () => null }));
vi.mock("../components/RelatedPanel", () => ({ default: () => null }));
vi.mock("../components/AddToPlaylistMenu", () => ({ default: () => null }));
vi.mock("../components/ImagePicker", () => ({ ImagePicker: () => null }));

import TrackDetail from "./TrackDetail";

function track(over: Partial<Track>): Track {
  return {
    id: 1, file_path: "/music/Megadeth/Rust In Peace/01 - Holy Wars.mp3", file_hash: null, bpm: 120,
    bpm_dr: null, bpm_es: null, bpm_lb: null, bpm_confidence: 0.2, detector: "librosa", analyzed_at: null,
    status: "done", error_message: null, needs_review: 1, reviewed: 0, locked: 0,
    title: "Holy Wars... The Punishment Due", artist: "Megadeth", album: "Rust In Peace",
    ...over,
  } as Track;
}

function detail(over: Partial<TrackDetailResponse>): TrackDetailResponse {
  return { track: track({}), back: "review", prev_path: null, next_path: "/music/b.mp3",
    queue_pos: 1, queue_total: 3, playback_buffer: 3, ...over };
}

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname + loc.search}</div>;
}

function renderAt(url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/track" element={<><TrackDetail /><Where /></>} />
          <Route path="/review" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  cleanup();
  h.get.mockReset(); h.post.mockReset(); h.refresh.mockClear();
  h.get.mockImplementation((url: string) =>
    url.startsWith("/api/track?") ? Promise.resolve(h.detail) : Promise.resolve({}));
  h.post.mockResolvedValue({ ok: true, review_count: 2 });
});

describe("TrackDetail header", () => {
  it("shows the song title, with the file name under the folder", async () => {
    h.detail = detail({});
    renderAt("/track?path=%2Fmusic%2FMegadeth%2FRust%20In%20Peace%2F01%20-%20Holy%20Wars.mp3&back=review&pos=1");
    expect((await screen.findByRole("heading", { level: 1 })).textContent).toContain("Holy Wars... The Punishment Due");
    expect(screen.getByTestId("track-file-name").textContent).toContain("01 - Holy Wars.mp3");
  });

  it("falls back to the file name when the track has no title tag", async () => {
    h.detail = detail({ track: track({ title: null }) });
    renderAt("/track?path=x&back=review&pos=1");
    expect((await screen.findByRole("heading", { level: 1 })).textContent).toContain("01 - Holy Wars.mp3");
  });
});

describe("TrackDetail review queue", () => {
  it("approves, refreshes the review count and opens the next track in place", async () => {
    h.detail = detail({});
    renderAt("/track?path=x&back=review&pos=1");
    fireEvent.click(await screen.findByRole("button", { name: /Approve & next/ }));
    await waitFor(() => expect(screen.getByTestId("where").textContent).toContain("/track?path=%2Fmusic%2Fb.mp3&back=review&pos=1"));
    expect(h.post).toHaveBeenCalledWith("/api/approve", { file_path: track({}).file_path });
    expect(h.refresh).toHaveBeenCalled();
  });

  it("still offers the next track once this one has been reviewed", async () => {
    h.detail = detail({ track: track({ needs_review: 0, reviewed: 1, locked: 1 }), queue_pos: null, queue_total: 2,
      prev_path: "/music/a.mp3", next_path: "/music/c.mp3" });
    renderAt("/track?path=x&back=review&pos=2");
    expect(await screen.findByText("2 left to review")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull();
    expect(screen.getByRole("link", { name: /Next to review/ }).getAttribute("href")).toBe("/track?path=%2Fmusic%2Fc.mp3&back=review&pos=2");
    expect(screen.getByRole("link", { name: /Prev/ }).getAttribute("href")).toBe("/track?path=%2Fmusic%2Fa.mp3&back=review&pos=1");
    expect(h.get).toHaveBeenCalledWith("/api/track?path=x&back=review&pos=2");
  });
});
