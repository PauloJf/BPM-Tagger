import { describe, it, expect } from "vitest";
import { render } from "@testing-library/react";
import type { Track } from "../lib/types";
import { DetectorBar } from "./DetectorBar";

describe("DetectorBar", () => {
  it("stretches the scale for readings below 60 and above 200 BPM", () => {
    const { container } = render(<DetectorBar track={{ bpm: 48, bpm_es: 48, bpm_lb: 212 } as Track} />);
    const xs = Array.from(container.querySelectorAll<HTMLElement>(".detector-dot")).map((c) => parseFloat(c.style.left));
    expect(xs).toEqual([0, 100]);
  });
});
