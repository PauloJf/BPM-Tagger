import { useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";

export interface TempoBucket { bpm: number; count: number }
export interface TempoMark { name: string; bpm: number }

export const RULER_MIN = 60;
export const RULER_MAX = 220;
/** Pixels per BPM. Wide enough that one step is a deliberate thumb movement. */
const PX = 9;
const BUCKET = 5;

const clamp = (v: number) => Math.max(RULER_MIN, Math.min(RULER_MAX, v));

/** Songs available around each point of the scale. With octave folding on, an 80
 *  BPM song also counts at 160 and a 160 one at 80, because the player will use
 *  them there. */
export function reachableBuckets(dist: readonly TempoBucket[], octave: boolean): Map<number, number> {
  const out = new Map<number, number>();
  const add = (bpm: number, n: number) => {
    const b = Math.floor(bpm / BUCKET) * BUCKET;
    if (b >= RULER_MIN && b < RULER_MAX) out.set(b, (out.get(b) ?? 0) + n);
  };
  for (const d of dist) {
    if (!(d.count > 0)) continue;
    const mid = d.bpm + BUCKET / 2;
    add(mid, d.count);
    if (octave) { add(mid * 2, d.count); add(mid / 2, d.count); }
  }
  return out;
}

/** Whether a song at `bpm` can be stretched onto `target` within the limit. */
export function inReach(bpm: number, target: number, stretchPct: number): boolean {
  const lim = stretchPct / 100;
  return Math.abs(target / bpm - 1) <= lim;
}

/** The tempo scale: slide it under the needle to set a pace.
 *
 *  Standing on the scale is the library itself: a bar for how many songs sit at
 *  each tempo, lit where they can be stretched onto the current pace. So picking
 *  a pace and seeing whether you own the music for it are the same action.
 *  Drag it, click anywhere on it, or use the arrow keys (Page Up/Down jump 5). */
export default function TempoRuler({ value, onChange, dist = [], marks = [], octave = true, stretchPct = 15, label = "Target cadence", valueText, children }: {
  value: number;
  onChange: (bpm: number) => void;
  dist?: readonly TempoBucket[];
  marks?: readonly TempoMark[];
  octave?: boolean;
  stretchPct?: number;
  label?: string;
  valueText?: string;
  children?: ReactNode;
}) {
  const [drag, setDrag] = useState<number | null>(null);
  const start = useRef<{ x: number; v: number; moved: boolean } | null>(null);
  const at = drag ?? clamp(value);

  function set(v: number) {
    const next = Math.round(clamp(v));
    if (next !== value) onChange(next);
  }
  function down(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return;
    start.current = { x: e.clientX, v: clamp(value), moved: false };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  }
  function move(e: PointerEvent<HTMLDivElement>) {
    const s = start.current;
    if (!s) return;
    const dx = e.clientX - s.x;
    if (!s.moved && Math.abs(dx) < 4) return;
    s.moved = true;
    const v = clamp(s.v - dx / PX);
    setDrag(v);
    set(v);
  }
  function up(e: PointerEvent<HTMLDivElement>) {
    const s = start.current;
    start.current = null;
    setDrag(null);
    if (!s || s.moved || e.type === "pointercancel") return;
    // A click: bring that point of the scale under the needle.
    const box = e.currentTarget.getBoundingClientRect();
    set(clamp(value) + (e.clientX - (box.left + box.width / 2)) / PX);
  }
  function key(e: KeyboardEvent<HTMLDivElement>) {
    const step = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 5, PageDown: -5 }[e.key];
    if (step) set(value + step);
    else if (e.key === "Home") set(RULER_MIN);
    else if (e.key === "End") set(RULER_MAX);
    else return;
    e.preventDefault();
    e.stopPropagation();   // the player's own arrow-key shortcuts must not also fire
  }

  const buckets = reachableBuckets(dist, octave);
  const top = Math.max(1, ...buckets.values());
  const ticks: number[] = [];
  for (let b = RULER_MIN; b <= RULER_MAX; b += BUCKET) ticks.push(b);
  const x = (bpm: number) => (bpm - RULER_MIN) * PX;

  return (
    <div
      className="ruler" role="slider" tabIndex={0} aria-label={label} data-dragging={drag != null || undefined}
      aria-valuemin={RULER_MIN} aria-valuemax={RULER_MAX} aria-valuenow={Math.round(clamp(value))}
      aria-valuetext={valueText ?? `${Math.round(value)} steps per minute`}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onKeyDown={key}
    >
      <div className="ruler-scale" aria-hidden="true" style={{ "--x": `${-x(at)}px`, width: x(RULER_MAX) } as CSSProperties}>
        {[...buckets].map(([bpm, count]) => (
          <span
            key={bpm} className="ruler-bar" data-lit={inReach(bpm + BUCKET / 2, at, stretchPct) || undefined}
            style={{ left: x(bpm) + 1, width: BUCKET * PX - 2, height: `${Math.max(6, (count / top) * 100)}%` }}
          />
        ))}
        {ticks.map((b) => (
          <span key={b} className="ruler-tick" data-major={b % 10 === 0 || undefined} style={{ left: x(b) }}>
            {b % 10 === 0 && <span>{b}</span>}
          </span>
        ))}
        {marks.map((m, i) => (
          <span key={i} className="ruler-mark" data-on={Math.round(value) === m.bpm || undefined} style={{ left: x(clamp(m.bpm)) }} />
        ))}
      </div>
      <span className="ruler-needle" aria-hidden="true" />
      {children}
    </div>
  );
}
