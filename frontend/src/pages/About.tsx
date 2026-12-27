import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useTitle } from "../hooks/useTitle";
import { Toggle } from "../components/Toggle";
import { ChangelogModal } from "../components/Changelog";
import type { SettingsMap } from "../lib/types";
import { updateState } from "../lib/version";

const STACK: [string, string][] = [
  ["Flask + Waitress", "web server"],
  ["SQLite (WAL)", "database"],
  ["DeepRhythm", "primary BPM detector"],
  ["Essentia", "secondary BPM detector"],
  ["librosa", "confidence + fallback"],
  ["Mutagen", "tag writing"],
  ["Watchdog", "filesystem watcher"],
];

export default function About() {
  useTitle("About");
  const { version, role } = useAuth();
  const [changelogOpen, setChangelogOpen] = useState(false);
  const versionQ = useQuery({
    queryKey: ["version-check"],
    queryFn: () => api.get<{ latest?: string }>("/api/version/check"),
    enabled: role === "admin",
    retry: false,
  });

  const qc = useQueryClient();
  const settingsQ = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.get<{ settings: SettingsMap }>("/api/settings"),
    retry: false,
  });
  const pingMut = useMutation({
    mutationFn: (consent: boolean) => api.post("/api/settings/install-ping", { consent }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["settings"] }),
  });
  const s = settingsQ.data?.settings;
  const pingConfigured = !!String(s?.install_ping_url || "").trim();
  const pingOn = s?.install_ping_consent === true;
  const pingedThisVersion = !!version && s?.install_ping_version === version;

  const latest = versionQ.data?.latest?.replace(/^v/, "");
  let badge: { text: string; color: string; bold?: boolean } | null = null;
  switch (updateState(version, latest)) {
    case "update-available":
      badge = { text: `Version ${latest} is available`, color: "var(--warn-fg)", bold: true };
      break;
    case "up-to-date":
    // A build ahead of the newest published release is not out of date — say so
    // rather than nagging about a "newer" version that is actually older.
    case "ahead":
      badge = { text: "Up to date", color: "var(--ok-fg)" };
      break;
  }

  return (
    <>
      {changelogOpen && <ChangelogModal onClose={() => setChangelogOpen(false)} />}
      <div style={{ display: "flex", gap: 20, flexWrap: "wrap", alignItems: "stretch", marginBottom: 18 }}>
        <div style={{ flex: "1 1 320px", minWidth: 0 }}>
          <h1 style={{ fontSize: "var(--fs-2xl)", fontWeight: 700, marginBottom: 6 }}>
            BPM Tagger
          </h1>
          <p style={{ fontSize: "var(--fs-md)", color: "var(--muted)", lineHeight: 1.65, margin: 0 }}>
            A self-hosted tool that scans your music library and writes accurate BPM tags directly into your audio files, so Navidrome (and any other player) always shows the right tempo without third-party services or manual work. It also bundles optional extras: a built-in library browser and audio player, a full-screen <strong style={{ color: "var(--text)", fontWeight: 600 }}>Run mode</strong> that shifts every track onto one target cadence with the tempo lock (pitch preserved), plus a Related panel (Deezer) for finding similar artists and tracks.
          </p>
        </div>

        <div className="card" style={{ flex: "1 1 320px", minWidth: 0 }}>
          <div className="about-section-title">Why this exists</div>
          <p style={{ fontSize: "var(--fs-md)", lineHeight: 1.7, color: "var(--text)", margin: 0 }}>
            Built out of a personal necessity: keeping a running playlist where every song sits at exactly the right cadence. Wrong BPMs meant either fighting the beat or constantly editing playlists by hand. BPM Tagger automates the whole thing. Scan once, tag forever, and let Navidrome surface the right tracks for any target cadence.
          </p>
        </div>
      </div>

      <div className="about-grid">
        <div className="card">
          <div className="about-section-title">Authors</div>
          <div className="author-row">
            <div className="author-avatar">P</div>
            <div>
              <div className="author-name">Paulo Fernandes</div>
              <div className="author-role">
                Creator &amp; maintainer,{" "}
                <a href="https://github.com/paulojf" target="_blank" rel="noopener" style={{ color: "var(--accent-2)", textDecoration: "none" }}>
                  @paulojf
                </a>
              </div>
            </div>
          </div>
          <div className="author-row">
            <div className="author-avatar">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 2 C6.5 2 2 6.5 2 12 s4.5 10 10 10 10-4.5 10-10 S17.5 2 12 2" />
                <path d="M8 9 Q12 6 16 9 Q14 14 12 16 Q10 14 8 9 Z" />
              </svg>
            </div>
            <div>
              <div className="author-name">Claude</div>
              <div className="author-role">
                Co-author &amp; pair programmer,{" "}
                <a href="https://claude.ai" target="_blank" rel="noopener" style={{ color: "var(--accent-2)", textDecoration: "none" }}>
                  claude.ai
                </a>
              </div>
            </div>
          </div>
        </div>

        <div className="card">
          <div className="about-section-title">Built with</div>
          {STACK.map(([name, label]) => (
            <div className="stack-row" key={name}>
              <span>{name}</span>
              <span className="stack-label">{label}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="card" style={{ marginTop: 18 }}>
        <div className="about-section-title">Support this project</div>
        <div style={{ display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap" }}>
          <p style={{ flex: "1 1 320px", minWidth: 0, fontSize: "var(--fs-md)", lineHeight: 1.7, color: "var(--text)", margin: 0 }}>
            BPM Tagger is free and open source. If it&rsquo;s been useful to you,
            consider supporting its development. Every bit helps keep it
            maintained and open source.
          </p>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <a
              href="https://ko-fi.com/paulojf"
              target="_blank"
              rel="noopener"
              className="btn btn-ghost"
            >
              Ko-fi
            </a>
            <a
              href="https://github.com/sponsors/PauloJf"
              target="_blank"
              rel="noopener"
              className="btn btn-ghost"
            >
              GitHub Sponsors
            </a>
          </div>
        </div>
      </div>

      {pingConfigured && (
        <div className="card" style={{ marginTop: 18 }}>
          <div className="about-section-title">Anonymous install count</div>
          <div style={{ display: "flex", gap: 16, alignItems: "flex-start", flexWrap: "wrap" }}>
            <p style={{ flex: "1 1 320px", minWidth: 0, fontSize: "var(--fs-md)", lineHeight: 1.7, color: "var(--text)", margin: 0 }}>
              An optional ping lets me gauge roughly how many installs exist. It
              carries only the app version: <strong>no</strong> identifier, no
              library or usage data, no cookies, and IP addresses aren&rsquo;t
              logged. It fires once on install and once after each update,
              never on a timer. Turning it off (or leaving it off) sends nothing and
              changes nothing about how the app works.
              {pingOn && pingedThisVersion && (
                <span style={{ color: "var(--muted)" }}> This version has been counted.</span>
              )}
            </p>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <Toggle
                on={pingOn}
                onChange={(v) => pingMut.mutate(v)}
                disabled={pingMut.isPending || settingsQ.isLoading}
                label="Anonymous install count"
              />
              <span style={{ fontSize: "var(--fs-xs)", color: pingOn ? "var(--ok-fg)" : "var(--muted)" }}>
                {pingOn ? "on" : "off"}
              </span>
            </div>
          </div>
        </div>
      )}

      <div style={{ marginTop: 18, padding: "14px 0", display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap", borderTop: "1px solid var(--border)", fontSize: "var(--fs-xs)", color: "var(--muted)" }}>
        <span>BPM Tagger {version}</span>
        {badge && <span style={{ color: badge.color, fontWeight: badge.bold ? 600 : undefined }}>{badge.text}</span>}
        <button
          className="btn btn-bare"
          style={{ padding: 0, fontSize: "var(--fs-xs)", color: "var(--accent-2)" }}
          onClick={() => setChangelogOpen(true)}
        >
          What's new
        </button>
        <a href="https://github.com/paulojf/bpm-tagger" target="_blank" rel="noopener" style={{ color: "var(--accent-2)", textDecoration: "none" }}>
          github.com/paulojf/bpm-tagger
        </a>
        <a href="https://www.gnu.org/licenses/agpl-3.0.html" target="_blank" rel="noopener" style={{ color: "inherit", textDecoration: "none" }}>AGPLv3 licence</a>
      </div>
    </>
  );
}
