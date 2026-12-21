import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, getCsrfToken } from "../lib/api";
import AddToPlaylistMenu from "./AddToPlaylistMenu";

/** The Library page's action bar for picked tracks: the rows ticked by hand, or
 *  every track the current filter shows ("Select all N"). Fills what they're
 *  missing (covers, lyrics, ISRCs, loudness, waveforms), fixes their tempo, edits
 *  their tags or reads them from the file names, sends them to Review, rates
 *  them, adds them to a playlist or a library, exports them, or trashes them.
 *
 *  What writes to files or runs a while (web/api/bulk.py) runs in the background
 *  and shows in the sidebar's activity list; the bar asks first, saying how many
 *  tracks and albums and whether the files change, offers to stop a running task
 *  and to undo what can be put back. Members get the marking, playlist and export
 *  actions only (the server refuses the rest). */

type Action = {
  key: string; label: string; body?: Record<string, unknown>;
  /** What the confirm says it does; none = runs at once (database only). */
  confirm?: string; danger?: boolean;
  /** Opens a dialog instead of running (tags, file names). */
  dialog?: "tags" | "names";
};

const FILL: Action[] = [
  { key: "covers", label: "Find covers", confirm: "Embeds a cover in each track that has none: the album's folder image, else a clear match from Deezer. Unclear albums wait for you in Settings → Covers. Can be undone." },
  { key: "lyrics", label: "Fetch lyrics", confirm: "Looks up lyrics on LRCLIB for each track that has none and stores them the way Settings → Lyrics says." },
  { key: "isrc", label: "Look up ISRCs", confirm: "Looks up each missing ISRC on Deezer and MusicBrainz and writes sure matches to the files. Unclear ones wait in Settings → ISRC." },
  { key: "loudness", label: "Measure loudness", confirm: "Decodes each track that has no loudness value yet. Heavy on the CPU; the files don't change." },
  { key: "waveforms", label: "Build waveforms", confirm: "Decodes each track that has no waveform yet. The files don't change." },
];
const TEMPO: Action[] = [
  { key: "reanalyze", label: "Re-analyse BPM", confirm: "Runs BPM detection again on these tracks (locked ones are left alone). Shows as a scan." },
  { key: "bpm_scale", label: "Halve BPM", body: { factor: 0.5 }, confirm: "Halves the BPM of each track, locks it and writes it to the file. For songs detected at double time. Can be undone." },
  { key: "bpm_scale", label: "Double BPM", body: { factor: 2 }, confirm: "Doubles the BPM of each track, locks it and writes it to the file. For songs detected at half time. Can be undone." },
  { key: "lock", label: "Lock BPM" },
  { key: "unlock", label: "Unlock BPM" },
];
const REVIEW: Action[] = [
  { key: "review", label: "Send to Review" },
  { key: "unreview", label: "Clear review" },
];
const NAMES: Action = { key: "names", label: "Tags from file names", dialog: "names" };
const UNPLAYLIST: Action = { key: "remove_playlists", label: "Remove from every playlist",
  confirm: "Takes the tracks out of every local playlist. Navidrome and smart playlists follow their own source and rule. This can't be undone." };
const TRASH: Action = { key: "trash", label: "Move to trash", danger: true,
  confirm: "Moves the files to the trash (Settings → Trash empties it; until then they can be restored from Duplicates). Locked tracks are skipped." };

/** When the page is filtered to one of these, the fix for it is offered first. */
export const FIX_FOR_FILTER: Record<string, Action> = {
  no_art: FILL[0], no_lyrics: FILL[1], no_isrc: FILL[2], no_loudness: FILL[3],
  no_bpm: TEMPO[0], low_conf: TEMPO[0], disagree: REVIEW[0], missing_tags: NAMES,
  disliked_playlisted: UNPLAYLIST,
};

/** Background tasks the bar can stop (the scan behind "Re-analyse" stops from the scan banner). */
const STOPPABLE = new Set(["cover-fill", "lyrics-fill", "isrc-fill", "loudness-fill", "waveform-fill",
  "tag-edit", "name-tags", "bpm-scale", "trash"]);

const TAG_FIELDS: [string, string][] = [
  ["artist", "Artist"], ["album_artist", "Album artist"], ["album", "Album"], ["year", "Year"], ["genre", "Genre"],
];

type Msg = { ok: boolean; text: string; started?: string; undo?: number | null; stopping?: boolean };

/** Download the picked tracks as an m3u file. */
async function exportM3u(paths: string[]) {
  const resp = await fetch("/api/tracks/bulk/export", {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
    body: JSON.stringify({ paths, name: "picked tracks" }),
  });
  if (!resp.ok) throw new Error(`Export failed (HTTP ${resp.status})`);
  const url = URL.createObjectURL(await resp.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = "picked tracks.m3u";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function BulkBar({ count, total, allMatching, resolvePaths, filter, isAdmin, hasOwnLibrary,
  accounts = [], onSelectAll, onClear, onDone }: {
  count: number;                 // ticked rows (ignored when allMatching)
  total: number;                 // tracks the filter shows
  allMatching: boolean;
  resolvePaths: () => Promise<string[]>;
  filter: string;
  isAdmin: boolean;
  hasOwnLibrary: boolean;
  /** Admin: the accounts whose library the picked tracks can be added to. */
  accounts?: { id: number; username: string }[];
  onSelectAll: () => void;
  onClear: () => void;
  onDone: (started: boolean) => void;
}) {
  const n = allMatching ? Math.min(total, 5000) : count;
  const [menuOpen, setMenuOpen] = useState(false);
  const [confirm, setConfirm] = useState<Action | null>(null);
  const [dialog, setDialog] = useState<"tags" | "names" | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg | null>(null);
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

  // A started job runs in the background: watch it, and when it ends, show the
  // tracks as they are now (new tags, tempos, covers) and drop the Stop button.
  const watching = msg?.started;
  useEffect(() => {
    if (!watching) return;
    const id = watching.replace(/-fill$/, "");
    let live = true;
    const timer = window.setInterval(() => {
      void Promise.resolve(api.get<{ items: { id: string }[] }>("/api/activity")).then((a) => {
        if (!live || a.items.some((i) => i.id === id)) return;
        setMsg((m) => m && m.started === watching ? {
          ...m, started: undefined, stopping: false,
          text: watching === "undo" ? "Undone: the tracks are back as they were."
            : m.stopping ? "Stopped." : m.text.replace(/: started on (.*?)\..*$/, ": done on $1."),
        } : m);
        onDone(false);
      }).catch(() => { /* the next tick tries again */ });
    }, 1500);
    return () => { live = false; window.clearInterval(timer); };
    // onDone is a fresh closure each render; the job is what matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [watching]);

  async function run(fn: (paths: string[]) => Promise<Msg>) {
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
      setDialog(null);
    }
  }

  const tracks = (k: number) => `${k} track${k === 1 ? "" : "s"}`;
  const bulk = (a: Action, extra?: Record<string, unknown>) => run(async (p) => {
    const r = await api.post<{ started?: string; changed?: number; undo_id?: number | null }>(
      "/api/tracks/bulk", { action: a.key, paths: p, ...a.body, ...extra });
    if (r.started) return { ok: true, started: r.started, undo: r.undo_id,
      text: `${a.label}: started on ${tracks(p.length)}. Progress shows in the activity list.` };
    return { ok: true, undo: r.undo_id, text: `${a.label}: ${tracks(r.changed ?? 0)} changed.` };
  });
  const mark = (body: Record<string, unknown>, what: string) => run(async (p) => {
    const r = await api.post<{ changed: number }>("/api/tracks/bulk/mark", { paths: p, ...body });
    return { ok: true, text: `${what}: ${tracks(r.changed)}.` };
  });
  const toLibrary = (action: "add" | "remove", owner?: { id: number; username: string }) => run(async (p) => {
    const r = await api.post<{ changed?: number }>("/api/library/items",
      { paths: p, action, ...(owner ? { owner: `player:${owner.id}` } : {}) });
    const whose = owner ? `${owner.username}'s library` : "your library";
    return { ok: true, text: `${action === "add" ? "Added to" : "Removed from"} ${whose}: ${tracks(r.changed ?? 0)}.` };
  });
  const choose = (a: Action) => {
    setMenuOpen(false);
    if (a.dialog) setDialog(a.dialog);
    else if (a.confirm) setConfirm(a);
    else void bulk(a);
  };

  async function stop(job: string) {
    try {
      await api.post("/api/tracks/bulk/cancel", { job });
      // What it changed so far can still be undone.
      setMsg((m) => ({ ok: true, text: "Stopping after the track it is on.", undo: m?.undo, started: m?.started, stopping: true }));
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    }
  }
  async function undo(id: number) {
    try {
      await api.post(`/api/tracks/bulk/undo/${id}`);
      setMsg({ ok: true, started: "undo", text: "Undoing: the tracks are being put back. Progress shows in the activity list." });
      onDone(true);
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    }
  }

  const fix = isAdmin ? FIX_FOR_FILTER[filter] : undefined;
  const item = (a: Action) => (
    <button key={a.label} type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
      style={a.danger ? { color: "var(--err-fg)" } : undefined} onClick={() => choose(a)}>
      {a.label}{a.confirm || a.dialog ? "…" : ""}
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
          {fix.label}{fix.confirm || fix.dialog ? "…" : ""}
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
                onClick={() => { setMenuOpen(false); setDialog("tags"); }}>Edit tags…</button>
              {item(NAMES)}
              <div className="filter-more-title">Review</div>
              {REVIEW.map(item)}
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
            {isAdmin && item(UNPLAYLIST)}
            {hasOwnLibrary && <>
              <button type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
                onClick={() => void toLibrary("add")}>Add to my library</button>
              <button type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
                onClick={() => void toLibrary("remove")}>Remove from my library</button>
            </>}
            {isAdmin && accounts.map((a) => (
              <button key={a.id} type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
                onClick={() => void toLibrary("add", a)}>Add to {a.username}'s library</button>
            ))}
            <button type="button" role="menuitem" className="bulk-menu-item" disabled={busy}
              onClick={() => void run(async (p) => { await exportM3u(p); return { ok: true, text: `Exported ${tracks(p.length)} as an m3u playlist.` }; })}>
              Export as m3u
            </button>
            {isAdmin && <>
              <div className="filter-more-title">Remove</div>
              {item(TRASH)}
            </>}
          </div>
        )}
      </div>
      {msg && (
        <span role="status" style={{ flexBasis: "100%", fontSize: 12, color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)", display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          {msg.text}
          {msg.started && !msg.stopping && STOPPABLE.has(msg.started) && (
            <button type="button" className="btn btn-bare btn-sm" onClick={() => void stop(msg.started!)}>Stop</button>
          )}
          {msg.undo != null && !msg.started && (
            <button type="button" className="btn btn-bare btn-sm" title="Put back what this changed (Settings → Library & scanning → Undo lists recent changes)"
              onClick={() => void undo(msg.undo!)}>Undo</button>
          )}
        </span>
      )}

      {confirm && <ConfirmDialog action={confirm} n={n} busy={busy} resolvePaths={resolvePaths}
        onCancel={() => setConfirm(null)} onGo={() => void bulk(confirm)} />}

      {dialog === "tags" && <TagDialog count={n} busy={busy} onCancel={() => setDialog(null)}
        onApply={(fields) => void bulk({ key: "tags", label: "Edit tags" }, { fields })} />}
      {dialog === "names" && <NamesDialog count={n} busy={busy} resolvePaths={resolvePaths} onCancel={() => setDialog(null)}
        onApply={(pattern) => void bulk(NAMES, { pattern })} />}
    </div>
  );
}

function Modal({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  return createPortal(
    <div role="dialog" aria-modal="true" aria-label={label} onClick={onClose}
      style={{ position: "fixed", inset: 0, zIndex: 200, background: "rgba(0,0,0,0.55)", display: "grid", placeItems: "center", padding: 16 }}>
      {children}
    </div>,
    document.body,
  );
}

/** "Halve BPM: 40 tracks?" with what it does, and what the pick covers: albums,
 *  and locked tracks an action skips. */
function ConfirmDialog({ action, n, busy, resolvePaths, onCancel, onGo }: {
  action: Action; n: number; busy: boolean; resolvePaths: () => Promise<string[]>; onCancel: () => void; onGo: () => void;
}) {
  const [info, setInfo] = useState<{ tracks: number; albums: number; locked: number } | null>(null);
  useEffect(() => {
    let live = true;
    void resolvePaths()
      .then((p) => api.post<{ tracks: number; albums: number; locked: number }>("/api/tracks/bulk/preview", { paths: p }))
      .then((r) => { if (live && r && typeof r.tracks === "number") setInfo(r); })
      .catch(() => undefined);
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const skipsLocked = ["trash", "reanalyze"].includes(action.key);
  return (
    <Modal label={action.label} onClose={() => { if (!busy) onCancel(); }}>
      <div className="card" onClick={(e) => e.stopPropagation()} style={{ maxWidth: 440, width: "100%" }}>
        <div style={{ fontWeight: 600, fontSize: 16 }}>{action.label}: {n} track{n === 1 ? "" : "s"}?</div>
        {info && (
          <p style={{ fontSize: 12, color: "var(--text)", margin: "6px 0 0" }} data-testid="bulk-preview">
            {info.tracks} track{info.tracks === 1 ? "" : "s"} across {info.albums} album{info.albums === 1 ? "" : "s"}
            {skipsLocked && info.locked > 0 ? `; ${info.locked} locked, skipped` : ""}.
          </p>
        )}
        <p style={{ fontSize: 13, color: "var(--muted)", margin: "8px 0 16px", lineHeight: 1.5 }}>{action.confirm}</p>
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onCancel}>Cancel</button>
          <button type="button" className={"btn btn-sm " + (action.danger ? "btn-danger" : "btn-primary")} disabled={busy}
            onClick={onGo}>
            {busy ? "Starting…" : action.label}
          </button>
        </div>
      </div>
    </Modal>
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
  return (
    <Modal label="Edit tags" onClose={() => { if (!busy) onCancel(); }}>
      <form className="card" onClick={(e) => e.stopPropagation()} style={{ maxWidth: 460, width: "100%" }}
        onSubmit={(e) => { e.preventDefault(); if (Object.keys(fields).length && !yearBad) onApply(fields); }}>
        <div style={{ fontWeight: 600, fontSize: 16 }}>Edit tags of {count} track{count === 1 ? "" : "s"}</div>
        <p style={{ fontSize: 13, color: "var(--muted)", margin: "6px 0 14px", lineHeight: 1.5 }}>
          Tick the tags to set. Each picked file gets the same value; an empty field clears the tag. The other tags stay as they are. Can be undone.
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
    </Modal>
  );
}

const NAME_PRESETS = ["{Artist} - {Title}", "{TrackNo} - {Title}", "{AlbumArtist}/{Album}/{TrackNo} - {Title}",
  "{Artist}/{Album}/{TrackNo} {Title}"];
const FIELD_LABEL: Record<string, string> = { artist: "Artist", album_artist: "Album artist", album: "Album",
  title: "Title", track_no: "Track", disc_no: "Disc", year: "Year", genre: "Genre" };

/** Read tags out of the file names and folders with a pattern, previewed on the
 *  first few picked tracks before anything is written. */
function NamesDialog({ count, busy, resolvePaths, onCancel, onApply }: {
  count: number; busy: boolean; resolvePaths: () => Promise<string[]>; onCancel: () => void; onApply: (pattern: string) => void;
}) {
  const [pattern, setPattern] = useState(NAME_PRESETS[0]);
  const [preview, setPreview] = useState<{ sample: { file_path: string; tags: Record<string, string | number> | null }[]; fits: number; total: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    const t = window.setTimeout(() => {
      void resolvePaths()
        .then((p) => api.post<NonNullable<typeof preview>>("/api/tracks/bulk/names", { paths: p, pattern }))
        .then((r) => { if (live) { setPreview(r); setErr(null); } })
        .catch((e) => { if (live) { setPreview(null); setErr(e instanceof Error ? e.message : "Failed"); } });
    }, 250);
    return () => { live = false; window.clearTimeout(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pattern]);
  const name = (p: string) => p.split(/[\\/]/).slice(-3).join("/");
  return (
    <Modal label="Tags from file names" onClose={() => { if (!busy) onCancel(); }}>
      <form className="card" onClick={(e) => e.stopPropagation()} style={{ maxWidth: 620, width: "100%" }}
        onSubmit={(e) => { e.preventDefault(); if (!err && preview?.fits) onApply(pattern); }}>
        <div style={{ fontWeight: 600, fontSize: 16 }}>Tags from file names: {count} track{count === 1 ? "" : "s"}</div>
        <p style={{ fontSize: 13, color: "var(--muted)", margin: "6px 0 12px", lineHeight: 1.5 }}>
          The pattern reads the end of each path: the file name, and with <code>/</code> the folders above it.
          Fields: {"{Artist} {AlbumArtist} {Album} {Title} {TrackNo} {DiscNo} {Year} {Genre}"}, and {"{*}"} to skip a part.
          Files that don't fit are left alone. Can be undone.
        </p>
        <input type="text" aria-label="Pattern" value={pattern} onChange={(e) => setPattern(e.target.value)}
          style={{ width: "100%", fontFamily: "var(--mono)", fontSize: 13 }} />
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", margin: "8px 0 12px" }}>
          {NAME_PRESETS.map((p) => (
            <button key={p} type="button" className="btn btn-ghost btn-sm" style={{ fontFamily: "var(--mono)", fontSize: 11 }}
              onClick={() => setPattern(p)}>{p}</button>
          ))}
        </div>
        {err && <p role="alert" style={{ fontSize: 12, color: "var(--err-fg)", margin: "0 0 8px" }}>{err}</p>}
        {preview && (
          <div style={{ fontSize: 12 }}>
            <div style={{ color: "var(--muted)", marginBottom: 6 }}>
              {preview.fits} of {preview.total} fit the pattern. The first ones:
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 240, overflow: "auto" }}>
              {preview.sample.map((s) => (
                <div key={s.file_path} style={{ borderTop: "1px solid var(--border)", paddingTop: 6 }}>
                  <div style={{ fontFamily: "var(--mono)", color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{name(s.file_path)}</div>
                  <div>
                    {s.tags
                      ? Object.entries(s.tags).map(([k, v]) => <span key={k} style={{ marginRight: 12 }}><span style={{ color: "var(--muted)" }}>{FIELD_LABEL[k] ?? k}:</span> {String(v)}</span>)
                      : <span style={{ color: "var(--muted)" }}>Doesn't fit; left alone.</span>}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 16 }}>
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={onCancel}>Cancel</button>
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !!err || !preview?.fits}>
            {busy ? "Starting…" : `Write tags to ${preview?.fits ?? 0}`}
          </button>
        </div>
      </form>
    </Modal>
  );
}
