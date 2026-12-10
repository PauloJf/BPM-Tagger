import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { fieldLabel, readers, useSettings } from "./shared";

/** Settings → Integrations → MCP server: lets an AI assistant (Claude Code,
 *  Claude Desktop…) read and edit the library through POST /api/mcp, with an
 *  API key that has the mcp (read) or mcp:write (read and edit) scope. */

export function mcpEndpoint(publicUrl: string, origin: string): string {
  return (publicUrl.trim() || origin).replace(/\/+$/, "") + "/api/mcp";
}

export function McpCard() {
  const { cfg } = useSettings();
  const qc = useQueryClient();
  const [enabled, setEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (cfg) setEnabled(readers(cfg).b("mcp_enabled", false)); }, [cfg]);

  const url = mcpEndpoint(cfg ? readers(cfg).s("ui_public_url") : "", window.location.origin);
  const command = `claude mcp add --transport http bpm-tagger ${url} --header "Authorization: Bearer <your key>"`;
  const restBase = url.replace(/\/api\/mcp$/, "/api/v1/tools");
  const curl = `curl -H "Authorization: Bearer <your key>" -d '{"filter":"review"}' ${restBase}/search_tracks`;

  async function toggle(next: boolean) {
    setBusy(true); setErr(null);
    try {
      await api.post("/api/settings/mcp", { enabled: next });
      setEnabled(next);
      void qc.invalidateQueries({ queryKey: ["settings"] });
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed");
    } finally { setBusy(false); }
  }

  return (
    <div id="sec-mcp" className="settings-card card">
      <div className="settings-card-header">
        <h2>MCP server & tools API</h2>
        <p>
          Optional. Lets an AI assistant such as Claude Code or Claude Desktop work on your library: search tracks,
          see every detector's BPM, fix tempos, fill in tags and genres, rate and add to playlists. It connects to{" "}
          <code>{url}</code> with an API key: the <code>mcp</code> scope only reads, <code>mcp:write</code> can also
          edit (every edit can be previewed first). Edits change the files' tags, like the tag editor does.
          Scripts and programs that don't speak MCP get the same tools as a plain REST API under{" "}
          <code>{restBase}</code>, with the same keys.
        </p>
      </div>
      <div className="settings-fields">
        <div className="field-row">
          {fieldLabel("Enabled", "Off: /api/mcp and /api/v1/tools answer 404, whatever keys exist. Takes effect at once.")}
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" }}>
            <input type="checkbox" aria-label="Enable the MCP server" checked={enabled} disabled={busy || !cfg}
                   onChange={(e) => void toggle(e.target.checked)} />
            {enabled ? "On" : "Off"}
          </label>
        </div>
        {enabled && (
          <div className="field-row">
            {fieldLabel("Connect", "Create a key with the mcp or mcp:write scope under API keys, then run this where Claude Code runs.")}
            <code data-testid="mcp-command"
                  style={{ fontFamily: "var(--mono)", fontSize: 12, wordBreak: "break-all", maxWidth: 460 }}>
              {command}
            </code>
          </div>
        )}
        {enabled && (
          <div className="field-row">
            {fieldLabel("REST", "GET /api/v1/tools lists the tools and their arguments; POST a JSON object to /api/v1/tools/<name> to call one.")}
            <code data-testid="mcp-curl"
                  style={{ fontFamily: "var(--mono)", fontSize: 12, wordBreak: "break-all", maxWidth: 460 }}>
              {curl}
            </code>
          </div>
        )}
        {err && <span style={{ fontSize: 12, color: "var(--err-fg)" }}>{err}</span>}
      </div>
    </div>
  );
}
