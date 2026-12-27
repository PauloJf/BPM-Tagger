import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { TempoRuler } from "../ui";
import type { BpmBucket } from "./BpmHistogram";

/** Setting a pace, the same way on Run and on Home: the figure with its step
 *  buttons, the ruler under it, and the saved paces. */

/** The library's tempo spread. Shared with the Library's tempo filter; the server
 *  keeps it from player accounts, so pass `enabled: false` for those. */
export function useTempoSpread(enabled: boolean): BpmBucket[] {
  const q = useQuery({
    queryKey: ["stats", "bpm"],
    queryFn: () => api.get<{ bpm_distribution: BpmBucket[] }>("/api/stats?part=bpm"),
    enabled,
    staleTime: 60_000,
    retry: false,
  });
  return q.data?.bpm_distribution ?? [];
}

export function PaceDial({ target, onChange, children }: {
  target: number;
  onChange: (bpm: number) => void;
  /** The line under the figure. */
  children?: React.ReactNode;
}) {
  const step = (d: number, name: string) => (
    <button type="button" className="step" onClick={() => onChange(target + d)} aria-label={`${name} BPM`}>
      {d > 0 ? "+" : "−"}{Math.abs(d)}
    </button>
  );
  return (
    <>
      <div className="cockpit-dial">
        {step(-5, "Minus 5")}{step(-1, "Minus 1")}
        <span className="tempo-figure" data-testid="run-target">{Math.round(target)}</span>
        {step(1, "Plus 1")}{step(5, "Plus 5")}
      </div>
      {children}
    </>
  );
}

export function PaceRuler({ target, onChange, dist, presets, octave = true, stretchPct, ready }: {
  target: number;
  onChange: (bpm: number) => void;
  dist: BpmBucket[];
  presets: readonly { name: string; bpm: number }[];
  octave?: boolean;
  stretchPct?: number;
  ready?: number | null;
}) {
  return (
    <TempoRuler
      value={target} onChange={onChange} dist={dist} marks={presets} octave={octave} stretchPct={stretchPct}
      valueText={`${Math.round(target)} steps per minute${ready != null ? `, ${ready} songs ready` : ""}`}
    />
  );
}

export function PacePresets({ presets, target, onPick, ready }: {
  presets: readonly { name: string; bpm: number }[];
  target: number;
  onPick: (bpm: number) => void;
  /** Songs that can be played at a pace from the chosen source; null = unknown. */
  ready: (bpm: number) => number | null;
}) {
  return (
    <div className="presets" role="group" aria-label="Saved paces">
      {presets.map((p, i) => {
        const n = ready(p.bpm);
        return (
          <button
            key={i} type="button" className="preset" onClick={() => onPick(p.bpm)} aria-pressed={Math.round(target) === p.bpm}
            aria-label={n == null ? undefined : `${p.name}, ${p.bpm} BPM, ${n} ${n === 1 ? "track" : "tracks"} ready`}
          >
            <span className="preset-name">{p.name}</span>
            <span className="preset-bpm">{p.bpm}</span>
            {n != null && (
              <span className="preset-ready" data-none={n === 0 || undefined} title={`${n} ${n === 1 ? "song" : "songs"} can be played at ${p.bpm} BPM from this source`}>
                {n.toLocaleString()} ready
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
