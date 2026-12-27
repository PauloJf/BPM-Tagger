import { describe, it, expect } from "vitest";
import { buildSections } from "./Nav";

// The admin nav groups pages by intent. The sidebar and the phone's tabs and More sheet all read
// buildSections, so pinning it here covers them all.
describe("buildSections — admin navigation groups", () => {
  const sections = buildSections();

  it("orders the sections Play, Organize, Detect, System", () => {
    expect(sections.map((s) => s.label)).toEqual(["Play", "Organize", "Detect", "System"]);
  });

  it("puts the runner's pages first and groups the rest by task", () => {
    const labels = (name: string) => sections.find((s) => s.label === name)!.items.map((i) => i.label);
    expect(labels("Play")).toEqual(["Home", "Run & Listen"]);
    expect(labels("Organize")).toEqual(["Library", "Playlists", "Cadences", "Duplicates"]);
    expect(labels("Detect")).toEqual(["BPM review", "Stats"]);
    expect(labels("System")).toEqual(["Settings", "About"]);
  });

  it("keeps every destination reachable exactly once", () => {
    const routes = sections.flatMap((s) => s.items.map((i) => i.to));
    expect(routes.sort()).toEqual(
      ["/about", "/cadence", "/duplicates", "/home", "/playlists", "/review", "/run", "/settings", "/stats", "/tracks"],
    );
  });

  it("has one entry for the player, lit on both of its pages", () => {
    const listen = sections.flatMap((s) => s.items).find((i) => i.label === "Run & Listen")!;
    expect(sections.flatMap((s) => s.items).some((i) => i.label === "Run")).toBe(false);
    expect(listen.match).toEqual(["/run", "/listen"]);
  });

  it("keeps the review badge on BPM review only", () => {
    const badged = sections.flatMap((s) => s.items).filter((i) => i.badge).map((i) => i.label);
    expect(badged).toEqual(["BPM review"]);
  });
});
