import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError } from "../lib/api";
import AddToPlaylistMenu from "./AddToPlaylistMenu";

/** The Library page's action bar for picked tracks: the rows ticked by hand, or
 *  every track the current filter shows ("Select all N"). Fills what they're
 *  missing (covers, lyrics, ISRCs, loudness, waveforms), fixes their tempo, edits
 *  their tags, rates them, adds them to a playlist or a library, or trashes them.
 *
 *  What writes to files or runs a while (web/api/bulk.py) runs in the background
 *  and shows in the sidebar's activity list; the bar asks first, saying how many
 *  tracks and whether the files change. Members get the marking and playlist
 *  actions only (the server refuses the rest). */

type Action = {
  key: string; label: string; body?: Record<string, unknown>;
  /** What the confirm says it does; none = runs at once (database only). */
  confirm?: string; danger?: boolean;
};

const FILL: Action[] = [
  { key: "covers", label: "Find covers", confirm: "Embeds a cover in each track that has none: the album's folder image, else a clear match from Deezer. Unclear albums wait for you in Settings → Covers." },
  { key: "lyrics", label: "Fetch lyrics", confirm: "Looks up lyrics on LRCLIB for each track that has none and stores them the way Settings → Lyrics says." },
  { key: "isrc", label: "Look up ISRCs", confirm: "Looks up each missing ISRC on Deezer and MusicBrainz and writes sure matches to the files. Unclear ones wait in Settings → ISRC." },
  { key: "loudness", label: "Measure loudness", confirm: "Decodes each track that has no loudness value yet. Heavy on the CPU; the files don't change." },
  { key: "waveforms", label: "Build waveforms", confirm: "Decodes each track that has no waveform yet. The files don't change." },
];
const TEMPO: Action[] = [
  { key: "reanalyze", label: "Re-analyse BPM", confirm: "Runs BPM detection again on these tracks (locked ones are left alone). Shows as a scan." },
  { key: "bpm_scale", label: "Halve BPM", body: { factor: 0.5 }, confirm: "Halves the BPM of each track, locks it and writes it to the file. For songs detected at double time." },
  { key: "bpm_scale", label: "Double BPM", body: { factor: 2 }, confirm: "Doubles the BPM of each track, locks it and writes it to the file. For songs detected at half time." },
  { key: "lock", label: "Lock BPM" },
  { key: "unlock", label: "Unlock BPM" },
];
const TRASH: Action = { key: "trash", label: "Move to trash", danger: true,
  confirm: "Moves the files to the trash (Settings → Trash empties it; until then they can be restored from Duplicates). Locked tracks are skipped." };

/** When the page is filtered to one of these, the fix for it is offered first. */
export const FIX_FOR_FILTER: Record<string, Action> = {
  no_art: FILL[0], no_lyrics: FILL[1], no_isrc: FILL[2], no_loudness: FILL[3],
  no_bpm: TEMPO[0], low_conf: TEMPO[0],
};

const TAG_FIELDS: [string, string][] = [
  ["artist", "Artist"], ["album_artist", "Album artist"], ["album", "Album"], ["year", "Year"], ["genre", "Genre"],
];

export default function BulkBar({ count, total, allMatching, resolvePaths, filter, isAdmin, hasOwnLibrary,
  onSelectAll, onClear, onDone }: {
  count: number;                 // ticked rows (ignored when allMatching)
  total: number;                 // tracks the filter shows
  allMatching: boolean;
  resolvePaths: () => Promise<string[]>;
  filter: string;
  isAdmin: boolean;
  hasOwnLibrary: boolean;
  onSelectAll: () => void;
  onClear: () => void;
  onDone: (started: boolean) => void;
}) {
  const n = allMatching ? Math.min(total, 5000) : count;
  const [menuOpen, setMenuOpen] = useState(false);
  const [confirm, setConfirm] = useState<Action | null>(null);
  const [tagsOpen, setTagsOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  // The picked paths, for the playlist menu (which needs them up front).
  const [paths, setPaths] = useState<string[] | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  // A new pick needs its paths again; the last result stays until the next action.
  useEffect(() => { setPaths(null); }, [count, allMatching, total]);
  useEffect(() => {
    if (!menuOpen) return;
    setMsg(null);
    let live = true;
    void resolvePaths().then((p) => { if (live) setPaths(p); });
    const onDown = (e: MouseEvent) => {
      // The playlist popover is portaled to <body>: clicks in it aren't "outside".
      const t = e.target as HTMLElement;
      if (menuRef.current && !menuRef.current.contains(t) && !t.closest?.("[data-add-to-playlist]")) setMenuOpen(false);
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setMenuOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { live = false; document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
    // resolvePaths changes identity every render; the selection itself is in the deps above.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [menuOpen]);

  async function run(fn: (paths: string[]) => Promise<{ ok: boolean; text: string; started?: boolean }>) {
    setBusy(true);
    setMsg(null);
    try {
      const p = await resolvePaths();
      if (!p.length) { setMsg({ ok: true, text: "No tracks picked." }); return; }
      const res = await fn(p);
      setMsg(res);
      onDone(!!res.started);
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError || e instanceof Error ? e.message : "Failed" });
    } finally {
      setBusy(false);
      setMenuOpen(false);
      setConfirm(null);
      setTagsOpen(false);
    }
  }

  const tracks = (k: number) => `${k} track${k === 1 ? "" : "s"}`;
  const bulk = (a: Action, extra?: Record<string, unknown>) => run(async (p) => {
    const r = await api.post<{ started?: string; changed?: number }>("/api/tracks/bulk", { action: a.key, paths: p, ...a.body, ...extra });
    if (r.started) return { ok: true, started: true, text: `${a.label}: started on ${tracks(p.length)}. Progress shows in the activity list.` };
    return { ok: true, text: `${a.label}: ${tracks(r.changed ?? 0)} changed.` };
  });
  const mark = (body: Record<string, unknown>, what: string) => run(async (p) => {
    const r = await api.post<{ changed: number }>("/api/tracks/bulk/mark", { paths: p, ...body });
    return { ok: true, text: `${what}: ${tracks(r.changed)}.` };
  });
  const toLibrary = (action: "add" | "remove") => run(async (p) => {
    const r = await api.post<{ changed?: number }>("/api/library/items", { paths: p, action });
    return { ok: true, text: `${action === "add" ? "Added to" : "Removed from"} your library: ${tracks(r.changed ?? 0)}.` };
  });
  const choose = (a: Action) => { setMenuOpen(false); if (a.confirm) setConfirm(a); else void bulk(a); };

  const fix = isAdmin ? FIX_FOR_FILTER[filter] : undefined;
  const item = (a: Action) => (
    <button key={a.label} type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
      style={a.danger ? { color: "var(--err-fg)" } : undefined} onClick={() => choose(a)}>
      {a.label}{a.confirm ? "…" : ""}
    </button>
  );

  return (
    <div className="bulk-bar card" role="region" aria-label="Picked tracks">
      <span className="bulk-count">
        <b style={{ fontFamily: "var(--mono)" }}>{n}</b> {n === 1 ? "track" : "tracks"} picked
        {allMatching && total > 5000 && <span style={{ color: "var(--muted)" }}> (the first 5000 of {total})</span>}
      </span>
      {!allMatching && total > count && (
        <button type="button" className="btn btn-bare btn-sm" onClick={onSelectAll}>Pick all {total}</button>
      )}
      <button type="button" className="btn btn-bare btn-sm" onClick={onClear}>Clear</button>
      <div style={{ flex: 1 }} />
      {fix && (
        <button type="button" className="btn btn-primary btn-sm" disabled={busy || !n} onClick={() => choose(fix)}>
          {fix.label}…
        </button>
      )}
      <div ref={menuRef} style={{ position: "relative" }}>
        <button type="button" className="btn btn-sm" aria-haspopup="menu" aria-expanded={menuOpen} disabled={busy || !n}
          onClick={() => setMenuOpen((o) => !o)}>
          {busy ? "Working…" : "Actions"}
          <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" style={{ marginLeft: 6 }}><path d="M6 9l6 6 6-6" /></svg>
        </button>
        {menuOpen && (
          <div className="bulk-menu" role="menu" aria-label="Actions for the picked tracks">
            {isAdmin && <>
              <div className="filter-more-title">Fill what's missing</div>
              {FILL.map(item)}
              <div className="filter-more-title">Tempo</div>
              {TEMPO.map(item)}
              <div className="filter-more-title">Tags</div>
              <button type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
                onClick={() => { setMenuOpen(false); setTagsOpen(true); }}>Edit tags…</button>
            </>}
            <div className="filter-more-title">Rate</div>
            <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginBottom: 6 }}>
              {[1, 2, 3, 4, 5].map((r) => (
                <button key={r} type="button" role="menuitem" className="btn btn-ghost btn-sm" disabled={busy}
                  aria-label={`Rate ${r} stars`} onClick={() => void mark({ rating: r }, `Rated ${r}★`)}>{r}★</button>
              ))}
              <button type="button" role="menuitem" className="btn btn-ghost btn-sm" disabled={busy}
                onClick={() => void mark({ rating: null }, "Rating cleared")}>Clear</button>
            </div>
            <button type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
              onClick={() => void mark({ disliked: true }, "Disliked")}>Dislike</button>
            <button type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
              onClick={() => void mark({ disliked: false }, "Dislike removed")}>Remove dislike</button>
            <div className="filter-more-title">Organise</div>
            <div data-add-to-playlist>
              {paths
                ? <AddToPlaylistMenu paths={paths} label="Add to playlist…" heading={`Add ${tracks(paths.length)} to`}
                    className="bulk-menu-item" title="Add the picked tracks to a playlist" />
                : <span className="bulk-menu-item" style={{ color: "var(--muted)" }}>Add to playlist…</span>}
            </div>
            {hasOwnLibrary && <>
              <button type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
                onClick={() => void toLibrary("add")}>Add to my library</button>
              <button type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
                onClick={() => void toLibrary("remove")}>Remove from my library</button>
            </>}
            {isAdmin && <>
              <div className="filter-more-title">Remove</div>
              {item(TRASH)}
            </>}
          </div>
        )}
      </div>
      {msg && (
        <span role="status" style={{ flexBasis: "100%", fontSize: 12, color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</span>
      )}

      {confirm && createPortal(
        <div role="dialog" aria-modal="true" aria-label={confirm.label} onClick={() => { if (!busy) setConfirm(null); }}
          style={{ position: "fixed", inset: 0, zIndex: 200, background: "rgba(0,0,0,0.55)", display: "grid", placeItems: "center", padding: 16 }}>
          <div className="card" onClick={(e) => e.stopPropagation()} style={{ maxWidth: 440, width: "100%" }}>
            <div style={{ fontWeight: 600, fontSize: 16 }}>{confirm.label}: {tracks(n)}?</div>
            <p style={{ fontSize: 13, color: "var(--muted)", margin: "8px 0 16px", lineHeight: 1.5 }}>{confirm.confirm}</p>
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => setConfirm(null)}>Cancel</button>
              <button type="button" className={"btn btn-sm " + (confirm.danger ? "btn-danger" : "btn-primary")} disabled={busy}
                onClick={() => void bulk(confirm)}>
                {busy ? "Starting…" : confirm.label}
              </button>
            </div>
          </div>
        </div>,
        document.body,
      )}

      {tagsOpen && <TagDialog count={n} busy={busy} onCancel={() => setTagsOpen(false)}
        onApply={(fields) => void bulk({ key: "tags", label: "Edit tags" }, { fields })} />}
    </div>
  );
}

/** Set the same tags on every picked track. Only the ticked fields change; an
 *  empty ticked field clears that tag. */
function TagDialog({ count, busy, onCancel, onApply }: {
  count: number; busy: boolean; onCancel: () => void; onApply: (fields: Record<string, string>) => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [on, setOn] = useState<Record<string, boolean>>({});
  const fields = Object.fromEntries(TAG_FIELDS.filter(([k]) => on[k]).map(([k]) => [k, values[k] ?? ""]));
  const year = fields.year;
  const yearBad = year != null && year !== "" && !/^\d{4}$/.test(year);
  return createPortal(
    <div role="dialog" aria-modal="true" aria-label="Edit tags" onClick={() => { if (!busy) onCancel(); }}
      style={{ position: "fixed", inset: 0, zIndex: 200, background: "rgba(0,0,0,0.55)", display: "grid", placeItems: "center", padding: 16 }}>
      <form className="card" onClick={(e) => e.stopPropagation()} style={{ maxWidth: 460, width: "100%" }}
        onSubmit={(e) => { e.preventDefault(); if (Object.keys(fields).length && !yearBad) onApply(fields); }}>
        <div style={{ fontWeight: 600, fontSize: 16 }}>Edit tags of {count} track{count === 1 ? "" : "s"}</div>
        <p style={{ fontSize: 13, color: "var(--muted)", margin: "6px 0 14px", lineHeight: 1.5 }}>
          Tick the tags to set. Each picked file gets the same value; an empty field clears the tag. The other tags stay as they are.
        </p>
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {TAG_FIELDS.map(([k, label]) => (
            <div key={k} style={{ display: "grid", gridTemplateColumns: "20px 110px 1fr", alignItems: "center", gap: 8, fontSize: 13 }}>
              <input type="checkbox" checked={!!on[k]} aria-label={`Set ${label}`} onChange={(e) => setOn({ ...on, [k]: e.target.checked })} />
              <span>{label}</span>
              <input type="text" value={values[k] ?? ""} aria-label={label} inputMode={k === "year" ? "numeric" : undefined}
                onChange={(e) => { setValues({ ...values, [k]: e.target.value }); setOn({ ...on, [k]: true }); }} />
            </div>
          ))}
        </div>
        {yearBad && <p style={{ fontSize: 12, color: "var(--err-fg)", margin: "8px 0 0" }}>Year must be four digits.</p>}
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 16 }}>
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onCancel}>Cancel</button>
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !Object.keys(fields).length || yearBad}>
            {busy ? "Starting…" : "Write tags"}
          </button>
        </div>
      </form>
    </div>,
    document.body,
  );
}
