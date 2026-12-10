import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";

const get = vi.fn();
const post = vi.fn();
vi.mock("../../lib/api", () => ({ api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) } }));

import { ApiKeysCard, type ApiKey } from "./ApiKeysCard";

const key: ApiKey = { id: 1, name: "Music Grabber", prefix: "bpt_abcdef", scopes: ["ingest"],
  created_at: null, last_used_at: null, revoked: false };

describe("ApiKeysCard", () => {
  beforeEach(() => { get.mockReset(); post.mockReset(); });
  afterEach(cleanup);

  it("shows a new key once and lists keys by prefix only", async () => {
    get.mockResolvedValueOnce({ keys: [] }).mockResolvedValue({ keys: [key] });
    post.mockResolvedValue({ key, secret: "bpt_abcdef_the_whole_secret" });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByText("Create key"));
    expect((await screen.findByTestId("api-key-secret")).textContent).toContain("bpt_abcdef_the_whole_secret");
    expect(post).toHaveBeenCalledWith("/api/api-keys", { name: "Music Grabber", scopes: ["ingest"] });
    expect((await screen.findByTestId("api-key-1")).textContent).toContain("bpt_abcdef…");
    expect(screen.getByTestId("api-key-1").textContent).not.toContain("the_whole_secret");
  });

  it("creates an MCP key with the scope picked", async () => {
    get.mockResolvedValue({ keys: [] });
    post.mockResolvedValue({ key: { ...key, scopes: ["mcp:write"] }, secret: "bpt_x" });
    render(<ApiKeysCard />);
    fireEvent.change(await screen.findByLabelText("API key scope"), { target: { value: "mcp:write" } });
    expect((screen.getByLabelText("API key name") as HTMLInputElement).value).toBe("Claude");
    fireEvent.click(screen.getByText("Create key"));
    expect(await screen.findByTestId("api-key-secret")).toBeTruthy();
    expect(post).toHaveBeenCalledWith("/api/api-keys", { name: "Claude", scopes: ["mcp:write"] });
  });

  it("sends the expiry picked and shows when a key expires", async () => {
    const soon = { ...key, id: 2, expires_at: "2030-01-01T10:00:00+00:00" };
    get.mockResolvedValueOnce({ keys: [] }).mockResolvedValue({ keys: [soon, { ...key, id: 3, expired: true }] });
    post.mockResolvedValue({ key: soon, secret: "bpt_y" });
    render(<ApiKeysCard />);
    fireEvent.change(await screen.findByLabelText("API key expiry"), { target: { value: "4" } });
    fireEvent.click(screen.getByText("Create key"));
    expect(await screen.findByTestId("api-key-secret")).toBeTruthy();
    expect(post).toHaveBeenCalledWith("/api/api-keys", { name: "Music Grabber", scopes: ["ingest"], expires_in_hours: 4 });
    expect((await screen.findByTestId("api-key-2")).textContent).toContain("expires");
    expect(screen.getByTestId("api-key-3").textContent).toContain("expired");
    expect(screen.getByTestId("api-key-3").textContent).not.toContain("Revoke");
  });

  it("revokes after confirming", async () => {
    get.mockResolvedValue({ keys: [key] });
    post.mockResolvedValue({ keys: [{ ...key, revoked: true }] });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByText("Revoke"));
    expect(await screen.findByText(/revoked/)).toBeTruthy();
    expect(post).toHaveBeenCalledWith("/api/api-keys/1/revoke", {});
  });
});
