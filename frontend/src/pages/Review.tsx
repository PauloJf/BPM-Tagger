import { useEffect } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { usePlayer } from "../lib/player";
import type { ReviewPage, Track } from "../lib/types";
import { trackSubtitle, trackTitle } from "../components/trackBits";
import { DetectorBar, detectorReadings } from "../components/DetectorBar";
import { Cover } from "../components/Artwork";
import { Icon } from "../ui";
import { useTitle } from "../hooks/useTitle";
import LoadError from "../components/LoadError";
import PageHeader from "../components/PageHeader";
import Pagination from "../components/Pagination";
import EmptyState from "../components/EmptyState";

/** The tempos worth offering for a track in doubt: what each detector heard, then
 *  half and double the current BPM (the usual mistake), without near-duplicates of
 *  each other or of the BPM already in use. */
export function tempoChoices(t: Track): { bpm: number; from: string }[] {
  const out: { bpm: number; from: string }[] = [];
  const near = (a: number, b: number) => Math.abs(a - b) / b < 0.01;
  const add = (bpm: number, from: string) => {
    if (bpm < 40 || bpm > 240) return;
    if (t.bpm && near(bpm, t.bpm)) return;
    const same = out.find((c) => near(bpm, c.bpm));
    if (same) { if (!same.from.includes(from)) same.from += ` and ${from}`; return; }
    out.push({ bpm, from });
  };
  for (const r of detectorReadings(t)) add(r.bpm, r.name);
  if (t.bpm) { add(t.bpm / 2, "half time"); add(t.bpm * 2, "double time"); }
  return out;
}

function why(t: Track, confThreshold: number): string {
  if (t.status === "error") return t.error_message || "This file couldn't be analysed.";
  const reasons: string[] = [];
  if (detectorReadings(t).length > 1 && t.needs_review) reasons.push("The detectors disagree");
  if (t.bpm_confidence != null && t.bpm_confidence < confThreshold) reasons.push(`Only ${Math.round(t.bpm_confidence * 100)}% sure`);
  if (t.detector === "librosa") reasons.push("Only the fallback detector gave a reading");
  return reasons.length ? `${reasons.join(". ")}.` : "Flagged for a check.";
}

function ReviewCard({ track: t, pos, confThreshold, busy, onKeep, onUse }: {
  track: Track;
  pos: number;
  confThreshold: number;
  busy: boolean;
  onKeep: () => void;
  onUse: (bpm: number) => void;
}) {
  const player = usePlayer();
  const title = trackTitle(t);
  const playing = player.isCurrent(t.file_path) && player.playing;
  return (
    <article className="review-card" aria-label={title}>
      <div className="review-song">
        <button type="button" className="review-play" aria-label={playing ? `Pause ${title}` : `Play ${title}`}
          onClick={() => (player.isCurrent(t.file_path) ? player.toggle()
            : player.play({ path: t.file_path, title, artist: t.artist || "", bpm: t.bpm, loudnessLufs: t.loudness_lufs }))}>
          <Cover path={t.file_path} size={56} />
          <Icon name={playing ? "pause" : "play"} size={20} />
        </button>
        <div style={{ minWidth: 0 }}>
          <h2><Link to={`/track?path=${encodeURIComponent(t.file_path)}&back=review&pos=${pos}`}>{title}</Link></h2>
          <p title={t.file_path}>{trackSubtitle(t) || t.file_path}</p>
          <p className={t.status === "error" ? "review-why review-why--error" : "review-why"}>{why(t, confThreshold)}</p>
        </div>
      </div>
      {t.status !== "error" && <DetectorBar track={t} />}
      <div className="review-choices">
        {t.bpm ? (
          <button type="button" className="review-choice review-choice--keep" disabled={busy} onClick={onKeep}>
            <b>{t.bpm.toFixed(1)}</b><span>Keep this one</span>
          </button>
        ) : (
          <button type="button" className="review-choice" disabled={busy} onClick={onKeep}><span>Dismiss</span></button>
        )}
        {tempoChoices(t).map((c) => (
          <button key={c.bpm} type="button" className="review-choice" disabled={busy} onClick={() => onUse(c.bpm)}
                  aria-label={`Use ${c.bpm.toFixed(1)} BPM, ${c.from}`}>
            <b>{c.bpm.toFixed(1)}</b><span>{c.from}</span>
          </button>
        ))}
        <Link className="review-choice" to={`/track?path=${encodeURIComponent(t.file_path)}&back=review&pos=${pos}`}>
          <Icon name="tap" size={20} /><span>Tap it yourself</span>
        </Link>
      </div>
    </article>
  );
}

export default function Review() {
  useTitle("BPM review");
  const [params, setParams] = useSearchParams();
  const qc = useQueryClient();
  const { refresh: refreshMe } = useAuth();
  const page = Math.max(1, parseInt(params.get("page") || "1", 10) || 1);

  const reviewQ = useQuery({
    queryKey: ["review", page],
    queryFn: () => api.get<ReviewPage>(`/api/review?page=${page}`),
  });

  // Keeping the BPM only marks the track as checked. Picking another one saves it
  // to the file and locks it, the same as on the track's own page.
  const decide = useMutation({
    mutationFn: async ({ path, bpm }: { path: string; bpm?: number }) => {
      const r = await api.post<{ ok: boolean; error?: string }>(
        bpm == null ? "/api/approve" : "/api/save_bpm",
        bpm == null ? { file_path: path } : { file_path: path, bpm: Math.round(bpm * 10) / 10 });
      if (!r.ok) throw new Error(r.error || "Couldn't save that BPM.");
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["review"] });
      qc.invalidateQueries({ queryKey: ["tracks"] });
      // The sidebar's "BPM review" count comes from /api/me.
      refreshMe().catch(() => {});
    },
  });

  const data = reviewQ.data;
  // A scan can flag (or clear) tracks while the page is open: keep the sidebar
  // count in step with the list whenever the total moves.
  const listedTotal = data?.total;
  useEffect(() => {
    if (listedTotal != null) refreshMe().catch(() => {});
  }, [listedTotal, refreshMe]);
  const tracks = data?.tracks ?? [];
  const total = data?.total ?? 0;

  return (
    <>
      <PageHeader
        title="BPM review"
        subtitle={total > 0
          ? `${total.toLocaleString()} ${total === 1 ? "track needs" : "tracks need"} a check. Play one, then pick the tempo you hear.`
          : undefined}
      />
      {decide.isError && <p className="review-error" role="alert">{(decide.error as Error).message}</p>}
      <div className="review-list">
        {reviewQ.isError && !data ? (
          <LoadError what="the review list" onRetry={() => void reviewQ.refetch()} retrying={reviewQ.isFetching} />
        ) : tracks.length === 0 ? (
          <EmptyState
            message={reviewQ.isLoading ? "Loading…" : "Every BPM is settled. Tracks land here when the detectors disagree or aren't sure."}
            action={reviewQ.isLoading ? undefined : <Link to="/run" className="btn btn-soft">Go for a run</Link>}
          />
        ) : (
          tracks.map((t, i) => (
            <ReviewCard
              key={t.file_path}
              track={t}
              pos={(page - 1) * (data?.per_page ?? 50) + i + 1}
              confThreshold={data?.conf_threshold ?? 0.4}
              busy={decide.isPending}
              onKeep={() => decide.mutate({ path: t.file_path })}
              onUse={(bpm) => decide.mutate({ path: t.file_path, bpm })}
            />
          ))
        )}
      </div>
      <Pagination page={page} pages={data?.pages ?? 1} onPage={(n) => setParams({ page: String(n) })} />
    </>
  );
}
