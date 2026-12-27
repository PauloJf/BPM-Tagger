import SongRow from "../components/SongRow";
import LoadError from "../components/LoadError";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../lib/auth";
import { api, apiUpload } from "../lib/api";
import type { Track } from "../lib/types";
import { basename } from "../lib/paths";
import { useTitle } from "../hooks/useTitle";
import { ArtToggle, Cover, useArtwork } from "../components/Artwork";
import { ArtistLinks } from "../components/ArtistLinks";
import { ImagePicker } from "../components/ImagePicker";
import { QueueActions } from "../components/QueueActions";
import RelatedPanel from "../components/RelatedPanel";
import { Icon } from "../ui";

interface AlbumResp {
  album: string;
  album_artist: string;
  tracks: Track[];
  stats: { tracks: number; avg_bpm: number | null; year: number | null };
}


export default function Album() {
  const [params] = useSearchParams();
  const album = params.get("album") || "";
  const albumArtist = params.get("album_artist") || "";
  useTitle(album || "Album");
  const isAdmin = useAuth().role === "admin";
  const [showArt, toggleArt] = useArtwork();

  const q = useQuery({
    queryKey: ["album", album, albumArtist],
    queryFn: () => api.get<AlbumResp>(`/api/album?album=${encodeURIComponent(album)}&album_artist=${encodeURIComponent(albumArtist)}`),
    enabled: !!album,
  });

  const tracks = q.data?.tracks ?? [];
  const stats = q.data?.stats;
  const aa = q.data?.album_artist || albumArtist;
  const toPT = (t: Track) => ({ path: t.file_path, title: t.title || basename(t.file_path),
    artist: t.artist || "", bpm: t.bpm, starred: !!t.starred, rating: t.rating ?? null,
    disliked: !!t.disliked, loudnessLufs: t.loudness_lufs });

  const [pickerOpen, setPickerOpen] = useState(false);
  const [imgV, setImgV] = useState(0);
  const [coverMsg, setCoverMsg] = useState("");

  async function applyAlbumCover(pick: { url?: string; file?: File }) {
    let r: { ok: boolean; updated: number; failed: string[] };
    if (pick.url) {
      r = await api.post(`/api/album/cover`, { album, album_artist: aa, url: pick.url });
    } else if (pick.file) {
      r = await apiUpload(`/api/album/cover?album=${encodeURIComponent(album)}&album_artist=${encodeURIComponent(aa)}`, pick.file);
    } else return;
    setImgV(Date.now());
    setPickerOpen(false);
    setCoverMsg(r.failed.length
      ? `Cover set on ${r.updated} track${r.updated === 1 ? "" : "s"}: ${r.failed.length} failed`
      : `Cover set on ${r.updated} track${r.updated === 1 ? "" : "s"}`);
    setTimeout(() => setCoverMsg(""), 5000);
  }

  return (
    <>
      <div className="detail-header">
        {showArt && tracks.length > 0 && <Cover path={tracks[0].file_path} size={92} v={imgV} />}
        <div className="detail-header-text">
          <Link to="/albums" className="back-link"><Icon name="back" size={15} />Albums</Link>
          <h1 style={{ fontSize: "var(--fs-2xl)", fontWeight: 600, margin: "6px 0 4px" }}>{album || "Album"}</h1>
          <p style={{ fontSize: "var(--fs-sm)", color: "var(--muted)" }}>
            <ArtistLinks artist={aa} linkStyle={{ color: "var(--accent-2)" }} />
            {stats ? `${aa ? ", " : ""}${stats.tracks} tracks${stats.year ? `, ${stats.year}` : ""}${stats.avg_bpm != null ? `, avg ${stats.avg_bpm} BPM` : ""}` : ""}
            {coverMsg && <span style={{ color: "var(--ok-fg)" }}>, {coverMsg}</span>}
          </p>
        </div>
        <div className="detail-header-actions">
          <ArtToggle show={showArt} onToggle={toggleArt} />
{isAdmin && (
          <button className="btn btn-ghost btn-sm" disabled={!tracks.length} onClick={() => setPickerOpen(true)} title="Change the cover on every track of this album">
            <Icon name="pencil" size={14} />
            Cover
          </button>
          )}
          <QueueActions tracks={tracks.map(toPT)} label=" all" disabledTitle="No tracks on this album" />
        </div>
      </div>

      {q.isLoading ? (
        <div className="card" style={{ color: "var(--muted)" }}>Loading…</div>
      ) : q.isError && !q.data ? (
        <LoadError what="this album" onRetry={() => void q.refetch()} retrying={q.isFetching} />
      ) : tracks.length === 0 ? (
        <div className="card" style={{ color: "var(--muted)" }}>No tracks found for this album.</div>
      ) : (
        <div className="tracks-table album-tracks">
          {tracks.map((t) => (
            <SongRow
              key={t.file_path} track={toPT(t)} position={t.track_no ?? null}
              to={`/track?path=${encodeURIComponent(t.file_path)}&back=album&back_album=${encodeURIComponent(album)}&back_artist=${encodeURIComponent(aa)}`}
            />
          ))}
        </div>
      )}

      {(() => {
        const seed = aa || tracks[0]?.artist || "";
        return seed ? <RelatedPanel artist={seed} context="album" /> : null;
      })()}

      {pickerOpen && (
        <ImagePicker
          kind="album"
          title={`Album cover: ${album}`}
          initialQuery={`${aa} ${album}`.trim()}
          onPick={applyAlbumCover}
          onClose={() => setPickerOpen(false)}
        />
      )}
    </>
  );
}
