import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, act, cleanup } from "@testing-library/react";
import { PlayerProvider, usePlayer } from "./player";

// Integration test: mount the real PlayerProvider with a faked <audio> element
// and drive the auto-advance path end-to-end through the buffer/preload
// machinery. Verifies the queue advances on `ended` for:
//   1. normal play (stream the next track)
//   2. slow-net buffering (an adaptive rebuffer hold fires, then the track ends)
//   3. slow-net full preload (the next track was downloaded into a blob)
// plus the repeat/end-of-queue semantics that share the same code path.

vi.mock("./api", () => ({
  api: {
    // The mid-run refill hits /api/run/queue; an empty batch just ends the run.
    post: vi.fn(() => Promise.resolve({ tracks: [] })),
    get: vi.fn(() => Promise.resolve({})),
  },
  audioUrl: (p: string) => `/audio?path=${encodeURIComponent(p)}`,
  notifyUnauthorized: vi.fn(),
}));

// The player context, captured fresh on every render of the harness.
let pc!: ReturnType<typeof usePlayer>;
function Harness() {
  pc = usePlayer();
  return null;
}

// Turn jsdom's inert <audio> into a controllable fake: real play/pause/load
// spies, settable currentTime/buffered, a fixed duration. Returns handles so a
// test can move the playhead / buffer and inspect the spies.
function fakeAudio(audio: HTMLAudioElement) {
  let paused = true;
  let currentTime = 0;
  let bufferedEnd = 0;
  let error: MediaError | null = null;
  let readyState = 0;
  let seeking = false;
  let playFailsLeft = 0;
  const play = vi.fn(() => {
    if (playFailsLeft > 0) { playFailsLeft -= 1; return Promise.reject(new DOMException("interrupted by load()", "AbortError")); }
    paused = false; return Promise.resolve();
  });
  const pause = vi.fn(() => { paused = true; });
  const load = vi.fn();
  const def = (name: string, spec: PropertyDescriptor) =>
    Object.defineProperty(audio, name, { configurable: true, ...spec });
  def("play", { value: play });
  def("pause", { value: pause });
  def("load", { value: load });
  def("paused", { get: () => paused });
  def("error", { get: () => error });
  def("readyState", { get: () => readyState });
  def("seeking", { get: () => seeking });
  def("duration", { get: () => 180 });
  def("currentTime", { get: () => currentTime, set: (v: number) => { currentTime = v; } });
  def("buffered", {
    get: () => ({
      length: bufferedEnd > 0 ? 1 : 0,
      start: () => 0,
      end: () => bufferedEnd,
    }),
  });
  return {
    play, pause, load,
    setBuffered: (end: number) => { bufferedEnd = end; },
    setTime: (t: number) => { currentTime = t; },
    setError: (e: MediaError | null) => { error = e; },
    setReady: (n: number) => { readyState = n; },
    setSeeking: (on: boolean) => { seeking = on; },
    failNextPlays: (n: number) => { playFailsLeft = n; },
  };
}

const MEDIA_ERR = { code: 2, MEDIA_ERR_NETWORK: 2 } as unknown as MediaError;
const ERROR_MAX_RETRIES = 3;   // mirrors the player's boundary-retry budget

const emit = (audio: HTMLAudioElement, type: string) =>
  act(() => { audio.dispatchEvent(new Event(type)); });

const flush = () => new Promise((r) => setTimeout(r, 0));

const A = { path: "/a.mp3", title: "A", bpm: 120 };
const B = { path: "/b.mp3", title: "B", bpm: 120 };
const C = { path: "/c.mp3", title: "C", bpm: 120 };

let audio: HTMLAudioElement;
let fa: ReturnType<typeof fakeAudio>;

function mount() {
  render(<PlayerProvider><Harness /></PlayerProvider>);
  audio = document.querySelector("audio")!;
  fa = fakeAudio(audio);
}

beforeEach(() => {
  localStorage.clear();
  // beginHold and other guards require a visible foreground page.
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  Object.defineProperty(document, "hidden", { configurable: true, value: false });
  // Preload blob plumbing.
  let n = 0;
  URL.createObjectURL = vi.fn(() => `blob:mock/${++n}`);
  URL.revokeObjectURL = vi.fn();
  global.fetch = vi.fn(() =>
    Promise.resolve({ ok: true, status: 200, blob: () => Promise.resolve(new Blob(["x"])) } as unknown as Response));
});

afterEach(() => cleanup());

describe("auto-advance — normal play", () => {
  it("advances to the next track when the current one ends", () => {
    mount();
    act(() => pc.playQueue([A, B]));
    expect(pc.current?.path).toBe("/a.mp3");
    expect(audio.src).toContain("a.mp3");
    const playsBefore = fa.play.mock.calls.length;

    emit(audio, "ended");

    expect(pc.current?.path).toBe("/b.mp3");
    expect(audio.src).toContain("b.mp3");
    expect(fa.play.mock.calls.length).toBeGreaterThan(playsBefore);
  });

  it("starts a new queue that opens with the song already loaded and paused", () => {
    mount();
    act(() => pc.playQueue([A, B]));
    act(() => { audio.pause(); });
    fa.setTime(70);
    const playsBefore = fa.play.mock.calls.length;
    act(() => pc.playQueue([A, C]));
    expect(fa.play.mock.calls.length).toBe(playsBefore + 1);
    expect(audio.currentTime).toBe(0);
    // Already playing: the song carries on from where it is.
    fa.setTime(30);
    act(() => pc.playQueue([A, B]));
    expect(audio.currentTime).toBe(30);
  });

  it("retries play on canplay when the boundary play() is interrupted (loads but won't start)", async () => {
    // The "blinks buffering but doesn't start" bug: load()+play() synchronously
    // at the boundary rejects with AbortError on some engines; the track reaches
    // canplay but never plays. goToPos must retry play() on canplay.
    mount();
    act(() => pc.playQueue([A, B]));
    fa.failNextPlays(1);                       // the advance play() rejects once
    const playsBefore = fa.play.mock.calls.length;
    emit(audio, "ended");                      // advance → goToPos → play() rejects
    await act(async () => { await flush(); }); // let the rejection microtask arm the retry
    emit(audio, "canplay");                     // element is now playable
    await act(async () => { await flush(); });
    expect(fa.play.mock.calls.length).toBeGreaterThan(playsBefore + 1);   // retried
    expect(pc.current?.path).toBe("/b.mp3");
  });

  it("retries immediately (no canplay) when the element is already playable at rejection", async () => {
    // Race guard: if canplay already fired before the rejection microtask, the
    // retry must not depend on a future canplay — it checks readyState.
    mount();
    act(() => pc.playQueue([A, B]));
    fa.failNextPlays(1);
    fa.setReady(4);                            // HAVE_ENOUGH_DATA — canplay already passed
    const playsBefore = fa.play.mock.calls.length;
    emit(audio, "ended");
    await act(async () => { await flush(); }); // rejection microtask retries right away
    expect(fa.play.mock.calls.length).toBeGreaterThan(playsBefore + 1);
    expect(pc.current?.path).toBe("/b.mp3");
  });

  it("calls load() then play() on advance (mirrors the reliable rebuild path)", () => {
    // goToPos mirrors the load effect used by Rebuild — load() then play() — so
    // advance behaves identically to a rebuild, which plays reliably on Android
    // where the old synchronous/rate-first path stalled. The canplay retry (see
    // below) covers a play() that load() interrupted; the error path is bounded.
    mount();
    act(() => pc.playQueue([A, B]));
    const loadsBefore = fa.load.mock.calls.length;
    emit(audio, "ended");
    expect(fa.load.mock.calls.length).toBeGreaterThan(loadsBefore);   // load() on advance
    expect(fa.play).toHaveBeenCalled();
  });
});

describe("auto-advance — slow-net buffering", () => {
  it("still advances after an adaptive rebuffer hold engaged and resumed", () => {
    mount();
    act(() => pc.playQueue([A, B]));

    // A mid-track underrun (past the start grace) with 10s buffered ahead (> the
    // first hold step of 4s), so the hold engages (pauses) then immediately
    // resumes on its first poll.
    fa.setTime(30);
    fa.setBuffered(40);                       // buffered end 40s → 10s ahead of the 30s playhead
    emit(audio, "waiting");
    expect(fa.pause).toHaveBeenCalled();     // the hold paused to accumulate buffer
    expect(pc.buffering).toBe(false);        // ...and resumed once 4s was ahead

    // The track eventually reaches the end and fires `ended`.
    emit(audio, "ended");
    expect(pc.current?.path).toBe("/b.mp3");
  });

  it("does not treat a jump to another part of the song as an underrun", () => {
    mount();
    act(() => pc.playQueue([A, B]));
    fa.setTime(45); fa.setBuffered(46); fa.setSeeking(true);
    const pausesBefore = fa.pause.mock.calls.length;
    emit(audio, "waiting");
    expect(fa.pause.mock.calls.length).toBe(pausesBefore);
  });

  it("ends a hold the browser will never satisfy, once the buffer stops growing", () => {
    // Skipping around a FLAC left it paused for good: the browser stops filling a
    // paused element's buffer at its own limit, below what the hold was waiting for.
    vi.useFakeTimers();
    try {
      mount();
      act(() => pc.playQueue([A, B]));
      fa.setTime(45); fa.setBuffered(47);
      emit(audio, "waiting");
      expect(fa.pause).toHaveBeenCalled();
      const playsBefore = fa.play.mock.calls.length;

      fa.setReady(2);                           // can't play yet: keep holding
      act(() => { vi.advanceTimersByTime(6000); });
      expect(fa.play.mock.calls.length).toBe(playsBefore);

      fa.setReady(4); fa.setBuffered(48);       // still arriving: keep holding
      act(() => { vi.advanceTimersByTime(1200); });
      expect(fa.play.mock.calls.length).toBe(playsBefore);

      act(() => { vi.advanceTimersByTime(3000); });   // stopped at 3s of the 4 asked for
      expect(fa.play.mock.calls.length).toBe(playsBefore + 1);
      expect(pc.buffering).toBe(false);
    } finally { vi.useRealTimers(); }
  });

  it("does NOT pause-hold on the initial buffering of a freshly-advanced track", () => {
    // Regression: goToPos used to sit in `waiting` and the hold would pause a
    // still-loading element (playhead at 0), wedging every track advance. The
    // browser's own load handles the start; we must not pause it.
    mount();
    act(() => pc.playQueue([A, B]));
    emit(audio, "ended");                     // advance to B (playhead ~0)
    const pausesBefore = fa.pause.mock.calls.length;
    fa.setTime(0);
    fa.setBuffered(1);                        // barely anything buffered yet
    emit(audio, "waiting");                   // initial load, not an underrun
    expect(fa.pause.mock.calls.length).toBe(pausesBefore);   // never paused
  });

  it("advances even if a buffering flag is still set when the track ends", () => {
    // A `waiting` with the whole track buffered short-circuits the hold, leaving
    // `buffering` true with no resume event — the boundary must still advance.
    mount();
    act(() => pc.playQueue([A, B]));
    fa.setBuffered(180);                      // whole track present → hold no-ops
    emit(audio, "waiting");
    expect(pc.buffering).toBe(true);

    emit(audio, "ended");
    expect(pc.current?.path).toBe("/b.mp3");
    expect(pc.buffering).toBe(false);         // reset on the track change
  });
});

describe("auto-advance — tempo-locked runs stream over the network (blob preload disabled)", () => {
  it("advances under a tempo lock by streaming the next track, never a blob URL", async () => {
    // Regression: playing the boundary track from a preloaded blob: URL stalled
    // whenever a tempo lock was on (both iOS and Android), while streaming the
    // same file works everywhere. Preload is disabled, so advance must stream.
    mount();
    act(() => pc.playQueue([A, B, C]));
    act(() => pc.setTempoLock({ target: 150, octave: true, stretchLimitPct: 15 }));
    await act(async () => { await flush(); await flush(); });

    // No prefetch happens while preload is off.
    expect(URL.createObjectURL).not.toHaveBeenCalled();

    emit(audio, "ended");
    expect(pc.current?.path).toBe("/b.mp3");
    expect(audio.src.startsWith("blob:")).toBe(false);
    expect(audio.src).toContain("b.mp3");        // streamed from the network
  });
});

describe("auto-advance — backgrounded / phone-locked (the run use case)", () => {
  it("advances on ended while the page is hidden", () => {
    // The primary run case: phone locked, PWA backgrounded. The ended->next->
    // goToPos chain must not depend on the page being visible.
    mount();
    act(() => pc.playQueue([A, B]));
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    Object.defineProperty(document, "hidden", { configurable: true, value: true });

    emit(audio, "ended");
    expect(pc.current?.path).toBe("/b.mp3");
    expect(fa.play).toHaveBeenCalled();
  });

  it("advances after a stall pause under a tempo lock (streams, intent holds)", async () => {
    // A stall pauses the element (`playing` flips false) but intent stays true,
    // so the run keeps going. With preload disabled the boundary streams.
    mount();
    act(() => pc.playQueue([A, B, C]));
    act(() => pc.setTempoLock({ target: 150, octave: true, stretchLimitPct: 15 }));
    await act(async () => { await flush(); await flush(); });

    emit(audio, "pause");
    await act(async () => { await flush(); });

    emit(audio, "ended");
    expect(pc.current?.path).toBe("/b.mp3");
    expect(audio.src).toContain("b.mp3");
    expect(audio.src.startsWith("blob:")).toBe(false);
  });
});

describe("boundary error — transient failures recover instead of stopping the run", () => {
  it("does not surface a banner on a transient error; auto-retries load+play (foreground)", async () => {
    vi.useFakeTimers();
    try {
      mount();
      act(() => pc.playQueue([A, B]));
      const loadsBefore = fa.load.mock.calls.length;

      // A transient media error at the boundary while we still intend to play.
      fa.setError(MEDIA_ERR);
      emit(audio, "error");
      expect(pc.error).toBeNull();            // no scary "file missing" banner

      // The retry fires after the backoff and reloads the element.
      await act(async () => { await vi.advanceTimersByTimeAsync(700); });
      expect(fa.load.mock.calls.length).toBeGreaterThan(loadsBefore);

      // It recovers — `playing` clears the error and resets the retry budget.
      fa.setError(null);
      emit(audio, "playing");
      expect(pc.error).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("arms resume-on-show (no banner) when the error hits while backgrounded", () => {
    mount();
    act(() => pc.playQueue([A, B]));
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });

    fa.setError(MEDIA_ERR);
    emit(audio, "error");
    expect(pc.error).toBeNull();              // stays quiet while backgrounded

    // Foregrounding auto-resumes without a tap.
    fa.setError(null);
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    const playsBefore = fa.play.mock.calls.length;
    emit(document as unknown as HTMLElement, "visibilitychange");
    expect(fa.play.mock.calls.length).toBeGreaterThan(playsBefore);
  });

  it("surfaces a banner only after recovery is exhausted (genuinely broken file)", async () => {
    vi.useFakeTimers();
    try {
      mount();
      act(() => pc.playQueue([A, B]));
      fa.setError(MEDIA_ERR);   // stays broken across every reload attempt

      // Each reload re-fails, so re-emit `error` after each backoff window.
      for (let i = 0; i < ERROR_MAX_RETRIES + 1; i++) {
        emit(audio, "error");
        await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
      }
      // The HEAD probe (200) now classifies it as reachable-but-stalled, not a
      // false "missing/unsupported".
      expect(pc.error).toMatch(/Playback stalled/);
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not reload forever when a stream flaps play/error (bounded, no infinite 'connecting')", async () => {
    // Regression: onPlay used to reset the retry budget, so a stream that briefly
    // played then re-errored reloaded on every cycle — an endless "connecting"
    // blink. The budget must survive brief plays and cap per track.
    vi.useFakeTimers();
    try {
      mount();
      act(() => pc.playQueue([A, B]));
      const loadsBefore = fa.load.mock.calls.length;
      fa.setError(MEDIA_ERR);
      for (let i = 0; i < 6; i++) {
        emit(audio, "error");
        await act(async () => { await vi.advanceTimersByTimeAsync(2500); });   // scheduled reload fires
        emit(audio, "play");   // brief success between errors — must NOT refresh the budget
      }
      expect(fa.load.mock.calls.length - loadsBefore).toBeLessThanOrEqual(ERROR_MAX_RETRIES);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("auto-advance — repeat / end-of-queue semantics", () => {
  it("stops advancing at the end of the queue with repeat off", () => {
    mount();
    act(() => pc.playQueue([A, B]));
    emit(audio, "ended");                     // A -> B
    expect(pc.current?.path).toBe("/b.mp3");
    emit(audio, "ended");                     // B -> (end)
    expect(pc.current?.path).toBe("/b.mp3");  // stays on last track
  });

  it("wraps to the front with repeat all", () => {
    mount();
    act(() => pc.playQueue([A, B]));
    act(() => pc.cycleRepeat());              // off -> all
    emit(audio, "ended");                     // A -> B
    emit(audio, "ended");                     // B -> wrap to A
    expect(pc.current?.path).toBe("/a.mp3");
  });

  it("restarts the same track with repeat one", () => {
    mount();
    act(() => pc.playQueue([A, B]));
    act(() => { pc.cycleRepeat(); pc.cycleRepeat(); });   // off -> all -> one
    fa.setTime(120);
    emit(audio, "ended");
    expect(pc.current?.path).toBe("/a.mp3");   // same track
    expect(audio.currentTime).toBe(0);         // rewound
  });
});
