import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useAuth, useAuthOptional } from "../lib/auth";
import { api } from "../lib/api";
import { useScan, type ScanState } from "../hooks/useScan";
import { useActivity } from "../hooks/useActivity";
import { usePlayer } from "../lib/player";
import ActivityList from "./ActivityList";
import { applyTheme, type Theme } from "../lib/theme";
import type { Progress } from "../lib/types";
import BpmMark from "./BpmMark";
import { Icon, Sheet, type IconName } from "../ui";

type ScanAct = (a: "start" | "pause" | "resume" | "stop") => void;

interface NavItem { to: string; label: string; match: string[]; icon: IconName; badge?: "review" }
interface NavSection { label: string; items: NavItem[] }

/** The menu, grouped by what people come to do: play, organize what they own, and
 *  get the tempo right. A member account gets no tagging or system pages. */
export function buildSections(role: string | null = "admin"): NavSection[] {
  const admin = role === "admin";
  const sections: NavSection[] = [
    {
      label: "Play",
      items: [
        { to: "/home", label: "Home", icon: "home", match: ["/home"] },
        // One entry for the player: Run and Listen are one page with a switch, so
        // it stays lit in both modes. It opens Run unless you're mid-Listen.
        { to: "/run", label: "Run & Listen", icon: "run", match: ["/run", "/listen"] },
      ],
    },
    {
      label: "Organize",
      items: [
        { to: "/tracks", label: "Library", icon: "library", match: ["/tracks", "/artists", "/albums", "/artist", "/album", "/track"] },
        { to: "/playlists", label: "Playlists", icon: "playlists", match: ["/playlists", "/playlist", "/playlist-diff"] },
        { to: "/cadence", label: "Cadences", icon: "cadence", match: ["/cadence"] },
      ],
    },
  ];
  if (admin) {
    sections[1].items.push({ to: "/duplicates", label: "Duplicates", icon: "duplicates", match: ["/duplicates", "/compare"] });
    sections.push({
      label: "Detect",
      items: [
        { to: "/review", label: "BPM review", icon: "review", match: ["/review"], badge: "review" },
        { to: "/stats", label: "Stats", icon: "stats", match: ["/stats"] },
      ],
    });
  }
  sections.push({
    label: "System",
    items: [
      admin
        ? { to: "/settings", label: "Settings", icon: "settings", match: ["/settings"] }
        : { to: "/account", label: "Account", icon: "account", match: ["/account"] },
      { to: "/about", label: "About", icon: "about", match: ["/about"] },
    ],
  });
  return sections;
}

function isActivePath(pathname: string, match: string[]): boolean {
  return match.some((p) => pathname === p || pathname.startsWith(p + "/"));
}

/** Where the Play entry leads: the mode that is running, Run when nothing is. */
function usePlayPath(): string {
  const { tempoLock, orderedQueue } = usePlayer();
  return !tempoLock && orderedQueue.length > 0 ? "/listen" : "/run";
}

const SCAN: Record<ScanState, { tone: string; label: string; live: boolean }> = {
  analysing: { tone: "live", label: "Analyzing", live: true },
  watching: { tone: "live", label: "Analyzing new files", live: true },
  paused: { tone: "warn", label: "Scan paused", live: false },
  stopping: { tone: "err", label: "Stopping", live: true },
  idle: { tone: "idle", label: "No scan running", live: false },
};
const scanInfo = (s: ScanState) => SCAN[s] ?? SCAN.idle;

function ThemeToggle({ row }: { row?: boolean }) {
  const signedIn = Boolean(useAuthOptional()?.authenticated);
  const [theme, setTheme] = useState<Theme>(() => (document.documentElement.dataset.theme as Theme) || "dark");
  const next: Theme = theme === "dark" ? "light" : "dark";
  const toggle = () => {
    applyTheme(next);
    setTheme(next);
    // Follow the account across devices; a failure keeps it local.
    if (signedIn) void api.post("/api/account/theme", { theme: next }).catch(() => {});
  };
  const label = next === "light" ? "Use light theme" : "Use dark theme";
  return row ? (
    <button type="button" className="menu-row" onClick={toggle}><Icon name={next === "light" ? "sun" : "moon"} />{label}</button>
  ) : (
    <button type="button" className="icon-btn" onClick={toggle} aria-label={label} title={label}>
      <Icon name={next === "light" ? "sun" : "moon"} />
    </button>
  );
}

const SUPPORT_URL = "https://ko-fi.com/paulojf";

/** Scan status with a live count, a bar while it works, and its controls. */
function ScanBlock({ state, act, progress }: { state: ScanState; act: ScanAct; progress: Progress | null }) {
  const info = scanInfo(state);
  const scanning = state === "analysing" && !!progress && progress.total > 0;
  const watching = state === "watching" && !!progress && (progress.batch_total ?? 0) > 0;
  const done = watching ? (progress!.batch_done ?? 0) : scanning ? progress!.completed : 0;
  const total = watching ? progress!.batch_total! : scanning ? progress!.total : 0;
  const pct = total > 0 ? Math.round((done / total) * 100) : 0;
  return (
    <div className="sidebar-scan">
      <div className="sidebar-scan-head">
        <span className={"scan-dot" + (info.live ? " pulsing" : "")} data-tone={info.tone} />
        <span className="scan-label">{info.label}</span>
        {total > 0 && <span className="sidebar-scan-count">{done} of {total}</span>}
      </div>
      {total > 0 && <div className="sidebar-scan-track"><div className="sidebar-scan-fill" style={{ width: `${pct}%` }} /></div>}
      {watching && progress!.batch_file && (
        <div className="sidebar-scan-file" title={progress!.batch_file}>{progress!.batch_file}</div>
      )}
      <div className="sidebar-scan-btns">
        {state === "idle" && (
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => act("start")} title="Look for new songs and detect their BPM">
            <Icon name="play" size={13} /><span className="btn-label">Start scan</span>
          </button>
        )}
        {state === "analysing" && (
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => act("pause")} title="Pause scan">
            <Icon name="pause" size={13} /><span className="btn-label">Pause</span>
          </button>
        )}
        {state === "paused" && (
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => act("resume")} title="Resume scan">
            <Icon name="play" size={13} /><span className="btn-label">Resume</span>
          </button>
        )}
        {(state === "analysing" || state === "paused") && (
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => act("stop")} title="Stop scan">
            <Icon name="stop" size={13} /><span className="btn-label">Stop</span>
          </button>
        )}
      </div>
    </div>
  );
}

function Logo({ to = "/home" }: { to?: string }) {
  return (
    <NavLink to={to} className="nav-logo" title="BPM Tagger">
      <span className="nav-logo-tile"><BpmMark size={20} /></span>
      <span className="nav-logo-title">BPM Tagger</span>
    </NavLink>
  );
}

function SideLink({ item, to, badge }: { item: NavItem; to?: string; badge?: number }) {
  const { pathname } = useLocation();
  return (
    <NavLink to={to ?? item.to} title={item.label} className={"sidebar-link" + (isActivePath(pathname, item.match) ? " active" : "")}>
      <Icon name={item.icon} />
      <span className="sidebar-link-label">{item.label}</span>
      {!!badge && <span className="nav-badge">{badge}</span>}
    </NavLink>
  );
}

/* ── Phone and tablet: tabs under the thumb ─────────────────────────────────
 * The four places people go stay one tap away at the bottom of the screen, with
 * everything else in a sheet behind "More". */

function TabBar({ tabs, moreLit, dot, more }: {
  tabs: { to: string; label: string; icon: IconName; match: string[] }[];
  moreLit: boolean;
  /** Something behind More wants a look: a count, or work in progress. */
  dot?: number | "live" | null;
  more: (close: () => void) => React.ReactNode;
}) {
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [pathname]);
  const active = tabs.findIndex((t) => isActivePath(pathname, t.match));
  const at = active >= 0 ? active : moreLit ? tabs.length : -1;
  return (
    <>
      <nav className="tabbar" aria-label="Main" data-empty={at < 0 || undefined}
           style={{ "--n": tabs.length + 1, "--i": Math.max(0, at) } as React.CSSProperties}>
        {tabs.map((t, i) => (
          <NavLink key={t.label} to={t.to} className={"tabbar-item" + (i === active ? " active" : "")}>
            <Icon name={t.icon} size={22} />
            <span>{t.label}</span>
          </NavLink>
        ))}
        <button type="button" className={"tabbar-item" + (at === tabs.length ? " active" : "")}
                aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(true)}>
          <span className="tabbar-icon">
            <Icon name="more" size={22} />
            {dot === "live" ? <span className="scan-dot pulsing" data-tone="live" /> : dot ? <span className="nav-badge">{dot > 99 ? "99+" : dot}</span> : null}
          </span>
          <span>More</span>
        </button>
      </nav>
      {open && <Sheet title="More" onClose={() => setOpen(false)}>{more(() => setOpen(false))}</Sheet>}
    </>
  );
}

function MenuLink({ item, badge, onClick }: { item: NavItem; badge?: number; onClick: () => void }) {
  const { pathname } = useLocation();
  return (
    <NavLink to={item.to} className={"menu-row" + (isActivePath(pathname, item.match) ? " active" : "")} onClick={onClick}>
      <Icon name={item.icon} />{item.label}
      {!!badge && <span className="nav-badge">{badge}</span>}
    </NavLink>
  );
}

/* ── Player accounts ────────────────────────────────────────────────────────
 * The kiosk role reaches only its own pages (Run, Listen when the admin's
 * listen-mode setting allows it, and About), so its menu holds just those. */

type PlayerItem = { to: string; label: string; icon: IconName };

/** The kiosk pages for the configured listen mode. Mirrors the routes
 *  PlayerLayout mounts (App.tsx), so the menu never offers a dead link. An
 *  unrecognized mode degrades to the original Run-only kiosk. */
export function playerItems(listenMode: string): PlayerItem[] {
  const mode = ["on", "default", "only"].includes(listenMode) ? listenMode : "off";
  const items: PlayerItem[] = [];
  if (mode !== "only") items.push({ to: "/run", label: "Run", icon: "run" });
  if (mode !== "off") items.push({ to: "/listen", label: "Listen", icon: "listen" });
  items.push({ to: "/about", label: "About", icon: "about" });
  return items;
}

const playerHome = (listenMode: string) => (listenMode === "only" || listenMode === "default" ? "/listen" : "/run");

export function PlayerNav() {
  const { logout, listenMode } = useAuth();
  return (
    <aside className="app-sidebar">
      <Logo to={playerHome(listenMode)} />
      <div className="sidebar-nav-scroll">
        <div className="sidebar-section">
          {playerItems(listenMode).map((l) => <SideLink key={l.to} item={{ ...l, match: [l.to] }} />)}
        </div>
      </div>
      <div className="sidebar-footer">
        <div className="sidebar-footer-row">
          <ThemeToggle />
          <button type="button" className="icon-btn" onClick={() => logout()} title="Sign out" aria-label="Sign out"><Icon name="signout" /></button>
        </div>
      </div>
    </aside>
  );
}

/** The kiosk's tabs below 1100px, where the sidebar gives way. */
export function PlayerMobileBar() {
  const { logout, listenMode } = useAuth();
  return (
    <TabBar
      tabs={playerItems(listenMode).map((l) => ({ ...l, match: [l.to] }))}
      moreLit={false}
      more={() => (
        <div className="menu-list">
          <ThemeToggle row />
          <button type="button" className="menu-row" onClick={() => logout()}><Icon name="signout" />Sign out</button>
        </div>
      )}
    />
  );
}

const COLLAPSE_KEY = "bpmtagger.sidebarCollapsed";

export default function Nav() {
  const { reviewCount, logout, role } = useAuth();
  const isAdmin = role === "admin";
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSE_KEY) === "1");
  const { pathname } = useLocation();
  const { state, act, progress } = useScan();
  const activity = useActivity();
  const playPath = usePlayPath();
  const sections = buildSections(role);
  const badge = (item: NavItem) => (item.badge === "review" ? reviewCount : 0);
  const items = sections.flatMap((s) => s.items);

  // The collapsed state lives on <body> so .app-main and .player-bar (outside
  // this component) can follow the sidebar width via --sidebar-w.
  useEffect(() => {
    document.body.classList.toggle("sidebar-collapsed", collapsed);
    localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0");
    return () => document.body.classList.remove("sidebar-collapsed");
  }, [collapsed]);

  const tabs = ["/home", "/run", "/tracks", "/playlists"].map((to) => {
    const it = items.find((i) => i.to === to)!;
    return to === "/run" ? { ...it, to: playPath, label: "Play" } : it;
  });
  const tabPaths = ["/home", "/run", "/tracks", "/playlists"];
  const rest = sections.map((s) => ({ ...s, items: s.items.filter((i) => !tabPaths.includes(i.to)) })).filter((s) => s.items.length > 0);
  const working = isAdmin && (scanInfo(state).live || activity.length > 0);

  return (
    <>
      <aside className="app-sidebar">
        <Logo />
        {/* Only this region scrolls on short windows: the logo above and the
            footer below stay put and always reachable. */}
        <nav className="sidebar-nav-scroll" aria-label="Main">
          {sections.map((s) => (
            <div key={s.label} className="sidebar-section">
              <div className="sidebar-section-label">{s.label}</div>
              {s.items.map((l) => <SideLink key={l.to} item={l} to={l.to === "/run" ? playPath : undefined} badge={badge(l)} />)}
            </div>
          ))}
        </nav>
        <div className="sidebar-footer">
          {isAdmin && <ScanBlock state={state} act={act} progress={progress} />}
          <ActivityList items={activity} />
          <div className="sidebar-footer-row">
            <button type="button" className="icon-btn" onClick={() => setCollapsed((c) => !c)} aria-expanded={!collapsed}
                    aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} title={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
              <Icon name={collapsed ? "expand" : "collapse"} />
            </button>
            <ThemeToggle />
            <a className="icon-btn" href={SUPPORT_URL} target="_blank" rel="noopener" aria-label="Support BPM Tagger" title="Support BPM Tagger"><Icon name="heart" /></a>
            <button type="button" className="icon-btn" onClick={() => logout()} aria-label="Sign out" title="Sign out"><Icon name="signout" /></button>
          </div>
        </div>
      </aside>

      <TabBar
        tabs={tabs}
        moreLit={rest.some((s) => s.items.some((i) => isActivePath(pathname, i.match)))}
        dot={working ? "live" : reviewCount || null}
        more={(close) => (
          <>
            {isAdmin && <ScanBlock state={state} act={act} progress={progress} />}
            <ActivityList items={activity} />
            <div className="menu-list">
              {rest.flatMap((s) => s.items).map((i) => <MenuLink key={i.to} item={i} badge={badge(i)} onClick={close} />)}
            </div>
            <div className="menu-list">
              <ThemeToggle row />
              <a className="menu-row" href={SUPPORT_URL} target="_blank" rel="noopener"><Icon name="heart" />Support BPM Tagger</a>
              <button type="button" className="menu-row" onClick={() => logout()}><Icon name="signout" />Sign out</button>
            </div>
          </>
        )}
      />
    </>
  );
}
