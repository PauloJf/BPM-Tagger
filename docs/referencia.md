# Referência técnica

The technical description that was in `CLAUDE.md` until 2027-01-01, with outdated points corrected. The rules are in `CLAUDE.md`; where they differ, those win. "This file" below means this description.

## Cost Guardrail (ALWAYS ENFORCE)

Before taking any action that could incur charges on the team plan — including but not limited to: making API calls, spawning paid agents (e.g. /ultrareview), running cloud services, using billable MCP tools, or any other metered resource — always warn the user and ask for explicit confirmation before proceeding.

---

## Project Identity

| Field | Value |
|---|---|
| Name | BPM Tagger |
| Version | see `VERSION` |
| GitHub | https://github.com/PauloJf/BPM-Tagger (public since 2026-05-27) |
| Docker Hub | `gatoserio/bpm-tagger:latest` (slim) · `gatoserio/bpm-tagger:full` (PyTorch/deeprhythm) |
| Author | Paulo (paulo@gatoserio.dev) |
| Git identity | `Paulo <PauloJf@users.noreply.github.com>` (GitHub rejects pushes exposing the private address, GH007) |
| Origin | Built by a runner who needed BPM-tagged music for cadence-synced running |

---

## What It Does

**Positioning (since the v2.13.x docs reframe):** the name stays "BPM Tagger", but the docs now lead with what the app became — **a cadence-synced running player for your own music**, built on the tagging engine. Three pillars, in this order: **BPM engine · Run (cadence player) · library companion**. New features and docs should be framed against these pillars; the app runs as a Navidrome *companion* **or standalone** (`SERVER_MODE`: auto / companion / standalone; `config.navidrome_active()` is the single gate for anything that talks to Navidrome). Standalone means BPM Tagger serves apps through its Subsonic API with no Navidrome; the multi-user pool and libraries that build on it are planned in `docs/plans/users-and-libraries.md`.

Automatically detects the BPM of every track in a [Navidrome](https://www.navidrome.org/) music library, writes the result back to the file's metadata tag, tracks everything in a SQLite database, sends batched [ntfy](https://ntfy.sh/) notifications, and exposes a password-protected **React** web UI for reviewing and correcting results. The UI installs as a **PWA** (reopens the last-used page — start_url `/run` on first launch, restore logic in `frontend/src/lib/lastPage.ts`; Media Session lock-screen controls; app shell/API never cached by design — but **audio is offline-preloadable**: the service worker serves `/audio` from a capped per-device cache filled by the player's look-ahead and the Run page's per-preset "Prepare offline" downloads, HTTPS-only since it rides the Cache API — see `frontend/src/lib/offline.ts` + `frontend/public/sw.js`) and includes **Run mode** — a tempo-run cadence player: octave-folded BPM queue building preferring **starred** tracks, and a pitch-preserving tempo lock via `playbackRate` — plus **Listen mode** (`/listen`), the regular non-cadence player: play a playlist in order or shuffled at native speed (no BPM required), with a **radio** auto-refill from the same playlist, or (**similar** mode) with related tracks from the library for any queue. Offline "similar" picks (same artist, then octave-folded tempo) live in `web/similar.py`, shared by `/api/related/library` (Similar panel + similar radio) and Subsonic `getSimilarSongs`. The kiosk (player role) gets Listen per the four-level `player_listen_mode` setting (`off`/`on`/`default`/`only` — up to a pure jukebox with no Run page), enforced server-side.

**The grabber was detached.** The optional Music Grabber (Spotify playlist watching + downloading) no longer lives in this repo: it is a separate project (Music Grabber) that coordinates through the shared music folder — BPM Tagger picks new files up in watch mode — and optionally over HTTP. `GRABBER_ENABLED` and the other grabber settings are ignored (stale keys stay in `settings.json`); old Spotify-source playlists stay as static playlists. Don't reintroduce downloading, Spotify OAuth or provider code here, and keep the public docs free of download mechanics. Plan: `docs/plans/grabber-detach.md`.

---

## Core vs optional layers

The core is **BPM detection + tag writing + the SQLite record** (`bpm/`, `scan/`, `db/`, `config.py`, `main.py`). Everything else — `web/`, `integrations/`, `notify/`, `install_ping.py` — is an optional layer: off by default or inert until configured, and **never imported at module level by core code** (lazy imports behind a config check only). `tests/test_core_isolation.py` enforces this, and the `core-only` CI job runs every `pytest.mark.core` test with only `requirements-core.txt` installed. New core tests: add `pytestmark = pytest.mark.core`. New features: add an opt-in toggle. See `docs/plans/core-decoupling.md`.

## Repository Layout

| File / Dir | Purpose |
|---|---|
| `bpm_tagger/` | Backend package — `python -m bpm_tagger` (see sub-modules below) |
| `bpm_tagger/main.py` | Entry point: build config → dispatch on `MODE` |
| `bpm_tagger/config.py` | env → config table, `settings.json` overrides, version discovery |
| `bpm_tagger/db/` | `BPMDatabase` — SQLite, WAL, additive migrations. Split into domain mixins: `base.py` (connect + schema/migrations), `tracks.py`, `playlists.py`, `players.py`, `runs.py` (run journal + per-account play attribution), composed in `database.py`; `constants.py` holds `TRACK_SORTS`. Import surface unchanged (`from bpm_tagger.db import BPMDatabase`) |
| `bpm_tagger/bpm/` | Detection: `detectors.py`, `pipeline.py` (reconcile/normalize + `ScanProgress`), `tags.py`, `waveform.py` |
| `bpm_tagger/scan/` | `scanner.py` (`BPMTagger`), `watcher.py` (filesystem watch mode) |
| `bpm_tagger/integrations/` | `navidrome.py` (Subsonic rescan), `isrc.py`, `musicbrainz.py` |
| `bpm_tagger/notify/` | `ntfy.py` — `NotificationManager` |
| `bpm_tagger/web/` | Flask app factory (`app.py`), `auth.py` (CSRF), `state.py`, and JSON API blueprints under `api/` |
| `bpm_tagger/web/covers.py`, `web/transport.py` | Resized, disk-cached cover art (web UI `?size=` and Subsonic `getCoverArt`) · gzip, asset caching and request-body limits |
| `bpm_tagger/text.py` | Stdlib-only title/artist normalizers (`normalize_artist`, `split_artist_credits`, …) — used by the core; `matching.py` re-exports them and adds the rapidfuzz scoring |
| `bpm_tagger/matching.py`, `tagging.py`, `path_template.py` | Shared helpers used by the optional layers (fuzzy match scoring, tag/cover writing, path templates). Root-level and free of grabber/web/integrations imports (`tests/test_core_isolation.py` enforces it, and that nothing imports `bpm_tagger.grabber`) |
| `bpm_tagger/library_artists.py` | `build_library_artists` — which artists the library holds, for the Related panel |
| `bpm_tagger/activity.py` | Stdlib-only registry (`track(key, label)`) of short background work with no progress object of its own — the Navidrome syncs. `web/api/activity.py` combines it with the bulk fills' counters for `/api/activity` |
| `bpm_tagger/hooks.py` | Neutral hooks the core fires for optional layers (`library_changed` → Navidrome rescan when configured) |
| `bpm_tagger/trash.py` | Soft-delete / recoverable trash for duplicate resolution |
| `frontend/` | React SPA (Vite + TypeScript + Tailwind); built to `frontend/dist`, served by Flask |
| `web_ui.py` | Back-compat shim → re-exports `bpm_tagger.web.app.start` / `create_app` |
| `tests/` | pytest suite (`conftest.py` + `test_*.py`); `pytest.ini` sets `pythonpath` |
| `ruff.toml` | Ruff lint config |
| `run.ps1` | Local Windows dev launcher |
| `requirements-core.txt` | Core-only deps (detection + tagging); CI's `core-only` job installs just this |
| `requirements.txt` | Core + every optional layer (`-r requirements-core.txt`); what the Docker image installs |
| `Dockerfile` | Multi-stage build; `WITH_DEEPRHYTHM=true` for full image; builds the frontend bundle |
| `docker-compose.yml` | Primary deployment path |
| `.github/workflows/ci.yml` | CI on push/PR — backend (ruff + pytest) and frontend (tsc + build) |
| `.github/workflows/docker-publish.yml` | Builds & pushes both image variants — auto after green CI on `main` when `VERSION` is new; manual dispatch force-publishes |
| `VERSION` | Single source of version truth for CI |
| `README.md` | Full user-facing documentation |
| `DOCKERHUB_README.md` | Docker Hub short description |
| `CHANGELOG.md` | Version history |
| `docs/features.md` | Every feature in detail; the README's Features section is the short version |
| `docs/screenshots/` | UI screenshots used in both READMEs; regenerate with `pwsh scripts/screenshots/capture.ps1` (Docker, made-up demo library) |

---

## Architecture

### Entry Point & Thread Model

```
bpm_tagger.main()  (bpm_tagger/main.py)
  ├── build_config() (env) → load_settings_override() (/data/settings.json)
  ├── creates BPMTagger (owns BPMDatabase + NotificationManager)
  ├── if ENABLE_UI: [daemon thread] bpm_tagger.web.app.start() ← Flask/Waitress on :5000
  └── dispatches on MODE: scan_all / scan_unscanned / scan_review / watch / watch_all / report / lock / unlock
```

### BPM Detection Pipeline

Three detectors run in order per file:

1. **deeprhythm** — PyTorch CNN; lazy-loaded per worker thread. Full image only.
2. **essentia** — `RhythmExtractor2013(method="multifeature")` at 44 100 Hz; optional, fails gracefully.
3. **librosa** — always present; multi-segment analysis, returns median BPM + beat-consistency confidence.

Detectors live in `bpm/detectors.py`; `bpm/pipeline.py` orchestrates per-file detection (`detect_bpm()`), reconciliation (`_reconcile()` → `(final_bpm, needs_review)`), and normalization (`_normalize_bpm()` into `[BPM_MIN, BPM_MAX]`), plus the shared `ScanProgress` state. Tag writing is `bpm/tags.py` (`write_bpm_tag`); waveform peaks are `bpm/waveform.py`.

### Scan Phases (`scan/scanner.py` → `BPMTagger`; watch mode in `scan/watcher.py`)

1. **Discovery** — bulk-registers all audio files as `status='pending'` (skips locked/unchanged). Library is immediately visible in UI.
2. **Processing** — `ThreadPoolExecutor` processes all `pending` rows. `_pause_event` / `_stop_event` control pause/stop.

`file_hash` = `size:mtime` (not content hash) for speed. Hash is re-read after tag write to avoid re-analysis loop.

### Grabber (detached)

`bpm_tagger/grabber/` is gone; see **What It Does** above. The only link left is HTTP: `integrations/music_grabber.py` + `web/api/grabber.py` send *requests* for missing tracks to a separate Music Grabber's `/api/v1` (API key with the `request` scope, server to server, inert until `MUSIC_GRABBER_URL` + key are set) and track their state in a `grabber_requests` table created on first use. No downloading here. What remains of it here: the legacy `grab_*`, `oauth_tokens` and `suggestions` tables are no longer created for new databases, and existing databases keep theirs untouched (never dropped, so a rollback or a re-run of the export keeps working) — nothing reads or writes them; `PeriodicSync` syncs Navidrome playlists, stars and play counts only; `GRABBER_ENABLED=true` only logs a startup warning.

### Ecosystem link (optional)

Decision: `docs/plans/ecosystem/ADR-002-identity.md`. BPM Tagger is the identity provider for companion apps behind one gateway: `web/api/ecosystem.py` mints 60-second single-use HMAC tokens (`web/ecosystem_token.py`, stdlib only, kept byte-identical in the companion and pinned by hash) when `ECOSYSTEM_SECRET` (env only, 32+ chars) is set; every route 404s without it. Cross-app APIs have written contracts in `docs/contracts/*.json`, pinned by digest in the tests on both sides. Still no shared DB and no Python imports between the apps.

### Database (`bpm_tagger/db/` → `BPMDatabase`)

SQLite, WAL mode. Schema migrations are additive `ALTER TABLE ADD COLUMN` in `_migrate()` — safe on existing DBs.

`tracks` key columns: `file_path`, `file_hash`, `bpm` / `bpm_dr` / `bpm_es` / `bpm_lb`, `bpm_confidence`, `detector`, `status` (`pending` / `done` / `error` / `deleted`), `needs_review`, `reviewed`, `locked`, `starred`, `disliked`, `isrc`, `managed`, `waveform_peaks` (JSON, lazy-computed). Tag-index columns (library matching, Subsonic, Related): `title` / `artist` / `album` / `album_artist` / `norm_artist` / `norm_title` / `duration_ms` / `spotify_track_id`.

Legacy grabber tables (not created for new DBs; left untouched in existing ones for rollback): `grab_queue`, `grab_candidates`, `grab_events`, `oauth_tokens`, `suggestions`, `suggestion_dismissed`. `tests/test_legacy_tables.py` pins both behaviours. Still live: `playlists` (navidrome / local rows; old `spotify` rows are static), `playlist_tracks`, `dismissed_dupes`.

### Web UI (`bpm_tagger/web/`, React SPA + Flask JSON API)

- **Frontend** is a React SPA (`frontend/`, Vite + TypeScript + Tailwind) built to `frontend/dist`. Flask serves the hashed bundle, static shell, and an `index.html` catch-all for client routes; `web_ui.py` is a back-compat shim.
- **Backend** is a Flask app factory (`web/app.py` → `create_app` / `start`), served by Waitress on `UI_PORT` (default 5000, 12 threads). JSON API split into blueprints under `web/api/`: `auth`, `tracks`, `scan`, `stats`, `settings`, `media`, `playlists`, `playlist_ops` (diff/merge/split), `lyrics`, `loudness`, `images`, `run`, `listen`, `player_state`, `players`, `related` (Related panel + Deezer browse), `mcp` (optional MCP server, tools in `web/mcp/`), `waveform` (back-fill job), `activity` (the sidebar's background-activity feed), `jobs` (bulk-job schedules + the `jobs`-scope `/api/v1/jobs`; the jobs themselves are Flask-free in `integrations/bulk_fill.py`, their scheduler in `integrations/job_schedule.py`, what they remember in `db/jobs.py`), `subsonic_admin` (Subsonic toggle + credentials).
- **Optional Subsonic API** (`web/subsonic/`, `SUBSONIC_ENABLED`): a stateless `/rest/*` blueprint registered only when enabled (CSRF-exempt, no session). Own credentials per account (`subsonic_credentials` table: hashed API key + generated password); player users are scoped to their playlists via a `scope` argument on every `db/subsonic.py` query. Album lists read `subsonic_album_index`, kept current by triggers on `tracks` that exist only while the API is enabled. Genres are in the core tag index (`tracks.genre` + `track_genres`). Queries in `db/subsonic.py`. Plan: `docs/plans/subsonic-api.md`.
- **Roles:** `admin` (single, `UI_PASSWORD`), and named accounts in the `players` table with `role` = `player` (Run/Listen kiosk, `_PLAYER_ALLOWED`; playlist-scoped unless `full_access`) or `member` (regular SPA without admin tools, `_MEMBER_ALLOWED`; whole library). The shared `RUN_PASSWORD` guest (role `player`, no `player_id`) is deprecated since v2.21: it can't be newly enabled and converts to a named player via `/api/settings/run-password/convert`; removing it is the follow-up. Both lists in `web/app.py` are default-deny; admin-only checks in handlers use `role != "admin"`, never `== "player"`. Plays/ratings attribute to `player:<id>` (`session_owner`).
- Shared request state lives in `web/state.py` (`AppState`, on `app.extensions["state"]`) — holds `db`, `progress`, `tagger`, config, `settings_path`.
- All state-changing routes require a per-session CSRF token (`web/auth.py`; SPA fetches it from `/api/me`). File paths are validated against `MUSIC_DIR`.
- Security: `SameSite=Lax` + `HttpOnly` cookies (`Secure` when `UI_PUBLIC_URL` is https), CSP restricting to same-origin (Spotify/Deezer image CDNs allowed for cover art), standard hardening headers.
- Runtime settings saved to `/data/settings.json` (`config.save_settings`) — no restart needed for most changes.
- Restart via the settings API uses `os.execv()` (in-place process replacement).
- Waveform cache: in-memory dict → DB `waveform_peaks` → on-demand librosa recompute (deduplicated via `threading.Event`).

### Settings Persistence

`/data/settings.json` overrides env vars at startup. Env vars = defaults; UI = source of truth after first write.

### Notifications (`bpm_tagger/notify/ntfy.py` → `NotificationManager`)

Batches ntfy pushes: fires on `NTFY_BATCH_SIZE` tracks accumulated **or** `NTFY_MIN_INTERVAL` seconds elapsed. Watch mode flushes every 60 s. Scan summaries and review reports are separate messages.

---

## Docker Image Variants

| Build arg | Tag | Detectors | Peak RAM |
|---|---|---|---|
| `WITH_DEEPRHYTHM=false` (default) | `:latest` | essentia + librosa | ~400 MB |
| `WITH_DEEPRHYTHM=true` | `:full` | deeprhythm + essentia + librosa | ~1.8 GB |

`USE_DEEPRHYTHM` env var controls runtime usage (detector must also be present in the image).

Both variants (and the betas) are multi-arch: `linux/amd64` + `linux/arm64`, built under QEMU in `docker-publish.yml` / `docker-beta.yml`. essentia has no Linux arm64 wheel, so the Dockerfile installs it wheels-only and arm64 images run without it. The frontend stage builds on `$BUILDPLATFORM` (the bundle is arch-independent).

---

## Key Commands

### Docker (primary)

```bash
# Build and start (slim)
docker compose up -d --build

# Build full image
docker build --build-arg WITH_DEEPRHYTHM=true -t bpm-tagger:full .

# Follow logs
docker compose logs -f

# One-shot mode (e.g. lock a track)
docker compose run --rm --no-deps bpm-tagger \
  env MODE=lock LOCK_FILE="/music/artist/track.mp3" LOCK_BPM=128 \
  python -m bpm_tagger
```

### Local

```bash
pip install -r requirements.txt
pip install --pre essentia   # optional

MODE=scan_unscanned MUSIC_DIR=/path/to/music DB_PATH=./bpm.db python -m bpm_tagger
ENABLE_UI=true UI_PASSWORD=<pw> MODE=watch MUSIC_DIR=/path/to/music python -m bpm_tagger
```

On Windows, `run.ps1` wraps the local launch.

### Frontend

```bash
cd frontend
npm ci
npm run dev        # Vite dev server (proxies the API)
npm run typecheck  # tsc --noEmit
npm run build      # emits frontend/dist (what Flask serves)
npm test           # vitest component suite (src/**/*.test.tsx)
```

### Tests & lint

```bash
pytest -q                    # backend suite (pytest.ini sets pythonpath)
ruff check bpm_tagger/ tests/
cd frontend && npm test      # frontend suite (vitest) — required gate alongside typecheck/build
```

### CI & publishing

- **`ci.yml`** runs on every push to `main` and on PRs: backend (ruff + pytest) and frontend (tsc + `npm run build`).
- **`docker-beta.yml`** is the public **beta channel**. Pushing a git tag `vX.Y.Z-beta.N` on any commit (typically the PR branch under test) runs the backend tests, then builds that exact commit. It pushes `:vX.Y.Z-beta.N`, `:vX.Y.Z-beta.N-full`, and the moving `:beta` / `:beta-full` tags, then creates a GitHub **pre-release** whose notes are the CHANGELOG's *Unreleased* section plus how to test and report. It stamps the beta version into the image's VERSION only, never the repo, and never touches `:latest` / `:full`, the Docker Hub overview, or stable releases. Flow: fix on the branch, tag `-beta.N+1`, testers re-pull `:beta`, and once it's clean, merge and bump `VERSION` on `main`.
- **`docker-publish.yml`** builds & pushes both image variants from `main` using the `VERSION` file. It fires automatically after CI succeeds on `main` and publishes only when the repo's `VERSION` has no matching tag on Docker Hub yet — so the release commit that bumps `VERSION` triggers the publish, and ordinary merges are no-ops. Manual `workflow_dispatch` still works and publishes unconditionally (re-push / overview re-sync).

---

## README Rules

After every commit that changes user-facing behaviour, update **both**:
- `README.md`
- `DOCKERHUB_README.md`

New features get a full entry in `docs/features.md` and at most a line in the README's Features section.
When a page in `docs/screenshots/` changes visibly, retake its screenshot.

Include README changes in the same commit or an immediate follow-up. Never leave source files committed with READMEs out of date.

**On every release**, also bump the version in both places (historically missed —
the README header sat at v2.6.5 through nine releases):
- `VERSION` (source of truth for CI)
- the `**vX.Y.Z**` header near the top of `README.md`

**⚠ A pushed `VERSION` bump IS the Docker Hub release trigger.** Once CI goes green
on `main`, `docker-publish.yml` sees the new `VERSION` has no matching Docker Hub tag
and automatically builds & pushes both image variants (`:latest` and `:full`, plus the
version tags). So: never bump `VERSION` on `main` unless the release should ship —
and conversely, pushes *without* a version change never publish (the publish run
still appears in Actions but exits as a no-op).

---

## Launch & Community

- Made public: 2026-05-27
- Community posts published 2026-05-27 on: r/IMadeThis, r/selfhosted, r/navidrome (comment), r/running, r/homelab
- selfh.st newsletter blurb submitted 2026-05-28
