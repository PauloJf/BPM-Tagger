import type { CSSProperties } from "react";

/** Every icon in the app, drawn on one 24px grid with one stroke. Pages ask for
 *  an icon by name instead of pasting SVG or using a text glyph, so weight and
 *  size stay the same everywhere and a new icon is one line here. */
const STROKE = {
  home: "M3 11l9-7 9 7M5 9.5V20h5v-6h4v6h5V9.5",
  run: "M14 5.5a1.7 1.7 0 1 0 .01 0M8 11l3.5-2.5 3 2 2.5 1.5M11.5 8.5L10 14l4 2 1 5M10 14l-1.5 3L4 18",
  listen: "M4 15v-3a8 8 0 0 1 16 0v3M4 15a2 2 0 0 1 2-2h1v7H6a2 2 0 0 1-2-2zM20 15a2 2 0 0 0-2-2h-1v7h1a2 2 0 0 0 2-2z",
  library: "M4 4v16M9 4v16M13.5 4.5l5.5 15M4 20h5",
  playlists: "M4 6h12M4 11h12M4 16h7M19 9v8M19 17a2 2 0 1 1-4 0 2 2 0 0 1 4 0z",
  cadence: "M2 12h3l3-7 4 14 3-9 2 2h5",
  review: "M4 6h10M4 11h7M4 16h5M13 17l2.5 2.5L21 14",
  duplicates: "M8 8h12v12H8zM16 8V4H4v12h4",
  stats: "M4 20V11M10 20V4M16 20v-7M21 20H3",
  settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4",
  about: "M12 3a9 9 0 1 0 .01 0M12 11v6M12 7.5v.01",
  account: "M12 4a4 4 0 1 0 .01 0M4 21a8 8 0 0 1 16 0",
  signout: "M10 21H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5M16 17l5-5-5-5M21 12H10",
  heart: "M12 20.5L4.2 13a5.2 5.2 0 0 1 0-7.4 5.2 5.2 0 0 1 7.4 0l.4.4.4-.4a5.2 5.2 0 0 1 7.4 7.4z",
  sun: "M12 8a4 4 0 1 0 .01 0M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
  moon: "M20.5 13.5A8.5 8.5 0 1 1 10.5 3.5a7 7 0 0 0 10 10z",
  more: "M5 12h.01M12 12h.01M19 12h.01",
  close: "M5 5l14 14M19 5L5 19",
  check: "M5 12.5l4.5 4.5L19 7",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
  plus: "M12 5v14M5 12h14",
  warn: "M12 4L2.5 20h19zM12 10v4M12 17v.01",
  up: "M12 20V5M6 11l6-6 6 6",
  down: "M12 4v15M6 13l6 6 6-6",
  chevron: "M9 5l7 7-7 7",
  back: "M15 5l-7 7 7 7",
  collapse: "M11 17l-5-5 5-5M18 17l-5-5 5-5",
  expand: "M6 17l5-5-5-5M13 17l5-5-5-5",
  lock: "M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4",
  unlock: "M5 11h14v10H5zM8 11V7a4 4 0 0 1 7.6-1.7",
  rebuild: "M20 11a8 8 0 0 0-14.5-3.5L3 10M3 5v5h5M4 13a8 8 0 0 0 14.5 3.5L21 14M21 19v-5h-5",
  queue: "M4 6h16M4 11h16M4 16h9M17 14v6M14 17h6",
  lyrics: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11v1a7 7 0 0 0 14 0v-1M12 19v3",
  shuffle: "M16 4h5v5M4 20L21 4M21 15v5h-5M15 14l6 6M4 4l5 5",
  repeat: "M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4M21 13v2a3 3 0 0 1-3 3H3",
  radio: "M12 11a1 1 0 1 0 .01 0M16.2 7.8a6 6 0 0 1 0 8.5M7.8 16.3a6 6 0 0 1 0-8.5M19 5a10 10 0 0 1 0 14M5 19A10 10 0 0 1 5 5",
  popout: "M3 5h18v14H3zM12 12h6v4h-6z",
  open: "M7 14l5-5 5 5M4 20h16",
  tap: "M9 11V5a2 2 0 0 1 4 0v5l5 1.2a2 2 0 0 1 1.5 2.3L18.5 20H10l-4.5-5.5a1.5 1.5 0 0 1 2.3-2z",
  pencil: "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z",
  folder: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
  file: "M6 3h8l4 4v14H6zM14 3v4h4",
  image: "M3 3h18v18H3zM9 7a2 2 0 1 0 .01 0M21 15l-4.5-4.5L7 20",
  imageOff: "M3 3h18v18H3zM21 15l-4.5-4.5L7 20M3 3l18 18",
  shrink: "M8 3v5H3M21 8h-5V3M3 16h5v5M16 21v-5h5",
  grow: "M8 3H3v5M21 8V3h-5M3 16v5h5M16 21h5v-5",
  addTo: "M3 6h11M3 12h8M3 18h8M18 9v9M13.5 13.5h9",
  search: "M11 4a7 7 0 1 0 .01 0M16 16l5 5",
  pin: "M9 3h6l-1 7 4 4H6l4-4zM12 14v7",
  offline: "M12 4v10M7 10l5 5 5-5M5 20h14",
  grip: "M9 6h.01M9 12h.01M9 18h.01M15 6h.01M15 12h.01M15 18h.01",
  note: "M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
  volume: "M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4.5 4.5 0 0 1 0 6M18.5 6.5a8.5 8.5 0 0 1 0 11",
  mute: "M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM16 9.5l5 5M21 9.5l-5 5",
  star: "M12 3.5l2.7 5.5 6 .9-4.4 4.2 1 6L12 17.2 6.7 20.1l1-6L3.3 9.9l6-.9z",
  spinner: "M12 3a9 9 0 1 0 9 9",
  eye: "M2 12c3-5 6.5-7 10-7s7 2 10 7c-3 5-6.5 7-10 7s-7-2-10-7zM12 9a3 3 0 1 0 .01 0",
  eyeOff: "M4 4l16 16M9.9 5.3A9.6 9.6 0 0 1 12 5c3.5 0 7 2 10 7a18 18 0 0 1-2.7 3.5M6.5 7A17 17 0 0 0 2 12c3 5 6.5 7 10 7a9.6 9.6 0 0 0 4.5-1.2",
} as const;

const SOLID = {
  play: "M7 4.5v15a.8.8 0 0 0 1.2.7l12-7.5a.8.8 0 0 0 0-1.4l-12-7.5A.8.8 0 0 0 7 4.5z",
  pause: "M6.5 4h3.5v16H6.5zM14 4h3.5v16H14z",
  prev: "M5 5h2.4v14H5zM20 5.5v13L9 12z",
  next: "M16.6 5H19v14h-2.4zM4 5.5v13L15 12z",
  stop: "M6 6h12v12H6z",
} as const;

export type IconName = keyof typeof STROKE | keyof typeof SOLID;

export default function Icon({ name, size = 18, strokeWidth = 1.9, className, style }: {
  name: IconName;
  size?: number;
  strokeWidth?: number;
  className?: string;
  style?: CSSProperties;
}) {
  const solid = name in SOLID;
  return (
    <svg
      width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" className={className}
      style={{ flexShrink: 0, ...style }}
      {...(solid
        ? { fill: "currentColor" }
        : { fill: "none", stroke: "currentColor", strokeLinecap: "round", strokeLinejoin: "round",
            strokeWidth: name === "more" || name === "grip" ? 3 : strokeWidth })}
    >
      <path d={solid ? SOLID[name as keyof typeof SOLID] : STROKE[name as keyof typeof STROKE]} />
    </svg>
  );
}
