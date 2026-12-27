import { Link } from "react-router-dom";
import { Cover, useSubsonicClients } from "./SubsonicClients";

/** Admin Home: who is on the Subsonic API right now and what they're playing.
 *  Renders nothing while no app has connected in the last hour (or the API is
 *  off), so the Home page stays quiet for anyone not using it. The detailed,
 *  per-account view lives in Settings → Subsonic API. */
export default function SubsonicNowPlaying() {
  const q = useSubsonicClients();
  const clients = q.data?.clients ?? [];
  if (clients.length === 0) return null;

  const playing = clients.filter((c) => c.playing);
  const users = new Set(clients.map((c) => c.owner)).size;
  const idleApps = clients.length - playing.length;

  return (
    <div className="home-attn" data-testid="subsonic-now-playing">
      <div className="home-section-head">
        <h2>Connected apps</h2>
        <Link to="/settings#sec-subsonic">Details</Link>
      </div>
      <div style={{ fontSize: "var(--fs-xs)", color: "var(--muted)", padding: "0 0 8px" }}>
        {users} {users === 1 ? "user" : "users"}, {clients.length} {clients.length === 1 ? "app" : "apps"} in the last hour
      </div>
      {playing.map((c) => {
        const p = c.playing!;
        return (
          <div key={`${c.owner}|${c.app}|${c.ip}`} className="home-attn-row" data-testid="subsonic-now-playing-row">
            <Cover url={p.cover_url} size={34} />
            <span className="home-attn-text">
              <span className="home-attn-title" style={{ fontSize: "var(--fs-sm)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}
                    title={p.artist ? `${p.title} by ${p.artist}` : p.title}>
                {p.title || "Untitled"}{p.artist && <span style={{ fontWeight: 400, color: "var(--muted)" }}> by {p.artist}</span>}
              </span>
              <span className="home-attn-sub">
                {c.username} on {c.app}{p.bpm ? `, ${Math.round(p.bpm)} BPM` : ""}
              </span>
            </span>
          </div>
        );
      })}
      {playing.length === 0 ? (
        <div className="home-attn-sub" style={{ padding: "4px 0 10px" }}>Nothing playing right now.</div>
      ) : idleApps > 0 ? (
        <div className="home-attn-sub" style={{ padding: "4px 0 10px" }}>
          {idleApps} more {idleApps === 1 ? "app" : "apps"} connected, not playing.
        </div>
      ) : null}
    </div>
  );
}
