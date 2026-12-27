// Custom accent colour. Every accent shade derives from one OKLCH hue angle
// (`--accent-h` in styles/tokens.css), so recolouring the UI is overriding that one
// variable. Lightness and chroma stay fixed, so any hue stays readable in both
// themes.
//
// Persisted per browser in localStorage (like lib/theme.ts) so the accent is
// applied before React mounts, including on the sign-in screen, which a
// server-side store could not reach without a flash of the default.

export type AccentHue = number;

const KEY = "bpm-accent";

/** The stock hi-vis orange in styles/tokens.css. */
export const DEFAULT_ACCENT_HUE = 50;

// The stock hue up to v2.25. The old code stored it for everyone, chosen or not,
// so a stored 290 means "never picked one" and follows the new default.
const OLD_DEFAULT_HUE = 290;

export interface AccentPreset {
  name: string;
  hue: number;
}

export const ACCENT_PRESETS: AccentPreset[] = [
  { name: "Hi-vis", hue: 50 },
  { name: "Blue", hue: 255 },
  { name: "Cyan", hue: 220 },
  { name: "Teal", hue: 185 },
  { name: "Green", hue: 150 },
  { name: "Lime", hue: 125 },
  { name: "Yellow", hue: 95 },
  { name: "Red", hue: 25 },
  { name: "Rose", hue: 5 },
  { name: "Pink", hue: 350 },
  { name: "Violet", hue: 300 },
];

/** Swatch preview color — mirrors the `--accent` formula in tokens.css. */
export function accentSwatch(hue: number): string {
  return `oklch(0.765 0.165 ${hue})`;
}

/** The hue to show for a stored one. */
export function accentOrDefault(hue: number): AccentHue {
  return hue === OLD_DEFAULT_HUE ? DEFAULT_ACCENT_HUE : hue;
}

export function initialAccentHue(): AccentHue {
  const raw = localStorage.getItem(KEY);
  const n = Number(raw);
  return raw !== null && Number.isFinite(n) && n >= 0 && n <= 360 ? accentOrDefault(n) : DEFAULT_ACCENT_HUE;
}

/** Show an accent. `remember: false` applies it without storing it, so a browser
 *  that never picked a colour keeps following the default. */
export function applyAccentHue(hue: AccentHue, { remember = true }: { remember?: boolean } = {}) {
  let clamped = Math.max(0, Math.min(360, Math.round(hue)));
  if (remember && clamped === OLD_DEFAULT_HUE) clamped += 1;   // 290 is the "never picked" marker
  document.documentElement.style.setProperty("--accent-h", String(clamped));
  if (remember) localStorage.setItem(KEY, String(clamped));
  // Canvas-drawn UI (the waveform) can't read CSS vars live: tell it to re-resolve
  // its colours and repaint. See hooks/useWaveform.ts.
  window.dispatchEvent(new CustomEvent("bpm:appearance"));
}
