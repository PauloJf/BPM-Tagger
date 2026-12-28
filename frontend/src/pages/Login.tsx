import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../lib/auth";
import { ApiError } from "../lib/api";
import { Icon, Strobe } from "../ui";

// Set once this browser has met the 2FA step. A password manager fills a login in
// one go, and only into fields already on the page, so from the next visit the
// code field is there from the start and one fill covers everything. Kept per
// device: the server doesn't tell a signed-out visitor whether 2FA is on, and
// devices where only players sign in never see an admin code field.
const CODE_KEY = "bpm_login_code";
const usesCode = () => { try { return localStorage.getItem(CODE_KEY) === "1"; } catch { return false; } };
const rememberCode = (on: boolean) => {
  try { if (on) localStorage.setItem(CODE_KEY, "1"); else localStorage.removeItem(CODE_KEY); } catch { /* private mode */ }
};

type Problem = { field: "password" | "code" | "form"; text: string };

/** Seconds as m:ss, for the wait after too many attempts. */
export const fmtWait = (s: number) => `${Math.floor(s / 60)}:${String(Math.max(0, s) % 60).padStart(2, "0")}`;

function FieldProblem({ id, text }: { id: string; text: string }) {
  return <p className="login-error" id={id} role="alert"><Icon name="warn" size={16} />{text}</p>;
}

export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  // The page a signed-out visit was bounced from (App passes it in state): a
  // session expiry returns there. The player shell collapses any admin path to
  // its own home, so this is safe for every role.
  const from = (useLocation().state as { from?: string } | null)?.from;
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [waitUntil, setWaitUntil] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const [busy, setBusy] = useState(false);
  const [shake, setShake] = useState(false);
  // Admin 2FA: the server answers the password step with "totp_required" when a
  // code is needed. We then show a code field and resubmit password + code.
  const [totpStep, setTotpStep] = useState(false);
  const [codeFirst, setCodeFirst] = useState(usesCode);
  const codeShown = totpStep || codeFirst;
  const [totp, setTotp] = useState("");
  const codeRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const wait = Math.max(0, Math.ceil((waitUntil - now) / 1000));
  useEffect(() => {
    if (!waitUntil) return;
    const id = window.setInterval(() => {
      const t = Date.now();
      setNow(t);
      if (t >= waitUntil) { setWaitUntil(0); setProblem(null); }
    }, 500);
    return () => window.clearInterval(id);
  }, [waitUntil]);

  function refuse(p: Problem) {
    setProblem(p);
    setShake(true);
    window.setTimeout(() => setShake(false), 400);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy || wait > 0) return;
    setBusy(true);
    setProblem(null);
    try {
      const code = codeShown && totp ? totp : undefined;
      const role = await login(password, username, code);
      if (role === "admin" && !code) rememberCode(false);   // 2FA was turned off
      navigate(from && from !== "/login" ? from : "/home", { replace: true });
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      const code = err instanceof ApiError ? err.message : "";
      if (status === 429) {
        const body = (err as ApiError).body as { retry_after?: number } | null;
        const secs = Number(body?.retry_after) > 0 ? Number(body!.retry_after) : 300;
        const t = Date.now();
        setNow(t);
        setWaitUntil(t + secs * 1000);
      } else if (code === "totp_required") {
        // Password was right; move to the code step (keep the password in state).
        rememberCode(true);
        setTotpStep(true);
        window.setTimeout(() => codeRef.current?.focus(), 0);
      } else if (code === "totp_invalid" || code === "totp_used") {
        setTotp("");
        refuse({ field: "code", text: code === "totp_used"
          ? "That code was already used. Wait for the next one."
          : "Invalid code. Check your authenticator app and try the current one." });
        codeRef.current?.focus();
      } else if (status === 401) {
        // Wrong password: back to the password step.
        setTotpStep(false);
        setCodeFirst(usesCode());
        setTotp("");
        setPassword("");
        refuse({ field: "password", text: "Wrong username or password." });
        passwordRef.current?.focus();
      } else {
        // Nothing was wrong with what was typed, so keep it.
        setProblem({ field: "form", text: status
          ? `The server couldn't sign you in (error ${status}). Try again, or check its log.`
          : "Can't reach the server. Check your connection and try again." });
      }
    } finally {
      setBusy(false);
    }
  }

  function backToPassword() {
    setTotpStep(false);
    setCodeFirst(usesCode());
    setTotp("");
    setProblem(null);
  }

  const bad = (field: Problem["field"]) => problem?.field === field;
  return (
    <main className="login-page">
      <div className="login-wrap">
        <div className="login-brand">
          <Strobe drift={0.12} playing={busy} locked={false} />
          <h1>BPM Tagger</h1>
          <p className="login-lead">
            {totpStep ? "Enter the 6-digit code from your authenticator app." : "Sign in to your music."}
          </p>
        </div>
        {/* One form for both steps, with username and password always mounted and
            never disabled: a password manager fills a one-time code only as part
            of filling a login form, and reads the fields again after the submit
            to offer to save them. */}
        <form className={"login-form" + (shake ? " shake" : "")} onSubmit={submit} aria-busy={busy}>
          <div className="login-field">
            <label htmlFor="login-user">Username <small>(optional for the admin)</small></label>
            <div className="login-input-wrap">
              <input
                id="login-user" name="username" type="text" autoComplete="username"
                autoCapitalize="none" autoCorrect="off" spellCheck={false}
                value={username} onChange={(e) => setUsername(e.target.value)}
              />
            </div>
          </div>
          <div className="login-field">
            <label htmlFor="login-pw">Password</label>
            <div className="login-input-wrap">
              <input
                id="login-pw" name="password" className="with-eye" type={show ? "text" : "password"} autoComplete="current-password"
                ref={passwordRef} value={password} onChange={(e) => setPassword(e.target.value)} autoFocus required
                aria-invalid={bad("password") || undefined} aria-describedby={bad("password") ? "login-pw-problem" : undefined}
              />
              <button type="button" className="icon-btn login-eye" onClick={() => setShow((s) => !s)} aria-label={show ? "Hide password" : "Show password"}>
                <Icon name={show ? "eyeOff" : "eye"} />
              </button>
            </div>
            {bad("password") && <FieldProblem id="login-pw-problem" text={problem!.text} />}
          </div>
          {codeShown && (
            <div className="login-field login-code">
              <label htmlFor="login-totp">Authentication code{!totpStep && <small> (admin only)</small>}</label>
              <div className="login-input-wrap">
                <input
                  id="login-totp" name="totp" type="text" inputMode="numeric" autoComplete="one-time-code"
                  autoCapitalize="none" spellCheck={false} maxLength={14} ref={codeRef}
                  value={totp} onChange={(e) => setTotp(e.target.value.replace(/[^0-9a-zA-Z-]/g, ""))}
                  aria-invalid={bad("code") || undefined} aria-describedby={bad("code") ? "login-code-problem" : undefined}
                />
              </div>
              {bad("code") && <FieldProblem id="login-code-problem" text={problem!.text} />}
              {totpStep && <p className="login-hint">Lost your device? A recovery code works here too.</p>}
            </div>
          )}
          {bad("form") && <FieldProblem id="login-problem" text={problem!.text} />}
          {wait > 0 && <FieldProblem id="login-wait" text={`Too many attempts. You can try again in ${fmtWait(wait)}.`} />}
          <button className="btn btn-primary btn-lg login-submit" type="submit" disabled={busy || wait > 0}>
            {busy ? (totpStep ? "Verifying…" : "Signing in…") : (totpStep ? "Verify" : "Sign in")}
          </button>
          {totpStep && (
            <button type="button" className="btn btn-bare" onClick={backToPassword} disabled={busy}>
              <Icon name="back" size={16} />Back
            </button>
          )}
        </form>
      </div>
    </main>
  );
}
