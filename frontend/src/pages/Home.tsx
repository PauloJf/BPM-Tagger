import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { usePlayer } from "../lib/player";
import { useScan } from "../hooks/useScan";
import { useTitle } from "../hooks/useTitle";
import { readyCount, useRunReadiness } from "../hooks/useRunReadiness";
import { PaceDial, PacePresets, PaceRuler, useTempoSpread } from "../components/Pace";
import { Icon, type IconName } from "../ui";
import { clampTarget, rememberedRunSource, rememberedTarget, TARGET_KEY } from "../lib/runSettings";
import PageHeader from "../components/PageHeader";
import SubsonicNowPlaying from "../components/SubsonicNowPlaying";
import { useSubsonicClients } from "../components/SubsonicClients";
import { fmtRunDur, fmtRunWhen, type RunJournalPage } from "../components/RunJournal";

interface StatsSummary {
  summary: { total: number; done: number; decode_problems: number };
}

const plural = (n: number, one: string, many: string) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

interface AttentionItem { key: string; icon: IconName; title: string; sub: string; to: string }

/** The runner's front door: pick a pace and go, with whatever needs attention
 *  underneath. Built only from endpoints that already exist. */
export default function Home() {
  useTitle("Home");
  const { reviewCount, role } = useAuth();
  const { state, act, progress } = useScan();
  const player = usePlayer();

  // Per-preset runnable counts, shared with Playlists and Run.
  const readinessQ = useRunReadiness();
  const statsQ = useQuery({
    queryKey: ["stats", "home"],
    queryFn: () => api.get<StatsSummary>("/api/stats?part=summary"),
    staleTime: 30_000,
    retry: false,
  });

  // The last few runs from the journal. Failure is silent, like the cards.
  const runsQ = useQuery({
    queryKey: ["runs", "home"],
    queryFn: () => api.get<RunJournalPage>("/api/stats/runs?offset=0"),
    staleTime: 30_000,
    retry: false,
  });
  // Members have no Stats page; their journal is on their account page.
  const runsPage = role === "admin" ? "/stats" : "/account";
  const runs = (runsQ.data?.items ?? []).slice(0, 3);

  // Admin only: who's on the Subsonic API right now (empty while it's off).
  const subsonicQ = useSubsonicClients(role === "admin");
  const subsonicLive = role === "admin" && (subsonicQ.data?.clients?.length ?? 0) > 0;

  const readiness = readinessQ.data;
  const summary = statsQ.data?.summary;
  const analysed = summary?.done ?? 0;
  const scanning = state === "analysing" || state === "paused" || state === "watching";

  // Nothing analysed yet: the cards would all read "0 ready", so offer the one
  // thing that helps. Only once the numbers are in, so it never flashes up.
  const firstRun = !!summary && analysed === 0;

  // A queue to pick back up: the player's own (it restores from this device or the
  // account's synced snapshot), not a copy. A one-off preview clip isn't one.
  const cur = player.current;
  const resumable = !!cur && !cur.ephemeral && !player.previewing && player.orderedQueue.length > 0;
  const lock = player.tempoLock;
  const lockPreset = lock ? readiness?.presets.find((p) => p.bpm === lock.target) : undefined;
  const resumeKind = lock
    ? (lockPreset ? `${lockPreset.name} ${lock.target}` : `${lock.target} steps/min`)
    : "Listening";

  // The pace and source Run would open with: Home is a shortcut to it, not a
  // second set of choices.
  const [target, setTargetState] = useState(rememberedTarget);
  const setTarget = (v: number) => {
    const t = clampTarget(v);
    setTargetState(t);
    try { localStorage.setItem(TARGET_KEY, String(t)); } catch { /* no storage */ }
  };
  const spread = useTempoSpread(true);
  const { source } = rememberedRunSource();
  const playlist = typeof source === "number" ? readiness?.playlists?.find((p) => p.id === source) : undefined;
  const from = playlist?.id ?? null;

  const attention: AttentionItem[] = [];
  if (reviewCount > 0) {
    attention.push({
      key: "review", icon: "cadence",
      title: `${plural(reviewCount, "track needs", "tracks need")} a BPM check`,
      sub: "Detectors disagree or a file couldn't be analysed.",
      to: "/review",
    });
  }
  if (summary && (summary.decode_problems ?? 0) > 0) {
    attention.push({
      key: "problems", icon: "warn",
      title: `${plural(summary.decode_problems, "file had", "files had")} decode problems`,
      sub: "Part of the audio wouldn't decode. Show them in the library.",
      to: "/tracks?filter=problems",
    });
  }
  if (state === "analysing" || state === "paused") {
    const p = progress;
    attention.push({
      key: "scan", icon: "rebuild",
      title: state === "paused" ? "Scan paused" : "Analyzing your library",
      sub: p && p.total > 0 ? `${p.completed.toLocaleString()} of ${p.total.toLocaleString()} tracks` : "Working out how much there is…",
      to: "/tracks",
    });
  }

  return (
    <>
      <PageHeader title="Home" />

      {firstRun ? (
        <section className="home-cta" aria-label="Scan your library">
          <div className="home-cta-title">Scan your library</div>
          <p className="home-cta-text">
            Nothing has been analysed yet. Once your tracks have a tempo, you can pick a pace here and start a run.
          </p>
          {scanning ? (
            <span className="home-cta-note">
              {progress && progress.total > 0
                ? `Analyzing: ${progress.completed.toLocaleString()} of ${progress.total.toLocaleString()} tracks`
                : "Analyzing your library…"}
            </span>
          ) : (
            role === "admin" ? (
              <button type="button" className="btn btn-primary" onClick={() => act("start")}>
                Start scan
              </button>
            ) : <span className="home-cta-note">Ask the person who runs this server to start a scan.</span>
          )}
        </section>
      ) : (
        <div className="home-grid">
          <div className="home-main">
          {resumable && cur && (
            <section aria-label="Resume" className="home-resume">
              <div className="home-resume-text">
                <span className="home-resume-label">{player.playing ? "Playing now" : "Pick up where you left off"}</span>
                <span className="home-resume-title" title={cur.title}>{cur.title}</span>
                <span className="home-resume-sub">
                  {cur.artist ? `${cur.artist}, ` : ""}track {player.orderPos + 1} of {player.orderedQueue.length}. {resumeKind}
                </span>
              </div>
              <button type="button" className="btn btn-soft btn-lg" onClick={() => player.toggle()}>
                <Icon name={player.playing ? "pause" : "play"} size={16} />{player.playing ? "Pause" : "Resume"}
              </button>
              <Link to={lock ? "/run" : "/listen"} className="btn btn-ghost btn-lg">
                {lock ? "Open Run" : "Open Listen"}
              </Link>
            </section>
          )}
          <section aria-label="Start a run">
            {readiness ? (
              <div className="home-pace cockpit" data-locked>
                <PaceDial target={target} onChange={setTarget}>
                  <p className="cockpit-song">steps per minute</p>
                </PaceDial>
                <PaceRuler target={target} onChange={setTarget} dist={spread} presets={readiness.presets} stretchPct={readiness.stretch_limit_pct} />
                <PacePresets presets={readiness.presets} target={target} onPick={setTarget} ready={(bpm) => readyCount(readiness, bpm, from)} />
                <Link to={`/run?bpm=${target}`} state={{ start: true }} className="btn btn-primary btn-lg">
                  <Icon name="play" size={16} />Start run at {target}
                </Link>
                <p className="cockpit-song">
                  <span>Songs from {playlist ? playlist.name : "your whole library"}, stretched onto your pace. <Link to="/run">Change</Link></span>
                </p>
              </div>
            ) : readinessQ.isError ? (
              <p className="home-note">
                Couldn't load the run presets. <Link to="/run">Open Run</Link> to pick a pace there.
              </p>
            ) : null}
          </section>

          {runs.length > 0 && (
            <section aria-label="Recent runs">
              <div className="home-section-head">
                <h2>Recent runs</h2>
                <Link to={runsPage}>All runs</Link>
              </div>
              <div className="home-runs">
                {runs.map((r) => (
                  <Link key={r.id} to={runsPage} className="home-run-row">
                    <span className="home-run-when">{r.open ? "Running now" : fmtRunWhen(r.started_at)}</span>
                    <span className="home-run-dur">{fmtRunDur(r.duration_ms)}</span>
                    <span className="home-run-cad">
                      <b>{r.avg_cadence != null ? Math.round(r.avg_cadence) : "–"}</b> steps/min
                      {r.target_bpm != null && <>, target {r.target_bpm}</>}
                    </span>
                    <span className="home-run-src">{r.source_label}</span>
                  </Link>
                ))}
              </div>
            </section>
          )}
          </div>

          {(attention.length > 0 || subsonicLive) && (
            <section aria-label="Needs attention" className="home-side" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              {subsonicLive && <SubsonicNowPlaying />}
              {attention.length > 0 && (
              <div className="home-attn">
                <div className="home-section-head">
                  <h2>Needs attention</h2>
                  <span className="home-attn-count">{attention.length}</span>
                </div>
                {attention.map((a) => (
                  <Link key={a.key} to={a.to} className="home-attn-row">
                    <span className="home-attn-icon">
                      <Icon name={a.icon} size={20} />
                    </span>
                    <span className="home-attn-text">
                      <span className="home-attn-title">{a.title}</span>
                      <span className="home-attn-sub">{a.sub}</span>
                    </span>
                    <Icon name="chevron" size={16} className="home-attn-go" />
                  </Link>
                ))}
              </div>
              )}
            </section>
          )}
        </div>
      )}
    </>
  );
}
