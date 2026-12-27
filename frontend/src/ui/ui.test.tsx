import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, cleanup, fireEvent } from "@testing-library/react";
import { encode } from "uqr";
import { QrCode, Segmented, Sheet, Strobe, TempoRuler } from "./index";
import { driftOf, driftPeriodMs } from "./Strobe";
import { inReach, reachableBuckets } from "./TempoRuler";

beforeEach(() => cleanup());

describe("Strobe", () => {
  const state = () => screen.getByTestId("strobe").dataset;

  it("stands still only when playing, locked and on pace", () => {
    const { rerender } = render(<Strobe drift={0} playing locked />);
    expect(state().state).toBe("held");
    rerender(<Strobe drift={0.05} playing locked />);
    expect(state()).toMatchObject({ state: "drifting", dir: "forward" });
    rerender(<Strobe drift={-0.05} playing locked={false} />);
    expect(state()).toMatchObject({ state: "drifting", dir: "back" });
    rerender(<Strobe drift={0.05} playing={false} locked />);
    expect(state().state).toBe("idle");
  });

  it("drifts faster the further off pace", () => {
    expect(driftOf(160.2, 160)).toBe(0);   // too little to hear
    expect(driftOf(168, 160)).toBeCloseTo(0.05);
    expect(driftOf(null, 160)).toBe(0);
    expect(driftPeriodMs(0)).toBeNull();
    expect(driftPeriodMs(0.02)!).toBeGreaterThan(driftPeriodMs(-0.1)!);
  });
});

describe("TempoRuler", () => {
  it("is a slider driven by the arrow keys, and stops at its ends", () => {
    const set = vi.fn();
    const { rerender } = render(<TempoRuler value={160} onChange={set} />);
    const ruler = screen.getByRole("slider", { name: "Target cadence" });
    expect(ruler.getAttribute("aria-valuetext")).toBe("160 steps per minute");
    for (const key of ["ArrowRight", "ArrowLeft", "PageUp", "PageDown", "End"]) fireEvent.keyDown(ruler, { key });
    expect(set.mock.calls.flat()).toEqual([161, 159, 165, 155, 220]);
    set.mockClear();
    rerender(<TempoRuler value={220} onChange={set} />);
    fireEvent.keyDown(ruler, { key: "ArrowRight" });
    expect(set).not.toHaveBeenCalled();
  });

  it("counts a song at half and double time only with octave folding on", () => {
    const dist = [{ bpm: 80, count: 3 }];
    expect([...reachableBuckets(dist, true).keys()].sort((a, b) => a - b)).toEqual([80, 165]);
    expect([...reachableBuckets(dist, false).keys()]).toEqual([80]);
  });

  it("knows what can be stretched onto a pace", () => {
    expect(inReach(150, 160, 15)).toBe(true);
    expect(inReach(120, 160, 15)).toBe(false);
  });
});

describe("Segmented", () => {
  it("carries the semantics of its kind and reports the choice", () => {
    const set = vi.fn();
    const options = [{ value: "a", label: "A" }, { value: "b", label: "B" }] as const;
    const { rerender } = render(<Segmented label="Which" options={options} value="a" onChange={set} kind="tabs" />);
    expect(screen.getByRole("tab", { name: "A" }).getAttribute("aria-selected")).toBe("true");
    rerender(<Segmented label="Which" options={options} value="a" onChange={set} kind="radio" />);
    fireEvent.click(screen.getByRole("radio", { name: "B" }));
    expect(set).toHaveBeenCalledWith("b");
  });
});

describe("Sheet", () => {
  it("takes focus, closes on Escape or the scrim, and gives focus back", () => {
    const close = vi.fn();
    const before = document.body.appendChild(document.createElement("button"));
    before.focus();
    const { unmount } = render(<Sheet title="Filters" onClose={close}><button>Inside</button></Sheet>);
    const sheet = screen.getByRole("dialog", { name: "Filters" });
    expect(document.activeElement).toBe(sheet);
    fireEvent.click(screen.getByText("Inside"));
    expect(close).not.toHaveBeenCalled();
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(sheet.parentElement!);
    expect(close).toHaveBeenCalledTimes(2);
    unmount();
    expect(document.activeElement).toBe(before);
    before.remove();
  });
});

describe("QrCode", () => {
  it("draws every dark module of the encoded text", () => {
    const text = "otpauth://totp/BPM%20Tagger:admin?secret=JBSWY3DPEHPK3PXP&issuer=BPM%20Tagger";
    render(<QrCode text={text} label="Scan me" />);
    const d = screen.getByRole("img", { name: "Scan me" }).querySelector("path")!.getAttribute("d")!;
    const dark = encode(text, { ecc: "M", border: 0 }).data.flat().filter(Boolean).length;
    expect(d.match(/M/g)).toHaveLength(dark);
  });
});
