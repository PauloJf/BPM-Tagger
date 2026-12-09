import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const get = vi.fn();
const post = vi.fn();
vi.mock("../lib/api", () => ({ api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) } }));
vi.mock("@tanstack/react-query", () => ({ useQueryClient: () => ({ invalidateQueries: vi.fn() }) }));

import LinkedCopies from "./LinkedCopies";

const copy = { id: 7, file_path: "/m/a.mp3", title: "Song", artist: "Band", linked_reason: "isrc",
  linked_at: "2026-12-09", canonical_id: 3, canonical_path: "/m/a.flac" };

describe("LinkedCopies", () => {
  beforeEach(() => { get.mockReset(); post.mockReset(); });

  it("lists copies and unlinks one", async () => {
    get.mockResolvedValue({ copies: [copy], fingerprints: { done: 4, left: 0, available: true, enabled: true } });
    post.mockResolvedValue({ ok: true });
    render(<LinkedCopies />);
    expect(await screen.findByText("copy: /m/a.mp3")).toBeTruthy();
    expect(screen.getByText("same ISRC")).toBeTruthy();
    fireEvent.click(screen.getByText("Unlink"));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/dedup/unlink", { copy_id: 7 }));
  });

  it("survives an empty answer and says when fpcalc is missing", async () => {
    get.mockResolvedValueOnce(undefined).mockResolvedValue({ copies: [], fingerprints: { done: 0, left: 0, available: false, enabled: true } });
    render(<LinkedCopies />);
    expect(await screen.findByText("0 hidden behind their song")).toBeTruthy();
    window.dispatchEvent(new Event("dedup-changed"));
    expect(await screen.findByText(/fpcalc is not installed/)).toBeTruthy();
  });
});
