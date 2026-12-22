import { Suspense, useEffect } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "./lib/auth";
import { consumeBootRestore, lastPage, rememberPage } from "./lib/lastPage";
import { lazyPage, prefetchPages } from "./lib/lazyPage";
import ErrorBoundary from "./components/ErrorBoundary";
import Nav, { PlayerNav, PlayerMobileBar } from "./components/Nav";
import PlayerBar from "./components/PlayerBar";
import InstallPingCard from "./components/InstallPingCard";
import WhatsNew from "./components/WhatsNew";
import Login from "./pages/Login";
import Run from "./pages/Run";
import Listen from "./pages/Listen";
import Player from "./pages/Player";
import PlayerAbout from "./pages/PlayerAbout";

// Loaded on demand, then in the background once the app is idle (prefetchPages).
// The players above ship with the app: someone out on a run may have no signal
// by the time they open one.
const Home = lazyPage(() => import("./pages/Home"));
const Tracks = lazyPage(() => import("./pages/Tracks"));
const TrackDetail = lazyPage(() => import("./pages/TrackDetail"));
const TrackCompare = lazyPage(() => import("./pages/TrackCompare"));
const Duplicates = lazyPage(() => import("./pages/Duplicates"));
const Artist = lazyPage(() => import("./pages/Artist"));
const Artists = lazyPage(() => import("./pages/Artists"));
const Album = lazyPage(() => import("./pages/Album"));
const Albums = lazyPage(() => import("./pages/Albums"));
const Playlists = lazyPage(() => import("./pages/Playlists"));
const PlaylistDetail = lazyPage(() => import("./pages/PlaylistDetail"));
const PlaylistDiff = lazyPage(() => import("./pages/PlaylistDiff"));
const Review = lazyPage(() => import("./pages/Review"));
const Cadence = lazyPage(() => import("./pages/Cadence"));
const Stats = lazyPage(() => import("./pages/Stats"));
const Settings = lazyPage(() => import("./pages/Settings"));
const About = lazyPage(() => import("./pages/About"));
const Account = lazyPage(() => import("./pages/Account"));

// The installed PWA always launches at its start_url (/run) — bounce that one
// entry to the last page the user had open (see lib/lastPage.ts; browser tabs
// and deep links are never redirected). Mounted inside each authenticated
// shell; `allow` lets the player shell keep the restore within its routable
// pages. One-shot per app load.
function BootRestore({ allow }: { allow?: (path: string) => boolean }) {
  const navigate = useNavigate();
  useEffect(() => {
    const target = consumeBootRestore(window.location.pathname + window.location.search);
    if (target && (!allow || allow(target.split("?")[0]))) navigate(target, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

function Layout({ children }: { children: React.ReactNode }) {
  // Run and Listen carry their own full-screen transport — the global bar
  // would duplicate it and steal vertical space on phones. Both also take the
  // container--run treatment (tight padding, no player-bar reserve) that their
  // one-screen mobile layout is budgeted against.
  const pathname = useLocation().pathname;
  const ownTransport = pathname === "/run" || pathname === "/listen";
  useEffect(() => prefetchPages(), []);
  return (
    <>
      <Nav />
      <div className="app-main">
        <div className={"container page-enter" + (ownTransport ? " container--run" : "")}>
          {/* A page that fails (or whose code can't be fetched) leaves the
              navigation and whatever is playing alone. */}
          <ErrorBoundary resetKey={pathname}>
            <Suspense fallback={<PageLoader />}>{children}</Suspense>
          </ErrorBoundary>
        </div>
      </div>
      {!ownTransport && <PlayerBar />}
      <InstallPingCard />
      <WhatsNew />
    </>
  );
}

// Locked-down shell for the run-only ("player") role: only the kiosk pages are
// routable — the backend independently refuses any endpoint those pages don't
// need. Which pages, and where the kiosk lands, is the admin's listen-mode
// setting (from /api/me):
//   off     → Run + About (the original kiosk)
//   on      → + Listen, landing stays /run
//   default → + Listen, landing is /listen
//   only    → Listen + About, /run itself redirects (pure jukebox)
// A slim PlayerNav fills the sidebar slot on desktop; below 1100px each page
// renders its own compact top bar. The global player bar stays off (Run and
// Listen carry their own transport).
function PlayerLayout() {
  const { listenMode } = useAuth();
  const pathname = useLocation().pathname;
  const ownTransport = pathname === "/run" || pathname === "/listen";
  const hasListen = listenMode !== "off";
  const hasRun = listenMode !== "only";
  const home = listenMode === "default" || listenMode === "only" ? "/listen" : "/run";
  return (
    <>
      <BootRestore allow={(p) => p === "/about" || (p === "/run" && hasRun) || (p === "/listen" && hasListen)} />
      <PlayerNav />
      {/* Player kiosk top bar, lifted out of the pages so it's a single sticky
          bar shared by the kiosk pages — consistent offset (no shift when
          switching pages) and it stays pinned while the page scrolls. Hidden
          ≥1101px, where the PlayerNav sidebar takes over. */}
      <PlayerMobileBar />
      <div className="app-main">
        <div className={"container page-enter" + (ownTransport ? " container--run" : "")}>
          <Routes>
            {hasRun && <Route path="/run" element={<Run />} />}
            {hasListen && <Route path="/listen" element={<Listen />} />}
            <Route path="/about" element={<PlayerAbout />} />
            <Route path="*" element={<Navigate to={home} replace />} />
          </Routes>
        </div>
      </div>
    </>
  );
}

function PageLoader() {
  return (
    <div role="status" style={{ padding: "64px 0", textAlign: "center", color: "var(--muted)", fontFamily: "var(--mono)", fontSize: 13 }}>
      Loading…
    </div>
  );
}

function FullScreenLoader() {
  return (
    <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", color: "var(--muted)" }}>
      <span style={{ fontFamily: "var(--mono)", fontSize: 13, animation: "pulse 1.2s ease-in-out infinite" }}>
        Loading…
      </span>
    </div>
  );
}

export default function App() {
  const { ready, authenticated, role } = useAuth();
  const location = useLocation();

  // Remember the page being viewed so the next launch can reopen it (the "/"
  // index redirect and the PWA BootRestore read it back). Recorded for every
  // role — the player shell's routes are a subset, and its restore filters.
  useEffect(() => {
    if (authenticated && location.pathname !== "/login" && location.pathname !== "/") {
      rememberPage(location.pathname + location.search);
    }
  }, [authenticated, location]);

  if (!ready) return <FullScreenLoader />;

  if (!authenticated) {
    // Any route while logged out → Login (preserve intended path via state).
    if (location.pathname === "/login") return <Login />;
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }

  // Run-only role: every route collapses to the player shell. The client router
  // never mounts the other pages, and the backend blocks their APIs regardless.
  if (role === "player") return <PlayerLayout />;

  // Authenticated: /login redirects into the app.
  if (location.pathname === "/login") return <Navigate to="/home" replace />;

  // Members get the regular shell without the admin pages (the server refuses
  // their endpoints regardless); those paths fall through to the library.
  const isAdmin = role === "admin";

  return (
    <Layout>
      <BootRestore />
      <Routes>
        {/* Bare-origin entry: reopen the last page this browser had open (a
            bogus saved value just falls through the catch-all to /home). */}
        <Route path="/" element={<Navigate to={lastPage() ?? "/home"} replace />} />
        <Route path="/home" element={<Home />} />
        <Route path="/tracks" element={<Tracks />} />
        <Route path="/track" element={<TrackDetail />} />
        {isAdmin && <Route path="/compare" element={<TrackCompare />} />}
        {isAdmin && <Route path="/duplicates" element={<Duplicates />} />}
        <Route path="/artists" element={<Artists />} />
        <Route path="/artist" element={<Artist />} />
        <Route path="/albums" element={<Albums />} />
        <Route path="/album" element={<Album />} />
        <Route path="/playlists" element={<Playlists />} />
        <Route path="/playlist" element={<PlaylistDetail />} />
        {/* Playlist operations are admin-side (the API is outside the
            default-deny player allowlist), so this lives here only. */}
        {isAdmin && <Route path="/playlist-diff" element={<PlaylistDiff />} />}
        {isAdmin && <Route path="/review" element={<Review />} />}
        <Route path="/run" element={<Player mode="run" />} />
        <Route path="/listen" element={<Player mode="listen" />} />
        {/* Cadence is admin-side only: it lives outside the player Routes block
            above (which bounces everything to /run), matching the default-deny
            allowlist that blocks its endpoints server-side. */}
        <Route path="/cadence" element={<Cadence />} />
        {isAdmin && <Route path="/stats" element={<Stats />} />}
        {isAdmin && <Route path="/settings" element={<Settings />} />}
        {!isAdmin && <Route path="/account" element={<Account />} />}
        <Route path="/about" element={<About />} />
        <Route path="*" element={<Navigate to="/home" replace />} />
      </Routes>
    </Layout>
  );
}
