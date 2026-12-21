import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const post = vi.fn();
vi.mock("../lib/api", () => ({
  api: { get: vi.fn(), post: (...a: unknown[]) => post(...a) },
  ApiError: class extends Error {},
}));
vi.mock("./AddToPlaylistMenu", () => ({ default: ({ label }: { label: string }) => <button>{label}</button> }));

import BulkBar from "./BulkBar";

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
