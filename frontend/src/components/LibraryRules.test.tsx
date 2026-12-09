import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const get = vi.fn();
const post = vi.fn();
vi.mock("../lib/api", () => ({ api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) } }));
vi.mock("@tanstack/react-query", () => ({
  useQuery: ({ queryKey }: { queryKey: string[] }) => ({
    data: queryKey[0] === "folders" ? { folders: [{ id: 1, name: "Music" }, { id: 2, name: "NAS" }] }
      : { playlists: [{ id: 7, name: "Runs" }] },
  }),
}));

import LibraryRules, { choiceOf } from "./LibraryRules";

describe("LibraryRules", () => {
  beforeEach(() => { get.mockReset(); post.mockReset(); });

  it("reads the choice from the rules", () => {
    expect(choiceOf([{ kind: "all" }])).toBe("all");
    expect(choiceOf([])).toBe("empty");
    expect(choiceOf([{ kind: "folder", ref: 2 }])).toBe("custom");
  });

  it("saves a folder rule", async () => {
    get.mockResolvedValue({ rules: [], tracks: 3, added: 3, removed: 0 });
    post.mockResolvedValue({ rules: [{ kind: "folder", ref: 2 }], tracks: 10 });
    render(<LibraryRules owner="player:4" />);
    expect(await screen.findByText(/3 songs, 3 added by them/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Library for player:4"), { target: { value: "custom" } });
    fireEvent.click(screen.getByLabelText("NAS"));
    fireEvent.click(screen.getByText("Save library"));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/library/rules",
      { owner: "player:4", rules: [{ kind: "folder", ref: 2 }] }));
    expect(await screen.findByText("Saved")).toBeTruthy();
  });

  it("survives an empty answer", async () => {
    get.mockResolvedValue(undefined);
    render(<LibraryRules owner="player:5" />);
    expect(await screen.findByText(/0 songs/)).toBeTruthy();
  });
});
