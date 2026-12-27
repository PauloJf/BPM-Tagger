# Plans — unified status

One page tracking every plan in `docs/plans/`: what shipped, what's open, and loose
follow-ups that never got their own plan doc. **Update this file whenever a plan phase
ships or a new plan lands.** Last updated: 2026-12-27 (design system).

## Overview

| Plan | Doc | Status |
|---|---|---|
| Suggestions page + Related panels + previews + queue-similar | [suggestions-page.md](suggestions-page.md) | ✅ Done (v2.5.0 / v2.5.1); the Suggestions page went with the grabber detach, Related panels stayed |
| Navidrome star sync | [navidrome-star-sync.md](navidrome-star-sync.md) | ✅ Done (v2.5.2); follow-ups open |
| Multi-source playlists + Run-mode integration | [playlists-integration.md](playlists-integration.md) | ✅ Phases 1–5 done |
| Inbox candidate previews | [inbox-candidate-previews.md](inbox-candidate-previews.md) | ✅ Done; removed with the grabber detach |
| Run settings — single "max stretch" slider | [run-settings-single-stretch-slider.md](run-settings-single-stretch-slider.md) | ✅ Done (v2.10.0, breaking) |
| Playlist playback + queue hygiene | [playlist-playback-and-queue-hygiene.md](playlist-playback-and-queue-hygiene.md) | ✅ Done (v2.10.0) |
| Core decoupling (waveform toggle, import isolation, core requirements) | [core-decoupling.md](core-decoupling.md) | ✅ Done (Unreleased) |
| Optional Subsonic / OpenSubsonic API | [subsonic-api.md](subsonic-api.md) | ✅ Phases 1–3 done (Unreleased); genres open |
| 1–5 star ratings + rating-weighted picking | [ratings-weighted-picking.md](ratings-weighted-picking.md) | ✅ Built (Unreleased, `feat/ratings`) |
| Detach the music grabber | [grabber-detach.md](grabber-detach.md) | ✅ Released in v2.19.0 |
| Music Grabber link (request missing tracks) | Music Grabber's `docs/plans/integration-and-suggestions.md`, step 4 | ✅ Released in v2.20.0 |
| Members + whole-library players | — | ✅ Released in v2.20.0 |
| UI revamp — information architecture + Home | [ui-revamp.md](ui-revamp.md) | 🔶 Steps 1–4, plus a Library tempo strip and the Artists and Albums views, built on `feature/ui-revamp-nav` (PR #22, beta `v2.22.0-beta.N`); step 5 (Settings grouping) superseded by the Settings tabs released in v2.20.0 |
| Design system and redesign (petrol and hi-vis, tempo ruler, strobe, shared primitives) | [DESIGN-SYSTEM.md](../../DESIGN-SYSTEM.md) | ✅ Built (2026-12-27), unreleased. Open: `TrackDetail` and Settings still carry many inline layout styles; move them into classes as those pages change |
| One Player for Run and Listen (UI revamp step 6) | [run-listen-merge.md](run-listen-merge.md) | ✅ Built (2026-10-28) on `feature/ui-revamp-nav` (PR #22), unreleased: shared shell, Run | Listen switch, Listen → Run dialog, radio and offline loose ends; README screenshots still to re-shoot |
| ListenBrainz scrobbling + history export | — | ✅ Built on `feature/ui-revamp-nav` (PR #22), unreleased |
| Song pool, user libraries, duplicates, standalone mode, per-account connections and preferences; accounts/2FA later | [users-and-libraries.md](users-and-libraries.md) | 🔶 Proposal rev. 2 (2026-12-09): folders feed one pool, per-account libraries, logical + physical dedup. Steps 1 (explicit standalone mode), 2 (identity groundwork), 3 (multiple folders), 4 (logical dedup with fingerprints), 5 (per-account libraries), 6 (member playlists), 7 (Duplicates workbench), 8 (per-account ListenBrainz and Navidrome links), 9 (Music Grabber requests per account), 10 (ingest API, BPM Tagger side) and 11 (per-account preferences) built on `feature/standalone-mode`, unreleased |
| Single sign-on for companion apps (`ECOSYSTEM_SECRET`) | [ecosystem/ADR-002-identity.md](ecosystem/ADR-002-identity.md) | ✅ Built (Unreleased), BPM Tagger's side; not yet run under Docker with a companion |

---

## Suggestions page (✅ complete)

All four parts shipped:

- **Part A** — `/suggestions` page: Deezer-derived artist/track suggestions seeded from
  the library (starred-weighted), dismissals, add-to-queue (v2.5.0).
- **Part B** — Related panel on Artist / Album / Track pages via `/api/related/*`
  (v2.5.0).
- **Part C** — 30 s Deezer previews through the ducking player
  (`PlayerTrack.src`/`ephemeral`, `PreviewButton`) (v2.5.0).
- **Part D** — "Queue similar" on the player bar + Run page (in-library → play queue,
  cadence-folded on Run; missing → grab queue) (v2.5.1).

Open: nothing planned. Ideas parked in the backlog below.

## Navidrome star sync (✅ complete, follow-ups open)

- ✅ Two-way star sync (`integrations/star_sync.py`, `POST /api/settings/sync-stars`,
  Settings toggle + button) — v2.5.2.
- ✅ Scrobbling at the 50 % mark (`NAVIDROME_SCROBBLE`, `POST /api/scrobble`) and one-way
  play-count pull (`integrations/play_sync.py`, `run_prefer_familiar`) — v2.6.0.

Open follow-ups (no plan doc yet):

- ✅ **Periodic/background sync** for stars *and* play counts — shipped with playlists
  Phase 5 as a single `PeriodicSync` scheduler (`integrations/periodic_sync.py`, owned by
  `main.py` so it runs with the grabber off). One `sync_interval_minutes` drives playlist
  sync, star sync, and play-count pulls; each job self-gates on its own toggle/creds.
- ⬜ **`starred_at` timestamp column** for a real newest-wins conflict policy. Low
  priority: with the boolean-flag + per-track-baseline design, conflicts are
  mathematically unreachable, so this only matters if sync semantics ever change.

## Multi-source playlists (🔶 in progress)

- ✅ **Phase 1** — schema generalization (`source` column, `playlists` table rebuild),
  diff/upsert sync with new/removed tombstones (2026-07-17).
- ✅ **Phase 2** — Navidrome source: `getPlaylists`/`getPlaylist`, add-by-pick,
  metadata-matched coverage, new/removed badges.
- ✅ **Phase 3** — Run-mode integration: `playlist=` scope on `/api/run/queue`,
  player-readable `/api/run/playlists`, Run-page source picker. Refined through v2.6.6 –
  v2.6.9 (playlist-scoped refill, playlist top-up, playlist-vs-library behavior).
- ✅ **Phase 4** — **Local playlists + "Add to playlist"** (2026-07-19): create a Local
  playlist by name, add library tracks from track pages and Library rows (each add is
  directly `have`), remove tracks / delete the playlist. Grabber-independent; reuses the
  existing coverage / m3u / Run-source machinery unchanged. (The Run *player* was left
  without an add button by decision.)
- ✅ **Phase 5** — **Per-user access via local player users** (2026-07-19): `players` +
  `player_playlists` tables, username login (`RUN_PASSWORD` kept as a shared full-access
  guest), Settings → Player Access → Run users panel, playlist-filtered
  `/api/run/playlists`, membership + library/starred gating on `/api/run/queue`. Plus the
  **"play everything, force tempo"** run toggle, the **background sync scheduler**
  (`integrations/periodic_sync.py`), and source-agnostic **"queue missing"** via a shared
  `grabber/enqueue.py::enqueue_track` (normalized dedupe folded into `enqueue_grab`).
- ✅ **"Queue missing in grabber" now source-agnostic** — a missing **Navidrome** track
  enqueues by metadata (adopting a confident Spotify match's id when connected) and reads
  as *queued* on its playlist via the `playlist_track_id` link. Shipped with Phase 5.

## Inbox candidate previews (✅ done, Unreleased)

Plan: [inbox-candidate-previews.md](inbox-candidate-previews.md) (2026-07-19). 30 s
Deezer previews on inbox candidate cards (lazy URL resolution, no schema change), an
external link for yt-dlp candidates, and an optional source-track preview via Deezer
ISRC lookup. Reuses the Part C player/preview infrastructure end to end.

- ✅ Part A — candidate previews (`GET /api/inbox/candidates/<id>/preview` + `PreviewButton`
  lazy `resolveUrl`; `deezer_catalog.track_preview_url`).
- ✅ Part B — source-track preview via `track/isrc:{ISRC}`
  (`GET /api/inbox/<id>/source-preview`; `deezer_catalog.track_by_isrc`).

Built against the v2.6.14 layout: the plan's `db.py` anchors are now the `db/` package
(no schema change either way), and the two TTL caches follow `web/api/suggestions.py`'s
lock-guarded `time.monotonic()` style rather than the plan's bare-dict sketch.

---

## Run settings — single "max stretch" slider (✅ done, v2.10.0)

Plan: [run-settings-single-stretch-slider.md](run-settings-single-stretch-slider.md)
(2026-07-26), shipped `612b9b6`. Deleted **Match tolerance** (`run_tolerance_pct`) and
**Force tempo** (`run_force_tempo`); `run_stretch_limit_pct` is now the single authority,
enforced both as a server-side selection filter and as the existing client playback clamp.

Rationale: tolerance and max stretch measure the same quantity (`|target/folded − 1|`) at
different stages, so they swapped authority depending on the force toggle and admitted a
broken config (tolerance > stretch limit queued tracks that could never reach the target).

**Breaking** — removed two env vars. Stale keys are swept out of the config on load
(`config._DEAD_SETTINGS`) rather than erroring, so no migration was needed.

---

## Playlist playback + queue hygiene (✅ done, v2.10.0)

Plan: [playlist-playback-and-queue-hygiene.md](playlist-playback-and-queue-hygiene.md)
(2026-07-26). All four phases shipped 2026-07-26:

- ✅ **Phase 1 — player context** (`9a83c9b`): `playQueue`/`play` now clear `tempoLock` +
  `runSource` via a shared `endRunMode()`, fixing a live bug where playing an album or the
  library mid-run left the run's auto-refill appending tracks from the old source at the
  old target. Adding to a queue (`enqueue`/`enqueueMany`/`playNext`) and previews
  deliberately don't. Plus `enqueueMany`, which appends a batch in one write — looping
  `enqueue` re-reads a post-render `nav.current` and drops all but the last track.
- ✅ **Phase 2 — loudness enrichment** (`c7dd902`): `local_loudness_lufs` through
  `get_playlist_tracks()` and `PlaylistTrack`, so playlist playback gets v2.9.0's volume
  levelling instead of playing hot next to album queues.
- ✅ **Phase 3 — PlaylistDetail UI** (`f0d9df0`): **▶ Play / ⇄ Shuffle / + Add to queue**
  over the `have` rows of the active status tab, with the playable count on the button when
  it's smaller than the list. Plus the **"Enqueue missing" → "Download missing"** rename
  (UI only; the `enqueue-missing` endpoint is unchanged).
- ✅ **Phase 4 — docs** (`95d2da5`): README feature bullet + a Run-mode paragraph on what
  does and doesn't end a run, DOCKERHUB_README, CHANGELOG.

Two notes from the build: `Run.test.tsx` mocks `../lib/player` rather than mounting it (the
plan assumed otherwise), so its regression test asserts the *call order* — both setters
after `playQueue` — against a recording stub, with the real-state assertions in the new
`player.queuehygiene.test.tsx`. And `enqueue`/`enqueueMany` delegate to `play`/`playQueue`
on an empty queue, so those paths do clear the lock; unreachable mid-run, since a run
always has a non-empty queue.

Recorded as out of scope: unifying the PlayerBar queue drawer and the Run page queue
panel into one `<QueuePanel>`; explicitly *not* as a `/queue` page (name taken by the
Grabber queue, and the queue is a transient surface, not a destination).

---

## Grabber detach (🔶 built on branches, not released)

Plan: [grabber-detach.md](grabber-detach.md) (2026-10-23). The grabber lives on as a
separate project; this repo drops it.

- ✅ **Step 1 — neutral modules** (`refactor/neutral-modules`, PR #16): shared helpers moved
  to the package root; layering test extended.
- ✅ **Step 2 — wiring removed** (`refactor/remove-grabber-backend`): `bpm_tagger/grabber/`
  deleted, blueprints and settings endpoints gone, Related split out as `web/api/related.py`.
- ✅ **Step 3 — frontend** and **step 5 — dependencies/docs**: same branch.
- ✅ **Step 4 — schema** (`refactor/legacy-tables`): `grab_*` / `oauth_tokens` / `suggestions`
  are no longer created for new DBs and are never dropped from existing ones; the dead DB
  mixins are deleted and playlists no longer derive a `queued` status.
- ✅ **Release:** v2.19.0 (2026-10-25).
- ✅ **Follow-up — request button:** `integrations/music_grabber.py` + `web/api/grabber.py`. Missing
  playlist rows and Related tracks can be requested from a connected Music Grabber (`/api/v1`, key
  with the `request` scope); states are polled in one batch call, and a finished file is linked to
  its playlist row. Server to server only; the key is masked and never sent to a browser.

---

## Ratings + weighted picking (✅ built, unreleased)

Plan: [ratings-weighted-picking.md](ratings-weighted-picking.md) (2026-09-25). All six
phases built on `feat/ratings` (uncommitted); deviations are in the plan's "Build notes". Per-account 1–5 star ratings (starred derived as rating ≥ 4, existing stars → 4★),
dislike kept as a separate per-account hard exclusion, and weighted sampling replacing
"starred first" across Run, Listen shuffle/radio, similar and the Subsonic API, with admin
weight settings and a new-songs multiplier. Six phases: ratings backend → weighted picking →
UI → Subsonic `setRating`/`userRating` → opt-in Navidrome rating sync → docs.

---

## Ideas backlog (explicitly out of scope of their plans — unscheduled)

From **suggestions-page.md**:
- Last.fm / ListenBrainz as additional similarity sources (engine is source-agnostic).
- Re-fetching a stale Deezer preview URL on playback error.
- Preview buttons on Spotify search results via Deezer ISRC cross-lookup.
- "Grab all top tracks of this artist" bulk action.
- ntfy digest ("12 new suggestions this week").

From **inbox-candidate-previews.md**:
- Waveform/segment comparison of candidate vs source (the Duplicates → Compare
  analogue for remote audio).
- Previews on Queue-page rows (pending/failed items).

From the Run mode / PWA work (shipped v2.4.2 → v2.6.9, predates `docs/plans/`):
- Offline caching (deliberately out of scope for the PWA).
- Server-side ffmpeg `atempo` / Web Audio time-stretch (rejected; `playbackRate` chosen).
