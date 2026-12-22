import { describe, it, expect } from "vitest";
import { render } from "@testing-library/react";
import type { Track } from "../lib/types";
import { DetectorBar } from "./DetectorBar";

describe("DetectorBar", () => {
  it("keeps readings below 60 and above 200 BPM on the scale", () => {
    const { container } = render(<DetectorBar track={{ bpm: 48, bpm_es: 48, bpm_lb: 212 } as Track} />);
    const xs = Array.from(container.querySelectorAll("circle")).map((c) => Number(c.getAttribute("cx")));
    expect(xs).toEqual([0, 300]);
  });
});
