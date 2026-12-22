import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";

const post = vi.fn();
vi.mock("../lib/api", () => ({
  api: { get: vi.fn(), post: (...a: unknown[]) => post(...a) },
  ApiError: class extends Error {},
  getCsrfToken: () => "t",
}));
vi.mock("./AddToPlaylistMenu", () => ({ default: ({ label }: { label: string }) => <button>{label}</button> }));

import BulkBar from "./BulkBar";
import { api } from "../lib/api";

const PATHS = ["/m/a.flac", "/m/b.flac"];

function bar(over: Partial<Parameters<typeof BulkBar>[0]> = {}) {
  const props = {
    count: 2, total: 40, allMatching: false, resolvePaths: async () => PATHS, filter: "",
    isAdmin: true, hasOwnLibrary: true, onSelectAll: vi.fn(), onClear: vi.fn(), onDone: vi.fn(), ...over,
  };
  render(<BulkBar {...props} />);
  return props;
}

describe("BulkBar", () => {
  beforeEach(() => post.mockReset());

  it("offers to pick every track the filter shows", () => {
    const p = bar();
    expect(screen.getByText(/tracks picked/).textContent).toContain("2");
    fireEvent.click(screen.getByText("Pick all 40"));
    expect(p.onSelectAll).toHaveBeenCalled();
  });

  it("asks before a job that writes files, then starts it on the picked paths", async () => {
    post.mockResolvedValue({ started: "cover-fill" });
    const p = bar({ filter: "no_art" });
    // The filter's own fix comes first.
    fireEvent.click(screen.getByText("Find covers…"));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("Find covers: 2 tracks?");
    fireEvent.click(screen.getByRole("button", { name: "Find covers" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/tracks/bulk", { action: "covers", paths: PATHS }));
    expect(await screen.findByText(/started on 2 tracks/)).toBeTruthy();
    expect(p.onDone).toHaveBeenCalledWith(true);
  });

  it("rates at once, without asking", async () => {
    post.mockResolvedValue({ changed: 2 });
    bar();
    fireEvent.click(screen.getByText("Actions"));
    fireEvent.click(screen.getByLabelText("Rate 5 stars"));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/tracks/bulk/mark", { paths: PATHS, rating: 5 }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("sends only the ticked tags", async () => {
    post.mockResolvedValue({ started: "tag-edit" });
    bar();
    fireEvent.click(screen.getByText("Actions"));
    fireEvent.click(screen.getByText("Edit tags…"));
    fireEvent.change(screen.getByLabelText("Album"), { target: { value: "Blue" } });
    fireEvent.click(screen.getByLabelText("Set Year"));
    fireEvent.change(screen.getByLabelText("Year"), { target: { value: "99" } });
    expect(screen.getByText("Year must be four digits.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Year"), { target: { value: "1999" } });
    fireEvent.click(screen.getByText("Write tags"));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/tracks/bulk",
      { action: "tags", paths: PATHS, fields: { album: "Blue", year: "1999" } }));
  });

  it("gives members the marking actions only", () => {
    bar({ isAdmin: false, filter: "no_art" });
    expect(screen.queryByText("Find covers…")).toBeNull();
    fireEvent.click(screen.getByText("Actions"));
    expect(screen.queryByText("Edit tags…")).toBeNull();
    expect(screen.queryByText("Move to trash…")).toBeNull();
    expect(screen.getByText("Dislike")).toBeTruthy();
    expect(screen.getByText("Add to my library")).toBeTruthy();
  });
});

describe("BulkBar — undo, stop and the newer actions", () => {
  beforeEach(() => post.mockReset());

  it("offers Undo after a change that can be put back, and Stop while it runs", async () => {
    post.mockResolvedValue({ started: "bpm-scale", undo_id: 12 });
    bar();
    fireEvent.click(screen.getByText("Actions"));
    fireEvent.click(screen.getByText("Halve BPM…"));
    await screen.findByRole("dialog");
    fireEvent.click(screen.getByRole("button", { name: "Halve BPM" }));
    await screen.findByText(/started on 2 tracks/);
    post.mockResolvedValue({ ok: true });
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();   // not while it runs
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/tracks/bulk/cancel", { job: "bpm-scale" }));
    // The job leaves the activity list: the bar says so, refreshes the tracks, offers Undo.
    vi.mocked(api.get).mockResolvedValue({ items: [] });
    expect(await screen.findByText("Stopped.", {}, { timeout: 3000 })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/tracks/bulk/undo/12"));
  });

  it("says how many albums and locked tracks the pick covers before asking", async () => {
    post.mockImplementation(async (url: string) =>
      url === "/api/tracks/bulk/preview" ? { tracks: 2, albums: 1, locked: 1, missing: 0 } : {});
    bar();
    fireEvent.click(screen.getByText("Actions"));
    fireEvent.click(screen.getByText("Move to trash…"));
    expect((await screen.findByTestId("bulk-preview")).textContent).toBe("2 tracks across 1 album; 1 locked, skipped.");
  });

  it("offers the fix for each newer filter first", () => {
    bar({ filter: "disagree" });
    expect(screen.getByRole("button", { name: "Send to Review" })).toBeTruthy();
    cleanup();
    bar({ filter: "missing_tags" });
    expect(screen.getByRole("button", { name: "Tags from file names…" })).toBeTruthy();
    cleanup();
    bar({ filter: "disliked_playlisted" });
    expect(screen.getByRole("button", { name: "Remove from every playlist…" })).toBeTruthy();
  });

  it("previews tags read from file names, then writes them", async () => {
    post.mockImplementation(async (url: string) => url === "/api/tracks/bulk/names"
      ? { sample: [{ file_path: "/m/Ana/01 - Song.flac", tags: { artist: "Ana", title: "Song" } },
                   { file_path: "/m/b.flac", tags: null }], fits: 1, total: 2 }
      : { started: "name-tags", undo_id: 3 });
    bar({ filter: "missing_tags" });
    fireEvent.click(screen.getByRole("button", { name: "Tags from file names…" }));
    expect(await screen.findByText("1 of 2 fit the pattern. The first ones:")).toBeTruthy();
    expect(screen.getByText("Doesn't fit; left alone.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Write tags to 1" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/tracks/bulk",
      { action: "names", paths: PATHS, pattern: "{Artist} - {Title}" }));
  });

  it("adds to another account's library for the admin", async () => {
    post.mockResolvedValue({ changed: 2 });
    bar({ accounts: [{ id: 4, username: "zoe" }] });
    fireEvent.click(screen.getByText("Actions"));
    fireEvent.click(screen.getByText("Add to zoe's library"));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/library/items",
      { paths: PATHS, action: "add", owner: "player:4" }));
    expect(await screen.findByText("Added to zoe's library: 2 tracks.")).toBeTruthy();
  });

  it("keeps the file-writing and admin actions from members", () => {
    bar({ isAdmin: false });
    fireEvent.click(screen.getByText("Actions"));
    expect(screen.queryByText("Tags from file names…")).toBeNull();
    expect(screen.queryByText("Send to Review")).toBeNull();
    expect(screen.queryByText("Remove from every playlist…")).toBeNull();
    expect(screen.getByText("Export as m3u")).toBeTruthy();
  });
});
