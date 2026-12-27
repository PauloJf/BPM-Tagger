import { useState } from "react";
import { api } from "../lib/api";
import { Icon } from "../ui";
import { usePlayer, type PlayerTrack, type ListenSource } from "../lib/player";
import type { ListenQueueResponse } from "../lib/types";

/** Play / Shuffle / Add-to-queue action trio for a whole list of tracks — an
 *  artist's, an album's, a filtered library view's. Play and Shuffle REPLACE
 *  the current queue (player.playQueue); Add to queue APPENDS to it
 *  (player.enqueueMany) without disturbing what's already playing — the one
 *  Playlist/Cadence pages already had that Artist/Album/Tracks didn't. */
export function QueueActions({
  tracks, getTracks, empty, label = "", disabledTitle, weightedSource, quiet,
}: {
  /** The page already has a main button; make Play an ordinary one. */
  quiet?: boolean;
  /** The tracks to act on, when already loaded (Artist/Album/Playlist/Cadence). */
  tracks?: PlayerTrack[];
  /** Or fetch the full set lazily at click time — e.g. the Tracks page queues
   *  everything matching the current filter, not just the loaded page. Wins
   *  over `tracks` when both are given. */
  getTracks?: () => Promise<PlayerTrack[]>;
  /** Explicit "nothing to queue" flag for the `getTracks` case, where the
   *  count is already known (e.g. from the loaded page) without fetching.
   *  Defaults to `tracks.length === 0` when using `tracks` directly. */
  empty?: boolean;
  /** Appended to the Play/Shuffle labels, e.g. " playlist". */
  label?: string;
  /** Tooltip shown on all three buttons while there's nothing to queue. */
  disabledTitle?: string;
  /** A playlist/library/mine Listen source (D12): when set, Shuffle fetches
   *  the server's weighted order (dislikes already excluded) instead of doing
   *  a client Fisher-Yates over `tracks`/`getTracks`. Play and Add to queue
   *  are unaffected — in-order play still includes everything (D13). */
  weightedSource?: ListenSource;
}) {
  const player = usePlayer();
  const [loading, setLoading] = useState(false);
  const knownEmpty = empty ?? (getTracks ? false : (tracks?.length ?? 0) === 0);
  const disabled = loading || knownEmpty;

  async function run(action: (list: PlayerTrack[]) => void) {
    if (getTracks) {
      setLoading(true);
      try {
        const list = await getTracks();
        if (list.length) action(list);
      } finally {
        setLoading(false);
      }
    } else if (tracks?.length) {
      action(tracks);
    }
  }

  async function shuffle() {
    if (weightedSource != null) {
      setLoading(true);
      try {
        const resp = await api.get<ListenQueueResponse>(
          `/api/listen/queue?playlist=${weightedSource}&order=weighted`);
        if (!resp?.tracks?.length) return;
        const list: PlayerTrack[] = resp.tracks.map((t) => ({
          path: t.path, title: t.title, artist: t.artist, bpm: t.bpm,
          starred: t.starred, rating: t.rating, disliked: t.disliked, loudnessLufs: t.loudness_lufs,
        }));
        // Already in the server's weighted order — no client shuffle.
        player.playQueue(list, 0, { shuffle: false });
        player.setListenSource(weightedSource);
      } finally {
        setLoading(false);
      }
      return;
    }
    // Album/artist (and any other caller without a weightedSource): uniform
    // client shuffle, but never surface a track the caller disliked (D13).
    run((list) => player.playQueue(list.filter((t) => !t.disliked), undefined, { shuffle: true }));
  }

  return (
    <>
      <button
        className={"btn btn-sm " + (quiet ? "btn-ghost" : "btn-primary")}
        disabled={disabled}
        title={disabled ? disabledTitle : undefined}
        onClick={() => run((list) => player.playQueue(list, 0, { shuffle: false }))}
      >
        <Icon name="play" size={14} />Play{label}
      </button>
      <button
        className="btn btn-ghost btn-sm"
        aria-label={`Shuffle${label}`}
        disabled={disabled}
        title={disabled ? disabledTitle : undefined}
        onClick={shuffle}
      >
        <Icon name="shuffle" size={15} /><span className="btn-label">Shuffle{label}</span>
      </button>
      <button
        className="btn btn-ghost btn-sm"
        aria-label="Add to queue"
        disabled={disabled}
        title={disabled ? disabledTitle : "Append to the current queue without replacing it"}
        onClick={() => run((list) => player.enqueueMany(list))}
      >
        <Icon name="queue" size={15} /><span className="btn-label">Add to queue</span>
      </button>
    </>
  );
}
