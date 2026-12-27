import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";

/** Duplicates workbench (docs/plans/users-and-libraries.md, step 7): the actions
 *  that move files. Each one asks the server for a dry run first and shows it
 *  before anything happens. Trashed files are listed here and can be put back. */

export type DrySummary = {
  files?: number; bytes?: number; locked?: number; libraries?: number;
  groups?: number; moves?: number; already?: boolean; to?: string | null;
};

export function fmtBytes(n = 0): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)} MB`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} kB`;
  return `${n} B`;
}

/** The dry run in one sentence. */
export function describeDry(d: DrySummary): string {
  const parts: string[] = [];
  if (d.groups != null) parts.push(`${d.groups} song${d.groups === 1 ? "" : "s"}`);
  if (d.files != null) parts.push(`${d.files} file${d.files === 1 ? "" : "s"} to the trash (${fmtBytes(d.bytes)})`);
  if (d.moves) parts.push(`move to ${d.to}`);
  if (d.locked) parts.push(`${d.locked} locked file${d.locked === 1 ? "" : "s"} skipped`);
  if (d.libraries) parts.push(`${d.libraries} account${d.libraries === 1 ? " keeps" : "s keep"} the song in their library`);
  return parts.join(", ");
}

/** Dry run, confirm, act. Returns the action's answer, or null when cancelled
 *  or there was nothing to do. */
export async function dryThenDo(url: string, body: Record<string, unknown>, verb: string): Promise<DrySummary | null> {
  const dry = await api.post<DrySummary>(url, { ...body, dry_run: true });
  if (!dry || (dry.files === 0 && !dry.moves)) {
    window.alert(dry?.already ? "Already in the main folder." : `Nothing to do${dry?.locked ? ` (${dry.locked} locked)` : ""}.`);
    return null;
  }
  if (!window.confirm(`${verb}?\n\n${describeDry(dry)}\n\nTrashed files can be put back from the Trash list until you purge it.`))
    return null;
  const done = await api.post<DrySummary>(url, body);
  window.dispatchEvent(new Event("dedup-changed"));
  return done;
}

type TrashItem = { id: number; original_path: string; size: number; reason: string; trashed_at: string; title: string | null; artist: string | null };

const mono = { fontSize: "var(--fs-xs)", color: "var(--muted)", overflow: "hidden",
  textOverflow: "ellipsis", whiteSpace: "nowrap" } as const;

export function CleanupCard() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  async function run() {
    setBusy(true); setMsg(null);
    try {
      const r = await dryThenDo("/api/dedup/cleanup", {}, "Keep the song's file in every linked group and trash the copies");
      if (r) setMsg({ ok: true, text: `${(r as { trashed?: number }).trashed ?? 0} file(s) moved to the trash` });
      void qc.invalidateQueries({ queryKey: ["duplicates"] });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    } finally { setBusy(false); }
  }
  return (
    <div className="card" style={{ marginBottom: 16 }}>
      <div className="section-label"><span>Clean up</span><span className="section-hint">frees disk space</span></div>
      <div style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", marginBottom: 8 }}>
        Linked copies still take disk space. This keeps the song's file in every linked group and moves the
        copies to the trash. You see what it will do first; locked files are skipped.
      </div>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => void run()}>Keep the best copy everywhere…</button>
        {msg && <span style={{ fontSize: "var(--fs-xs)", color: msg.ok ? "var(--muted)" : "var(--danger)" }}>{msg.text}</span>}
      </div>
    </div>
  );
}

export function TrashCard() {
  const [items, setItems] = useState<TrashItem[]>([]);
  const [err, setErr] = useState<string | null>(null);
  async function load() {
    try { setItems((await api.get<{ items: TrashItem[] }>("/api/dedup/trash"))?.items ?? []); }
    catch { /* keep last */ }
  }
  useEffect(() => {
    void load();
    const reload = () => { void load(); };
    window.addEventListener("dedup-changed", reload);
    return () => window.removeEventListener("dedup-changed", reload);
  }, []);
  async function restore(id: number) {
    setErr(null);
    try {
      await api.post("/api/dedup/trash/restore", { id });
      window.dispatchEvent(new Event("dedup-changed"));
    } catch (e) { setErr(e instanceof Error ? e.message : "Restore failed"); }
  }
  if (items.length === 0) return null;
  return (
    <div className="card" style={{ marginBottom: 16 }}>
      <div className="section-label">
        <span>Trash</span>
        <span className="section-hint">{items.length} file{items.length === 1 ? "" : "s"}, {fmtBytes(items.reduce((a, i) => a + (i.size || 0), 0))}, purge in Settings</span>
      </div>
      {err && <div style={{ color: "var(--danger)", fontSize: "var(--fs-xs)", marginBottom: 6 }}>{err}</div>}
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        {items.map((i) => (
          <div key={i.id} style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontSize: "var(--fs-sm)" }}>{i.artist || "?"} – {i.title || "?"} <span className="chip" style={{ marginLeft: 6 }}>{i.reason}</span></div>
              <div style={mono} title={i.original_path}>{i.original_path}</div>
            </div>
            <button className="btn btn-ghost btn-sm" onClick={() => void restore(i.id)}>Restore</button>
          </div>
        ))}
      </div>
    </div>
  );
}
