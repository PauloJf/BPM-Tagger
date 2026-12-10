import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const post = vi.fn();
let accounts: { owner: string; username: string }[] = [];
vi.mock("../lib/api", () => ({ api: { get: vi.fn(), post: (...a: unknown[]) => post(...a) } }));
vi.mock("@tanstack/react-query", () => ({ useQuery: () => ({ data: { accounts } }) }));

import OrphanAssign from "./OrphanAssign";

describe("OrphanAssign", () => {
  beforeEach(() => {
    post.mockReset();
    accounts = [{ owner: "player:3", username: "ana" }, { owner: "player:4", username: "rui" }];
  });

  it("adds every song the filter shows to the chosen account", async () => {
    post.mockResolvedValue({ changed: 2 });
    const onDone = vi.fn();
    render(<OrphanAssign total={2} fetchPaths={async () => ["/m/a.flac", "/m/b.flac"]} onDone={onDone} />);
    expect(screen.getByText(/These 2 songs are in no account's library/)).toBeTruthy();
    const button = screen.getByText("Add all to their library") as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Account"), { target: { value: "player:4" } });
    fireEvent.click(button);
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/library/items",
      { paths: ["/m/a.flac", "/m/b.flac"], action: "add", owner: "player:4" }));
    expect(await screen.findByText("Added 2 to rui's library")).toBeTruthy();
    expect(onDone).toHaveBeenCalled();
  });

  it("points to People when there are no accounts", () => {
    accounts = [];
    render(<OrphanAssign total={1} fetchPaths={async () => []} onDone={() => {}} />);
    expect(screen.getByText(/This song is in no account's library/)).toBeTruthy();
    expect(screen.getByText(/Settings → People/)).toBeTruthy();
    expect(screen.queryByLabelText("Account")).toBeNull();
  });
});
