import type { CSSProperties } from "react";

/** How far off pace something plays, as a share of the target. 0 is dead on. */
export function driftOf(heard: number | null, target: number): number {
  if (!heard || !(target > 0)) return 0;
  const d = (heard - target) / target;
  return Math.abs(d) < 0.003 ? 0 : d;   // under half a step a minute at 160
}

/** Milliseconds for the dots to travel one space: 1% off pace takes 4s, 20% off
 *  is quick but still readable. Null when there is nothing to drift. */
export function driftPeriodMs(drift: number): number | null {
  if (!drift) return null;
  return Math.round(Math.min(9000, Math.max(260, 40 / Math.abs(drift))));
}

/** The rim of a turntable platter under its strobe light.
 *
 *  On a deck, the dots on the platter stand still when the speed is right and
 *  creep forwards or back when it isn't. This does the same for a song against
 *  your cadence: locked onto the pace the rows stand still and light up, off
 *  pace they drift, faster the further away it is, forwards when the song is
 *  quicker than your feet. So one glance says whether the lock is holding.
 *
 *  The rows also flash once per beat while playing. With reduced motion they
 *  don't move, and lit against unlit still tells the two states apart. */
export default function Strobe({ drift, playing, locked, beatMs, rows = 3, className }: {
  /** From driftOf(): what you hear against the target. */
  drift: number;
  playing: boolean;
  locked: boolean;
  beatMs?: number;
  rows?: number;
  className?: string;
}) {
  const period = playing ? driftPeriodMs(drift) : null;
  const state = !playing ? "idle" : drift === 0 && locked ? "held" : "drifting";
  const style = {
    "--beat": `${beatMs && beatMs > 0 ? beatMs : 500}ms`,
    "--drift": period ? `${period}ms` : "0ms",
  } as CSSProperties;
  return (
    <div
      className={"strobe" + (className ? " " + className : "")} style={style} aria-hidden="true"
      data-testid="strobe" data-state={state} data-dir={drift < 0 ? "back" : "forward"}
    >
      {Array.from({ length: rows }, (_, i) => <span key={i} className="strobe-row" data-row={i} />)}
    </div>
  );
}
