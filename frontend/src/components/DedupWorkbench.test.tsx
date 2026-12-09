import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const get = vi.fn();
const post = vi.fn();
vi.mock("../lib/api", () => ({ api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) } }));
vi.mock("@tanstack/react-query", () => ({ useQueryClient: () => ({ invalidateQueries: vi.fn() }) }));

import { CleanupCard, TrashCard, describeDry } from "./DedupWorkbench";

describe("DedupWorkbench", () => {
  beforeEach(() => { get.mockReset(); post.mockReset(); });
  afterEach(() => { vi.restoreAllMocks(); });

  it("describes a dry run", () => {
    expect(describeDry({ groups: 2, files: 3, bytes: 12_500_000, locked: 1, libraries: 0 }))
      .toBe("2 songs · 3 files to the trash (12.5 MB) · 1 locked file skipped");
  });

  it("shows the dry run, and acts only after confirmation", async () => {
    post.mockResolvedValueOnce({ groups: 1, files: 1, bytes: 1000, locked: 0, libraries: 0 })
      .mockResolvedValueOnce({ trashed: 1 });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<CleanupCard />);
    fireEvent.click(screen.getByText("Keep the best copy everywhere…"));
    expect(await screen.findByText("1 file(s) moved to the trash")).toBeTruthy();
    expect(confirm.mock.calls[0][0]).toContain("1 file to the trash (1 kB)");
    expect(post.mock.calls).toEqual([["/api/dedup/cleanup", { dry_run: true }], ["/api/dedup/cleanup", {}]]);
  });

  it("does nothing when the dry run is declined", async () => {
    post.mockResolvedValueOnce({ groups: 1, files: 2, bytes: 10, locked: 0, libraries: 0 });
    vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<CleanupCard />);
    fireEvent.click(screen.getByText("Keep the best copy everywhere…"));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  });

  it("lists the trash and restores a file", async () => {
    get.mockResolvedValue({ items: [{ id: 4, original_path: "/m/a.mp3", size: 2_000_000, reason: "keep",
      trashed_at: "2026-12-09", title: "Song", artist: "Band" }] });
    post.mockResolvedValue({ ok: true });
    render(<TrashCard />);
    expect(await screen.findByText("/m/a.mp3")).toBeTruthy();
    fireEvent.click(screen.getByText("Restore"));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/dedup/trash/restore", { id: 4 }));
  });
});
