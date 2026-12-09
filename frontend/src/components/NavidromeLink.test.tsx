import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const get = vi.fn();
const post = vi.fn();
vi.mock("../lib/api", () => ({ api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) } }));

import NavidromeLink, { syncSummary, type NdLink } from "./NavidromeLink";

const base: NdLink = { owner: "player:2", server: true, active: true, settings_login: false,
  username: "ann", enabled: true, has_password: true, last_error: null, last_sync_at: null,
  star_sync: true, rating_sync: false, scrobble: true };

describe("NavidromeLink", () => {
  beforeEach(() => { get.mockReset(); post.mockReset(); });

  it("says what syncing covers", () => {
    expect(syncSummary(base)).toBe("Your stars and play counts sync with your own Navidrome user, and your plays are scrobbled there.");
  });

  it("masks a saved password and keeps it on save", async () => {
    get.mockResolvedValue(base);
    post.mockResolvedValue({ ...base, ok: true });
    render(<NavidromeLink />);
    const pwd = (await screen.findByLabelText("Navidrome password")) as HTMLInputElement;
    expect(pwd.value).toBe("********");
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/account/navidrome",
      { owner: undefined, enabled: true, username: "ann", password: "********" }));
  });

  it("says so when the server doesn't use Navidrome", async () => {
    get.mockResolvedValue({ ...base, active: false });
    render(<NavidromeLink />);
    expect(await screen.findByText("This server doesn't use Navidrome.")).toBeTruthy();
  });

  it("syncs now and shows an error from the server", async () => {
    get.mockResolvedValue(base);
    post.mockResolvedValue({ ...base, ok: false, error: "plays: nope" });
    render(<NavidromeLink owner="player:2" />);
    fireEvent.click(await screen.findByText("Sync now"));
    expect(await screen.findByText("plays: nope")).toBeTruthy();
    expect(post).toHaveBeenCalledWith("/api/account/navidrome/sync", { owner: "player:2" });
  });
});
