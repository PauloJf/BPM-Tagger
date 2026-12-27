import { useState } from "react";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { usePlayer } from "../lib/player";
import { Cover } from "./Artwork";
import { Icon } from "../ui";
import { EqBars } from "./EqBars";
import { RatingStars, DislikeButton } from "./RatingStars";

/** The playback queue rows — drag-to-reorder, jump, move, remove — extracted
 *  from PlayerBar's queue drawer so the Listen page can embed the same list
 *  outside a drawer. Owns only the transient drag state; everything else comes
 *  from the player context. The host supplies the scrolling container's sizing
 *  via its own wrapper; `fontClass` carries PlayerBar's drawer font stepping
 *  (unused by hosts without one). */
export default function QueueList({ fontClass = "" }: { fontClass?: string }) {
  const { orderedQueue, orderPos, playing, tempoLock, jumpTo, removeAt, moveAt, reorderTo,
          setTrackRating, setTrackDisliked } = usePlayer();
  const { isGuest } = useAuth();
  const [dragIdx, setDragIdx] = useState<number | null>(null);
  const [openIdx, setOpenIdx] = useState<number | null>(null);   // touch: the row showing its actions
  const [dragOverIdx, setDragOverIdx] = useState<number | null>(null);

  function setRating(path: string, rating: number | null) {
    setTrackRating(path, rating);
    api.post("/api/track/rating", { path, rating }).catch(() => {});
  }
  function toggleDislike(path: string, disliked: boolean) {
    setTrackDisliked(path, !disliked);
    api.post("/api/track/dislike", { path, disliked: !disliked }).catch(() => {});
  }

  return (
    <div className={("player-queue-list " + fontClass).trim()}>
      {orderedQueue.map((t, i) => (
        <div
          key={`${t.path}-${i}`}
          className={"player-queue-row"
            + (i === orderPos ? " current" : "")
            + (openIdx === i ? " open" : "")
            + (dragIdx === i ? " dragging" : "")
            + (dragOverIdx === i && dragIdx !== null && dragIdx !== i ? " drag-over" : "")}
          draggable
          onDragStart={(e) => { setDragIdx(i); e.dataTransfer.effectAllowed = "move"; }}
          onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = "move"; if (dragOverIdx !== i) setDragOverIdx(i); }}
          onDrop={(e) => { e.preventDefault(); if (dragIdx !== null) reorderTo(dragIdx, i); setDragIdx(null); setDragOverIdx(null); }}
          onDragEnd={() => { setDragIdx(null); setDragOverIdx(null); }}
        >
          <span className="player-queue-grip" aria-hidden title="Drag to reorder"><Icon name="grip" size={16} /></span>
          {!t.ephemeral && <Cover path={t.path} size={30} />}
          <button className="player-queue-title" title={t.title} onClick={() => jumpTo(i)}>
            {i === orderPos && (
              // Playing → beat-paced equalizer bars; paused → a play marker.
              // Fixed-width slot so toggling playback never shifts the title.
              <span style={{ display: "inline-flex", width: 17, flexShrink: 0, marginRight: 4, color: "var(--accent-2)" }}>
                {playing
                  ? <EqBars playing beatMs={(tempoLock?.target ?? t.bpm) ? Math.round(60000 / (tempoLock?.target ?? t.bpm!)) : undefined} size={11} color="var(--accent-2)" />
                  : <Icon name="play" size={12} />}
              </span>
            )}
            {/* Artist under the title: side by side, a long artist squeezed the
                title down to a letter or two in a narrow column. */}
            <span className="player-queue-text">
              <span>{t.title}</span>
              {t.artist && <span className="player-queue-artist">{t.artist}</span>}
            </span>
          </button>
          {t.bpm != null && <span className="player-queue-bpm" title={`${Math.round(t.bpm)} BPM`}>{Math.round(t.bpm)}</span>}
          <button className="icon-btn player-queue-more" aria-label={`Options for ${t.title}`} aria-expanded={openIdx === i}
                  onClick={() => setOpenIdx(openIdx === i ? null : i)}>
            <Icon name="more" size={16} />
          </button>
          <div className="player-queue-actions">
            {!isGuest && !t.ephemeral && (
              <>
                <RatingStars value={t.rating ?? null} onChange={(v) => setRating(t.path, v)} compact size={13} label={t.title} />
                <DislikeButton on={!!t.disliked} onToggle={() => toggleDislike(t.path, !!t.disliked)} size={13} />
              </>
            )}
            <button className="icon-btn" disabled={i === 0} onClick={() => moveAt(i, -1)} aria-label="Move up" title="Move up"><Icon name="up" size={15} /></button>
            <button className="icon-btn" disabled={i === orderedQueue.length - 1} onClick={() => moveAt(i, 1)} aria-label="Move down" title="Move down"><Icon name="down" size={15} /></button>
            <button className="icon-btn" onClick={() => removeAt(i)} aria-label="Remove" title="Remove from queue"><Icon name="close" size={14} /></button>
          </div>
        </div>
      ))}
    </div>
  );
}
