import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { Toggle } from "./Toggle";
import { fieldLabel } from "./settings/shared";

/** One account's own Navidrome login (docs/plans/users-and-libraries.md, step 8,
 *  D4). Stars, ratings and play counts then sync with that Navidrome user, and
 *  this account's plays are scrobbled there. Without `owner` it is the signed-in
 *  account's; the admin passes 'player:<id>' to set a kiosk player's. The
 *  password never comes back from the server: the field shows a mask. */

const MASK = "********";

export type NdLink = {
  owner: string; server: boolean; active: boolean; settings_login: boolean;
  username: string; enabled: boolean; has_password: boolean;
  last_error: string | null; last_sync_at: string | null; plays_pulled?: number;
  star_sync: boolean; rating_sync: boolean; scrobble: boolean;
};

function withOwner(path: string, owner?: string) {
  return owner ? `${path}?owner=${encodeURIComponent(owner)}` : path;
}

/** What syncing does, from the admin's switches. */
export function syncSummary(l: NdLink): string {
  const parts = [l.star_sync && "stars", l.rating_sync && "ratings", "play counts"].filter(Boolean) as string[];
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0];
  return `Your ${list} sync with your own Navidrome user` + (l.scrobble ? ", and your plays are scrobbled there." : ".");
}

export default function NavidromeLink({ owner, onChange }: { owner?: string; onChange?: () => void }) {
  const [link, setLink] = useState<NdLink | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [user, setUser] = useState("");
  const [pass, setPass] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  function adopt(l: NdLink | undefined) {
    if (!l || l.owner === undefined) return;
    setLink(l);
    setEnabled(l.enabled);
    setUser(l.username || "");
    setPass(l.has_password ? MASK : "");
  }
  useEffect(() => {
    void (async () => {
      try { adopt(await api.get<NdLink>(withOwner("/api/account/navidrome", owner))); } catch { /* keep last */ }
    })();
  }, [owner]);

  async function call(fn: () => Promise<NdLink & { ok?: boolean; error?: string | null; message?: string }>, done: string) {
    setBusy(true); setMsg(null);
    try {
      const r = await fn();
      adopt(r);
      setMsg({ ok: r.ok !== false, text: r.ok === false ? r.error || "Failed" : r.message || done });
      onChange?.();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    } finally { setBusy(false); }
  }

  if (!link) return null;
  if (!link.server || !link.active)
    return <p style={{ fontSize: "var(--fs-sm)", color: "var(--muted)", margin: 0 }}>This server doesn't use Navidrome.</p>;

  return (
    <div className="settings-fields">
      <div className="field-row">
        {fieldLabel("Sync with Navidrome", syncSummary(link))}
        <Toggle on={enabled} onChange={setEnabled} label="Sync with my Navidrome user" />
      </div>
      <div className="field-row">
        {fieldLabel("Navidrome username")}
        <input type="text" aria-label="Navidrome username" value={user} onChange={(e) => setUser(e.target.value)}
               autoComplete="off" style={{ maxWidth: 340, width: "100%", fontSize: "var(--fs-sm)" }} />
      </div>
      <div className="field-row">
        {fieldLabel("Navidrome password", "Stored on the server (Navidrome needs it to sign each request) and never shown again; leave the masked value to keep it.")}
        <input type="password" aria-label="Navidrome password" value={pass} onChange={(e) => setPass(e.target.value)}
               autoComplete="new-password" style={{ maxWidth: 340, width: "100%", fontSize: "var(--fs-sm)" }} />
      </div>
      {link.last_error && <p data-testid="nd-last-error" style={{ fontSize: "var(--fs-xs)", color: "var(--err-fg)", margin: 0 }}>{link.last_error}</p>}
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <button type="button" className="btn btn-primary btn-sm" disabled={busy}
          onClick={() => void call(() => api.post("/api/account/navidrome", { owner, enabled, username: user, password: pass }), "Saved.")}>
          Save
        </button>
        <button type="button" className="btn btn-ghost btn-sm" disabled={busy}
          onClick={() => void call(async () => ({ ...link, ...(await api.post("/api/account/navidrome/test", { owner, username: user, password: pass })) }), "Connected.")}>
          Test
        </button>
        <button type="button" className="btn btn-soft btn-sm" disabled={busy || !link.enabled || !link.has_password}
          onClick={() => void call(() => api.post("/api/account/navidrome/sync", { owner }), "Synced.")}>
          {busy ? "Working…" : "Sync now"}
        </button>
        {link.has_password && (
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy}
            onClick={() => void call(() => api.post("/api/account/navidrome", { owner, password: "", clear_password: true, enabled: false }), "Removed.")}>
            Remove login
          </button>
        )}
        {msg && <span style={{ fontSize: "var(--fs-xs)", color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</span>}
      </div>
      {link.last_sync_at && (
        <p style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", margin: 0 }}>
          Last sync {new Date(link.last_sync_at).toLocaleString()}, {link.plays_pulled ?? 0} plays from Navidrome
        </p>
      )}
    </div>
  );
}
