import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";

// Server mode on the Navidrome card (docs/plans/users-and-libraries.md, step 1).
const h = vi.hoisted(() => ({
  settings: {} as Record<string, unknown>,
  posts: [] as Array<{ path: string; body: unknown }>,
}));

vi.mock("@tanstack/react-query", () => ({
  useQueryClient: () => ({ invalidateQueries: () => Promise.resolve() }),
  useQuery: () => ({ data: { settings: h.settings, env_locked: [] }, isLoading: false }),
}));

vi.mock("../../lib/api", () => ({
  api: {
    get: vi.fn(() => Promise.resolve({})),
    post: vi.fn((path: string, body: unknown) => {
      h.posts.push({ path, body });
      return Promise.resolve({ ok: true });
    }),
  },
}));
vi.mock("../SubsonicSettings", () => ({ default: () => null }));
vi.mock("../MusicGrabberSettings", () => ({ default: () => null }));

import { NavidromeCard } from "./IntegrationCards";

beforeEach(() => {
  cleanup();
  h.posts = [];
});

describe("NavidromeCard server mode", () => {
  it("auto without credentials runs standalone but keeps the login fields", () => {
    h.settings = { server_mode: "auto", server_mode_effective: "standalone", subsonic_enabled: false };
    render(<NavidromeCard />);
    expect(screen.getByRole("radio", { name: "Auto" }).getAttribute("aria-checked")).toBe("true");
    expect(screen.getByTestId("server-mode-effective").textContent).toMatch(/standalone/i);
    expect(screen.getByText(/Turn on the Subsonic API/)).toBeTruthy();
    expect(screen.getByPlaceholderText("http://navidrome:4533")).toBeTruthy();
  });

  it("explicit standalone hides the Navidrome settings", () => {
    h.settings = { server_mode: "standalone", server_mode_effective: "standalone", subsonic_enabled: true };
    render(<NavidromeCard />);
    expect(screen.queryByPlaceholderText("http://navidrome:4533")).toBeNull();
    expect(screen.getByText(/settings are hidden in standalone mode/)).toBeTruthy();
    expect(screen.queryByText(/Turn on the Subsonic API/)).toBeNull();
  });

  it("companion says so", () => {
    h.settings = { server_mode: "auto", server_mode_effective: "companion" };
    render(<NavidromeCard />);
    expect(screen.getByTestId("server-mode-effective").textContent).toMatch(/with Navidrome/i);
  });

  it("choosing a mode saves it", async () => {
    h.settings = { server_mode: "auto", server_mode_effective: "companion" };
    render(<NavidromeCard />);
    fireEvent.click(screen.getByRole("radio", { name: "Standalone" }));
    await waitFor(() => expect(h.posts).toEqual([
      { path: "/api/settings/server-mode", body: { server_mode: "standalone" } },
    ]));
  });
});
