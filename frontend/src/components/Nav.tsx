import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useAuth, useAuthOptional } from "../lib/auth";
import { api } from "../lib/api";
import { useScan, type ScanState } from "../hooks/useScan";
import type { Progress } from "../lib/types";
import { useActivity } from "../hooks/useActivity";
import ActivityList from "./ActivityList";
import { applyTheme, type Theme } from "../lib/theme";
import BpmMark from "./BpmMark";

/* 15px stroke icons, one per nav destination. */
const ic = { width: 15, height: 15, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round", strokeLinejoin: "round" } as const;
const IconLibrary = () => (
  <svg {...ic}><path d="M9 18V5l12-2v13" /><circle cx="6" cy="18" r="3" /><circle cx="18" cy="16" r="3" /></svg>
);
const IconPlaylists = () => (
  <svg {...ic}><path d="M3 6h11M3 11h11M3 16h6" /><path d="M18 8v8" /><circle cx="15.5" cy="16" r="2.5" /></svg>
);
const IconReview = () => (
  <svg {...ic}><path d="M22 12h-4l-3 8L9 4l-3 8H2" /></svg>
);
const IconHome = () => (
  <svg {...ic}><path d="M3 11l9-8 9 8" /><path d="M5 10v10h5v-6h4v6h5V10" /></svg>
);
const IconRun = () => (
  <svg {...ic}><circle cx="12" cy="14" r="7" /><path d="M12 14v-4M9 2h6M12 2v3" /></svg>
);
const IconListen = () => (
  <svg {...ic}><path d="M3 18v-6a9 9 0 0 1 18 0v6" /><path d="M21 19a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3zM3 19a2 2 0 0 0 2 2h1a2 2 0 0 0 2-2v-3a2 2 0 0 0-2-2H3z" /></svg>
);
const IconDuplicates = () => (
  <svg {...ic}><rect x="9" y="9" width="12" height="12" rx="2" /><path d="M5 15V5a2 2 0 0 1 2-2h10" /></svg>
);
const IconStats = () => (
  <svg {...ic}><path d="M4 21v-8M10 21V4M16 21v-12M22 21v-5" /></svg>
);
const IconSettings = () => (
  <svg {...ic}><path d="M5 21v-7M5 10V3M12 21v-9M12 8V3M19 21v-5M19 12V3" /><path d="M2 14h6M9 8h6M16 16h6" /></svg>
);
const IconAccount = () => (
  <svg {...ic}><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></svg>
);
const IconAbout = () => (
  <svg {...ic}><circle cx="12" cy="12" r="9" /><path d="M12 8h.01M12 12v5" /></svg>
);
const IconLogout = () => (
  <svg {...ic}><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><path d="M16 17l5-5-5-5M21 12H9" /></svg>
);
const IconHeart = () => (
  <svg {...ic}><path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1.1L12 21l7.8-7.5 1-1.1a5.5 5.5 0 0 0 0-7.8z" /></svg>
);

function ThemeToggle({ mobile }: { mobile?: boolean }) {
  const signedIn = Boolean(useAuthOptional()?.authenticated);
  const [theme, setTheme] = useState<Theme>(() => (document.documentElement.dataset.theme as Theme) || "dark");
  const toggle = () => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    applyTheme(next);
    setTheme(next);
    // Follow the account across devices (step 11); a failure keeps it local.
    if (signedIn) void api.post("/api/account/theme", { theme: next }).catch(() => {});
  };
  const icon = theme === "dark" ? (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </svg>
  ) : (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8Z" />
    </svg>
  );
  if (mobile) {
    return (
      <button className="nav-mobile-link" style={{ width: "100%", border: "none", background: "none", cursor: "pointer", textAlign: "left" }} onClick={toggle}>
        {icon}
        {theme === "dark" ? "Light mode" : "Dark mode"}
      </button>
    );
  }
  return (
    <button className="btn btn-bare btn-sm" style={{ padding: 6 }} onClick={toggle} aria-label="Toggle theme" title="Toggle theme">
      {icon}
    </button>
  );
}

interface NavItem { to: string; label: string; match: string[]; icon: () => JSX.Element; badge?: "review" }
interface NavSection { label: string; items: NavItem[] }

const IconCadence = () => (
  <svg {...ic}><path d="M3 12h3l3-7 4 14 3-7h5" /></svg>
);

/** Grouped navigation by intent: Play (the runner's side), Library (browse and
 *  organise), Maintain (the tagger's side) and System (app chrome). A member
 *  account gets Play, Library and About — no tagging or system pages. */
export function buildSections(role: string | null = "admin"): NavSection[] {
  const admin = role === "admin";
  const sections: NavSection[] = [
    {
      label: "Play",
      items: [
        { to: "/home", label: "Home", icon: IconHome, match: ["/home"] },
        // One entry for the player: Run and Listen are one page with a switch, so
        // it stays lit in both modes (Home's run cards and the PWA start page
        // still open /run directly).
        { to: "/listen", label: "Run & Listen", icon: IconListen, match: ["/listen", "/run"] },
      ],
    },
    {
      label: "Library",
      items: [
        { to: "/tracks", label: "Library", icon: IconLibrary, match: ["/tracks", "/artists", "/albums", "/artist", "/album", "/track"] },
        { to: "/playlists", label: "Playlists", icon: IconPlaylists, match: ["/playlists", "/playlist", "/playlist-diff"] },
        { to: "/cadence", label: "Cadences", icon: IconCadence, match: ["/cadence"] },
      ],
    },
  ];
  if (admin) {
    sections.push({
      label: "Maintain",
      items: [
        { to: "/review", label: "BPM Review", icon: IconReview, match: ["/review"], badge: "review" },
        { to: "/duplicates", label: "Duplicates", icon: IconDuplicates, match: ["/duplicates", "/compare"] },
        { to: "/stats", label: "Stats", icon: IconStats, match: ["/stats"] },
      ],
    });
  }
  sections.push({
    label: "System",
    items: admin
      ? [
          { to: "/settings", label: "Settings", icon: IconSettings, match: ["/settings"] },
          { to: "/about", label: "About", icon: IconAbout, match: ["/about"] },
        ]
      : [
          { to: "/account", label: "Account", icon: IconAccount, match: ["/account"] },
          { to: "/about", label: "About", icon: IconAbout, match: ["/about"] },
        ],
  });
  return sections;
}

function isActivePath(pathname: string, match: string[]): boolean {
  return match.some((p) => pathname === p || pathname.startsWith(p + "/"));
}

function stateColor(s: ScanState): { color: string; pulsing: boolean; label: string; labelColor: string } {
  switch (s) {
    case "analysing":
    case "watching":
      return { color: "var(--accent)", pulsing: true, label: "Analyzing", labelColor: "var(--accent-2)" };
    case "paused":
      return { color: "var(--warn-fg)", pulsing: false, label: "Paused", labelColor: "var(--warn-fg)" };
    case "stopping":
      return { color: "var(--err-fg)", pulsing: true, label: "Stopping…", labelColor: "var(--err-fg)" };
    default:
      return { color: "var(--muted)", pulsing: false, label: "Idle", labelColor: "var(--muted)" };
  }
}

function Dot({ color, pulsing }: { color: string; pulsing: boolean }) {
  return (
    <span
      className={"scan-dot" + (pulsing ? " pulsing" : "")}
      style={{ background: color, boxShadow: `0 0 0 3px ${color}33` }}
    />
  );
}

function ScanControls({ state, act, mobile }: { state: ScanState; act: (a: "start" | "pause" | "resume" | "stop") => void; mobile?: boolean }) {
  const info = stateColor(state);
  const btnClass = mobile ? "btn btn-ghost btn-sm" : "btn btn-bare btn-sm";
  return (
    <>
      <span style={{ display: "flex", alignItems: "center", gap: 6, fontSize: mobile ? 13 : 12, flexShrink: 0 }} title={info.label}>
        <Dot color={info.color} pulsing={info.pulsing} />
        <span className="scan-label" style={{ color: info.labelColor, fontWeight: 500 }}>{info.label}</span>
      </span>
      {state === "idle" && (
        <button className={btnClass} style={{ color: "var(--ok-fg)" }} onClick={() => act("start")} title="Start scan">
          ▶<span className="btn-label"> Start scan</span>
        </button>
      )}
      {state === "analysing" && (
        <>
          <button className={btnClass} onClick={() => act("pause")} title="Pause scan">
            <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor">
              <rect x="6" y="4" width="4" height="16" rx="1" />
              <rect x="14" y="4" width="4" height="16" rx="1" />
            </svg>
            {mobile && " Pause"}
          </button>
          <button className={mobile ? "btn btn-danger btn-sm" : "btn btn-bare btn-sm"} style={mobile ? {} : { color: "var(--err-fg)" }} onClick={() => act("stop")} title="Stop scan">
            <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor">
              <rect x="5" y="5" width="14" height="14" rx="2" />
            </svg>
            {mobile && " Stop"}
          </button>
        </>
      )}
      {state === "paused" && (
        <button className={btnClass} style={{ color: "var(--ok-fg)" }} onClick={() => act("resume")} title="Resume scan">
          <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor">
            <polygon points="6,4 20,12 6,20" />
          </svg>
          {mobile && " Resume"}
        </button>
      )}
    </>
  );
}

/** Desktop sidebar footer: the scan status promoted to a small block — state +
 *  live count on top, a thin progress bar while analysing, full-width controls. */
function SidebarScan({ state, act, progress }: { state: ScanState; act: (a: "start" | "pause" | "resume" | "stop") => void; progress: Progress | null }) {
  const info = stateColor(state);
  const scanning = state === "analysing" && !!progress && progress.total > 0;
  const watching = state === "watching" && !!progress && (progress.batch_total ?? 0) > 0;
  const done = watching ? (progress!.batch_done ?? 0) : scanning ? progress!.completed : 0;
  const total = watching ? progress!.batch_total! : scanning ? progress!.total : 0;
  const pct = total > 0 ? Math.round((done / total) * 100) : 0;
  return (
    <div className="sidebar-scan">
      <div className="sidebar-scan-head">
        <Dot color={info.color} pulsing={info.pulsing} />
        <span className="scan-label" style={{ color: info.labelColor, fontWeight: 500, fontSize: 12 }}>{info.label}</span>
        {(scanning || watching) && <span className="sidebar-scan-count">{done} / {total}</span>}
      </div>
      {(scanning || watching) && (
        <div className="sidebar-scan-track"><div className="sidebar-scan-fill" style={{ width: `${pct}%` }} /></div>
      )}
      {watching && (
        <div className="sidebar-scan-file" title={progress!.batch_file || "New files in the music folder"}>
          {progress!.batch_file || "New files in the music folder"}
        </div>
      )}
      <div className="sidebar-scan-btns">
        {state === "idle" && (
          <button className="btn btn-ghost btn-sm" style={{ color: "var(--ok-fg)" }} onClick={() => act("start")} title="Start scan">
            <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><polygon points="6,4 20,12 6,20" /></svg>
            <span className="btn-label"> Start scan</span>
          </button>
        )}
        {state === "analysing" && (
          <>
            <button className="btn btn-ghost btn-sm" onClick={() => act("pause")} title="Pause scan">
              <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4" width="4" height="16" rx="1" /><rect x="14" y="4" width="4" height="16" rx="1" /></svg>
              <span className="btn-label"> Pause</span>
            </button>
            <button className="btn btn-danger btn-sm" onClick={() => act("stop")} title="Stop scan">
              <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><rect x="5" y="5" width="14" height="14" rx="2" /></svg>
              <span className="btn-label"> Stop</span>
            </button>
          </>
        )}
        {state === "paused" && (
          <button className="btn btn-ghost btn-sm" style={{ color: "var(--ok-fg)" }} onClick={() => act("resume")} title="Resume scan">
            <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><polygon points="6,4 20,12 6,20" /></svg>
            <span className="btn-label"> Resume</span>
          </button>
        )}
        {state === "stopping" && <span style={{ fontSize: 12, color: "var(--err-fg)" }}>Stopping…</span>}
      </div>
    </div>
  );
}

function Logo({ to = "/home", sub }: { to?: string; sub?: string }) {
  const standalone = useAuthOptional()?.navidromeActive === false;
  return (
    <NavLink to={to} className="nav-logo">
      <div className="nav-logo-tile">
        <BpmMark size={17} />
      </div>
      <div className="nav-logo-text">
        <span className="nav-logo-title">BPM Tagger</span>
        <span className="nav-logo-sub">{sub ?? (standalone ? "cadence player" : "for navidrome")}</span>
      </div>
    </NavLink>
  );
}

/* Player ("Run-only") chrome. The kiosk role reaches only its own pages — Run,
 * optionally Listen (the admin's listen-mode setting), and a player-specific
 * About — so it gets a stripped-down nav: no scan controls, no tagging
 * sections, no data-fetching hooks (the backend 403s those endpoints for
 * players anyway). Desktop shows a slim sidebar; below 1100px the
 * PlayerMobileBar takes over (mirroring the admin sidebar/top-bar split). */
type PlayerItem = { to: string; label: string; icon: () => JSX.Element };

/** The kiosk tabs for the configured listen mode — mirrors the routes
 *  PlayerLayout mounts (App.tsx), so the nav never offers a dead link. An
 *  unrecognized mode degrades to the original Run-only kiosk. */
export function playerItems(listenMode: string): PlayerItem[] {
  const mode = ["on", "default", "only"].includes(listenMode) ? listenMode : "off";
  const items: PlayerItem[] = [];
  if (mode !== "only") items.push({ to: "/run", label: "Run", icon: IconRun });
  if (mode !== "off") items.push({ to: "/listen", label: "Listen", icon: IconListen });
  items.push({ to: "/about", label: "About", icon: IconAbout });
  return items;
}

/** Kiosk brand + logo target for the configured listen mode. */
function playerBrand(listenMode: string): { home: string; sub: string } {
  if (listenMode === "only") return { home: "/listen", sub: "player" };
  if (listenMode === "default") return { home: "/listen", sub: "player" };
  return { home: "/run", sub: "run mode" };
}

export function PlayerNav() {
  const { logout, listenMode } = useAuth();
  const location = useLocation();
  const brand = playerBrand(listenMode);
  return (
    <aside className="app-sidebar">
      <Logo to={brand.home} sub={brand.sub} />
      <div className="sidebar-section">
        <div className="sidebar-section-label">Player</div>
        {playerItems(listenMode).map((l) => (
          <NavLink
            key={l.to}
            to={l.to}
            title={l.label}
            className={"sidebar-link" + (location.pathname === l.to ? " active" : "")}
          >
            <l.icon />
            <span className="sidebar-link-label">{l.label}</span>
          </NavLink>
        ))}
      </div>
      <div className="sidebar-footer">
        <div className="sidebar-footer-row">
          <ThemeToggle />
          <button
            className="btn btn-bare btn-sm"
            style={{ color: "var(--err-fg)" }}
            onClick={() => logout()}
            title="Sign out"
          >
            <IconLogout />
            <span className="btn-label"> Sign out</span>
          </button>
        </div>
      </div>
    </aside>
  );
}

/** Compact top bar for the player kiosk below 1100px, where the sidebar hides.
 *  Brand on the left, Run/About tabs + sign-out on the right; a CSS rule keeps
 *  it out of the way on desktop, so both layouts stay in sync. */
export function PlayerMobileBar() {
  const { logout, listenMode } = useAuth();
  const location = useLocation();
  const brand = playerBrand(listenMode);
  return (
    <div className="player-mobile-bar">
      <div className="nav-logo-tile" style={{ width: 30, height: 30 }}>
        <BpmMark size={18} />
      </div>
      <div className="nav-logo-text">
        <span className="nav-logo-title">BPM Tagger</span>
        <span className="nav-logo-sub">{brand.sub === "player" ? "Player" : "Run mode"}</span>
      </div>
      <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 2 }}>
        {playerItems(listenMode).map((l) => (
          <NavLink
            key={l.to}
            to={l.to}
            className="btn btn-bare btn-sm"
            style={{ padding: "5px 9px", fontWeight: 600, color: location.pathname === l.to ? "var(--accent-2)" : "var(--muted)" }}
          >
            {l.label}
          </NavLink>
        ))}
        <button className="btn btn-ghost btn-sm" style={{ marginLeft: 4 }} onClick={() => logout()} title="Sign out">
          Sign out
        </button>
      </div>
    </div>
  );
}

const COLLAPSE_KEY = "bpmtagger.sidebarCollapsed";

export default function Nav() {
  const { reviewCount, logout, role } = useAuth();
  const isAdmin = role === "admin";
  const [open, setOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSE_KEY) === "1");
  const location = useLocation();
  const panelRef = useRef<HTMLDivElement>(null);
  const { state, act, progress } = useScan();
  const activity = useActivity();
  const dot = stateColor(state);
  // Idle scan but background work running: the dot still says so.
  const dotColor = !dot.pulsing && activity.length > 0 ? "var(--accent)" : dot.color;

  const sections = buildSections(role);
  const badgeCount = (item: NavItem) => (item.badge === "review" ? reviewCount : 0);

  // The collapsed state lives on <body> so .app-main and .player-bar (outside
  // this component) can follow the sidebar width via --sidebar-w.
  useEffect(() => {
    document.body.classList.toggle("sidebar-collapsed", collapsed);
    localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0");
    return () => document.body.classList.remove("sidebar-collapsed");
  }, [collapsed]);

  // Close the mobile panel on navigation.
  useEffect(() => setOpen(false), [location.pathname]);

  // Close on outside click.
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (!panelRef.current) return;
      const t = e.target as Element;
      if (!t.closest("#nav-mobile-panel") && !t.closest("#nav-hamburger")) setOpen(false);
    };
    document.addEventListener("click", onClick);
    return () => document.removeEventListener("click", onClick);
  }, [open]);

  return (
    <>
      {/* Desktop sidebar */}
      <aside className="app-sidebar">
        <Logo />
        {/* Only this region scrolls on short viewports — the logo above and the
            collapse button + footer below stay pinned and always reachable. */}
        <div className="sidebar-nav-scroll">
          {sections.map((s) => (
            <div key={s.label} className="sidebar-section">
              <div className="sidebar-section-label">{s.label}</div>
              {s.items.map((l) => (
                <NavLink
                  key={l.to}
                  to={l.to}
                  title={l.label}
                  className={"sidebar-link" + (isActivePath(location.pathname, l.match) ? " active" : "")}
                >
                  <l.icon />
                  <span className="sidebar-link-label">{l.label}</span>
                  {badgeCount(l) > 0 && <span className="nav-badge">{badgeCount(l)}</span>}
                </NavLink>
              ))}
            </div>
          ))}
        </div>
        <button
          className="sidebar-collapse-btn"
          onClick={() => setCollapsed((c) => !c)}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-expanded={!collapsed}
        >
          {collapsed ? (
            <svg {...ic}><path d="M6 17l5-5-5-5M13 17l5-5-5-5" /></svg>
          ) : (
            <svg {...ic}><path d="M11 17l-5-5 5-5M18 17l-5-5 5-5" /></svg>
          )}
        </button>
        <div className="sidebar-footer">
          {isAdmin && <SidebarScan state={state} act={act} progress={progress} />}
          <ActivityList items={activity} />
          <a
            href="https://ko-fi.com/paulojf"
            target="_blank"
            rel="noopener"
            className="btn btn-bare btn-sm"
            style={{ color: "var(--accent-2)", justifyContent: "flex-start", textDecoration: "none" }}
            title="Support BPM Tagger"
          >
            <IconHeart />
            <span className="btn-label"> Support</span>
          </a>
          <div className="sidebar-footer-row">
            <ThemeToggle />
            <button
              className="btn btn-bare btn-sm"
              style={{ color: "var(--err-fg)" }}
              onClick={() => logout()}
              title="Logout"
            >
              <IconLogout />
              <span className="btn-label"> Logout</span>
            </button>
          </div>
        </div>
      </aside>

      {/* Mobile top bar + panel */}
      <nav className="app-nav">
        <Logo />
        <span
          className={"scan-dot nav-scan-dot-mobile" + (dot.pulsing || activity.length > 0 ? " pulsing" : "")}
          title={[dot.label, ...activity.map((a) => a.label)].join(" · ")}
          style={{ background: dotColor, marginLeft: "auto", marginRight: 10, boxShadow: `0 0 0 3px ${dotColor}33` }}
        />
        <button
          id="nav-hamburger"
          className="nav-hamburger"
          aria-label="Toggle menu"
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
        >
          {open ? (
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M1 1 L13 13 M13 1 L1 13" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
            </svg>
          ) : (
            <svg width="18" height="13" viewBox="0 0 18 13" fill="none">
              <rect y="0" width="18" height="2" rx="1" fill="currentColor" />
              <rect y="5.5" width="18" height="2" rx="1" fill="currentColor" />
              <rect y="11" width="18" height="2" rx="1" fill="currentColor" />
            </svg>
          )}
        </button>

        <div
          id="nav-mobile-panel"
          ref={panelRef}
          className={"nav-mobile-panel" + (open ? " open" : "")}
          role="navigation"
          aria-label="Mobile navigation"
        >
          {sections.map((s) => (
            <div key={s.label}>
              <div className="nav-mobile-section">{s.label}</div>
              {s.items.map((l) => (
                <NavLink
                  key={l.to}
                  to={l.to}
                  className={"nav-mobile-link" + (isActivePath(location.pathname, l.match) ? " active" : "")}
                >
                  <l.icon />
                  {l.label}
                  {badgeCount(l) > 0 && <span className="nav-badge">{badgeCount(l)}</span>}
                </NavLink>
              ))}
            </div>
          ))}
          <div className="nav-mobile-sep" />
          {isAdmin && (
            <div style={{ padding: "6px 10px", display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <ScanControls state={state} act={act} mobile />
            </div>
          )}
          <div style={{ padding: "0 10px 6px" }}><ActivityList items={activity} /></div>
          <div className="nav-mobile-sep" />
          <ThemeToggle mobile />
          <a
            href="https://ko-fi.com/paulojf"
            target="_blank"
            rel="noopener"
            className="nav-mobile-link"
            style={{ width: "100%", color: "var(--accent-2)", textDecoration: "none" }}
          >
            <IconHeart />
            Support
          </a>
          <button
            className="nav-mobile-link"
            style={{ width: "100%", color: "var(--err-fg)", border: "none", background: "none", cursor: "pointer", textAlign: "left" }}
            onClick={() => logout()}
          >
            <IconLogout />
            Logout
          </button>
        </div>
      </nav>
    </>
  );
}
