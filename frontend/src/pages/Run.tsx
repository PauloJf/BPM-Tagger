import { useEffect, useRef, useState } from "react";
import { deviceOr } from "../lib/devicePrefs";
import { Link } from "react-router-dom";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";
import { usePlayer, lockRate, type BufferInfo } from "../lib/player";
import { useMiniPlayer } from "../lib/miniPlayer";
import type { AudioQuality, RunPlaylistOption, RunQueueResponse, SettingsMap, TrackDetailResponse } from "../lib/types";
import { useTapTempo } from "../hooks/useTapTempo";
import { readyCount, useRunReadiness } from "../hooks/useRunReadiness";
import { GlowLayer, LyricsDrawer, QueueCard, TransportButtons, WaveformStrip } from "../components/PlayerShell";
import QueueSimilar from "../components/QueueSimilar";
import AddToPlaylistMenu from "../components/AddToPlaylistMenu";
import { fmtTime } from "../hooks/useAudioTime";
import { usePlaybackSurface } from "../hooks/usePlaybackSurface";
import { useTitle } from "../hooks/useTitle";
import { useIsMobile } from "../hooks/useIsMobile";
import PageHeader from "../components/PageHeader";
import type { ModeSwitchSlot } from "../components/ModeSwitch";
import { EqBars } from "../components/EqBars";
import PlayerCover from "../components/PlayerCover";
import PrepareOffline from "../components/PrepareOffline";
import { pinnedRunQueue } from "../lib/offline";
import { TARGET_KEY, SOURCE_KEY, clampTarget, parseRunPresets, runOctave, runStretchLimitPct } from "../lib/runSettings";
import { RatingStars, DislikeButton } from "../components/RatingStars";
import { PaceDial, PacePresets, PaceRuler, useTempoSpread } from "../components/Pace";
import { driftOf, Icon, Segmented, Strobe } from "../ui";

const MODE_KEY = "bpm.run.mode";

/** The octave candidate (×½ / ×1 / ×2) closest to the target. */
function fold(bpm: number, target: number, octave: boolean): number {
  const cands = octave ? [bpm, bpm / 2, bpm * 2] : [bpm];
  return cands.reduce((a, b) => (Math.abs(target / b - 1) < Math.abs(target / a - 1) ? b : a));
}

function foldLabel(bpm: number, folded: number): string {
  return folded > bpm * 1.5 ? "×2" : folded < bpm * 0.75 ? "×½" : "×1";
}

/** Beat-pulse period in ms. Locked → the cadence you actually hear (`shifted`,
 *  which equals the target unless the stretch was clamped to the limit);
 *  unlocked → the track's native BPM. Falls back to the target when unknown. */
export function pulsePeriodMs(lockOn: boolean, shifted: number | null, nativeBpm: number | null, target: number): number {
  const bpm = lockOn ? (shifted || target) : (nativeBpm || target);
  return Math.round(60000 / bpm);
}

/** Human-readable buffering diagnostics for the run status note. Turns the
 *  player's live BufferInfo into "Connecting… / Loading, 42%, 3.2s ahead,
 *  try 2" so a stall on a slow link is legible instead of a silent spinner. */
const BUFFER_PHASE_LABEL: Record<BufferInfo["phase"], string> = {
  idle: "Buffering", connecting: "Connecting", loading: "Loading",
  waiting: "Waiting for data", stalled: "Stalled", hold: "Rebuffering",
  playing: "Buffering",
};
export function bufferNote(info: BufferInfo | undefined, pctFallback: number): string {
  const phase = info?.phase ?? "idle";
  const pct = info?.pct ?? pctFallback ?? 0;
  const parts = [BUFFER_PHASE_LABEL[phase] ?? "Buffering"];
  if (pct > 0) parts.push(`${pct}%`);
  if (info && info.aheadSec > 0) parts.push(`${info.aheadSec.toFixed(1)}s ahead`);
  if (info && info.stalls > 0) parts.push(`try ${info.stalls}`);
  return parts.join(", ");
}

/** Compact one-line audio-quality summary, e.g. "FLAC, 16-bit/44.1 kHz" or
 *  "MP3, 320 kbps, 44.1 kHz". Returns null when nothing useful is known. */
function fmtQuality(q: AudioQuality | null | undefined): string | null {
  if (!q) return null;
  const parts: string[] = [];
  if (q.format) parts.push(q.format);
  const depthRate: string[] = [];
  if (q.bits_per_sample) depthRate.push(`${q.bits_per_sample}-bit`);
  if (q.sample_rate) depthRate.push(`${(q.sample_rate / 1000).toFixed(1)} kHz`);
  // Lossless copies are best described by depth/sample-rate; bitrate is huge
  // and uninformative. Lossy copies lead with the bitrate instead.
  if (!q.lossless && q.bitrate) parts.push(`${Math.round(q.bitrate / 1000)} kbps`);
  if (depthRate.length) parts.push(depthRate.join("/"));
  return parts.length ? parts.join(", ") : null;
}

/** Tap the beat to set + lock the *current track's* native BPM. Only usable at
 *  the track's true speed, so it's disabled while the tempo lock is stretching
 *  playback — you'd otherwise be tapping the shifted tempo, not the real one. */
function TapTempoControl({ locked, nativeBpm, onSave }: {
  locked: boolean;
  nativeBpm: number | null;
  onSave: (bpm: number) => Promise<void>;
}) {
  const tap = useTapTempo(!locked);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function save() {
    if (!tap.canApply) return;
    const bpm = parseFloat(tap.display);
    setSaving(true);
    setMsg(null);
    try {
      await onSave(bpm);
      setMsg({ ok: true, text: `Saved as ${bpm.toFixed(1)} BPM` });
      tap.reset();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Save failed" });
    } finally {
      setSaving(false);
    }
  }

  if (locked) {
    return (
      <div className="tap-card tap-card--empty">
        Songs are being stretched to your pace, so a tap would measure the wrong speed. Free the tempo first.
      </div>
    );
  }

  return (
    <div className="tap-card">
      <button type="button" className="tap-pad" onClick={tap.onTap} aria-label="Tap to the beat">
        {tap.taps > 0 && <span key={tap.taps} className="tap-ripple" />}
        <span className="tap-pad-figure" data-ready={tap.canApply || undefined}>{tap.taps > 0 || tap.canApply ? tap.display : "Tap"}</span>
        <span className="tap-pad-hint">
          {tap.taps > 0 ? `${tap.taps} ${tap.taps === 1 ? "tap" : "taps"}, keep going` : "along with the beat, or press Space"}
        </span>
      </button>
      <div className="tap-card-row">
        <button type="button" className="btn btn-ghost" onClick={tap.reset} disabled={tap.taps === 0 && !tap.canApply}>Reset</button>
        <button type="button" className="btn btn-primary" onClick={save} disabled={!tap.canApply || saving}>{saving ? "Saving…" : "Save BPM"}</button>
      </div>
      {/* Always there, so a message never moves the buttons. */}
      <p className="tap-card-note" data-tone={msg ? (msg.ok ? "ok" : "err") : undefined} role="status">
        {msg?.text ?? (nativeBpm != null ? `Saved now: ${Math.round(nativeBpm)} BPM. Stops counting after 3 seconds.` : "Stops counting after 3 seconds.")}
      </p>
    </div>
  );
}

export default function Run({ modeSwitch }: { modeSwitch?: ModeSwitchSlot } = {}) {
  useTitle("Run");
  // Run-only role: no tap-tempo (writes tags), no "similar" (reaches Deezer /
  // grab), no links out to pages the player can't open. The backend enforces
  // the same limits; this just keeps the UI honest.
  const { role, fullAccess, isGuest } = useAuth();
  const playerMode = role === "player";
  // How many tracks are runnable at each preset. The server refuses this to named
  // player accounts (their pages are a locked-down subset), so only ask when it
  // will answer; without it the buttons simply show no count.
  const readinessQ = useRunReadiness({ enabled: role === "admin" || isGuest });
  const player = usePlayer();
  const mini = useMiniPlayer();
  const { current, playing, audioRef } = player;
  const { time, dur, canvasRef, glow } = usePlaybackSurface(audioRef, {
    path: current?.path || "", waveform: !!current, glowPath: current?.path ?? null,
  });
  // Desktop gets a two-column layout: the player on the left, the run queue
  // living permanently in a full-height panel on the right (no Queue tab, no
  // hiding the cover). Below this width we keep the single-column phone layout.
  const desktop = !useIsMobile(900);

  const settingsQ = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.get<{ settings: SettingsMap }>("/api/settings"),
  });
  const cfg = settingsQ.data?.settings;
  const cfgReady = settingsQ.data != null || settingsQ.isError;
  // Presets accept both shapes: {name,bpm} dicts and the legacy number list.
  const presets = parseRunPresets(cfg);
  const octave = runOctave(cfg);
  const stretchLimitPct = runStretchLimitPct(cfg);
  const queueSize = cfg?.run_queue_size == null ? 20 : Number(cfg.run_queue_size);
  const preloadTracks = Number(deviceOr("run_preload_tracks", cfg?.run_preload_tracks == null ? 10 : Number(cfg.run_preload_tracks)));

  // ?bpm= (the Cadence page's "Open in Run" deep link) wins over the remembered
  // target for this arrival; the param is stripped straight afterwards so a
  // refresh — or a later slider move followed by one — isn't clobbered by it.
  const [target, setTargetState] = useState(() => {
    const deepLink = Number(new URLSearchParams(window.location.search).get("bpm"));
    if (deepLink >= 30 && deepLink <= 300) return clampTarget(deepLink);
    const saved = Number(localStorage.getItem(TARGET_KEY));
    return saved >= 30 && saved <= 300 ? saved : 155;
  });
  const [mode, setModeState] = useState<"presets" | "queue" | "tap">(() => {
    const m = localStorage.getItem(MODE_KEY);
    return m === "queue" || m === "tap" ? m : "presets";
  });
  // Initialize from the restored tempo lock, not a blind `true`: a run restored
  // from a previous session (queue persisted in the player) keeps whether its
  // lock was on, so the lock button + native→BPM readout match what's actually
  // playing. A fresh session (no restored queue) keeps the default-on intent.
  const [lockOn, setLockOn] = useState(
    () => player.orderedQueue.length === 0 || player.tempoLock != null);
  // Desktop only: the tap card is hidden behind a Cover/Tap toggle and, when
  // shown, swaps into the cover's slot (see nowPlayingDesktop). Mobile keeps its
  // own segmented Tap tab.
  const [desktopTapOpen, setDesktopTapOpen] = useState(false);
  const [lyricsOpen, setLyricsOpen] = useState(false);
  const [similarOpen, setSimilarOpen] = useState(false);
  const [queueInfo, setQueueInfo] = useState<RunQueueResponse | null>(null);
  const [building, setBuilding] = useState(false);
  const [buildErr, setBuildErr] = useState("");
  // The last Start fell back to a pinned Prepare-offline queue (server down).
  const [usedPinned, setUsedPinned] = useState(false);
  // Run source: the whole library (default) or a specific playlist ("pl:<id>").
  const [source, setSourceState] = useState<string>(() => localStorage.getItem(SOURCE_KEY) || "library");
  const setSource = (s: string) => { setSourceState(s); localStorage.setItem(SOURCE_KEY, s); };

  const runPlaylistsQ = useQuery({
    queryKey: ["run-playlists"],
    queryFn: () => api.get<{ playlists: RunPlaylistOption[] }>("/api/run/playlists"),
    staleTime: 30_000,
  });
  const runPlaylists = runPlaylistsQ.data?.playlists ?? [];
  const selectedPlaylistId = source.startsWith("pl:") ? Number(source.slice(3)) : null;
  const selectedPlaylist = runPlaylists.find((p) => p.id === selectedPlaylistId) ?? null;
  // "All my music": the pooled source — every playlist a scoped player may run,
  // unioned server-side. Offered only to scoped players with 2+ playlists (below).
  const pooled = source === "mine";
  // A stored selection that no longer exists (deleted playlist) falls back to library.
  useEffect(() => {
    if (selectedPlaylistId != null && runPlaylistsQ.data && !selectedPlaylist) setSource("library");
  }, [selectedPlaylistId, runPlaylistsQ.data, selectedPlaylist]);
  // A restricted (non-full-access) player can't run the whole library — it 403s.
  // If they're on "library" (or a now-missing playlist), snap to their first
  // playlist so the picker never offers a source the server will refuse. "mine"
  // (the pooled source) is a valid scoped source, so it's left alone.
  useEffect(() => {
    if (fullAccess || !runPlaylistsQ.data) return;
    const validSource = pooled || (selectedPlaylistId != null && !!selectedPlaylist);
    if (!validSource && runPlaylists.length > 0) setSource(`pl:${runPlaylists[0].id}`);
  }, [fullAccess, runPlaylistsQ.data, pooled, selectedPlaylistId, selectedPlaylist, runPlaylists]);
  // Disliked tracks are excluded server-side from future queue builds, so they
  // never appear in a fresh queueInfo — this only tracks what got disliked
  // *this session* on a track that's already sitting in the current queue.
  const [dislikedPaths, setDislikedPaths] = useState<Set<string>>(() => new Set());

  // Keep the playing row vertically centered in the queue card: instantly when
  // the panel appears (opening the mobile Queue tab, or the desktop column
  // mounting), smoothly as playback advances while it's visible. Rect-based
  // math (not offsetTop) so it's independent of which ancestor is positioned.
  const queueListRef = useRef<HTMLDivElement | null>(null);
  const playingRowRef = useRef<HTMLDivElement | null>(null);
  const queueWasVisible = useRef(false);
  useEffect(() => {
    const list = queueListRef.current;
    const row = playingRowRef.current;
    const justAppeared = !!list && !!row && !queueWasVisible.current;
    queueWasVisible.current = !!list && !!row;
    if (!list || !row) return;
    const delta = (row.getBoundingClientRect().top - list.getBoundingClientRect().top)
      - (list.clientHeight - row.offsetHeight) / 2;
    const top = list.scrollTop + delta;
    // Instant when the panel just appeared, and whenever the page isn't
    // visible: smooth scrolling animates on rAF, which is frozen while a
    // locked-screen / backgrounded PWA auto-advances tracks — the animation
    // would silently never run and the queue would stay parked off-center.
    if (justAppeared || document.hidden || typeof list.scrollTo !== "function") list.scrollTop = top;
    else list.scrollTo({ top, behavior: "smooth" });
  }, [mode, player.orderPos, player.orderedQueue.length]);

  // Keep the playing track fresh: fixing its BPM on the track page (or via
  // tap-tempo here) and coming back re-fetches this, and updateTrackBpm
  // re-stretches a live tempo lock. The full detail also feeds the desktop
  // track-info column (album, detector, confidence, length, plays).
  const qc = useQueryClient();
  const trackKey = ["track-bpm", current?.path || ""];
  const trackQ = useQuery({
    queryKey: trackKey,
    queryFn: () => api.get<TrackDetailResponse>(
      `/api/track?path=${encodeURIComponent(current!.path)}`),
    enabled: !!current,
    staleTime: 60_000,
    // Keep the previous track's detail on screen while the next one loads, so
    // the info column / play-count don't blank and jump on every track change
    // (matches the cover's hold-then-swap).
    placeholderData: keepPreviousData,
  });
  const detail = trackQ.data?.track;
  const quality = fmtQuality(trackQ.data?.quality);
  const freshBpm = detail?.bpm;
  useEffect(() => {
    if (current && freshBpm != null && freshBpm !== current.bpm) {
      player.updateTrackBpm(current.path, freshBpm);
    }
  }, [current, freshBpm, player]);

  // Save + lock a tapped BPM in one call, then reflect it locally: the queue
  // track re-stretches immediately and the cached detail updates so the
  // freshBpm effect above doesn't fight the change back to the old value.
  async function saveTappedBpm(bpm: number) {
    if (!current) throw new Error("No track playing");
    const path = current.path;
    const resp = await api.post<{ ok: boolean; error?: string }>(
      "/api/save_bpm", { file_path: path, bpm });
    if (!resp.ok) throw new Error(resp.error || "Save failed");
    player.updateTrackBpm(path, bpm);
    qc.setQueryData<TrackDetailResponse>(["track-bpm", path], (old) =>
      old ? { ...old, track: { ...old.track, bpm, locked: 1 } } : old);
  }

  const liveLock = { target, octave, stretchLimitPct };
  const running = !!player.tempoLock;

  // The run queue's current track. While a Similar preview clip ducks the queue,
  // `player.current` swaps to that ephemeral clip (whose artist is the previewed
  // track's, not the run track's) — but the queue position never moves, so this
  // stays pinned to the actual run track. Anchoring the Similar panel here keeps
  // it from reloading for the clip's artist mid-preview (which unmounted the row
  // whose Preview button was just pressed, losing its play/pause state).
  const queueTrack = player.orderedQueue[player.orderPos] ?? current;

  function setMode(m: "presets" | "queue" | "tap") {
    setModeState(m);
    localStorage.setItem(MODE_KEY, m);
  }

  // If the tempo lock switches on while the mobile Tap tab is selected, fall
  // back to Presets — Tap is disabled under the lock, so leaving it selected
  // would strand the view on a card that only tells you to release the lock.
  useEffect(() => {
    if ((running || playerMode) && mode === "tap") setMode("presets");
    // Same reasoning for the desktop Cover/Tap toggle: drop back to the cover.
    if ((running || playerMode) && desktopTapOpen) setDesktopTapOpen(false);
  }, [running, playerMode, mode, desktopTapOpen]);

  // Home's "Start run" arrives here with { start: true } in the link's state: build
  // the queue as soon as the settings it depends on (stretch limit, queue size)
  // are in, so the run is one press. A plain link or a reload never starts one.
  const [autoStart, setAutoStart] = useState(() => Boolean(window.history.state?.usr?.start));
  useEffect(() => {
    if (!autoStart || !cfgReady || !runPlaylistsQ.data) return;
    setAutoStart(false);
    void startRun();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoStart, cfgReady, runPlaylistsQ.data]);

  // Consume the ?bpm= deep link: persist it as the remembered target (the
  // initializer only seeded state) and drop the param from the URL.
  useEffect(() => {
    const url = new URL(window.location.href);
    if (!url.searchParams.has("bpm")) return;
    const n = Number(url.searchParams.get("bpm"));
    if (n >= 30 && n <= 300) localStorage.setItem(TARGET_KEY, String(clampTarget(n)));
    url.searchParams.delete("bpm");
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
  }, []);

  /** Change the target; a live tempo lock follows immediately (playbackRate is
   *  cheap to move), the queue itself only changes on the next Start. */
  function setTarget(v: number) {
    const t = clampTarget(v);
    setTargetState(t);
    localStorage.setItem(TARGET_KEY, String(t));
    if (running && lockOn) player.setTempoLock({ ...liveLock, target: t });
  }

  function toggleLock() {
    const on = !lockOn;
    setLockOn(on);
    player.setTempoLock(on && (running || queueInfo || current) ? liveLock : null);
  }

  // The &playlist=… scope suffix for queue builds — shared by startRun and the
  // per-preset Prepare-offline downloads so both draw from the same source.
  const scope = pooled ? "&playlist=mine" : selectedPlaylistId != null ? `&playlist=${selectedPlaylistId}` : "";

  /** Hand a freshly built (or pinned) queue to the player, locked and scoped.
   *  ⚠ ORDER IS LOAD-BEARING — do not reorder these three calls.
   *  playQueue() exits run mode (clears the tempo lock and the run source) so
   *  that hitting Play elsewhere can't hijack a run. Starting a run therefore
   *  has to clear-then-re-set: all three writes land in the same batch, so the
   *  last write per key wins and the run starts locked and scoped. Setting the
   *  lock/source *before* playQueue would have them wiped instead — the run
   *  would play native and the auto-refill would drift to the whole library.
   *  Guarded by a regression test in Run.test.tsx. */
  function launchQueue(resp: RunQueueResponse) {
    player.playQueue(
      resp.tracks.map((t) => ({ path: t.path, title: t.title, artist: t.artist, bpm: t.bpm,
        starred: t.starred, rating: t.rating, fromPlaylist: t.from_playlist, loudnessLufs: t.loudness_lufs })),
      0, { shuffle: false },
    );
    // Pin the run's source so the mid-run auto-refill stays scoped to it.
    player.setRunSource(pooled ? "mine" : selectedPlaylistId);
    player.setTempoLock(lockOn ? liveLock : null);
  }

  async function startRun() {
    setBuilding(true);
    setBuildErr("");
    setUsedPinned(false);
    try {
      const resp = await api.get<RunQueueResponse>(`/api/run/queue?bpm=${target}${scope}`);
      setQueueInfo(resp);
      if (!resp.tracks.length) {
        setBuildErr(selectedPlaylist
          ? `Nothing in “${selectedPlaylist.name}” can reach this pace. Pick another pace or source, or raise Max stretch in Settings.`
          : pooled
          ? "Nothing in your playlists can reach this pace. Pick another one."
          : "No songs can reach this pace. Pick another one, or raise Max stretch in Settings.");
        return;
      }
      launchQueue(resp);
    } catch (e) {
      // Server unreachable (offline, or a gateway with the app down behind it):
      // fall back to the queue a "Prepare offline" download pinned for this
      // exact target — its tracks are in the offline cache, so the run works
      // with no network at all. A real server *answer* (4xx — bad scope,
      // expired session) is surfaced instead: an old queue must not mask it.
      const unreachable = !(e instanceof ApiError) || e.status >= 502;
      const pinned = unreachable ? pinnedRunQueue<RunQueueResponse>(target) : null;
      if (pinned?.data?.tracks?.length) {
        setQueueInfo(pinned.data);
        launchQueue(pinned.data);
        setUsedPinned(true);
      } else {
        setBuildErr(e instanceof Error ? e.message : "Failed to build the queue");
      }
    } finally {
      setBuilding(false);
    }
  }

  function setRating(path: string, rating: number | null) {
    if (isGuest) return;
    // Optimistic, on the queued track itself so it works for auto-refilled
    // tracks too (they never lived in queueInfo). A failed write isn't worth
    // interrupting a run.
    player.setTrackRating(path, rating);
    api.post("/api/track/rating", { path, rating }).catch(() => {});
  }

  function toggleDislike(path: string, disliked: boolean) {
    if (isGuest) return;
    const next = !disliked;
    setDislikedPaths((s) => {
      const n = new Set(s);
      if (next) n.add(path); else n.delete(path);
      return n;
    });
    player.setTrackDisliked(path, next);
    api.post("/api/track/dislike", { path, disliked: next }).catch(() => {});
    // Disliking the track that's currently playing skips it right away —
    // no reason to keep listening to something you just ruled out.
    if (next && current?.path === path) player.next();
  }

  const staleQueue = queueInfo && Math.abs(queueInfo.target - target) > 0.5;
  // Source changed since the queue was built (queueInfo.playlist is the source
  // the current queue + its auto-refill are scoped to; null = whole library).
  // The change only takes effect on the next Rebuild, so prompt for it.
  const staleSource = !!queueInfo && (selectedPlaylistId ?? null) !== (queueInfo.playlist ?? null);

  const currentDisliked = !!current && dislikedPaths.has(current.path);

  // The "NATIVE 78 · 0.99× ×2 → 155 BPM" line for the playing track.
  const nativeBpm = current?.bpm ?? null;
  const folded = nativeBpm ? fold(nativeBpm, target, octave) : null;
  const rate = lockOn ? lockRate(nativeBpm, liveLock) : 1;
  const shifted = folded ? Math.round(folded * rate) : null;
  // Beat-pulse timing + the ×2 "double-time" treatment. Period tracks the cadence
  // you actually hear (`shifted`) — so a stretch-clamped track's pulse matches the
  // pill's number instead of blinking at an unreachable target. When locked and
  // the track folds ×2, its beat sits at half your cadence, so the pulse alternates
  // a strong on-beat ping with a smaller muted in-between one (see pulse-beat-2x).
  const beatMs = pulsePeriodMs(lockOn, shifted, nativeBpm, target);
  const pulseTwoStep = lockOn && folded != null && nativeBpm != null
    && foldLabel(nativeBpm, folded) === "×2";

  // How far what you hear is from the pace, for the strobe: nothing when the lock
  // holds, the song's own distance when it plays free or can't be stretched enough.
  const drift = current && folded ? driftOf(folded * rate, target) : 0;

  const spread = useTempoSpread(!playerMode);

  // Ambient tint from the cover art; crossfades between tracks via useCoverGlow
  // (see GlowLayer for why it is portaled to <body>).
  const glowLayer = <GlowLayer glow={glow} />;

  const titleArtist = current && (
    <div className="now-title">
      {playerMode ? (
        <span className="now-song">{current.title}</span>
      ) : (
        <Link className="now-song" to={`/track?path=${encodeURIComponent(current.path)}`} title="Open the track page to review or fix its BPM">
          {current.title}
        </Link>
      )}
      {current.artist && <span className="now-artist">{current.artist}</span>}
    </div>
  );

  // Run source: whole library or a specific playlist. Only rendered when at least
  // one playlist exists, so library-only users never see an empty dropdown.
  const sourcePicker = runPlaylists.length > 0 && (
    <div className="run-source">
      <label>
        <span>Songs from</span>
        <select value={source} onChange={(e) => setSource(e.target.value)} aria-label="Run source">
          {fullAccess && <option value="library">Whole library</option>}
          {/* Pooled source: only for a scoped player with more than one playlist
              (with a single playlist it would just duplicate that playlist). */}
          {!fullAccess && runPlaylists.length > 1 && <option value="mine">All my music</option>}
          {runPlaylists.map((p) => (
            <option key={p.id} value={`pl:${p.id}`}>{p.name} ({p.available})</option>
          ))}
        </select>
      </label>
      {selectedPlaylist && (
        <span className="run-source-note" data-warn={selectedPlaylist.available === 0 || undefined}>
          {selectedPlaylist.available === 0
            ? "None of its songs have a BPM yet"
            : `${selectedPlaylist.available} of ${selectedPlaylist.total} songs have a BPM`}
        </span>
      )}
      {pooled && <span className="run-source-note">All {runPlaylists.length} of your playlists</span>}
    </div>
  );

  // What is being done to the playing song, in words: its own tempo, whether it is
  // counted double or half, and how much it is sped up or slowed down.
  const capped = lockOn && shifted != null && Math.abs(shifted - target) > 1;
  const songLine = nativeBpm != null && folded != null && shifted != null ? (
    <p className="cockpit-song" data-warn={capped || undefined}>
      {/* Locked: pulses at the target cadence (what your feet follow). Unlocked:
          at the track's true BPM. Locked with a ×2 fold: a strong ping on the beat
          and a small one on the step between, over two steps (pulse-beat-2x). */}
      <span
        className="beat-dot" data-testid="beat-pulse"
        data-pulse={!playing ? "off" : pulseTwoStep ? "2x" : "1x"}
        style={{ "--beat": `${beatMs}ms` } as React.CSSProperties}
      />
      {lockOn ? (
        <>
          {Math.round(nativeBpm)} BPM song{foldLabel(nativeBpm, folded) === "×2" ? " counted double" : foldLabel(nativeBpm, folded) === "×½" ? " counted half" : ""}
          {capped
            ? `, only reaches ${shifted}`
            : Math.abs(rate - 1) < 0.005 ? ", already on pace" : `, played ${Math.abs((rate - 1) * 100).toFixed(rate < 0.95 || rate > 1.05 ? 0 : 1)}% ${rate > 1 ? "faster" : "slower"}`}
        </>
      ) : <>{Math.round(nativeBpm)} BPM song at its own speed</>}
    </p>
  ) : null;

  const readyHere = readinessQ.data && !pooled ? readyCount(readinessQ.data, target, selectedPlaylistId) : null;
  const needsBuild = !running || !!staleQueue || staleSource;
  const buildLabel = building ? "Building" : queueInfo || running ? "Rebuild queue" : "Start run";

  // The page's one big idea: a pace you set by hand, and whether the music is on it.
  const cockpit = (
    <section className="cockpit" aria-label="Pace" data-locked={lockOn || undefined} data-playing={playing || undefined}>
      <PaceDial target={target} onChange={setTarget} />
      {songLine ?? <p className="cockpit-song">steps per minute</p>}
      <Strobe drift={drift} playing={playing && !!current} locked={lockOn} beatMs={beatMs} rows={desktop || !current ? 3 : 2} />
      <PaceRuler target={target} onChange={setTarget} dist={spread} presets={presets} octave={octave} stretchPct={stretchLimitPct} ready={readyHere} />
      <div className="cockpit-actions">
        <button
          type="button" className="lock-btn" onClick={toggleLock} aria-pressed={lockOn}
          aria-label={lockOn ? "BPM locked" : "BPM unlocked"}
          title={lockOn
            ? `Every song is stretched onto ${target} BPM. The pitch stays the same, and nothing is stretched more than ${stretchLimitPct}%.`
            : "Songs play at their own speed. Lock to match them to your pace."}
        >
          <Icon key={lockOn ? "on" : "off"} name={lockOn ? "lock" : "unlock"} className="icon-swap" />
          {lockOn ? "Tempo locked" : "Tempo free"}
        </button>
        <button
          type="button" className={"btn btn-lg " + (needsBuild ? "btn-primary" : "btn-ghost")}
          disabled={building} onClick={startRun} aria-label={buildLabel}
          title={queueInfo || running ? "Pick a fresh set of songs for this pace" : "Pick songs for this pace and start playing"}
        >
          {building ? <Icon name="spinner" className="spin" /> : <Icon name={queueInfo || running ? "rebuild" : "play"} />}
          {building ? "Building…" : queueInfo || running ? "Rebuild" : "Start run"}
        </button>
      </div>
    </section>
  );

  // Counts are for the source the run will draw from. The pooled "all my music"
  // source is a scoped-player thing the readiness numbers don't cover: no count.
  const presetsRow = (
    <PacePresets presets={presets} target={target} onPick={setTarget}
                 ready={(bpm) => (pooled ? null : readyCount(readinessQ.data, bpm, selectedPlaylistId))} />
  );

  // Per-preset offline downloads, directly under the presets they belong to.
  // Renders nothing when the Cache API is unavailable (plain-http origins).
  const prepareOffline = <PrepareOffline presets={presets} scope={scope} count={preloadTracks} />;

  // One status note at a time, highest priority first: the connection/stream
  // state of the playing track (offline > hard error > buffering; with the
  // global player bar hidden on this page they'd otherwise be invisible, and a
  // runner would blame the app for what is really the network), then build /
  // queue notices. Single-slot on purpose: stacked banners used to grow the
  // tightly height-budgeted mobile column and shove the transport off-screen.
  const statusNote: { tone: "warn" | "err" | "info"; body: React.ReactNode } | null =
    !player.online
      ? { tone: "warn", body: <><span className="conn-dot conn-dot--off" /> Offline, waiting for a connection…</> }
      : player.error
      ? { tone: "err", body: player.error }
      : player.buffering
      ? { tone: "warn", body: <><Icon name="spinner" size={13} className="spin" />{bufferNote(player.bufferInfo, player.bufferedPct)}</> }
      : buildErr
      ? { tone: "err", body: buildErr }
      : usedPinned
      ? { tone: "info", body: "Can't reach the server, so this is the queue you prepared for offline." }
      : staleQueue
      ? { tone: "warn", body: `These songs were picked for ${queueInfo!.target} BPM. They stretch to follow ${target}; Rebuild picks better ones.` }
      : staleSource
      ? { tone: "warn", body: `Source changed to ${selectedPlaylist ? `“${selectedPlaylist.name}”` : "your whole library"}. Rebuild to use it.` }
      : queueInfo?.topped_up && selectedPlaylist
      ? { tone: "info", body: `“${selectedPlaylist.name}” has too few songs at this pace, so your library fills in the rest.` }
      : null;
  const statusPill = statusNote && <div className="status-note" role="status" data-tone={statusNote.tone}>{statusNote.body}</div>;
  // Pre-run (no transport on screen yet) the note flows inline: build errors like
  // "No tracks can reach this BPM" must still show. Once a track is playing it
  // floats above the waveform instead, so it never reflows the layout.
  const statusInline = !current && statusPill && <div className="status-inline">{statusPill}</div>;

  // Desktop only: facts about the playing song.
  const trackDetails = detail && (
    <dl className="facts">
      {detail.album && <><dt>Album</dt><dd>{detail.album}{detail.year ? ` (${detail.year})` : ""}</dd></>}
      <dt>Own BPM</dt><dd>{detail.bpm != null ? `${detail.bpm.toFixed(1)}${detail.locked ? ", checked by you" : ""}` : "Unknown"}</dd>
      {detail.detector && !detail.locked && (
        <><dt>Detected by</dt><dd>{detail.detector}{detail.bpm_confidence != null ? `, ${Math.round(detail.bpm_confidence * 100)}% sure` : ""}</dd></>
      )}
      {detail.duration_ms ? <><dt>Length</dt><dd>{fmtTime(detail.duration_ms / 1000)}</dd></> : null}
      {quality && <><dt>Quality</dt><dd>{quality}</dd></>}
      {detail.play_count != null && detail.play_count > 0 && <><dt>Played</dt><dd>{detail.play_count} {detail.play_count === 1 ? "time" : "times"}</dd></>}
    </dl>
  );

  const transport = current && (
    <div className="run-transport">
      {/* Notices sit in a zero-height strip pinned just above the waveform: always
          the same spot, right where a runner's eyes are, and out of the layout. */}
      <div className="status-float">{statusPill}</div>
      <WaveformStrip canvasRef={canvasRef} time={time} dur={dur} />
      <div className="transport">
        <div className="transport-side">
          {!isGuest && (
            <DislikeButton on={currentDisliked} onToggle={() => current && toggleDislike(current.path, currentDisliked)} size={20} />
          )}
        </div>
        <TransportButtons
          playing={playing} onPrev={player.prev} onToggle={player.toggle} onNext={player.next}
          sideSize={54} playSize={desktop ? 72 : 68} iconSize={28}
        />
        <div className="transport-side">
          {!playerMode && (
            <button type="button" className={"icon-btn" + (lyricsOpen ? " active" : "")} onClick={() => setLyricsOpen((o) => !o)}
                    aria-label="Show lyrics" aria-expanded={lyricsOpen} title="Lyrics">
              <Icon name="lyrics" size={20} />
            </button>
          )}
        </div>
      </div>
    </div>
  );

  // The run page has no player bar to hang the drawer off.
  const lyricsDrawer = lyricsOpen && current && (
    <LyricsDrawer path={current.path} audioRef={audioRef} onClose={() => setLyricsOpen(false)} />
  );

  // The run queue panel. `fill` makes it stretch to its container's full height
  // (the desktop side column); otherwise it sizes to its content but shrinks
  // to whatever the fixed-height mobile column has left (the Queue tab).
  const renderQueuePanel = (fill: boolean) => (
    <QueueCard
      column={fill}
      bottomGap={12}
      listRef={queueListRef}
      listTestId="queue-list"
      header={
        <div className="queue-head">
          <h2>Queue <span className="count">{player.orderedQueue.length}</span></h2>
          <span className="queue-head-actions">
            {!playerMode && queueTrack?.artist && (
              <button type="button" className={"btn btn-bare btn-sm" + (similarOpen ? " active" : "")} onClick={() => setSimilarOpen((o) => !o)}
                      aria-expanded={similarOpen} title={`Songs like ${queueTrack.artist}'s that fit this pace`}>
                Similar
              </button>
            )}
            {/* Save the queue you're actually running as a local playlist.
                Admin-only, like the rest of playlist management. */}
            {role === "admin" && !playerMode && player.orderedQueue.length > 0 && (
              <AddToPlaylistMenu
                paths={player.orderedQueue.map((t) => t.path)}
                heading="Save queue to…" label="Save" title="Save this run queue as a playlist"
                className="btn btn-bare btn-sm" iconSize={13}
              />
            )}
            {!playerMode && <Link to="/settings#sec-run" className="btn btn-bare btn-sm" title="Paces, stretch limit and queue size">Settings</Link>}
          </span>
          {queueInfo && (
            <span className="queue-head-note">
              Picked for {queueInfo.target} BPM, stretched up to {queueInfo.stretch_limit_pct.toFixed(1)}%
              {player.orderedQueue.length < queueSize ? `. Only ${player.orderedQueue.length} of ${queueSize} songs fit` : ""}
            </span>
          )}
        </div>
      }
      between={
        <>
          {/* Run-source picker, phones only (desktop keeps it with the paces).
              Reachable mid-run here without covering the artwork. */}
          {!fill && sourcePicker && <div data-testid="queue-source" className="queue-between">{sourcePicker}</div>}
          {similarOpen && queueTrack?.artist && (
            <div className="queue-similar">
              <QueueSimilar artist={queueTrack.artist} path={queueTrack.path} onClose={() => setSimilarOpen(false)} />
            </div>
          )}
        </>
      }
    >
      {player.orderedQueue.length === 0 && (
        <p className="queue-empty">Set a pace and press Start run. The songs picked for it show up here.</p>
      )}
      {player.orderedQueue.map((t, i) => {
        const rating = t.rating ?? null;
        const disliked = dislikedPaths.has(t.path) || !!t.disliked;
        const tFolded = t.bpm ? fold(t.bpm, target, octave) : null;
        const tRate = t.bpm && lockOn ? lockRate(t.bpm, liveLock) : 1;
        // Out of reach: the stretch limit keeps this track from the target. A
        // freshly built queue can't contain one, but the pace or the limit can
        // move afterwards without a rebuild. The clamp keeps playback sane; this
        // marks it.
        const idealRate = tFolded ? target / tFolded : 1;
        const outOfReach = lockOn && tFolded != null && Math.abs(idealRate - tRate) > 0.001;
        const isCurrentRow = i === player.orderPos;
        // In a single-playlist run, tracks added from the library to fill the queue
        // are dimmed so they read as secondary to the playlist's own. A pooled or
        // whole-library run has no such distinction, and the playing row never dims.
        const fromLibrary = player.runSource != null && player.runSource !== "mine" && t.fromPlaylist === false;
        const heard = tFolded != null ? Math.round(tFolded * tRate) : null;
        return (
          <div key={`${t.path}-${i}`} ref={isCurrentRow ? playingRowRef : undefined}
               className={"queue-row" + (isCurrentRow ? " current" : "")} style={{ opacity: fromLibrary && !isCurrentRow ? 0.5 : 1 }}>
            <button type="button" className="queue-row-main" onClick={() => player.jumpTo(i)}
                    title={fromLibrary ? `Play ${t.title} (added from your library)` : `Play ${t.title}`}>
              <span className="queue-row-title">
                {isCurrentRow && (
                  <EqBars playing={playing} size={12} color="var(--accent)" style={{ marginRight: 6 }}
                          beatMs={lockOn && heard ? Math.round(60000 / heard) : t.bpm ? Math.round(60000 / t.bpm) : undefined} />
                )}
                {t.title}
              </span>
              {t.artist && <span className="queue-row-artist">{t.artist}</span>}
            </button>
            {t.bpm != null && heard != null && (
              <span className="queue-row-tempo" data-warn={outOfReach || undefined}
                    title={outOfReach
                      ? `Tops out at ${heard} BPM, not ${target}: it was picked for a different pace. Rebuild for better matches.`
                      : `A ${Math.round(t.bpm)} BPM song${foldLabel(t.bpm, tFolded!) === "×1" ? "" : ` counted ${foldLabel(t.bpm, tFolded!)}`}, heard at ${heard}`}>
                {outOfReach && <span aria-label="Stretch cap reached"><Icon name="warn" size={13} /></span>}
                <b>{heard}</b>
                {heard !== Math.round(t.bpm) && <span>from {Math.round(t.bpm)}</span>}
              </span>
            )}
            {!isGuest && (
              <span className="queue-row-rate">
                <RatingStars value={rating} onChange={(v) => setRating(t.path, v)} compact size={14} label={t.title} />
                <DislikeButton on={disliked} onToggle={() => toggleDislike(t.path, disliked)} size={14} />
              </span>
            )}
          </div>
        );
      })}
    </QueueCard>
  );

  const tapControl = current ? (
    <TapTempoControl locked={!!player.tempoLock} nativeBpm={detail?.bpm ?? current.bpm ?? null} onSave={saveTappedBpm} />
  ) : (
    <p className="tap-card tap-card--empty">Play a song to tap its BPM.</p>
  );

  if (desktop) {
    // The song on the left, the pace on the right, the transport under both, and
    // the queue in its own full-height column.
    const mark = (
      <span className="cover-hint" data-on={mini.isOpen || undefined}>
        <Icon name="popout" size={20} />{mini.isOpen ? "Floating player open" : "Float this player"}
      </span>
    );
    const cover = current && (mini.supported ? (
      // The cover doubles as the switch for the floating window (Chromium only).
      <PlayerCover
        path={current.path} coverSize="100%" onClick={mini.toggle} ariaPressed={mini.isOpen}
        ariaLabel={mini.isOpen ? "Close the floating mini player" : "Open the floating mini player"}
        title={mini.isOpen ? "Close the floating player" : "Keep a small player on top of your other windows"}
      >{mark}</PlayerCover>
    ) : <PlayerCover path={current.path} coverSize="100%" />);
    return (
      <div className="run-desktop">
        {glowLayer}
        <PageHeader title="Run" tabs={modeSwitch?.(false)} />
        <div className="run-desktop-body">
          <div className="run-player-col">
            <div className="run-cockpit" data-idle={!current || undefined}>
              {current && (
                <div className="now">
                  {desktopTapOpen && !playerMode ? tapControl : <div className="now-cover">{cover}</div>}
                  {titleArtist}
                  {!desktopTapOpen && trackDetails}
                  {!playerMode && (
                    <button
                      type="button" className="btn btn-ghost btn-sm" onClick={() => setDesktopTapOpen((o) => !o)}
                      disabled={running} aria-expanded={desktopTapOpen}
                      title={running ? "Free the tempo first: tapping needs the song at its own speed" : undefined}
                    >
                      <Icon name={desktopTapOpen ? "back" : "tap"} size={15} />{desktopTapOpen ? "Back to the cover" : "Tap the right BPM"}
                    </button>
                  )}
                </div>
              )}
              <div className="run-pace">
                {cockpit}
                {presetsRow}
                {sourcePicker}
                {prepareOffline}
                {statusInline}
              </div>
            </div>
            {transport}
          </div>
          <aside className="run-queue-col">{renderQueuePanel(true)}</aside>
        </div>
        {lyricsDrawer}
      </div>
    );
  }

  // Phones: one screen that never scrolls (run-mobile-fill). The transport pins to
  // the bottom and the rest adapts to the height that is really left (container
  // queries in player.css). The lyrics drawer sits outside: the fill is a size
  // container, which would otherwise become what its position: fixed hangs from.
  const view = mode === "queue" || (mode === "tap" && !playerMode) ? mode : "presets";
  return (
    <>
    <div className={"run-mobile-fill" + (view === "queue" ? " run-queue-open" : "") + (current ? "" : " run-idle")}>
      {glowLayer}
      <h1 className="sr-only">Run</h1>
      <div className="run-mobile-body">
        {modeSwitch?.(true)}
        {view !== "queue" && current && (
          <div className="run-now">
            <div className="run-cover-slot" data-testid="cover-slot"><PlayerCover path={current.path} fillHeight /></div>
            {titleArtist}
          </div>
        )}
        {view === "queue" ? renderQueuePanel(false) : view === "tap" ? tapControl : (
          <>
            {cockpit}
            {presetsRow}
            {/* Only before a song plays: choosing the source and preparing offline
                are things you do before leaving, and mid-run every extra row eats
                the cover. Mid-run the source is in the Queue view. */}
            {!current && sourcePicker}
            {!current && prepareOffline}
          </>
        )}
        {statusInline}
        <Segmented
          label="Show" fill value={view} onChange={setMode}
          options={[
            { value: "presets", label: "Pace" },
            // Tapping needs the song at its own speed.
            ...(playerMode ? [] : [{ value: "tap", label: "Tap BPM", disabled: running, hint: running ? "Free the tempo first: tapping needs the song at its own speed" : undefined } as const]),
            { value: "queue", label: `Queue (${player.orderedQueue.length})` },
          ]}
        />
      </div>
      {transport}
    </div>
    {lyricsDrawer}
    </>
  );
}
