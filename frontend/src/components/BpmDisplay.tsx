/** A tempo figure: condensed, heavy numerals with a small unit, at sizePx. When
 *  `pulsing`, a dot beside it pings once per beat. */
export function BpmDisplay({ bpm, sizePx = 84, pulsing = false, beatMs = 500, dotPx }: {
  bpm: number | null;
  sizePx?: number;
  pulsing?: boolean;
  beatMs?: number;
  /** Dot diameter; the default suits large figures and is too small in a bar. */
  dotPx?: number;
}) {
  const dot = dotPx ?? Math.round(sizePx * 0.14);
  return (
    <span className="bpm-figure" style={{ "--figure": `${sizePx}px`, "--dot": `${dot}px`, "--beat": `${beatMs}ms` } as React.CSSProperties}>
      {pulsing && !!bpm && <span className="beat-dot" data-pulse="1x" />}
      <span>{bpm ? bpm.toFixed(1) : "–"}</span>
      <small>BPM</small>
    </span>
  );
}
