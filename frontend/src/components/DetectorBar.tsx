import type { Track } from "../lib/types";

/** Where each detector put the tempo, on one BPM scale, with the BPM in use as the
 *  line through it: agreement is a cluster, a half/double-time mistake is a dot far
 *  from the others. The scale runs 60 to 200 and stretches for a reading outside it. */

export const DETECTORS = [
  { key: "bpm_dr", name: "deeprhythm" },
  { key: "bpm_es", name: "essentia" },
  { key: "bpm_lb", name: "librosa" },
] as const;

export function detectorReadings(t: Track): { name: string; bpm: number }[] {
  return DETECTORS.flatMap(({ key, name }) => (t[key] ? [{ name, bpm: t[key] as number }] : []));
}

export function DetectorBar({ track }: { track: Track }) {
  const readings = detectorReadings(track);
  const known = [...readings.map((r) => r.bpm), ...(track.bpm ? [track.bpm] : [])];
  const lo = Math.min(60, ...known);
  const hi = Math.max(200, ...known);
  const x = (bpm: number) => `${(((bpm - lo) / (hi - lo)) * 100).toFixed(2)}%`;

  return (
    <div className="detector-scale" role="img"
         aria-label={readings.length ? readings.map((r) => `${r.name} ${r.bpm.toFixed(1)}`).join(", ") : "No detector readings"}>
      {[60, 90, 120, 150, 180].map((t) => (
        <span key={t} className="detector-tick" style={{ left: x(t) }}>{t}</span>
      ))}
      {track.bpm ? <span className="detector-needle" style={{ left: x(track.bpm) }} /> : null}
      {readings.map((r) => (
        <span key={r.name} className="detector-dot" style={{ left: x(r.bpm) }} title={`${r.name}: ${r.bpm.toFixed(1)} BPM`} />
      ))}
    </div>
  );
}
