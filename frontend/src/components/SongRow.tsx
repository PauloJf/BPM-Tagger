import { Link } from "react-router-dom";
import { usePlayer, type PlayerTrack } from "../lib/player";
import { Icon } from "../ui";
import { QueueButton } from "./trackBits";

/** One song in an album or artist listing: play it, open it, or line it up. */
export default function SongRow({ track, to, position }: {
  track: PlayerTrack;
  to: string;
  /** Its place on the album; leave out where order means nothing. */
  position?: number | null;
}) {
  const player = usePlayer();
  return (
    <div className="album-track">
      {position !== undefined && <span className="pl-track-pos">{position ?? ""}</span>}
      <button className="row-play" aria-label={`Play ${track.title}`} onClick={() => player.play(track)}><Icon name="play" size={14} /></button>
      <Link to={to} title={track.title}>{track.title}</Link>
      <span className="pl-track-actions">
        <QueueButton track={track} extraBtn />
        <button className="row-play row-extra-btn" aria-label={`Play ${track.title} next`} title="Play next" onClick={() => player.playNext(track)}><Icon name="next" size={14} /></button>
      </span>
      <span className="bpm-figure">{track.bpm ? track.bpm.toFixed(1) : "–"}</span>
    </div>
  );
}
