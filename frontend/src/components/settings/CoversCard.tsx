import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";

/** Settings → Library & scanning → Covers: albums the "Find missing covers" job
 *  could not settle by itself (bulk_fill.py's cover job). Each shows the Deezer
 *  candidates; one click embeds a cover in every track of the album that still has
 *  none, "None of these" sets the album aside as not found. */

type Candidate = { album: string; artist: string; image_url: string; thumb_url: string };
type Album = { album: string; artist: string; title: string; paths: string[]; candidates: Candidate[] };
type Review = { albums?: Album[]; counts?: { ambiguous: number; not_found: number } };

const PAGE = 12;

export function CoversCard() {
  const qc = useQueryClient();
  const [shown, setShown] = useState(PAGE);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const reviewQ = useQuery({
    queryKey: ["cover-review", shown],
    queryFn: () => api.get<Review>(`/api/covers/review?limit=${shown}`),
    placeholderData: (prev) => prev,
  });
  const albums = reviewQ.data?.albums ?? [];
  const counts = reviewQ.data?.counts;

  const done = () => {
    void qc.invalidateQueries({ queryKey: ["cover-review"] });
    void qc.invalidateQueries({ queryKey: ["tracks"] });
  };
  const apply = useMutation({
    mutationFn: (v: { paths: string[]; url: string }) =>
      api.post<{ updated: number; failed: number }>("/api/covers/review/apply", v),
    onSuccess: (r) => {
      setMsg({ ok: true, text: `Cover added to ${r.updated} track${r.updated === 1 ? "" : "s"}${r.failed ? ` (${r.failed} failed)` : ""}` });
      done();
    },
    onError: (e) => setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" }),
  });
  const skip = useMutation({
    mutationFn: (paths: string[]) => api.post("/api/covers/review/skip", { paths }),
    onSuccess: done,
  });
  const busy = apply.isPending || skip.isPending;

  return (
    <div id="sec-covers" className="settings-card card">
      <div className="settings-card-header">
        <h2>Covers</h2>
        <p>
          Tracks with no artwork can get one from the album's folder image or from Deezer: run <b>Find covers</b> on
          the Library page (filter <b>No artwork</b>, then select the tracks) or schedule it under Scheduled jobs. Clear matches are
          embedded right away. When the search isn't sure, the album waits here for you to pick a cover.
        </p>
      </div>
      {counts && (counts.ambiguous > 0 || counts.not_found > 0) && (
        <p style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", margin: "0 0 10px" }}>
          {counts.ambiguous > 0 && <>{counts.ambiguous} track{counts.ambiguous === 1 ? "" : "s"} to review. </>}
          {counts.not_found > 0 && <>{counts.not_found} track{counts.not_found === 1 ? " was" : "s were"} searched before and nothing was found.</>}
        </p>
      )}
      {msg && <p style={{ fontSize: "var(--fs-xs)", margin: "0 0 10px", color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</p>}
      {albums.length === 0 ? (
        <p style={{ fontSize: "var(--fs-sm)", color: "var(--muted)", margin: 0 }}>
          {reviewQ.isLoading ? "Loading…" : "Nothing to review."}
        </p>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {albums.map((a) => (
            <div key={a.paths[0]} data-testid="cover-review-album"
              style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-control)", padding: "8px 10px" }}>
              <div style={{ fontSize: "var(--fs-xs)", marginBottom: 8, display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
                <span style={{ fontWeight: 500 }}>{a.album || a.title || a.paths[0]}</span>
                <span style={{ color: "var(--muted)" }}>{a.artist}</span>
                <span style={{ color: "var(--muted)" }}>
                  {a.paths.length} track{a.paths.length === 1 ? "" : "s"}
                </span>
                <button className="btn btn-ghost btn-sm" type="button" style={{ marginLeft: "auto" }} disabled={busy}
                  onClick={() => skip.mutate(a.paths)}>
                  None of these
                </button>
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {a.candidates.map((c) => (
                  <button key={c.image_url} type="button" className="btn btn-bare" disabled={busy}
                    title={`Use this cover: ${c.album}, ${c.artist}`}
                    aria-label={`Use the cover of ${c.album} by ${c.artist}`}
                    onClick={() => apply.mutate({ paths: a.paths, url: c.image_url })}
                    style={{ display: "flex", flexDirection: "column", alignItems: "flex-start", gap: 4, width: 104, padding: 0 }}>
                    <img src={c.thumb_url} alt="" width={104} height={104} loading="lazy"
                      style={{ borderRadius: "var(--radius-control)", objectFit: "cover", border: "1px solid var(--border)" }} />
                    <span style={{ fontSize: "var(--fs-xs)", lineHeight: 1.3, textAlign: "left", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", width: "100%" }}>{c.album}</span>
                    <span style={{ fontSize: "var(--fs-2xs)", color: "var(--muted)", textAlign: "left", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", width: "100%" }}>{c.artist}</span>
                  </button>
                ))}
              </div>
            </div>
          ))}
          {albums.length >= shown && (
            <button className="btn btn-ghost btn-sm" type="button" style={{ alignSelf: "flex-start" }}
              onClick={() => setShown((n) => n + PAGE)}>
              Show more
            </button>
          )}
        </div>
      )}
    </div>
  );
}
