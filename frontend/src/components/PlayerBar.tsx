import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { usePlayer } from "../lib/player";
import { useMiniPlayer } from "../lib/miniPlayer";
import { fmtTime, useAudioTime } from "../hooks/useAudioTime";
import { useWaveform } from "../hooks/useWaveform";
import { ArtistLinks } from "./ArtistLinks";
import { BpmDisplay } from "./BpmDisplay";
import { LyricsPanel } from "./LyricsPanel";
import QueueSimilar from "./QueueSimilar";
import QueueList from "./QueueList";
import { FontStepper, MaximizeButton, ResizeHandle, useDrawerFont } from "./DrawerControls";
import { useResizableDrawer } from "../hooks/useResizableDrawer";
import { Icon } from "../ui";

export default function PlayerBar() {
  const { current, playing, error, buffering, bufferedPct, online, audioRef, toggle, stop,
          orderedQueue, orderPos, hasQueue, shuffle, repeat, previewing, volume, setVolume,
          next, prev, toggleShuffle, cycleRepeat, tempoLock } = usePlayer();
  const mini = useMiniPlayer();
  const { time, dur } = useAudioTime(audioRef);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [queueOpen, setQueueOpen] = useState(false);
  const [lyricsOpen, setLyricsOpen] = useState(false);
  const [similarOpen, setSimilarOpen] = useState(false);
  const queueDrawer = useResizableDrawer({ key: "bpm-queue-size" });
  const [queueFont, setQueueFont] = useDrawerFont("bpm-queue-font");

  // Keyboard shortcuts q/l toggle the drawers. The keypress is handled by the
  // global player handler (which owns the typing/modifier guard); it dispatches
  // these events so the open state stays owned here. Mirrors the button clicks
  // (opening one drawer closes the others).
  useEffect(() => {
    const onQ = () => { setQueueOpen((o) => !o); setLyricsOpen(false); setSimilarOpen(false); };
    const onL = () => { setLyricsOpen((o) => !o); setQueueOpen(false); setSimilarOpen(false); };
    window.addEventListener("bpm:toggle-queue", onQ);
    window.addEventListener("bpm:toggle-lyrics", onL);
    return () => {
      window.removeEventListener("bpm:toggle-queue", onQ);
      window.removeEventListener("bpm:toggle-lyrics", onL);
    };
  }, []);
  // Ephemeral tracks (30-s Deezer preview clips) have a synthetic path with no
  // library file, so every file-backed lookup below must stay off for them —
  // otherwise waveform/BPM/cover fetches 403 against the fake path.
  const isPreview = !!current?.ephemeral;
  // Hooks must run unconditionally; disabled until a real track is loaded.
  useWaveform(canvasRef, audioRef, current?.path || "", !!current && !isPreview, !!current && !isPreview);
  // Current track's BPM for the pulsing indicator. Own cache key — TrackDetail's
  // ["track", path] entry carries review-queue navigation this fetch would clobber.
  const bpmQ = useQuery({
    queryKey: ["track-bpm", current?.path || ""],
    queryFn: () => api.get<{ track: { bpm: number | null } }>(
      `/api/track?path=${encodeURIComponent(current!.path)}`),
    enabled: !!current && !isPreview,
    staleTime: 60_000,
  });
  const bpm = bpmQ.data?.track?.bpm ?? null;

  if (!current) return null;

  const repeatTitle = repeat === "off" ? "Repeat: off" : repeat === "all" ? "Repeat: all" : "Repeat: one";

  return (
    <div className="player-bar">
      {lyricsOpen && (
        <LyricsPanel path={current.path} audioRef={audioRef} onClose={() => setLyricsOpen(false)} />
      )}
      {similarOpen && current.artist && (
        <div className="player-queue">
          <QueueSimilar artist={current.artist} path={isPreview ? undefined : current.path} onClose={() => setSimilarOpen(false)} />
        </div>
      )}
      {queueOpen && hasQueue && (
        <div className={"player-queue" + (queueDrawer.maximized ? " maximized" : "")} data-drawer style={queueDrawer.style}>
          {!queueDrawer.small && <ResizeHandle onPointerDown={queueDrawer.startResize} />}
          <div className="player-queue-head">
            <span>Queue {orderedQueue.length}</span>
            <span style={{ display: "flex", gap: 4, alignItems: "center" }}>
              <FontStepper font={queueFont} onChange={setQueueFont} label="Queue text size" />
              <MaximizeButton maximized={queueDrawer.maximized} onToggle={queueDrawer.toggleMaximized} />
              <button className="btn btn-bare btn-sm" onClick={() => { stop(); setQueueOpen(false); }} title="Clear the queue">Clear</button>
              <button type="button" className="icon-btn" onClick={() => setQueueOpen(false)} aria-label="Close queue"><Icon name="close" size={18} /></button>
            </span>
          </div>
          <QueueList fontClass={"queue-font-" + queueFont} />
        </div>
      )}
      {hasQueue && (
        <button className="player-bar-ctl" onClick={prev} aria-label="Previous" title="Previous">
          <Icon name="prev" size={17} />
        </button>
      )}
      <button className="player-bar-play" onClick={toggle} aria-label={playing ? "Pause" : "Play"}>
        <Icon name={playing ? "pause" : "play"} size={18} />
      </button>
      {hasQueue && (
        <button className="player-bar-ctl" onClick={next} aria-label="Next" title="Next">
          <Icon name="next" size={17} />
        </button>
      )}
      <div className="player-bar-meta">
        {isPreview ? (
          // No library file behind a preview clip — nothing to link to.
          <span className="player-bar-title" title={current.title}>{current.title}</span>
        ) : (
          <Link
            to={`/track?path=${encodeURIComponent(current.path)}`}
            className="player-bar-title"
            title={`Open ${current.title}`}
          >
            {current.title}
          </Link>
        )}
        {!online ? (
          <div className="player-bar-artist" style={{ color: "var(--warn-fg)", display: "flex", alignItems: "center", gap: 5 }}>
            <span className="conn-dot conn-dot--off" /> Offline, waiting for connection…
          </div>
        ) : error ? (
          <div className="player-bar-artist" style={{ color: "var(--err-fg)" }}>{error}</div>
        ) : buffering ? (
          <div className="player-bar-artist" style={{ color: "var(--warn-fg)", display: "flex", alignItems: "center", gap: 5 }}>
            <Icon name="spinner" size={12} className="spin" />
            Buffering{bufferedPct > 0 ? ` ${bufferedPct}%` : "…"}
          </div>
        ) : previewing ? (
          <div className="player-bar-artist" style={{ color: "var(--accent-2)" }}>Preview, then back to the queue</div>
        ) : current.artist ? (
          isPreview ? (
            <span className="player-bar-artist">{current.artist}</span>
          ) : (
            <ArtistLinks
              artist={current.artist}
              className="player-bar-artist"
              linkStyle={{ color: "inherit", textDecoration: "none" }}
              title={`View ${current.artist}`}
            />
          )
        ) : null}
      </div>
      {tempoLock ? (
        // Run mode: the readout shows the locked target cadence, not the
        // track's native BPM — that's what your feet follow.
        <Link
          to="/run"
          className="player-bar-bpm"
          style={{ textDecoration: "none", gap: 5 }}
          title={`Tempo locked to ${tempoLock.target} BPM. Open Run`}
        >
          <Icon name="lock" size={14} />
          <BpmDisplay bpm={tempoLock.target} sizePx={17} dotPx={9} pulsing={playing} beatMs={Math.round(60000 / tempoLock.target)} />
        </Link>
      ) : bpm != null && (
        <span className="player-bar-bpm" title={`${bpm.toFixed(1)} BPM`}>
          <BpmDisplay bpm={bpm} sizePx={17} dotPx={9} pulsing={playing} beatMs={Math.round(60000 / bpm)} />
        </span>
      )}
      {!isPreview && current.artist && (
        <button
          className={"player-bar-ctl player-bar-ctl--optional" + (similarOpen ? " active" : "")}
          onClick={() => { setSimilarOpen((o) => !o); setQueueOpen(false); setLyricsOpen(false); }}
          title="Similar songs"
          aria-label="Show similar tracks"
          aria-expanded={similarOpen}
        >
          <Icon name="radio" size={17} />
        </button>
      )}
      <button
        className={"player-bar-ctl" + (lyricsOpen ? " active" : "")}
        onClick={() => { setLyricsOpen((o) => !o); setQueueOpen(false); setSimilarOpen(false); }}
        title="Lyrics"
        aria-label="Show lyrics"
        aria-expanded={lyricsOpen}
      >
        <Icon name="lyrics" size={17} />
      </button>
      {hasQueue && (
        <button
          className={"player-bar-ctl player-bar-ctl--optional" + (queueOpen ? " active" : "")}
          onClick={() => { setQueueOpen((o) => !o); setLyricsOpen(false); setSimilarOpen(false); }}
          title="Queue"
          aria-label="Show queue"
          aria-expanded={queueOpen}
        >
          <Icon name="queue" size={17} />
          <span style={{ fontSize: "var(--fs-2xs)", marginLeft: 2 }}>{orderPos + 1}/{orderedQueue.length}</span>
        </button>
      )}
      <span className="player-bar-time">{fmtTime(time)}</span>
      {isPreview ? (
        // Preview clips have no waveform peaks (no library file) — show a plain
        // seekable progress bar in the same slot instead of an empty canvas.
        <div
          className="player-bar-track"
          onClick={(e) => {
            const a = audioRef.current;
            if (!a || !a.duration) return;
            const rect = e.currentTarget.getBoundingClientRect();
            const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
            a.currentTime = ratio * a.duration;
          }}
          role="progressbar"
          aria-label="Preview progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round((dur > 0 ? time / dur : 0) * 100)}
        >
          <div className="player-bar-fill" style={{ width: `${(dur > 0 ? time / dur : 0) * 100}%` }} />
        </div>
      ) : (
        <canvas ref={canvasRef} className="player-bar-wave" />
      )}
      <span className="player-bar-time">{fmtTime(dur)}</span>
      <button
        className={"player-bar-ctl player-bar-ctl--optional" + (shuffle ? " active" : "")}
        onClick={toggleShuffle}
        aria-label="Shuffle"
        aria-pressed={shuffle}
        title={shuffle ? "Shuffle: on" : "Shuffle: off"}
      >
        <Icon name="shuffle" size={17} />
      </button>
      <button
        className={"player-bar-ctl player-bar-ctl--optional" + (repeat !== "off" ? " active" : "")}
        onClick={cycleRepeat}
        aria-label={repeatTitle}
        title={repeatTitle}
      >
        <Icon name="repeat" size={17} />
        {repeat === "one" && <span className="player-bar-ctl-badge">1</span>}
      </button>
      {mini.supported && (
        <button
          className={"player-bar-ctl player-bar-ctl--optional" + (mini.isOpen ? " active" : "")}
          onClick={mini.toggle}
          title={mini.isOpen ? "Close the floating player" : "Pop out a floating mini player"}
          aria-label="Floating mini player"
          aria-pressed={mini.isOpen}
        >
          <Icon name="popout" size={17} />
        </button>
      )}
      <Link
        to="/listen"
        className="player-bar-ctl player-bar-ctl--optional"
        style={{ textDecoration: "none", display: "inline-flex", alignItems: "center", justifyContent: "center" }}
        title="Open the full player"
        aria-label="Open the full player (Listen)"
      >
        <Icon name="open" size={17} />
      </Link>
      <span className="player-bar-volume player-bar-ctl--optional" title={`Volume ${Math.round(volume * 100)}%`}>
        <Icon name={volume > 0.01 ? "volume" : "mute"} size={16} />
        <input type="range" min={0} max={1} step={0.01} value={volume}
               onChange={(e) => setVolume(+e.target.value)} aria-label="Volume" />
      </span>
      <button className="player-bar-close" onClick={stop} aria-label="Close player">
        <Icon name="close" size={16} />
      </button>
    </div>
  );
}
