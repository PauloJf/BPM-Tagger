import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const get = vi.fn();
const post = vi.fn();
vi.mock("../../lib/api", () => ({ api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) } }));

import { McpCard, mcpEndpoint } from "./McpCard";

function renderCard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><McpCard /></QueryClientProvider>);
}

describe("McpCard", () => {
  beforeEach(() => { get.mockReset(); post.mockReset(); });
  afterEach(cleanup);

  it("builds the endpoint from the public URL, else this origin", () => {
    expect(mcpEndpoint("https://bpm.example.com/", "http://x")).toBe("https://bpm.example.com/api/mcp");
    expect(mcpEndpoint("", "http://192.168.1.5:5000")).toBe("http://192.168.1.5:5000/api/mcp");
  });

  it("turns the server on and shows how to connect", async () => {
    get.mockResolvedValue({ settings: { mcp_enabled: false, ui_public_url: "https://bpm.example.com" } });
    post.mockResolvedValue({ ok: true, enabled: true });
    renderCard();
    const box = await screen.findByLabelText("Enable the MCP server");
    await waitFor(() => expect((box as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByTestId("mcp-command")).toBeNull();
    fireEvent.click(box);
    expect(post).toHaveBeenCalledWith("/api/settings/mcp", { enabled: true });
    const cmd = await screen.findByTestId("mcp-command");
    expect(cmd.textContent).toContain("claude mcp add --transport http bpm-tagger https://bpm.example.com/api/mcp");
    expect(screen.getByTestId("mcp-curl").textContent).toContain("https://bpm.example.com/api/v1/tools/search_tracks");
  });
});
