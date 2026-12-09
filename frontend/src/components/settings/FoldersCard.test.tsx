import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";

// Settings → Folders (docs/plans/users-and-libraries.md, step 3).
const h = vi.hoisted(() => ({
  folders: [] as Array<Record<string, unknown>>,
  posts: [] as Array<{ path: string; body: unknown }>,
}));

vi.mock("@tanstack/react-query", () => ({
  useQueryClient: () => ({ invalidateQueries: () => Promise.resolve() }),
}));
vi.mock("../../lib/api", () => ({
  api: {
    get: vi.fn(() => Promise.resolve({ folders: h.folders })),
    post: vi.fn((path: string, body: unknown) => {
      h.posts.push({ path, body });
      return Promise.resolve({ ok: true, hint: "Run a scan to add its files." });
    }),
  },
}));

import { FoldersCard } from "./FoldersCard";

const music = { id: 1, name: "Music", path: "/music", is_main: true, enabled: true, online: true, tracks: 10, from_env: true };
const more = { id: 2, name: "More", path: "/music2", is_main: false, enabled: true, online: false, tracks: 3, from_env: false };

beforeEach(() => {
  cleanup();
  h.posts = [];
  h.folders = [music, more];
});

describe("FoldersCard", () => {
  it("lists folders, marks main and offline, and guards the main folder", async () => {
    render(<FoldersCard />);
    const row1 = await screen.findByTestId("folder-1");
    expect(row1.textContent).toMatch(/main/);
    expect(row1.textContent).not.toMatch(/Disable|Forget/);
    const row2 = screen.getByTestId("folder-2");
    expect(row2.textContent).toMatch(/offline/);
    expect(row2.textContent).toMatch(/Make main/);
  });

  it("adds a folder by path and shows the scan hint", async () => {
    render(<FoldersCard />);
    await screen.findByTestId("folder-1");
    fireEvent.change(screen.getByLabelText("Folder name"), { target: { value: "NAS" } });
    fireEvent.change(screen.getByLabelText("Folder path"), { target: { value: "/nas" } });
    fireEvent.click(screen.getByRole("button", { name: "Add folder" }));
    await waitFor(() => expect(h.posts).toEqual([{ path: "/api/folders", body: { name: "NAS", path: "/nas" } }]));
    expect(await screen.findByText(/Run a scan/)).toBeTruthy();
  });

  it("disables a folder", async () => {
    render(<FoldersCard />);
    await screen.findByTestId("folder-2");
    fireEvent.click(screen.getByRole("button", { name: "Disable" }));
    await waitFor(() => expect(h.posts[0]).toEqual({ path: "/api/folders/2", body: { enabled: false } }));
  });
});
