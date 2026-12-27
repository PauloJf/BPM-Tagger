import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { Icon } from "../ui";

// Live list of Subsonic apps seen in the last hour and what each is playing
// (/api/subsonic/clients, backed by web/subsonic/activity.py — in memory, so a
// restart clears it). Polls while mounted; the host only mounts it while the
// API is actually being served. Grouped by account: each one's apps, what each
// app is playing in detail, and the tracks it played before.

export interface SubsonicTrackRef {
  track_id: number; title: string; artist: string;
  bpm?: number | null; cover_url?: string | null;
}

export interface SubsonicClient {
  owner: string;
  username: string;
  app: string;
  version: string;
  ip: string;
  user_agent: string;
  first_seen: number;
  last_seen: number;
  requests: number;
  playing: null | (SubsonicTrackRef & {
    album: string; duration_s: number | null; elapsed_s: number; source: "report" | "stream";
  });
  last_played: null | (SubsonicTrackRef & { ago_s: number });
  history?: (SubsonicTrackRef & {
    album: string; duration_s: number | null; ago_s: number; source: "report" | "stream";
  })[];
}

/** Shared poll: Settings' detailed list and the admin Home card read the same data. */
export function useSubsonicClients(enabled = true) {
  return useQuery({
    queryKey: ["subsonic-clients"],
    queryFn: () => api.get<{ now: number; clients: SubsonicClient[] }>("/api/subsonic/clients"),
    refetchInterval: 5000,
    enabled,
    retry: false,
  });
}

export function ago(seconds: number): string {
  if (seconds < 45) return "just now";
  const m = Math.round(seconds / 60);
  if (m < 60) return `${m} min ago`;
  return `${Math.round(m / 60)} h ago`;
}

export function mmss(s: number): string {
  const m = Math.floor(s / 60);
  return `${m}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
}

export function Cover({ url, size }: { url?: string | null; size: number }) {
  const [broken, setBroken] = useState(false);
  const box = { width: size, height: size, borderRadius: "var(--radius-control)", flex: "none" as const };
  if (!url || broken) {
    return <span aria-hidden style={{ ...box, background: "var(--chip-bg)", border: "1px solid var(--border)" }} />;
  }
  return <img src={url} alt="" loading="lazy" style={{ ...box, objectFit: "cover" }} onError={() => setBroken(true)} />;
}

const muted = { color: "var(--muted)" } as const;
const mono = { fontSize: "var(--fs-xs)", color: "var(--muted)" } as const;

function ClientRow({ c, now }: { c: SubsonicClient; now: number }) {
  const [open, setOpen] = useState(false);
  const idle = now - c.last_seen;
  const p = c.playing;
  const history = c.history ?? [];
  const pos = p ? Math.min(p.elapsed_s, p.duration_s ?? p.elapsed_s) : 0;
  const pct = p?.duration_s ? Math.min(100, Math.round((pos / p.duration_s) * 100)) : 0;

  return (
    <div data-testid="subsonic-client" style={{ padding: "8px 0", borderTop: "1px solid var(--border)" }}>
      <div style={{ display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
        <span style={{ fontWeight: 600, fontSize: "var(--fs-sm)" }}>{c.app}</span>
        {c.version && <span style={mono}>API {c.version}</span>}
        <span style={{ fontSize: "var(--fs-xs)", ...muted, marginLeft: "auto" }} title={c.user_agent || undefined}>
          {c.ip}, {idle < 45 ? "active now" : `seen ${ago(idle)}`}
        </span>
      </div>

      {p ? (
        <div style={{ display: "flex", gap: 10, alignItems: "center", marginTop: 6 }}>
          <Cover url={p.cover_url} size={44} />
          <div style={{ flex: 1, minWidth: 0, fontSize: "var(--fs-xs)" }}>
            <div style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              <Icon name="play" size={11} style={{ marginRight: 5 }} />
              <span style={{ fontWeight: 500 }}>{p.title || "Untitled"}</span>
              {p.artist && <span style={muted}> by {p.artist}</span>}
            </div>
            <div style={{ ...muted, fontSize: "var(--fs-xs)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              {p.album && <>{p.album}, </>}
              {p.bpm ? <>{Math.round(p.bpm)} BPM, </> : null}
              <span style={mono}>{mmss(pos)}{p.duration_s ? ` / ${mmss(p.duration_s)}` : ""}</span>
              {p.source === "stream" && (
                <span title="This app doesn't report what it's playing, so this is the last track it streamed. It may be pre-loading ahead.">, from its last stream</span>
              )}
            </div>
            {p.duration_s ? (
              <div className="sidebar-scan-track" style={{ marginTop: 5 }}>
                <div className="sidebar-scan-fill" style={{ width: `${pct}%` }} />
              </div>
            ) : null}
          </div>
        </div>
      ) : (
        <div style={{ fontSize: "var(--fs-xs)", marginTop: 4, ...muted }}>
          {c.last_played
            ? <>Last played {c.last_played.title}{c.last_played.artist ? ` by ${c.last_played.artist}` : ""}, {ago(c.last_played.ago_s)}</>
            : <>Browsing, nothing played yet</>}
        </div>
      )}

      <div style={{ display: "flex", gap: 10, alignItems: "center", marginTop: 6, fontSize: "var(--fs-xs)", ...muted, flexWrap: "wrap" }}>
        <span>Connected {ago(now - c.first_seen)}</span>
        <span>{c.requests.toLocaleString()} {c.requests === 1 ? "request" : "requests"}</span>
        {history.length > 0 && (
          <button type="button" className="btn btn-ghost btn-sm" style={{ marginLeft: "auto" }}
                  aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            {open ? "Hide recent" : `Recent (${history.length})`}
          </button>
        )}
      </div>
      {open && (
        <ol data-testid="subsonic-history" style={{ listStyle: "none", margin: "6px 0 0", padding: 0, display: "flex", flexDirection: "column", gap: 4 }}>
          {history.map((h, i) => (
            <li key={`${h.track_id}-${i}`} style={{ display: "flex", gap: 8, alignItems: "center", fontSize: "var(--fs-xs)" }}>
              <Cover url={h.cover_url} size={24} />
              <span style={{ flex: 1, minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                {h.title || "Untitled"}{h.artist && <span style={muted}> by {h.artist}</span>}
              </span>
              {h.bpm ? <span style={mono}>{Math.round(h.bpm)} BPM</span> : null}
              <span style={{ fontSize: "var(--fs-xs)", ...muted, whiteSpace: "nowrap" }}>{ago(h.ago_s)}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export default function SubsonicClients() {
  const q = useSubsonicClients();
  const clients = q.data?.clients ?? [];
  const now = q.data?.now ?? Date.now() / 1000;

  // One group per account, in the order of its most recently seen app.
  const groups: { owner: string; username: string; clients: SubsonicClient[] }[] = [];
  for (const c of clients) {
    let g = groups.find((x) => x.owner === c.owner);
    if (!g) groups.push((g = { owner: c.owner, username: c.username, clients: [] }));
    g.clients.push(c);
  }

  return (
    <div data-testid="subsonic-clients">
      <div className="field-row-label" style={{ marginBottom: 2 }}>Connected apps</div>
      <div className="field-row-hint" style={{ marginBottom: 8 }}>
        Who used the API in the last hour, from which apps, and what each is playing. Live; not kept across restarts.
      </div>
      {clients.length === 0 ? (
        <div style={{ fontSize: "var(--fs-xs)", ...muted, padding: "4px 0 8px" }}>
          {q.isLoading ? "Loading…" : "No app has connected in the last hour."}
        </div>
      ) : groups.map((g) => {
        const playing = g.clients.filter((c) => c.playing).length;
        return (
          <div key={g.owner} data-testid="subsonic-user" style={{ marginBottom: 10 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "center", padding: "4px 0" }}>
              <span className="badge badge--neutral">{g.username}</span>
              <span style={{ fontSize: "var(--fs-xs)", ...muted }}>
                {g.clients.length} {g.clients.length === 1 ? "app" : "apps"}
                {playing > 0 && <>, {playing} playing</>}
              </span>
            </div>
            {g.clients.map((c) => <ClientRow key={`${c.owner}|${c.app}|${c.ip}`} c={c} now={now} />)}
          </div>
        );
      })}
    </div>
  );
}
