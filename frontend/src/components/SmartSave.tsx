import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";

/** The Library view's URL parameters a smart playlist keeps (see the server's
 *  _smart_rule): its filters, search, tempo, genre, decade, sort and library. */
export function smartRule(params: URLSearchParams): Record<string, unknown> {
  const rule: Record<string, unknown> = {};
  for (const key of ["filter", "q", "genre", "decade", "sort", "library", "account", "stale_days"]) {
    const v = params.get(key);
    if (v) rule[key] = v;
  }
  const bpm = params.get("bpm");
  if (bpm) {
    rule.bpm = Number(bpm);
    rule.tol = Number(params.get("bpm_tol") || 5);
    rule.cadence = params.get("bpm_cadence") === "1";
  }
  return rule;
}

/** A smart playlist's stored rule back as the Library page's URL query. */
export function ruleToSearch(raw: string | null | undefined): string {
  let rule: Record<string, unknown> = {};
  try { rule = JSON.parse(raw || "{}"); } catch { /* an unreadable rule opens the whole library */ }
  const sp = new URLSearchParams();
  for (const key of ["filter", "q", "genre", "decade", "sort", "library", "account", "stale_days"]) {
    if (rule[key] != null && rule[key] !== "") sp.set(key, String(rule[key]));
  }
  if (rule.bpm != null) {
    sp.set("bpm", String(rule.bpm));
    sp.set("bpm_tol", String(rule.tol ?? 5));
    if (rule.cadence) sp.set("bpm_cadence", "1");
  }
  return sp.toString();
}

/** "Save as smart playlist": a playlist that keeps the current Library view and
 *  follows it as the library changes. */
export default function SmartSave({ params, onSaved }: { params: URLSearchParams; onSaved?: () => void }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState<{ id: number; name: string; count: number } | null>(null);

  async function save() {
    if (!name.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      const r = await api.post<{ playlist: { id: number; name: string; have_count?: number } }>(
        "/api/playlists", { source: "smart", name: name.trim(), rule: smartRule(params) });
      setSaved({ id: r.playlist.id, name: r.playlist.name, count: r.playlist.have_count ?? 0 });
      setOpen(false);
      setName("");
      onSaved?.();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <span style={{ display: "inline-flex", gap: 8, alignItems: "center" }}>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setOpen(true); setSaved(null); }}
          title="A playlist that keeps this view and updates itself as the library changes">
          Save as smart playlist
        </button>
        {saved && (
          <span style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }} role="status">
            Saved <Link to={`/playlist?id=${saved.id}`}>{saved.name}</Link> ({saved.count} tracks)
          </span>
        )}
      </span>
    );
  }
  return (
    <form
      style={{ display: "inline-flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}
      onSubmit={(e) => { e.preventDefault(); void save(); }}
    >
      <input
        type="text"
        autoFocus
        aria-label="Smart playlist name"
        placeholder="Playlist name"
        value={name}
        maxLength={200}
        onChange={(e) => setName(e.target.value)}
        style={{ fontSize: "var(--fs-xs)", width: 180 }}
      />
      <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !name.trim()}>Save</button>
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setOpen(false); setErr(null); }}>Cancel</button>
      {err && <span style={{ fontSize: "var(--fs-xs)", color: "var(--danger)" }} role="alert">{err}</span>}
    </form>
  );
}
