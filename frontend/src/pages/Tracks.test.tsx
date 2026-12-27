import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, cleanup, fireEvent } from "@testing-library/react";
import type { Track, TracksPage } from "../lib/types";

// Tracks pulls in a lot of page chrome (queue actions, artwork, tabs) that's
// irrelevant to the decode-warnings surfacing under test; mock it all away so
// the table and filter pills render in isolation.
const h = vi.hoisted(() => ({
  data: undefined as TracksPage | undefined,
  params: new URLSearchParams(),
  setParams: vi.fn(),
  role: "admin" as string,
  failed: false,
}));
vi.mock("../lib/auth", () => ({ useAuth: () => ({ role: h.role }) }));

vi.mock("react-router-dom", () => ({
  Link: ({ to, children, ...rest }: { to: unknown; children?: unknown }) =>
    <a href={typeof to === "string" ? to : "#"} {...rest}>{children as never}</a>,
  useSearchParams: () => [h.params, h.setParams],
}));

vi.mock("@tanstack/react-query", () => ({
  useQuery: ({ queryKey }: { queryKey: unknown[] }) => {
    if (queryKey[0] === "tracks") return { data: h.data, isLoading: false, isError: h.failed };
    return { data: undefined };
  },
  useQueryClient: () => ({ invalidateQueries: () => {}, setQueryData: () => {} }),
}));

vi.mock("../lib/api", () => ({
  api: { get: vi.fn(() => Promise.resolve({})), post: vi.fn(() => Promise.resolve({})) },
}));

vi.mock("../lib/player", () => ({
  usePlayer: () => ({
    play: () => {}, playNext: () => {}, enqueue: () => {}, isQueued: () => false,
    orderedQueue: [], removeAt: () => {},
  }),
}));

vi.mock("../hooks/useTitle", () => ({ useTitle: () => {} }));
vi.mock("../components/PageHeader", () => ({ default: () => null }));
vi.mock("../components/LibraryTabs", () => ({ default: () => null }));
vi.mock("../components/QueueActions", () => ({ QueueActions: () => null }));
vi.mock("../components/AddToPlaylistMenu", () => ({ default: () => null }));
vi.mock("../components/Artwork", () => ({
  useArtwork: () => [false, () => {}],
  ArtToggle: () => null,
  Cover: () => null,
}));

// Import after the mocks are registered.
import Tracks from "./Tracks";

function track(overrides: Partial<Track>): Track {
  return {
    id: 1, file_path: "/music/a.mp3", file_hash: null, bpm: 120, bpm_dr: null, bpm_es: null,
    bpm_lb: null, bpm_confidence: 0.9, detector: "librosa", analyzed_at: null, status: "done",
    error_message: null, needs_review: 0, reviewed: 0, locked: 0,
    ...overrides,
  };
}

function page(tracks: Track[], extra: Partial<TracksPage> = {}): TracksPage {
  return {
    tracks, total: tracks.length, page: 1, pages: 1, per_page: 50, filter: "", sort: "",
    all_count: tracks.length, review_count: 0, locked_count: 0, deleted_count: 0,
    no_isrc_count: 0, starred_count: 0, disliked_count: 0, unplaylisted_count: 0,
    problems_count: 0,
    ...extra,
  };
}

beforeEach(() => {
  cleanup();
  h.params = new URLSearchParams();
  h.setParams.mockReset();
  h.data = undefined;
  h.role = "admin";
});

const openMore = () => fireEvent.click(screen.getByRole("button", { name: /More filters/ }));

describe("Tracks — Problems filter pill", () => {
  it("renders after Locked with the server-reported count", () => {
    h.data = page([], { problems_count: 3 });
    render(<Tracks />);
    openMore();
    const buttons = screen.getAllByRole("button").map((b) => b.textContent || "");
    const lockedIdx = buttons.findIndex((t) => t.startsWith("Locked"));
    const problemsIdx = buttons.findIndex((t) => t.startsWith("Problems"));
    expect(lockedIdx).toBeGreaterThanOrEqual(0);
    expect(problemsIdx).toBe(lockedIdx + 1);
    expect(screen.getByRole("button", { name: "Problems 3" })).toBeTruthy();
  });

  it("sets filter=problems in the URL params when clicked", () => {
    h.data = page([], { problems_count: 2 });
    render(<Tracks />);
    openMore();
    fireEvent.click(screen.getByRole("button", { name: "Problems 2" }));
    expect(h.setParams).toHaveBeenCalled();
    const updater = h.setParams.mock.calls[0][0] as (p: URLSearchParams) => URLSearchParams;
    const next = updater(new URLSearchParams());
    expect(next.get("filter")).toBe("problems");
  });
});

describe("Tracks — filter row", () => {
  it("keeps four filters on the toolbar and the rest behind More filters", () => {
    h.data = page([], { locked_count: 3, review_count: 6, starred_count: 4 });
    render(<Tracks />);
    for (const name of ["All 0", "Starred 4", "Unrated", "Review 6"]) {
      expect(screen.getByRole("button", { name })).toBeTruthy();
    }
    expect(screen.queryByRole("button", { name: "Locked 3" })).toBeNull();
    openMore();
    expect(screen.getByRole("button", { name: "Locked 3" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "3 stars and up" })).toBeTruthy();
  });

  it("closes the popover once a filter is picked", () => {
    h.data = page([], { locked_count: 3 });
    render(<Tracks />);
    openMore();
    fireEvent.click(screen.getByRole("button", { name: "Locked 3" }));
    expect(screen.queryByRole("group", { name: "More filters" })).toBeNull();
  });

  it("names the active filter on the More button when it is a hidden one", () => {
    h.params = new URLSearchParams("filter=locked");
    h.data = page([], { locked_count: 3 });
    render(<Tracks />);
    expect(screen.queryByRole("button", { name: /More filters/ })).toBeNull();
    const btn = screen.getByRole("button", { name: "Locked 3" });
    expect(btn.className).toContain("filter-more-btn");
  });
});

describe("Tracks — calmer rows", () => {
  it("leaves out the detector column", () => {
    h.data = page([track({ detector: "librosa" })]);
    render(<Tracks />);
    expect(screen.queryByText("Detector")).toBeNull();
    expect(screen.queryByText("librosa")).toBeNull();
  });

  it("says nothing for a track that is simply fine, and speaks up for one that isn't", () => {
    h.data = page([
      track({ file_path: "/music/fine.mp3", title: "Fine One" }),
      track({ file_path: "/music/odd.mp3", title: "Odd One", needs_review: 1 }),
    ]);
    render(<Tracks />);
    expect(screen.queryByText("ok")).toBeNull();
    expect(screen.getByText("review")).toBeTruthy();
  });

  it("shows a dash instead of a zero play count", () => {
    h.data = page([track({ play_count: 0 }), track({ file_path: "/music/b.mp3", play_count: 7 })]);
    render(<Tracks />);
    expect(screen.getAllByText("–").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("7")).toBeTruthy();
  });
});

describe("Tracks — decode warning row badge", () => {
  it("shows the badge with the joined detail text on hover for a flagged row", () => {
    h.data = page([
      track({ file_path: "/music/bad.mp3", decode_warnings: [
        { code: "empty_windows", detail: "2 of 3 analysis windows decoded to nothing" },
      ] }),
    ]);
    render(<Tracks />);
    const badge = screen.getByText("decode");
    expect(badge.closest(".badge")?.getAttribute("title")).toBe("2 of 3 analysis windows decoded to nothing");
  });

  it("shows no decode badge for a clean row", () => {
    h.data = page([track({ file_path: "/music/clean.mp3", decode_warnings: [] })]);
    render(<Tracks />);
    expect(screen.queryByText("decode")).toBeNull();
  });
});

describe("Tracks — filters per role", () => {
  it("shows a member only the listening filters", () => {
    h.role = "member";
    h.data = page([], { problems_count: 2 });
    render(<Tracks />);
    openMore();
    for (const label of ["All", "Unrated", "Starred", "Disliked"]) expect(screen.getByText(label)).toBeTruthy();
    for (const label of ["Review", "Locked", "Problems", "No ISRC", "No playlist", "Deleted"]) {
      expect(screen.queryByText(label)).toBeNull();
    }
    // The library-health group would be empty, so its heading goes too.
    expect(screen.queryByText("Library health")).toBeNull();
  });
});

describe("Tracks — combined and per-account filters", () => {
  it("adds filters up with Combine on, and lists them to remove one", () => {
    h.params = new URLSearchParams("filter=no_lyrics");
    h.data = page([], { health_counts: { no_lyrics: 5, disagree: 2 } });
    render(<Tracks />);
    fireEvent.click(document.querySelector(".filter-more-btn")!);
    fireEvent.click(screen.getByLabelText("Combine filters"));
    fireEvent.click(screen.getByRole("button", { name: "Detectors disagree 2" }));
    const next = h.setParams.mock.calls.at(-1)![0](new URLSearchParams("filter=no_lyrics"));
    expect(next.get("filter")).toBe("no_lyrics,disagree");
  });

  it("shows the combined filters as removable chips", () => {
    h.params = new URLSearchParams("filter=no_lyrics,starred");
    h.data = page([]);
    render(<Tracks />);
    expect(screen.getByRole("button", { name: /2 filters/ })).toBeTruthy();
    const chips = screen.getByRole("group", { name: "Combined filters" });
    fireEvent.click(chips.querySelector("button")!);
    const next = h.setParams.mock.calls.at(-1)![0](new URLSearchParams("filter=no_lyrics,starred"));
    expect(next.get("filter")).toBe("starred");
  });

  it("offers a stale period once that filter is on", () => {
    h.params = new URLSearchParams("filter=stale&stale_days=365");
    h.data = page([]);
    render(<Tracks />);
    expect((screen.getByLabelText("Not played for") as HTMLSelectElement).value).toBe("365");
    fireEvent.click(document.querySelector(".filter-more-btn")!);
    // The More button names it, and so does its pill in the panel.
    expect(screen.getAllByRole("button", { name: "Not played in a year" })).toHaveLength(2);
  });
});

describe("Tracks — a failed load", () => {
  it("offers a retry instead of saying there are no tracks", () => {
    h.data = undefined;
    h.failed = true;
    render(<Tracks />);
    h.failed = false;
    expect(screen.getByRole("alert").textContent).toContain("Couldn't load your tracks");
    expect(screen.queryByText("No tracks found.")).toBeNull();
  });
});
