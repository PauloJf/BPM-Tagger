import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";

// Per-account ListenBrainz link (docs/plans/users-and-libraries.md, D7).
const h = vi.hoisted(() => ({
  link: {} as Record<string, unknown>,
  gets: [] as string[],
  posts: [] as Array<{ path: string; body: Record<string, unknown> }>,
}));

vi.mock("../lib/api", () => ({
  api: {
    get: vi.fn((path: string) => {
      h.gets.push(path);
      return Promise.resolve(h.link);
    }),
    post: vi.fn((path: string, body: Record<string, unknown>) => {
      h.posts.push({ path, body });
      return Promise.resolve({ ...h.link, has_token: true, enabled: !!body.enabled });
    }),
  },
}));

import ListenBrainzLink from "./ListenBrainzLink";

const base = {
  owner: "player:3", enabled: false, has_token: false, last_error: null, last_sync_at: null,
  counts: { sent: 0, pending: 0, unsent: 2 },
  backfill: { running: false, sent: 0, skipped: 0, total: 0, error: null },
};

beforeEach(() => {
  cleanup();
  h.gets = [];
  h.posts = [];
  h.link = { ...base };
});

describe("ListenBrainzLink", () => {
  it("loads the signed-in account's own link when no owner is given", async () => {
    h.link = { ...base, enabled: true };
    render(<ListenBrainzLink />);
    await waitFor(() => expect(h.gets).toEqual(["/api/account/listenbrainz"]));
    expect(await screen.findByText("0 sent · 2 waiting")).toBeTruthy();
  });

  it("targets another account for the admin and saves the typed token", async () => {
    render(<ListenBrainzLink owner="player:3" />);
    await waitFor(() => expect(h.gets).toEqual(["/api/account/listenbrainz?owner=player%3A3"]));
    // Off: the token box stays hidden until submitting is switched on.
    expect(screen.queryByLabelText("ListenBrainz user token")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Submit plays to ListenBrainz" }));
    fireEvent.change(screen.getByLabelText("ListenBrainz user token"), { target: { value: "tok" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(h.posts).toHaveLength(1));
    expect(h.posts[0]).toEqual({ path: "/api/account/listenbrainz", body: { owner: "player:3", enabled: true, token: "tok" } });
  });

  it("shows a mask, never a token, and the last error", async () => {
    h.link = { ...base, has_token: true, enabled: true, last_error: "ListenBrainz refused the token." };
    render(<ListenBrainzLink />);
    await waitFor(() => expect((screen.getByLabelText("ListenBrainz user token") as HTMLInputElement).value).toBe("********"));
    expect(screen.getByTestId("lb-last-error").textContent).toMatch(/refused/);
    expect(screen.getByRole("button", { name: "Remove token" })).toBeTruthy();
  });
});
