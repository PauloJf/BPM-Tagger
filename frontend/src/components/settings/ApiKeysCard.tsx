import { useEffect, useState } from "react";
import { api } from "../../lib/api";
import { fieldLabel } from "./shared";

/** Settings → Integrations → API keys (step 10, docs/plans/users-and-libraries.md):
 *  keys for server-to-server calls: the ingest API that Music Grabber (or a
 *  script) uploads finished files through, and the MCP server an AI assistant
 *  connects to. A key is shown once, when created. */

export const KEY_SCOPES: { scope: string; label: string; name: string }[] = [
  { scope: "ingest", label: "ingest: upload files", name: "Music Grabber" },
  { scope: "mcp", label: "mcp: assistant, read only", name: "Claude (read)" },
  { scope: "mcp:write", label: "mcp:write: assistant, read and edit", name: "Claude" },
  { scope: "jobs", label: "jobs: start bulk jobs", name: "Cron" },
];

export type ApiKey = { id: number; name: string; prefix: string; scopes: string[]; created_at: string | null;
                       last_used_at: string | null; revoked: boolean;
                       expires_at?: string | null; expired?: boolean };

/** How long a new key lives; null = until revoked. */
export const KEY_EXPIRY: { hours: number | null; label: string }[] = [
  { hours: null, label: "Never expires" },
  { hours: 1, label: "Expires in 1 hour" },
  { hours: 4, label: "Expires in 4 hours" },
  { hours: 8, label: "Expires in 8 hours" },
  { hours: 24 * 30, label: "Expires in 30 days" },
  { hours: 24 * 90, label: "Expires in 90 days" },
  { hours: 24 * 365, label: "Expires in 1 year" },
];

function when(iso: string | null) {
  return iso ? new Date(iso).toLocaleString() : "never";
}

export function ApiKeysCard() {
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [scope, setScope] = useState("ingest");
  const [expiry, setExpiry] = useState<string>("");
  const [name, setName] = useState("Music Grabber");
  const [secret, setSecret] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    try { setKeys((await api.get<{ keys?: ApiKey[] }>("/api/api-keys"))?.keys ?? []); } catch { /* keep last */ }
  }
  useEffect(() => { void load(); }, []);

  async function create() {
    setBusy(true); setMsg(null); setSecret(null);
    try {
      const r = await api.post<{ key: ApiKey; secret: string }>("/api/api-keys", {
        name, scopes: [scope], ...(expiry ? { expires_in_hours: Number(expiry) } : {}),
      });
      setSecret(r.secret);
      await load();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    } finally { setBusy(false); }
  }

  function pickScope(next: string) {
    // Follow the default name along unless the admin typed one of their own.
    if (KEY_SCOPES.some((s) => s.name === name)) setName(KEY_SCOPES.find((s) => s.scope === next)?.name ?? name);
    setScope(next);
  }

  async function revoke(k: ApiKey) {
    if (!window.confirm(`Revoke "${k.name}"? Anything using it stops working.`)) return;
    try { setKeys((await api.post<{ keys: ApiKey[] }>(`/api/api-keys/${k.id}/revoke`, {})).keys); }
    catch (e) { setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" }); }
  }

  return (
    <div id="sec-apikeys" className="settings-card card">
      <div className="settings-card-header">
        <h2>API keys</h2>
        <p>
          Keys for other programs. A key with the <code>ingest</code> scope can upload finished files to{" "}
          <code>POST /api/v1/ingest</code>: each file goes into the main folder by the path template, is analysed
          straight away, is linked to the song if the library already has it, and can be added to an account's
          library (<code>for_owner</code>). A key with <code>mcp</code> or <code>mcp:write</code> connects an AI
          assistant to the MCP server (see below). A key with <code>jobs</code> can start and follow the bulk jobs
          (missing lyrics, missing ISRCs) at <code>/api/v1/jobs</code>, and nothing else. Send it as <code>Authorization: Bearer &lt;key&gt;</code>.
        </p>
      </div>
      <div className="settings-fields">
        <div className="field-row">
          {fieldLabel("New key", "Name it after what will use it. The key is shown once; only a fingerprint of it is stored.")}
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <input type="text" aria-label="API key name" value={name} onChange={(e) => setName(e.target.value)}
                   style={{ maxWidth: 240, width: "100%", fontSize: "var(--fs-sm)" }} />
            <select aria-label="API key scope" value={scope} onChange={(e) => pickScope(e.target.value)}
                    style={{ fontSize: "var(--fs-sm)" }}>
              {KEY_SCOPES.map((s) => <option key={s.scope} value={s.scope}>{s.label}</option>)}
            </select>
            <select aria-label="API key expiry" value={expiry} onChange={(e) => setExpiry(e.target.value)}
                    style={{ fontSize: "var(--fs-sm)" }}>
              {KEY_EXPIRY.map((x) => <option key={x.label} value={x.hours ?? ""}>{x.label}</option>)}
            </select>
            <button type="button" className="btn btn-primary btn-sm" disabled={busy || !name.trim()} onClick={() => void create()}>
              Create key
            </button>
          </div>
        </div>
        {secret && (
          <div data-testid="api-key-secret" style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-control)", padding: 10 }}>
            <p style={{ fontSize: "var(--fs-xs)", margin: "0 0 6px" }}>Copy it now: it won't be shown again.</p>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <code style={{ fontSize: "var(--fs-xs)", wordBreak: "break-all" }}>{secret}</code>
              <button type="button" className="btn btn-ghost btn-sm"
                      onClick={() => void navigator.clipboard?.writeText(secret).then(() => setMsg({ ok: true, text: "Copied." }), () => {})}>
                Copy
              </button>
            </div>
          </div>
        )}
        {msg && <span style={{ fontSize: "var(--fs-xs)", color: msg.ok ? "var(--ok-fg)" : "var(--err-fg)" }}>{msg.text}</span>}
        {keys.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {keys.map((k) => (
              <div key={k.id} data-testid={`api-key-${k.id}`}
                   style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", fontSize: "var(--fs-sm)",
                            opacity: k.revoked || k.expired ? 0.55 : 1 }}>
                <strong style={{ fontWeight: 600 }}>{k.name}</strong>
                <code style={{ fontSize: "var(--fs-xs)" }}>{k.prefix}…</code>
                <span style={{ fontSize: "var(--fs-xs)", color: "var(--muted)" }}>
                  {k.scopes.join(", ")}, last used {when(k.last_used_at)}
                  {k.revoked ? ", revoked" : k.expired ? ", expired" : k.expires_at ? `, expires ${when(k.expires_at)}` : ""}
                </span>
                {!k.revoked && !k.expired && (
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => void revoke(k)}>Revoke</button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
