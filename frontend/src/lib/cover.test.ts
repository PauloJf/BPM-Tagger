import { afterEach, describe, expect, it } from "vitest";
import { artistImageSrc, coverSrc } from "./cover";

const dpr = window.devicePixelRatio;
const setDpr = (v: number) => Object.defineProperty(window, "devicePixelRatio", { value: v, configurable: true });
afterEach(() => setDpr(dpr));

describe("cover URLs", () => {
  it("asks for the next size the server keeps, for this screen's density", () => {
    setDpr(1);
    expect(coverSrc("/m/a b.mp3", 40)).toBe("/api/track/cover?path=%2Fm%2Fa%20b.mp3&size=96");
    expect(coverSrc("/m/a.mp3", 480)).toContain("&size=640");
    setDpr(3);
    expect(coverSrc("/m/a.mp3", 40)).toContain("&size=192");
    expect(coverSrc("/m/a.mp3", 900)).toContain("&size=1200");
  });
  it("gives a list row and a card of nearby sizes the same URL, so they share the cached image", () => {
    setDpr(2);
    expect(coverSrc("/m/a.mp3", 50)).toBe(coverSrc("/m/a.mp3", 92));
  });
  it("keeps the cache-busting version", () => {
    expect(artistImageSrc("A&B", 40, 3)).toMatch(/name=A%26B&size=\d+&v=3$/);
  });
});
