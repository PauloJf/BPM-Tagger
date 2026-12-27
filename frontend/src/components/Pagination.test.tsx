import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, cleanup, fireEvent } from "@testing-library/react";
import Pagination from "./Pagination";

beforeEach(() => cleanup());

describe("Pagination", () => {
  it("is absent for a single page", () => {
    const { container } = render(<Pagination page={1} pages={1} onPage={() => {}} />);
    expect(container.innerHTML).toBe("");
  });

  it("shows both ends, the pages around this one, and gaps between", () => {
    const go = vi.fn();
    render(<Pagination page={10} pages={20} onPage={go} />);
    const nav = screen.getByRole("navigation", { name: "Pages" });
    expect(nav.textContent).toBe("Previous123…89101112…181920Next");
    expect(nav.querySelector("[aria-current=page]")!.textContent).toBe("10");
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Page 18" }));
    expect(go.mock.calls.flat()).toEqual([11, 18]);
  });
});
