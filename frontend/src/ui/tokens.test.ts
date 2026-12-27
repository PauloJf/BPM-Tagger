import { describe, it, expect } from "vitest";

/** Keeps new screens on the design system: sizes, corners and colours come from
 *  styles/tokens.css, so a change there reaches everywhere. See DESIGN-SYSTEM.md. */
const files = import.meta.glob("../**/*.tsx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const sources = Object.entries(files).filter(([f]) => !f.includes(".test."));

const RULES: [string, RegExp, RegExp?][] = [
  ["font sizes use var(--fs-*), or em inside a line of text", /fontSize: *["'`]?\d(?![\d.]*em)/],
  ["corners use var(--radius-*)", /borderRadius: *["'`]?\d/],
  // Covers are drawn on a canvas and the user picks accents by hue: both need real colours.
  ["colours use tokens", /["'`(]#[0-9a-f]{3,8}\b|\brgba?\(/i, /useCoverGlow|MiniPlayer|accent/],
  ["labels are written in sentence case, not shouted by CSS", /textTransform: *["'`]uppercase/],
];

describe("design tokens", () => {
  it.each(RULES)("%s", (_name, bad, except) => {
    const hits = sources.filter(([f]) => !except?.test(f)).flatMap(([f, src]) =>
      src.split("\n").flatMap((line, i) => (bad.test(line) && !/^\s*(\/\/|\*|\/\*)/.test(line) ? [`${f}:${i + 1} ${line.trim()}`] : [])));
    expect(hits).toEqual([]);
  });
});
