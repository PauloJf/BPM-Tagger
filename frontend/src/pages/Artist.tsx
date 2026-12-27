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
import { ArtistImage, ArtToggle, Cover, useArtwork } from "../components/Artwork";
import { ImagePicker } from "../components/ImagePicker";
import { QueueActions } from "../components/QueueActions";
import RelatedPanel from "../components/RelatedPanel";
import ArtistModal from "../components/ArtistModal";
import { Icon } from "../ui";

interface ArtistResp {
  name: string;
  tracks: Track[];
  stats: { tracks: number; albums: number; avg_bpm: number | null; min_bpm: number | null; max_bpm: number | null };
}

export default function Artist() {
  const [params] = useSearchParams();
  const name = params.get("name") || "";
  useTitle(name || "Artist");
  const isAdmin = useAuth().role === "admin";
  const [showArt, toggleArt] = useArtwork();
  const [pickerOpen, setPickerOpen] = useState(false);
  const [imgV, setImgV] = useState(0);

  async function applyArtistImage(pick: { url?: string; file?: File }) {
    if (pick.url) await api.post("/api/artist/image", { name, url: pick.url });
    else if (pick.file) await apiUpload(`/api/artist/image?name=${encodeURIComponent(name)}`, pick.file);
    setImgV(Date.now());
    setPickerOpen(false);
  }

  async function resetArtistImage() {
    await api.del("/api/artist/image", { name });
    setImgV(Date.now());
    setPickerOpen(false);
  }

  const q = useQuery({
    queryKey: ["artist", name],
    queryFn: () => api.get<ArtistResp>(`/api/artist?name=${encodeURIComponent(name)}`),
    enabled: !!name,
  });

  // Deezer catalog browser: the first click resolves the library name to a
  // Deezer artist id, then the shared ArtistModal (albums/singles/top tracks,
  // preview + add-to-queue) opens for it.
  const [dzOpen, setDzOpen] = useState(false);
  const dzQ = useQuery({
    queryKey: ["deezer-resolve", name],
    queryFn: () => api.get<{ artist: { dz_id: string; name: string; image_url: string } | null }>(
      `/api/deezer/resolve?name=${encodeURIComponent(name)}`),
    enabled: dzOpen && !!name,
    staleTime: Infinity,
  });
  const dzArtist = dzQ.data?.artist ?? null;
  const dzNotFound = dzQ.isSuccess && !dzArtist;

  const tracks = q.data?.tracks ?? [];
  const stats = q.data?.stats;
  const toPT = (t: Track) => ({ path: t.file_path, title: t.title || basename(t.file_path),
    artist: t.artist || "", bpm: t.bpm, starred: !!t.starred, rating: t.rating ?? null,
    disliked: !!t.disliked, loudnessLufs: t.loudness_lufs });

  // Group by album, preserving the album-ordered sequence from the API.
  const albums: { album: string; tracks: Track[] }[] = [];
  for (const t of tracks) {
    const a = t.album || "Unknown album";
    let g = albums.find((x) => x.album === a);
    if (!g) { g = { album: a, tracks: [] }; albums.push(g); }
    g.tracks.push(t);
  }

  return (
    <>
      <div className="detail-header">
        {showArt && tracks.length > 0 && <ArtistImage name={name} fallbackPath={tracks[0].file_path} size={92} v={imgV} />}
        <div className="detail-header-text">
          <Link to="/artists" className="back-link"><Icon name="back" size={15} />Artists</Link>
          <h1 style={{ fontSize: "var(--fs-2xl)", fontWeight: 600, margin: "6px 0 4px" }}>{name || "Artist"}</h1>
          {stats && (
            <p style={{ fontSize: "var(--fs-sm)", color: "var(--muted)" }}>
              {stats.tracks} tracks, {stats.albums} album{stats.albums === 1 ? "" : "s"}
              {stats.avg_bpm != null ? `, avg ${stats.avg_bpm} BPM` : ""}
              {stats.min_bpm != null ? `, range ${stats.min_bpm}–${stats.max_bpm}` : ""}
            </p>
          )}
        </div>
        <div className="detail-header-actions">
          <ArtToggle show={showArt} onToggle={toggleArt} />
          <button
            className="btn btn-ghost btn-sm"
            disabled={!name || dzQ.isFetching || dzNotFound}
            onClick={() => setDzOpen(true)}
            title="Browse this artist's albums and tracks on Deezer"
          >
            <Icon name="search" size={14} />
            {dzQ.isFetching ? "Opening…" : dzNotFound ? "Not on Deezer" : "Browse Deezer"}
          </button>
          {isAdmin && (
          <button className="btn btn-ghost btn-sm" disabled={!name} onClick={() => setPickerOpen(true)} title="Change artist image">
            <Icon name="pencil" size={14} />
            Image
          </button>
          )}
          <QueueActions tracks={tracks.map(toPT)} label=" all" disabledTitle="No tracks for this artist" />
        </div>
      </div>

      {q.isLoading ? (
        <div className="card" style={{ color: "var(--muted)" }}>Loading…</div>
      ) : q.isError && !q.data ? (
        <LoadError what="this artist" onRetry={() => void q.refetch()} retrying={q.isFetching} />
      ) : tracks.length === 0 ? (
        <div className="card" style={{ color: "var(--muted)" }}>No tracks found for this artist.</div>
      ) : (
        albums.map((g) => (
          <div key={g.album} style={{ marginBottom: 18 }}>
            <h2 className="album-head">
              {showArt && g.tracks.length > 0 && <Cover path={g.tracks[0].file_path} size={40} />}
              <Link to={`/album?album=${encodeURIComponent(g.album)}&album_artist=${encodeURIComponent(g.tracks[0]?.album_artist || name)}`}>{g.album}</Link>
            </h2>
            <div className="tracks-table album-tracks">
              {g.tracks.map((t) => (
                <SongRow
                  key={t.file_path} track={toPT(t)}
                  to={`/track?path=${encodeURIComponent(t.file_path)}&back=artist&back_name=${encodeURIComponent(name)}`}
                />
              ))}
            </div>
          </div>
        ))
      )}

      {name && <RelatedPanel artist={name} context="artist" />}

      {dzOpen && dzArtist && (
        <ArtistModal dzId={dzArtist.dz_id} name={dzArtist.name} onClose={() => setDzOpen(false)} />
      )}

      {pickerOpen && (
        <ImagePicker
          kind="artist"
          title={`Artist image: ${name}`}
          initialQuery={name}
          onPick={applyArtistImage}
          onReset={resetArtistImage}
          onClose={() => setPickerOpen(false)}
        />
      )}
    </>
  );
}
