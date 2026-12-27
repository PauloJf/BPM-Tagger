import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";

/** Settings → Library & scanning → Undo: the recent batch changes made from the
 *  Library page's Select bar and by the cover job (tags, file-name tags, halved or
 *  doubled tempos, locks, review flags, covers), each with what the tracks had
 *  before, to put one back (web/api/bulk.py). The newest 30 are kept. */

type Batch = { id: number; action: string; label: string; created_at: string; status: "open" | "done" | "undone"; tracks: number };

function when(iso: string) {
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function UndoCard() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const historyQ = useQuery({
    queryKey: ["bulk-undo"],
    queryFn: () => api.get<{ batches: Batch[]; running: boolean }>("/api/tracks/bulk/undo"),
    refetchInterval: (q) => (q.state.data?.running || q.state.data?.batches.some((b) => b.status === "open") ? 2000 : false),
  });
  const undo = useMutation({
    mutationFn: (id: number) => api.post(`/api/tracks/bulk/undo/${id}`),
    onSuccess: () => {
      setMsg({ ok: true, text: "Putting the tracks back. Progress shows in the activity list." });
      void qc.invalidateQueries({ queryKey: ["bulk-undo"] });
      void qc.invalidateQueries({ queryKey: ["tracks"] });
      void qc.invalidateQueries({ queryKey: ["activity"] });
    },
    onError: (e) => setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" }),
  });
  const batches = historyQ.data?.batches ?? [];
  const running = !!historyQ.data?.running;

  return (
    <div id="sec-undo" className="settings-card card">
      <div className="settings-card-header">
        <h2>Undo</h2>
        <p>
          Changes made to many tracks at once (tags, tags from file names, halved or doubled tempos, locks,
          review flags and added covers) remember what the tracks had before, so you can put them back.
          Lyrics, ISRCs and trashed files aren't listed: the trash restores files, and the others only fill what was missing.
        </p>
      </div>
      {msg && <p style={{ fontSize: "var(--fs-xs)", margin: "0 0 10px", color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</p>}
      {batches.length === 0 ? (
        <p style={{ fontSize: "var(--fs-sm)", color: "var(--muted)", margin: 0 }}>{historyQ.isLoading ? "Loading…" : "No recent changes."}</p>
      ) : (
        <div style={{ display: "flex", flexDirection: "column" }}>
          {batches.map((b) => (
            <div key={b.id} data-testid="undo-batch"
              style={{ display: "flex", alignItems: "center", gap: 10, padding: "6px 0", borderTop: "1px solid var(--border)", fontSize: "var(--fs-sm)" }}>
              <span style={{ fontWeight: 500 }}>{b.label}</span>
              <span style={{ color: "var(--muted)", fontSize: "var(--fs-xs)" }}>
                {b.tracks} track{b.tracks === 1 ? "" : "s"}
              </span>
              <span style={{ color: "var(--muted)", fontSize: "var(--fs-xs)" }}>{when(b.created_at)}</span>
              <span style={{ marginLeft: "auto" }}>
                {b.status === "undone" ? <span style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>Undone</span>
                  : b.status === "open" ? <span style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>Running…</span>
                  : <button type="button" className="btn btn-ghost btn-sm" disabled={running || undo.isPending}
                      onClick={() => undo.mutate(b.id)}>Undo</button>}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
