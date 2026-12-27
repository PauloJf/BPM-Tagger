import type { CSSProperties, ReactNode } from "react";

export interface SegmentedOption<T extends string> {
  value: T;
  label: ReactNode;
  hint?: string;
  disabled?: boolean;
}

/** One choice out of a few, with a thumb that slides to the chosen one.
 *
 *  Columns are equal width, so the thumb's place is arithmetic (--i of --n) and
 *  needs no measuring. `kind` picks the right semantics: "tabs" swaps what is
 *  shown, "radio" sets a value, "toggle" is a plain group of pressed buttons. */
export default function Segmented<T extends string>({ label, options, value, onChange, kind = "toggle", fill, testId, style }: {
  label: string;
  options: readonly SegmentedOption<T>[];
  value: T | null;
  onChange: (next: T) => void;
  kind?: "tabs" | "radio" | "toggle";
  /** Stretch across the row (phones). */
  fill?: boolean;
  testId?: string;
  style?: CSSProperties;
}) {
  const index = options.findIndex((o) => o.value === value);
  const role = kind === "tabs" ? "tablist" : kind === "radio" ? "radiogroup" : "group";
  return (
    <div
      className={"segmented" + (fill ? " segmented--fill" : "")}
      role={role}
      aria-label={label}
      data-testid={testId}
      data-empty={index < 0 || undefined}
      style={segmentedVars(options.length, index, style)}
    >
      {options.map((o) => {
        const on = o.value === value;
        const state = kind === "tabs" ? { role: "tab", "aria-selected": on }
          : kind === "radio" ? { role: "radio", "aria-checked": on }
          : { "aria-pressed": on };
        return (
          <button
            key={o.value} type="button" {...state}
            className={"segmented-btn" + (on ? " active" : "")}
            title={o.hint} disabled={o.disabled}
            onClick={() => onChange(o.value)}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

/** The two numbers the sliding thumb is placed with, for switches made of links. */
export function segmentedVars(n: number, i: number, style?: CSSProperties): CSSProperties {
  return { ...style, "--n": n, "--i": Math.max(0, i) } as CSSProperties;
}
