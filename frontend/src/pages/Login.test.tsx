import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, cleanup, fireEvent, waitFor } from "@testing-library/react";
import { ApiError } from "../lib/api";
import Login from "./Login";

const h = vi.hoisted(() => ({ login: vi.fn() }));

vi.mock("react-router-dom", () => ({
  useNavigate: () => vi.fn(),
  useLocation: () => ({ state: null }),
}));

vi.mock("../lib/auth", () => ({ useAuth: () => ({ login: h.login }) }));

const pwField = () => screen.getByLabelText("Password") as HTMLInputElement;
const userField = () => screen.getByLabelText(/^Username/) as HTMLInputElement;

/** Sign in far enough that the server asks for a second factor. */
async function reachCodeStep() {
  h.login.mockRejectedValueOnce(new ApiError(401, "totp_required"));
  render(<Login />);
  fireEvent.change(pwField(), { target: { value: "s3cret" } });
  fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
  await screen.findByLabelText(/authentication code/i);
}

describe("Login — two-factor step", () => {
  beforeEach(() => {
    cleanup();
    localStorage.clear();
    h.login.mockReset();
  });

  it("asks for a code when the server answers totp_required", async () => {
    await reachCodeStep();
    expect(screen.getByRole("button", { name: /verify/i })).toBeTruthy();
  });

  it("keeps the credential fields mounted alongside the code field", async () => {
    // Load-bearing for password-manager autofill: a manager fills a
    // one-time-code field only as part of filling a LOGIN form, so the code
    // input must sit in the same form as username + password rather than
    // replacing them. Swapping the form out again would silently break
    // Bitwarden's TOTP fill, hence this test.
    await reachCodeStep();
    const code = screen.getByLabelText(/authentication code/i) as HTMLInputElement;
    expect(code.getAttribute("autocomplete")).toBe("one-time-code");
    expect(userField().getAttribute("autocomplete")).toBe("username");
    expect(pwField().getAttribute("autocomplete")).toBe("current-password");
    // ...and all three in one form, which is what makes it a fillable login.
    expect(code.form).toBe(pwField().form);
    expect(code.form).toBe(userField().form);
    // The typed password survives the step change (it is resubmitted with the code).
    expect(pwField().value).toBe("s3cret");
  });

  it("submits password + code together, then goes back on a bad code", async () => {
    await reachCodeStep();
    h.login.mockRejectedValueOnce(new ApiError(401, "totp_invalid"));
    fireEvent.change(screen.getByLabelText(/authentication code/i), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: /verify/i }));
    await waitFor(() => expect(h.login).toHaveBeenLastCalledWith("s3cret", "", "123456"));
    // A wrong code keeps the user on the code step, cleared and flagged.
    const code = await screen.findByLabelText(/authentication code/i);
    expect((code as HTMLInputElement).value).toBe("");
    expect(screen.getByText(/invalid code/i)).toBeTruthy();
  });

  it("shows the code field from the first step once this device has used 2FA", async () => {
    // Bitwarden fills username, password and code in one pass, and only fields
    // that are on the page at that moment: a field added after the password
    // step is never filled.
    await reachCodeStep();
    cleanup();
    render(<Login />);
    const code = screen.getByLabelText(/authentication code/i) as HTMLInputElement;
    expect(code.form).toBe(pwField().form);
    expect(screen.getByRole("button", { name: /sign in/i })).toBeTruthy();
    h.login.mockResolvedValueOnce("admin");
    fireEvent.change(userField(), { target: { value: "paulo" } });
    fireEvent.change(pwField(), { target: { value: "s3cret" } });
    fireEvent.change(code, { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => expect(h.login).toHaveBeenLastCalledWith("s3cret", "paulo", "123456"));
  });

  it("stays a plain form on a device that never used 2FA, and goes back to one when 2FA is off", async () => {
    render(<Login />);
    expect(screen.queryByLabelText(/authentication code/i)).toBeNull();
    cleanup();
    await reachCodeStep();
    cleanup();
    render(<Login />);
    // The server let the admin in without a code: 2FA has been turned off.
    h.login.mockResolvedValueOnce("admin");
    fireEvent.change(pwField(), { target: { value: "s3cret" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => expect(localStorage.getItem("bpm_login_code")).toBeNull());
  });

  it("Back returns to the sign-in step", async () => {
    await reachCodeStep();
    fireEvent.click(screen.getByRole("button", { name: /back/i }));
    expect(screen.queryByRole("button", { name: /verify/i })).toBeNull();
    expect(screen.getByRole("button", { name: /sign in/i })).toBeTruthy();
  });

  it("says a repeated code was already used, and waits for the next one", async () => {
    await reachCodeStep();
    h.login.mockRejectedValueOnce(new ApiError(401, "totp_used"));
    fireEvent.change(screen.getByLabelText(/authentication code/i), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: /verify/i }));
    expect(await screen.findByText(/already used/i)).toBeTruthy();
    expect(pwField().value).toBe("s3cret");
  });
});

describe("Login — what went wrong", () => {
  beforeEach(() => { cleanup(); localStorage.clear(); h.login.mockReset(); });

  async function fail(err: unknown) {
    h.login.mockRejectedValueOnce(err);
    render(<Login />);
    fireEvent.change(pwField(), { target: { value: "s3cret" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await screen.findByRole("alert");
  }

  it("clears a wrong password and says so", async () => {
    await fail(new ApiError(401, "invalid_password"));
    expect(screen.getByRole("alert").textContent).toMatch(/wrong username or password/i);
    expect(pwField().value).toBe("");
  });

  it("does not blame the password when the server can't be reached", async () => {
    await fail(new TypeError("Failed to fetch"));
    expect(screen.getByRole("alert").textContent).toMatch(/can't reach the server/i);
    expect(pwField().value).toBe("s3cret");
  });

  it("shows the server's own waiting time and holds the button until then", async () => {
    // A clock that moves between any two readings: the wait must come from one.
    let clock = 1_000_000;
    const now = vi.spyOn(Date, "now").mockImplementation(() => clock++);
    try { await fail(new ApiError(429, "locked_out", { retry_after: 272 })); } finally { now.mockRestore(); }
    expect(screen.getByRole("alert").textContent).toContain("4:32");
    expect((screen.getByRole("button", { name: /sign in/i }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("never disables the fields, which would stop a password manager reading them", async () => {
    let done: (r: string) => void = () => {};
    h.login.mockReturnValueOnce(new Promise((r) => { done = r; }));
    render(<Login />);
    fireEvent.change(pwField(), { target: { value: "s3cret" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(pwField().disabled).toBe(false);
    expect(userField().disabled).toBe(false);
    done("admin");
    await waitFor(() => expect(screen.getByRole("button", { name: /sign in/i })).toBeTruthy());
  });
});
