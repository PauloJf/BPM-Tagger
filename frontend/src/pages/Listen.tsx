import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { usePlayer, type ListenSource, type PlayerTrack } from "../lib/player";
import { cacheStats, fmtBytes, offlineSupported } from "../lib/offline";
import type { ListenQueueResponse, RunPlaylistOption, TrackDetailResponse } from "../lib/types";
import { usePlaybackSurface } from "../hooks/usePlaybackSurface";
import { useTitle } from "../hooks/useTitle";
import { useIsMobile } from "../hooks/useIsMobile";
import { ArtistLinks } from "../components/ArtistLinks";
import { GlowLayer, LyricsDrawer, QueueCard, TransportButtons, WaveformStrip } from "../components/PlayerShell";
import { BpmDisplay } from "../components/BpmDisplay";
import PlayerCover from "../components/PlayerCover";
import QueueList from "../components/QueueList";
import PageHeader from "../components/PageHeader";
import type { ModeSwitchSlot } from "../components/ModeSwitch";
import { RatingStars, DislikeButton } from "../components/RatingStars";
import { Icon, Segmented } from "../ui";

const SOURCE_KEY = "bpm.listen.source";   // "library" | "mine" | "pl:<id>"

/**
 * Listen — the regular (non-cadence) player. A thin view over the shared player
 * engine: pick a source (the whole library, a playlist, or a scoped player's
 * pooled "All my music"), play it in order or shuffled, and optionally keep it
 * going with radio mode (auto-refill from the same source). Serves two
 * audiences with the same page: admin/guest get a proper now-playing screen for
 * whatever queue they built anywhere in the app; the kiosk (player role) gets
 * its first way to play music without a tempo lock — gated by the admin's
 * player_listen_mode setting (see App.tsx's PlayerLayout).
 *
 * Same shell as Run: on desktop the player on the left and the queue in a full
 * height column on the right, on a phone one screen that never scrolls, with a
 * Playing / Queue switch. The source picker rides in the queue, so switching
 * never covers the artwork; before anything plays it stands on its own.
 */
export default function Listen({ modeSwitch }: { modeSwitch?: ModeSwitchSlot } = {}) {
  useTitle("Listen");
  const { role, fullAccess, listenMode, isGuest } = useAuth();
  const playerMode = role === "player";
  const player = usePlayer();
  const { current, playing, audioRef, radio, setRadio, radioMode, setRadioMode, listenSource, tempoLock } = player;
  // Similar radio needs no Listen source: it seeds from whatever is playing.
  const radioReady = radioMode === "similar" || listenSource != null;
  // Offline chips are per-cadence downloads, so they live in Run. Here, one quiet
  // line, only when the look-ahead or a Run download has actually cached something.
  // Re-read as tracks change: the look-ahead fills the cache while you listen.
  const offline = useMemo(() => (offlineSupported() ? cacheStats() : { tracks: 0, bytes: 0 }), [current?.path]);
  const isPreview = !!current?.ephemeral;
  // While a preview clip ducks the queue, `current` is the clip, but the queue's
  // own position never moves: that track is what you will be back on. The cover
  // stays on it (so the page keeps its shape and the player's state stays visible)
  // and the title block says what is previewing and offers the way back.
  const queueTrack = isPreview ? player.orderedQueue[player.orderPos] ?? null : null;
  const { time, dur, canvasRef, glow } = usePlaybackSurface(audioRef, {
    path: current?.path || "", waveform: !!current && !isPreview, glowPath: current && !isPreview ? current.path : null,
  });
  const mobile = useIsMobile(900);
  const [view, setView] = useState<"playing" | "queue">("playing");
  const [lyricsOpen, setLyricsOpen] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startErr, setStartErr] = useState("");
  const [dislikedPaths, setDislikedPaths] = useState<Set<string>>(() => new Set());
  const [ratings, setRatings] = useState<Record<string, number | null>>({});

  // Playlist sources — the same session-scoped list the Run page draws from
  // (admin/guest: every playlist; a named player: its associated ones).
  const playlistsQ = useQuery({
    queryKey: ["run-playlists"],
    queryFn: () => api.get<{ playlists: RunPlaylistOption[] }>("/api/run/playlists"),
    staleTime: 30_000,
  });
  const playlists = playlistsQ.data?.playlists ?? [];
  const [source, setSourceState] = useState<string>(() => localStorage.getItem(SOURCE_KEY) || "");
  const setSource = (s: string) => { setSourceState(s); localStorage.setItem(SOURCE_KEY, s); };
  const library = source === "library";
  const pooled = source === "mine";
  const selectedPlaylistId = source.startsWith("pl:") ? Number(source.slice(3)) : null;
  const selectedPlaylist = playlists.find((p) => p.id === selectedPlaylistId) ?? null;
  // No remembered source (or a stale one): full-access sessions default to the
  // whole library; a scoped player to its pooled source (several playlists) or
  // its only playlist. Mirrors the Run picker's access rules.
  useEffect(() => {
    if (!playlistsQ.data) return;
    const valid = library ? fullAccess
      : pooled ? !fullAccess && playlists.length > 1
      : !!selectedPlaylist;
    if (valid) return;
    if (fullAccess) setSource("library");
    else if (playlists.length > 1) setSource("mine");
    else if (playlists.length > 0) setSource(`pl:${playlists[0].id}`);
  }, [playlistsQ.data, library, pooled, selectedPlaylist, fullAccess, playlists]);

  // Current track detail (fresh BPM + star state) — same cache key the other
  // players use, so a fix made on the track page is reflected here immediately.
  const trackQ = useQuery({
    queryKey: ["track-bpm", current?.path || ""],
    queryFn: () => api.get<TrackDetailResponse>(`/api/track?path=${encodeURIComponent(current!.path)}`),
    enabled: !!current && !isPreview,
    staleTime: 60_000,
  });
  const detail = trackQ.data?.track;
  const bpm = current?.bpm ?? detail?.bpm ?? null;
  const currentRating = current ? (ratings[current.path] ?? current.rating ?? detail?.rating ?? null) : null;
  const currentDisliked = !!current && (dislikedPaths.has(current.path) || !!detail?.disliked);

  async function startPlayback(shuffle: boolean) {
    if (!source) return;
    setStarting(true);
    setStartErr("");
    try {
      const src = library ? "library" : pooled ? "mine" : String(selectedPlaylistId);
      // Explicit shuffle of a playlist/library/mine source is weighted
      // server-side (D12) — dislikes already excluded — so no client shuffle.
      const resp = await api.get<ListenQueueResponse>(
        `/api/listen/queue?playlist=${src}${shuffle ? "&order=weighted" : ""}`);
      if (!resp.tracks.length) {
        setStartErr(selectedPlaylist
          ? `No playable tracks in “${selectedPlaylist.name}”. None of its entries matched a file in your library.`
          : library
          ? "No playable tracks in your library yet."
          : "No playable tracks in your playlists yet.");
        return;
      }
      const tracks: PlayerTrack[] = resp.tracks.map((t) => ({
        path: t.path, title: t.title, artist: t.artist, bpm: t.bpm,
        starred: t.starred, rating: t.rating, disliked: t.disliked, loudnessLufs: t.loudness_lufs,
      }));
      const scope: ListenSource = library ? "library" : pooled ? "mine" : selectedPlaylistId;
      // ⚠ ORDER IS LOAD-BEARING (mirrors Run's startRun): playQueue() clears the
      // tempo lock and both source scopes so a new queue never inherits a stale
      // run/radio refill — so the Listen source must be re-set *after* it.
      // No anchor: a shuffle here must draw from the whole list, not pin row 0
      // (the server already returned it in weighted/whole order).
      player.playQueue(tracks, undefined, { shuffle: false });
      player.setListenSource(scope);
      setView("playing");
    } catch (e) {
      setStartErr(e instanceof Error ? e.message : "Failed to load the source");
    } finally {
      setStarting(false);
    }
  }

  function setRating(rating: number | null) {
    if (!current || isGuest) return;
    setRatings((r) => ({ ...r, [current.path]: rating }));
    player.setTrackRating(current.path, rating);
    api.post("/api/track/rating", { path: current.path, rating }).catch(() => {
      setRatings((r) => ({ ...r, [current.path]: currentRating }));
      player.setTrackRating(current.path, currentRating);
    });
  }

  function toggleDislike() {
    if (!current || isGuest) return;
    const next = !currentDisliked;
    setDislikedPaths((s) => {
      const n = new Set(s);
      if (next) n.add(current.path); else n.delete(current.path);
      return n;
    });
    player.setTrackDisliked(current.path, next);
    api.post("/api/track/dislike", { path: current.path, disliked: next }).catch(() => {});
    if (next) player.next();
  }

  const glowLayer = <GlowLayer glow={glow} />;

  // One status note at a time, highest priority first (matches Run's ordering).
  const statusNote: { tone: "warn" | "err"; body: React.ReactNode } | null =
    !player.online
      ? { tone: "warn", body: <><span className="conn-dot conn-dot--off" /> Offline, waiting for a connection…</> }
      : player.error
      ? { tone: "err", body: player.error }
      : player.buffering
      ? { tone: "warn", body: <><Icon name="spinner" size={13} className="spin" />Buffering{player.bufferedPct > 0 ? `, ${player.bufferedPct}%` : "…"}</> }
      : startErr
      ? { tone: "err", body: startErr }
      : null;
  const statusPill = statusNote && <div className="status-note" role="status" data-tone={statusNote.tone}>{statusNote.body}</div>;

  // Source picker + Play/Shuffle. "Whole library" for full-access sessions only
  // (admin + the shared Guest); "All my music" pools a scoped player's
  // playlists once it has two or more: the same access rules as Run's picker.
  const hasSources = fullAccess || playlists.length > 0;
  const sourcePicker = hasSources && (
    <div className="run-source run-source--play">
      <label>
        <span>Songs from</span>
        <select value={source} onChange={(e) => setSource(e.target.value)} aria-label="Source to play">
          {fullAccess && <option value="library">Whole library</option>}
          {!fullAccess && playlists.length > 1 && <option value="mine">All my music</option>}
          {playlists.map((p) => (
            <option key={p.id} value={`pl:${p.id}`}>{p.name} ({p.total})</option>
          ))}
        </select>
      </label>
      <div className="run-source-actions">
        <button type="button" className="btn btn-primary" disabled={starting || !source} onClick={() => startPlayback(false)}>
          <Icon name="play" size={15} /><span>{starting ? "Loading…" : "Play"}</span>
        </button>
        <button type="button" className="btn btn-ghost" disabled={starting || !source}
                onClick={() => startPlayback(true)} title="Play this source in random order">
          <Icon name="shuffle" size={15} /><span>Shuffle</span>
        </button>
      </div>
    </div>
  );

  // A lock left on from Run keeps stretching songs here, so say so.
  const tempoLockChip = tempoLock && (
    playerMode && listenMode === "only" ? (
      <span className="lock-note"><Icon name="lock" size={13} />Tempo locked to {tempoLock.target} BPM</span>
    ) : (
      <Link to="/run" className="lock-note" title="Songs are being stretched to this pace. Free the tempo on Run.">
        <Icon name="lock" size={13} />Tempo locked to {tempoLock.target} BPM
      </Link>
    )
  );

  const titleBlock = current && (
    <div className="now-title">
      {playerMode || isPreview ? (
        <span className="now-song">{current.title}</span>
      ) : (
        <Link className="now-song" to={`/track?path=${encodeURIComponent(current.path)}`} title="Open the track page">
          {current.title}
        </Link>
      )}
      {current.artist && (
        playerMode || isPreview ? <span className="now-artist">{current.artist}</span> : (
          <span className="now-artist">
            <ArtistLinks artist={current.artist} linkStyle={{ color: "inherit", textDecoration: "none" }} title={`View ${current.artist}`} />
          </span>
        )
      )}
      {(bpm != null || tempoLockChip) && (
        <span className="now-tempo">
          {bpm != null && (
            <span title={`${Math.round(bpm)} BPM. The dot follows the beat.`}>
              <BpmDisplay bpm={bpm} sizePx={20} dotPx={8} pulsing={playing && !tempoLock} beatMs={Math.round(60000 / bpm)} />
            </span>
          )}
          {tempoLockChip}
        </span>
      )}
      {isPreview && (
        <span data-testid="preview-note" className="now-tempo">
          <span className="chip chip--accent">Preview</span>
          {queueTrack && player.previewing && (
            <button type="button" className="btn btn-bare btn-sm" onClick={player.endPreview} title="Stop the preview and go back to the queue">
              Back to {queueTrack.title}
            </button>
          )}
        </span>
      )}
    </div>
  );

  // Rendered in both phone views, so pause and skip stay reachable in the queue.
  const transportBlock = current && (
    <div className="run-transport">
      <div className="status-float">{statusPill}</div>
      <WaveformStrip canvasRef={canvasRef} time={time} dur={dur} />
      <div className="transport">
        <div className="transport-side">
          {!isGuest && !isPreview && (
            <DislikeButton on={currentDisliked} onToggle={toggleDislike} size={20} />
          )}
        </div>
        <TransportButtons
          playing={playing} onPrev={player.prev} onToggle={player.toggle} onNext={player.next}
          sideSize={54} playSize={mobile ? 68 : 72} iconSize={28}
        />
        <div className="transport-side">
          {!isGuest && !isPreview && (
            <RatingStars value={currentRating} onChange={setRating} compact label={current?.title} size={18} />
          )}
        </div>
      </div>
    </div>
  );

  // Shuffle / repeat / radio / lyrics, plus volume on desktop (phones have
  // hardware volume and the one-screen column can't spare the row).
  const modeRow = current && (
    <div className="play-modes">
      <button type="button" className={"icon-btn" + (player.shuffle ? " active" : "")} onClick={player.toggleShuffle}
              aria-pressed={player.shuffle} aria-label="Shuffle" title={player.shuffle ? "Shuffle is on" : "Shuffle"}>
        <Icon name="shuffle" />
      </button>
      <button type="button" className={"icon-btn" + (player.repeat !== "off" ? " active" : "")} onClick={player.cycleRepeat}
              aria-label={`Repeat: ${player.repeat}`} title={player.repeat === "one" ? "Repeating this song" : player.repeat === "all" ? "Repeating the queue" : "Repeat"}>
        <Icon name="repeat" />
        {player.repeat === "one" && <span className="icon-btn-count">1</span>}
      </button>
      <button
        type="button" data-testid="radio-toggle"
        className={"icon-btn icon-btn--text" + (radio ? " active" : "")} data-inert={(!radioReady && !radio) || undefined}
        onClick={() => setRadio(!radio)} aria-pressed={radio}
        aria-label={radioMode === "similar" ? "Radio: keep playing similar tracks" : "Radio: keep playing from this source"}
        title={radioMode === "similar"
          ? "Radio adds similar tracks from your library when the queue runs low"
          : listenSource == null
            ? "Start a source from the picker first, then radio keeps it going"
            : "Radio adds more from this source when the queue runs low"}
      >
        <Icon name="radio" />Radio
      </button>
      {/* Lyrics sits before the Source | Similar switch: on a phone the switch wraps to
          its own row, and the button should stay up with the rest of the controls. */}
      {!playerMode && !isPreview && (
        <button type="button" className={"icon-btn" + (lyricsOpen ? " active" : "")} onClick={() => setLyricsOpen((o) => !o)}
                aria-label="Show lyrics" aria-expanded={lyricsOpen} title="Lyrics">
          <Icon name="lyrics" />
        </button>
      )}
      {radio && (
        <Segmented
          label="Radio refills from" kind="radio" testId="radio-mode" value={radioMode} onChange={setRadioMode}
          options={[
            { value: "source", label: "Source", hint: "Add more from the playlist or source you started" },
            { value: "similar", label: "Similar", hint: "Add songs like the one playing: same artist first, then a similar tempo" },
          ]}
        />
      )}
      {!mobile && (
        <span className="volume" title={`Volume ${Math.round(player.volume * 100)}%`}>
          <Icon name={player.volume > 0.02 ? "volume" : "mute"} size={16} />
          <input type="range" min={0} max={1} step={0.01} value={player.volume}
                 onChange={(e) => player.setVolume(+e.target.value)} aria-label="Volume" />
        </span>
      )}
    </div>
  );

  const emptyState = !current && (
    <div className="listen-empty">
      <p>
        {hasSources ? "Songs play at their own speed here, in order or shuffled."
          : playlistsQ.isLoading ? "Loading playlists…"
          : "No playlists have been shared with this account yet."}
      </p>
      {!playerMode && <p>Anything you play from an album, artist, playlist or track page shows up here too.</p>}
      {statusPill}
    </div>
  );

  // The queue card. "column" (desktop) fills the side column and "fill" (phone)
  // takes what the fixed column has left; the list scrolls inside either way. The
  // source picker lives in it, so switching never covers the artwork.
  const queuePanel = (variant: "fill" | "column") => (
    <QueueCard
      column={variant === "column"}
      bottomGap={12}
      header={
        <div className="queue-head">
          <h2>Queue <span className="count">{player.orderedQueue.length}</span></h2>
          <span className="queue-head-actions">
            <button type="button" className="btn btn-bare btn-sm" onClick={player.stop} title="Stop and clear the queue">Clear</button>
          </span>
          {radio && radioReady && (
            <span className="queue-head-note">
              {tempoLock ? "Radio adds songs that fit the pace"
                : radioMode === "similar" ? "Radio adds similar songs" : "Radio keeps this going"}
            </span>
          )}
        </div>
      }
      between={(sourcePicker || offline.tracks > 0) && (
        <>
          {sourcePicker && <div data-testid="queue-source" className="queue-between">{sourcePicker}</div>}
          {offline.tracks > 0 && (
            <div data-testid="offline-note" className="queue-between queue-between--note">
              {offline.tracks} {offline.tracks === 1 ? "song" : "songs"} saved on this device, {fmtBytes(offline.bytes)}
            </div>
          )}
        </>
      )}
    >
      <QueueList />
    </QueueCard>
  );

  const lyricsDrawer = lyricsOpen && current && (
    <LyricsDrawer path={current.path} audioRef={audioRef} onClose={() => setLyricsOpen(false)} />
  );

  if (!mobile) {
    return (
      <div className="run-desktop">
        {glowLayer}
        <PageHeader title="Listen" tabs={modeSwitch?.(false)} />
        {!current ? (
          <div className="listen-start">{sourcePicker}{emptyState}</div>
        ) : (
          <div className="run-desktop-body">
            <div className="run-player-col">
              <div className="listen-cockpit">
                <div className="now-cover"><PlayerCover path={queueTrack?.path ?? current.path} coverSize="100%" /></div>
                {titleBlock}
              </div>
              {transportBlock}
              {modeRow}
            </div>
            <aside className="run-queue-col">{queuePanel("column")}</aside>
          </div>
        )}
        {lyricsDrawer}
      </div>
    );
  }

  // Phones: one screen, no page scroll, like Run.
  return (
    <>
    <div className={"run-mobile-fill listen-fill" + (view === "queue" && current ? " run-queue-open" : "")}>
      {glowLayer}
      <h1 className="sr-only">Listen</h1>
      <div className="run-mobile-body">
        {modeSwitch?.(true)}
        {!current && <>{sourcePicker}{emptyState}</>}
        {current && view === "playing" && (
          <>
            <div className="run-cover-slot" data-testid="cover-slot">
              <PlayerCover path={queueTrack?.path ?? current.path} fillHeight />
            </div>
            {titleBlock}
            {modeRow}
          </>
        )}
        {current && view === "queue" && queuePanel("fill")}
        {current && (
          <Segmented
            label="Show" fill testId="listen-tabs" value={view} onChange={setView}
            options={[{ value: "playing", label: "Playing" }, { value: "queue", label: `Queue (${player.orderedQueue.length})` }]}
          />
        )}
      </div>
      {transportBlock}
    </div>
    {lyricsDrawer}
    </>
  );
}
