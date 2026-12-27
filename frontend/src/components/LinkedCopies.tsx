import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { dryThenDo } from "./DedupWorkbench";

/** Duplicates → Linked copies (docs/plans/users-and-libraries.md, step 4).
 *  Copies of one song are linked, not deleted: the copy is hidden, its plays and
 *  ratings move to the song, and the link can be undone at any time. */

export type LinkedCopy = {
  id: number; file_path: string; title: string | null; artist: string | null;
  linked_reason: string | null; linked_at: string | null;
  canonical_id: number; canonical_path: string;
};

type DedupState = {
  copies?: LinkedCopy[];
  fingerprints?: { done: number; left: number; available: boolean; enabled: boolean };
  last_run?: { linked: number; groups: number; review: number; healed: number } | null;
};

const REASON: Record<string, string> = {
  isrc: "same ISRC", fingerprint: "same audio", manual: "linked by hand", swap: "swapped",
};

const mono = { fontSize: "var(--fs-xs)", color: "var(--muted)", overflow: "hidden",
  textOverflow: "ellipsis", whiteSpace: "nowrap" } as const;

export default function LinkedCopies() {
  const qc = useQueryClient();
  const [data, setData] = useState<DedupState>({});
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    try { setData((await api.get<DedupState>("/api/dedup")) ?? {}); }
    catch { /* keep last */ }
  }
  useEffect(() => {
    void load();
    const reload = () => { void load(); };
    window.addEventListener("dedup-changed", reload);
    return () => window.removeEventListener("dedup-changed", reload);
  }, []);

  async function run(fn: () => Promise<unknown>, ok: (r: unknown) => string) {
    setBusy(true);
    setMsg(null);
    try {
      const r = await fn();
      setMsg({ ok: true, text: ok(r) });
      await load();
      void qc.invalidateQueries({ queryKey: ["duplicates"] });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    } finally {
      setBusy(false);
    }
  }

  const copies = data.copies ?? [];
  const fp = data.fingerprints;
  const fpLine = !fp ? "" : !fp.available ? "Fingerprints off: fpcalc is not installed, so copies are linked by ISRC only."
    : !fp.enabled ? "Fingerprints are turned off (FINGERPRINT_ENABLED)."
    : fp.left > 0 ? `Fingerprinting: ${fp.done} done, ${fp.left} to go. Audio matches join in when it finishes.`
    : `Fingerprints: ${fp.done} files.`;

  return (
    <div className="card" style={{ marginBottom: 16 }}>
      <div className="section-label">
        <span>Linked copies</span>
        <span className="section-hint">{copies.length} hidden behind their song</span>
      </div>
      <div style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", marginBottom: 8 }}>
        Copies with the same ISRC or the same audio (and lengths within 2 s) are linked to the best
        file. They stay on disk, are hidden from the library, and their plays and ratings move to
        the song. {fpLine}
      </div>
      <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8, flexWrap: "wrap" }}>
        <button className="btn btn-ghost btn-sm" disabled={busy}
          onClick={() => run(() => api.post("/api/dedup/run"), (r) => {
            const x = r as { linked?: number; review?: number };
            return `${x.linked ?? 0} linked` + (x.review ? `, ${x.review} other cut(s) left for review` : "");
          })}>
          Link copies now
        </button>
        {msg && <span style={{ fontSize: "var(--fs-xs)", color: msg.ok ? "var(--muted)" : "var(--danger)" }}>{msg.text}</span>}
      </div>
      {copies.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {copies.map((c) => (
            <div key={c.id} style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: "var(--fs-sm)" }}>
                  {c.artist || "?"} – {c.title || "?"}
                  <span className="chip" style={{ marginLeft: 8 }}>{REASON[c.linked_reason ?? ""] ?? c.linked_reason}</span>
                </div>
                <div style={mono} title={c.canonical_path}>song: {c.canonical_path}</div>
                <div style={mono} title={c.file_path}>copy: {c.file_path}</div>
              </div>
              <button className="btn btn-ghost btn-sm" disabled={busy}
                onClick={() => run(() => api.post("/api/dedup/canonical", { track_id: c.id }), () => "Swapped")}>
                Use this copy
              </button>
              <button className="btn btn-ghost btn-sm" disabled={busy}
                onClick={() => run(() => api.post("/api/dedup/unlink", { copy_id: c.id }), () => "Unlinked")}>
                Unlink
              </button>
              <button className="btn btn-ghost btn-sm" disabled={busy}
                title="Keep the song's file and move this copy to the trash (recoverable)"
                onClick={() => run(() => dryThenDo("/api/dedup/keep", { keep: c.canonical_id },
                  "Keep the song's file and trash its copies"), (r) => r ? "Copies trashed" : "Nothing changed")}>
                Trash copies
              </button>
              <button className="btn btn-ghost btn-sm" disabled={busy}
                title="Move the song's file into the main folder, named by the path template"
                onClick={() => run(() => dryThenDo("/api/dedup/consolidate", { track_id: c.canonical_id },
                  "Move the song into the main folder"), (r) => r ? "Moved" : "Nothing changed")}>
                To main folder
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
