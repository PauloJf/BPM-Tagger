import { describe, it, expect } from "vitest";
import { ruleToSearch, smartRule } from "./SmartSave";

describe("SmartSave — the saved rule", () => {
  it("keeps the Library view's filters, tempo and facets, and reads back as the same view", () => {
    const view = new URLSearchParams("filter=no_lyrics,starred&q=ana&genre=Pop&decade=1990&bpm=170&bpm_tol=4&bpm_cadence=1&page=3&per_page=100");
    const rule = smartRule(view);
    expect(rule).toEqual({ filter: "no_lyrics,starred", q: "ana", genre: "Pop", decade: "1990", bpm: 170, tol: 4, cadence: true });
    const back = new URLSearchParams(ruleToSearch(JSON.stringify(rule)));
    for (const k of ["filter", "q", "genre", "decade", "bpm", "bpm_tol", "bpm_cadence"]) expect(back.get(k)).toBe(view.get(k));
    expect(ruleToSearch("not json")).toBe("");
  });
});
