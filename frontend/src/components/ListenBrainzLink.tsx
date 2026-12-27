import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { Toggle } from "./Toggle";
import { fieldLabel } from "./settings/shared";

/** One account's ListenBrainz link (docs/plans/users-and-libraries.md, D7).
 *  Without `owner` it is the signed-in account's own; the admin passes an
 *  owner ('player:<id>') to manage a player's. The token never comes back from
 *  the server: the field shows a mask when one is saved. */

const MASK = "********";

export type LbLink = {
  owner: string;
  enabled: boolean;
  has_token: boolean;
  last_error: string | null;
  last_sync_at: string | null;
  counts: { sent: number; pending: number; unsent: number };
  backfill: { running: boolean; sent: number; skipped: number; total: number; error: string | null };
};

function withOwner(path: string, owner?: string) {
  return owner ? `${path}?owner=${encodeURIComponent(owner)}` : path;
}

export default function ListenBrainzLink({ owner, onChange }: { owner?: string; onChange?: () => void }) {
  const [link, setLink] = useState<LbLink | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [token, setToken] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  function adopt(l: LbLink | undefined) {
    if (!l || !l.counts) return;
    setLink(l);
    setEnabled(l.enabled);
    setToken(l.has_token ? MASK : "");
  }

  async function refresh() {
    try { adopt(await api.get<LbLink>(withOwner("/api/account/listenbrainz", owner))); } catch { /* keep last */ }
  }
  useEffect(() => { void refresh(); }, [owner]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!link?.backfill.running) return;
    const t = setInterval(() => { void refresh(); }, 2000);
    return () => clearInterval(t);
  }, [link?.backfill.running]); // eslint-disable-line react-hooks/exhaustive-deps

  async function save(extra: Record<string, unknown> = {}) {
    setBusy(true);
    setMsg(null);
    try {
      adopt(await api.post<LbLink>("/api/account/listenbrainz", { owner, enabled, token, ...extra }));
      setMsg({ ok: true, text: "Saved." });
      onChange?.();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Could not save" });
    } finally {
      setBusy(false);
    }
  }

  async function test() {
    setMsg({ ok: true, text: "Testing…" });
    try {
      const r = await api.post<{ ok: boolean; message?: string; error?: string }>(
        "/api/account/listenbrainz/test", { owner, token });
      setMsg({ ok: r.ok, text: (r.ok ? r.message : r.error) || (r.ok ? "Connected." : "Failed") });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    }
  }

  async function exportPast() {
    try { adopt(await api.post<LbLink>("/api/account/listenbrainz/backfill", { owner })); }
    catch (e) { setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" }); }
  }

  const bf = link?.backfill;
  const waiting = (link?.counts.unsent ?? 0) + (link?.counts.pending ?? 0);
  return (
    <div className="settings-fields">
      <div className="field-row">
        {fieldLabel("Submit plays", "Send each play this account counts (built-in player or a Subsonic app) to its ListenBrainz profile.")}
        <Toggle on={enabled} onChange={setEnabled} label="Submit plays to ListenBrainz" />
      </div>
      {/* The token and the export only matter with submitting on: hidden until then. */}
      {enabled && <div className="field-row">
        {fieldLabel("User token", "From listenbrainz.org → Settings → Select Profile → User token. Stored on the server and never shown again; leave the masked value to keep it.")}
        <input type="password" aria-label="ListenBrainz user token" value={token} onChange={(e) => setToken(e.target.value)}
               autoComplete="off" style={{ maxWidth: 340, width: "100%", fontSize: "var(--fs-xs)" }} />
      </div>}
      {link?.last_error && (
        <p data-testid="lb-last-error" style={{ fontSize: "var(--fs-xs)", color: "var(--err-fg)", margin: 0 }}>{link.last_error}</p>
      )}
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void save()}>
          {busy ? "Saving…" : "Save"}
        </button>
        {enabled && <button type="button" className="btn btn-ghost btn-sm" onClick={() => void test()}>Test</button>}
        {link?.has_token && (
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy}
                  onClick={() => void save({ token: "", clear_token: true, enabled: false })}>
            Remove token
          </button>
        )}
        {msg && <span style={{ fontSize: "var(--fs-xs)", color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</span>}
      </div>
      {enabled && <div className="field-row" style={{ borderTop: "1px solid var(--border)", paddingTop: 12 }}>
        {fieldLabel("Export past plays", "Send this account's plays recorded before ListenBrainz was turned on (or while it was unreachable). Save first. Safe to run again: a play is never sent twice.")}
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <button type="button" className="btn btn-soft btn-sm"
                  disabled={!!bf?.running || !link?.enabled || !link?.has_token} onClick={() => void exportPast()}>
            {bf?.running ? "Exporting…" : "Export past plays"}
          </button>
          {link && (
            <span style={{ fontSize: "var(--fs-xs)", color: bf?.error ? "var(--err-fg)" : "var(--muted)" }}>
              {bf?.error ? bf.error : bf?.running ? `${bf.sent} of ${bf.total} sent…` : `${link.counts.sent} sent, ${waiting} waiting`}
            </span>
          )}
        </div>
      </div>}
    </div>
  );
}
