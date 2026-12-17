import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render } from "@testing-library/react";
import { useRef } from "react";

const h = vi.hoisted(() => ({ resolve: (_: unknown) => {} }));
vi.mock("../lib/api", () => ({ api: { get: () => new Promise((r) => { h.resolve = r; }) } }));

import { useWaveform } from "./useWaveform";

function Host({ audio }: { audio: HTMLAudioElement }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const audioRef = useRef(audio);
  useWaveform(canvasRef, audioRef, "/music/a.mp3", true, true);
  return <canvas ref={canvasRef} />;
}

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("useWaveform", () => {
  it("animates the playhead when the peaks arrive after playback has started", async () => {
    let frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => frames.push(cb));
    vi.stubGlobal("cancelAnimationFrame", () => {});
    const step = () => { const due = frames; frames = []; due.forEach((cb) => cb(0)); };

    const fillRect = vi.fn(); // only the playhead uses it
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
      setTransform() {}, clearRect() {}, beginPath() {}, rect() {}, fill() {}, fillRect,
    } as unknown as CanvasRenderingContext2D & null);
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(100);

    const audio = document.createElement("audio");
    Object.defineProperties(audio, {
      paused: { value: false }, duration: { value: 100 }, currentTime: { value: 0, writable: true },
    });
    render(<Host audio={audio} />);
    step(); // playing, but nothing to draw yet

    await act(async () => h.resolve({ peaks: [0.5, 0.5] }));
    audio.currentTime = 50;
    step();
    expect(fillRect.mock.lastCall?.[0]).toBeCloseTo(49.25);
  });
});
