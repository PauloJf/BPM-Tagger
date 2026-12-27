import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { fieldLabel } from "./shared";

/** Settings → Library & scanning → Folders (docs/plans/users-and-libraries.md,
 *  step 3). Several folders feed one library; the main one receives new music.
 *  Disabling hides a folder's tracks and keeps their history; Forget is final. */

export type MusicFolder = {
  id: number; name: string; path: string; is_main: boolean; enabled: boolean;
  online: boolean; tracks: number; from_env: boolean;
};

export function FoldersCard() {
  const qc = useQueryClient();
  const [folders, setFolders] = useState<MusicFolder[]>([]);
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    try { setFolders((await api.get<{ folders?: MusicFolder[] }>("/api/folders"))?.folders ?? []); }
    catch { /* keep last */ }
  }
  useEffect(() => { void load(); }, []);

  async function run(fn: () => Promise<unknown>, ok?: string) {
    setBusy(true);
    setMsg(null);
    try {
      const r = (await fn()) as { hint?: string } | undefined;
      setMsg(ok || r?.hint ? { ok: true, text: r?.hint || ok || "" } : null);
      await load();
      void qc.invalidateQueries({ queryKey: ["folders"] });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    } finally {
      setBusy(false);
    }
  }

  function add(e: React.FormEvent) {
    e.preventDefault();
    void run(async () => {
      const r = await api.post<{ hint?: string }>("/api/folders", { name, path });
      setName("");
      setPath("");
      return r;
    });
  }

  function forget(f: MusicFolder) {
    if (!window.confirm(`Forget “${f.name}”? Its ${f.tracks} tracks become missing files (their plays stay in your history). Files on disk are not touched.`)) return;
    void run(() => api.post(`/api/folders/${f.id}/forget`, { confirm: true }), "Folder forgotten.");
  }

  function rename(f: MusicFolder) {
    const n = window.prompt("Folder name", f.name);
    if (n && n.trim() && n.trim() !== f.name) void run(() => api.post(`/api/folders/${f.id}`, { name: n.trim() }));
  }

  return (
    <div id="sec-folders" className="settings-card card">
      <div className="settings-card-header">
        <h2>Folders</h2>
        <p>Every folder feeds one library. The <strong>main</strong> folder is where new music goes (Music Grabber, uploads). Disabling a folder hides its tracks and keeps their plays and ratings; enabling it brings them back without a rescan. A folder whose drive is missing or empty is skipped, never deleted.</p>
      </div>
      <div className="settings-fields">
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {folders.map((f) => (
            <div key={f.id} data-testid={`folder-${f.id}`}
                 style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontSize: "var(--fs-sm)", opacity: f.enabled ? 1 : 0.6 }}>
              <strong style={{ fontWeight: 600 }}>{f.name}</strong>
              {f.is_main && <span className="badge badge--accent">main</span>}
              {f.enabled && !f.online && <span style={{ fontSize: "var(--fs-xs)", color: "var(--warn-fg)" }}>offline</span>}
              {!f.enabled && <span style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>disabled</span>}
              <code style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>{f.path}</code>
              <span style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>{f.tracks} tracks</span>
              <span style={{ marginLeft: "auto", display: "flex", gap: 6 }}>
                <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => rename(f)}>Rename</button>
                {!f.is_main && f.enabled && (
                  <button type="button" className="btn btn-ghost btn-sm" disabled={busy}
                          onClick={() => void run(() => api.post(`/api/folders/${f.id}`, { main: true }))}>Make main</button>
                )}
                {!f.is_main && (
                  <button type="button" className="btn btn-ghost btn-sm" disabled={busy}
                          onClick={() => void run(() => api.post(`/api/folders/${f.id}`, { enabled: !f.enabled }))}>
                    {f.enabled ? "Disable" : "Enable"}
                  </button>
                )}
                {!f.is_main && !f.from_env && (
                  <button type="button" className="btn btn-ghost btn-sm" style={{ color: "var(--err-fg)" }} disabled={busy}
                          onClick={() => forget(f)}>Forget</button>
                )}
              </span>
            </div>
          ))}
        </div>
        <form onSubmit={add} style={{ borderTop: "1px solid var(--border)", paddingTop: 12 }}>
          <div className="field-row">
            {fieldLabel("Add a folder", "The path as the server sees it (in Docker, mount it first, e.g. /music2). Folders must not be inside one another.")}
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <input type="text" aria-label="Folder name" placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} style={{ width: 140 }} />
              <input type="text" aria-label="Folder path" placeholder="/music2" value={path} onChange={(e) => setPath(e.target.value)}
                     style={{ width: 260, fontSize: "var(--fs-xs)" }} />
              <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !path.trim()}>Add folder</button>
            </div>
          </div>
        </form>
        {msg && <p style={{ fontSize: "var(--fs-xs)", margin: 0, color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</p>}
      </div>
    </div>
  );
}
