// The sizes the server keeps (web/api/tracks.py _COVER_SIZES). Asking for one of
// them, rather than for the exact pixel count, lets a row, a card and the player
// bar share one cached image.
const SIZES = [96, 192, 320, 640, 1200];

/** `&size=…` for an image shown `px` CSS pixels wide on this screen. */
function sizeParam(px: number): string {
  const need = px * Math.min(window.devicePixelRatio || 1, 3);
  return `&size=${SIZES.find((s) => s >= need) ?? SIZES[SIZES.length - 1]}`;
}

/** A library file's cover, no larger than it is shown: embedded art is often a
 *  few MB, and a list shows fifty of them. Bump `v` after a cover edit. */
export const coverSrc = (path: string, px: number, v?: number) =>
  `/api/track/cover?path=${encodeURIComponent(path)}${sizeParam(px)}${v ? `&v=${v}` : ""}`;

export const artistImageSrc = (name: string, px: number, v?: number) =>
  `/api/artist/image?name=${encodeURIComponent(name)}${sizeParam(px)}${v ? `&v=${v}` : ""}`;
