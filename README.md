# BPM Tagger

```
██████╗ ██████╗ ███╗   ███╗  ████████╗ █████╗  ██████╗  ██████╗ ███████╗██████╗ 
██╔══██╗██╔══██╗████╗ ████║     ██╔══╝██╔══██╗██╔════╝ ██╔════╝ ██╔════╝██╔══██╗
██████╔╝██████╔╝██╔████╔██║     ██║   ███████║██║  ███╗██║  ███╗█████╗  ██████╔╝
██╔══██╗██╔═══╝ ██║╚██╔╝██║     ██║   ██╔══██║██║   ██║██║   ██║██╔══╝  ██╔══██╗
██████╔╝██║     ██║ ╚═╝ ██║     ██║   ██║  ██║╚██████╔╝╚██████╔╝███████╗██║  ██║
╚═════╝ ╚═╝     ╚═╝     ╚═╝     ╚═╝   ╚═╝  ╚═╝ ╚═════╝  ╚═════╝╚══════╝╚═╝  ╚═╝
                       ▁ ▂ ▃ ▅ ▇ █ ▇ ▅ ▃ ▂ ▁ ▂ ▃ ▅ ▇ ▅ ▃ ▂ ▁
             cadence-synced running music from your own library
        bpm detection & tagging · tempo-locked player · for navidrome
```

**v2.25.0** · [Changelog](CHANGELOG.md) · [![Docker Pulls](https://img.shields.io/docker/pulls/gatoserio/bpm-tagger)](https://hub.docker.com/r/gatoserio/bpm-tagger)

BPM Tagger started as exactly what the name says: a tool that detects the BPM of every song in your [Navidrome](https://www.navidrome.org/) music library and writes it back to the file's metadata tag — with a three-detector pipeline, a review queue for the doubtful cases, and a SQLite record of every result. It still does that. But the tags turned out to be a foundation rather than the product, and the app grew into what they make possible: **a cadence-synced running player for your own music**, wrapped in a full library companion.

One container, three jobs:

- **[The BPM engine](#the-bpm-engine)** — three-detector BPM analysis, tag writing, review queue, locks. The original core; everything else stands on it.
- **[Run — the cadence player](#run--the-cadence-player)** — pick a step cadence and run to your own library: octave-folded queue building weighted by your 1–5 star ratings, a pitch-preserving tempo lock, offline preloading for network dead zones, and a locked-down kiosk mode for handing someone a phone. **Listen**, the regular non-cadence player, covers everything that isn't a run.
- **[The library companion](#the-library-companion)** — playlists from Navidrome or built by hand; lyrics; cover & artist art; duplicate resolution; ISRCs; and two-way star sync, scrobbling, and auto-rescan back into Navidrome.

It was built by a runner who needed BPM-tagged music for cadence-synced running — which is why the tagger came first, and the player is what it became.

> **The optional music grabber has moved out of BPM Tagger (v2.19).** It is now a separate project, **Music Grabber**, with its own releases, so BPM Tagger can stay focused on the tagger and the player. It is published as a Docker image, [`gatoserio/music-grabber`](https://hub.docker.com/r/gatoserio/music-grabber) on Docker Hub. Navidrome stays your server of record, and BPM Tagger still picks up new files from the music folder (watch mode). See [Upgrading](#upgrading-from-a-release-with-the-grabber).

## Screenshots

| Login | Library |
|---|---|
| ![Login](docs/screenshots/01-login.png) | ![Library](docs/screenshots/02-library.png) |

| Track detail | Review queue |
|---|---|
| ![Track detail](docs/screenshots/05-track-detail.png) | ![Review](docs/screenshots/04-review.png) |

| Statistics | Settings |
|---|---|
| ![Stats](docs/screenshots/06-stats.png) | ![Settings](docs/screenshots/07-settings.png) |

| About | Library (mobile) |
|---|---|
| ![About](docs/screenshots/08-about.png) | ![Library on mobile](docs/screenshots/09-mobile-library.png) |

Same sign-in screen gates the full admin UI, **member** accounts and the locked-down **player mode** (a **named player** signs in with a username — Settings → People & security → People & player access; the shared **Guest login**, `RUN_PASSWORD`, is being retired) — the difference shows up after login, in what the session can reach:

| Player mode | Player mode (mobile) |
|---|---|
| ![Player mode Run page](docs/screenshots/11-player-desktop.png) | ![Player mode on mobile, one-screen layout](docs/screenshots/12-player-mobile.png) |

## Features

### The BPM engine

The part the name promises: detect every track's tempo, write it to the tag, and flag the doubtful ones for a human.

- **Three-detector BPM analysis** — [deeprhythm](https://github.com/bleugreen/deeprhythm) (CNN) and [essentia](https://essentia.upf.edu/) `RhythmExtractor2013` run as dual primary detectors; [librosa](https://librosa.org/) multi-segment analysis always runs as confidence scorer and tiebreaker
- **Octave error correction** — when any two detectors return a 2× discrepancy, the value inside your configured BPM range wins automatically
- **Plausibility normalization** — BPM is halved/doubled until it falls inside `[BPM_MIN, BPM_MAX]`
- **Parallel processing** — configurable worker thread pool; each thread maintains its own model instance for safe concurrent analysis
- **Tag writing** — writes the `BPM` tag to MP3 (ID3 `TBPM`), FLAC, OGG/Opus (Vorbis comment), M4A/AAC (MP4 `tmpo`), and any other format via mutagen
- **SQLite tracking** — records every file's path, hash, both raw detector values, final BPM, confidence, and timestamp; re-analyzes only files that are new or changed
- **Review flagging** — tracks where detectors genuinely disagree, confidence is low, or only the fallback was used are flagged `needs_review` in the DB; approving or locking a flagged track marks it `reviewed` (green badge) so it stays out of the queue
- **Re-analyze on demand** — re-run BPM detection for a single track from its detail page without starting a full library scan. The same page shows the track's measured **loudness** (and whether it came from a ReplayGain tag or a real measurement) with a **Measure loudness** button to re-measure it from the audio
- **Manual lock** — pin a track's BPM so future scans never overwrite it

### Run — the cadence player

The reason the engine exists: a tempo-run player over your own library, built on the tags above.

- **Run mode** — a full-screen tempo-run player that fits one phone screen: viewport-scaled cover art, a big target-BPM readout with the tempo-lock toggle and a `native · stretch × octave → result` breakdown, ±1/±5 steps, four **named presets** or an in-place **queue view**, a lyrics drawer, waveform scrubbing and large transport buttons; auto-queues the tracks whose octave-folded BPM matches the target — starred tracks first — **refills the queue automatically when the last track starts**, and **locks the tempo** so every song stretches onto your step, pitch preserved
- **Run from a playlist** — build the run queue from your **whole library** or a specific **playlist** via a source picker; the pool starts from that playlist's matched, BPM-tagged tracks, and a per-playlist "N of M available" count shows how much of it is actually runnable. A run **prefers the playlist's matches and tops up from your library at the same cadence** when the playlist has too few tracks matching your target — so a small playlist never loops one song (a note flags when a run was topped up, and the library-added tracks are **dimmed** (and italicised) in the run queue so you can tell them from the playlist's own)
- **Playlist run-readiness** — a playlist's detail page shows each matched track's **BPM and length** and links straight to its **track / artist / album** pages, so you can see which tracks are runnable and at what cadence
- **Cadence views** (`/cadence`) — "what can I run at 165?", answered by the *exact* rule the run queue uses (octave fold + your max-stretch limit), listing every eligible library track closest-cadence-first with its `native → folded ×rate` math. **▶ Play** / **⇄ Shuffle** / **+ Add to queue** them, **save the lot to a playlist**, or **Open in Run** to run *to* that cadence with the tempo lock. The **Playlists** page carries a strip of your run presets with a live library-ready count linking into each, and every playlist card shows quiet per-preset counts (`155:11 · 165:8`) — clicking one starts a run at that cadence with that playlist as the source
- **Run stats** — Run mode keeps cumulative usage totals on the Stats page: tracks played, total time on feet (with the native audio duration covered), how much was tempo-shifted vs played at native speed, average cadence, and time spent per cadence band
- **Run journal & per-account stats** — every tempo run is also recorded as a journal entry (date, duration, source, tracks, average cadence, % of time tempo-shifted) attributed to the account that ran it — admin, the shared Guest login, or a named player user. The Stats page lists recent runs and lets you filter the cumulative Run-mode totals per account; history starts at the upgrade, so older listening stays in the all-time totals (shown as *(unattributed)* where material)
- **Ratings & dislikes** — rate tracks **1–5 stars** from the player bar, track page, library, Run queue or the Run journal, and dislike the ones you never want offered. Both are **per account**: each player user has their own ratings, and one user's dislike never hides a song from anyone else. Ratings **weight** how often a track is picked by Run, Listen shuffle and radio, and "similar" (a 5★ track turns up about 6× as often as an unrated one by default, a 1★ rarely), tunable in **Settings → Ratings & picking**; a disliked track is never picked or shuffled in, whatever its rating (playing its album or playlist in order still includes it). A rating of 4★ or more counts as **starred** (for Navidrome and Subsonic apps). Library filters for **Unrated**, **Rated ≥ N**, **Starred** and **Disliked**, plus a **Rating** sort
- **Queue similar from the player** — a similar-tracks button on the player bar (and **≈ Similar** on the Run page's queue view) opens two lists:
  - **From your library**: offline picks that are always playable. First the same artist (every credited artist), then tracks at a similar tempo (±5 % of the song's BPM, with half and double tempo counting). During a tempo-locked run, the tempo band follows the run's cadence and stretch limit instead, so every pick fits the run. Each row says why it was picked.
  - **From Deezer**: the artist's Deezer radio. In-library matches queue straight onto the **play queue** (cadence-checked during a run; tracks that can't stretch onto the target show **off cadence**).
  - **Queue all** adds every eligible match from both lists at once.
- **Play a playlist** — any playlist's detail page has **▶ Play**, **⇄ Shuffle** and **+ Add to queue**, playing the tracks you actually own (volume-levelled like the rest of the library). They follow the tab you're on, so the **Have** tab plays exactly what you see, and the button carries the playable count when it's smaller than the list (`▶ Play (12)` for a 50-track playlist with 12 matched). Starting any queue this way **ends a run in progress** — the tempo lock releases and the run's auto-refill stops, so a playlist can't be quietly stretched onto your cadence or padded with run-mode tracks (use the Run page's source picker to run *to* a playlist)
- **Volume levelling** — every track's perceived loudness (LUFS, EBU R128) is measured during the BPM scan, and the player brings loud masters down to a target so one hot track doesn't blast you mid-run. Existing ReplayGain tags are reused instead of re-measured, and tracks with no measurement play untouched
- **Floating mini player** — pop the now-playing card out into an always-on-top window that stays put as you switch tabs or apps: the track's **cover art fills the background** (blurred, behind a glass now-playing card), title/artist with a **beat-paced equalizer** beside the title (its bars bounce in time with what you hear — the locked cadence, or the track's native BPM), a seekable progress bar, prev/play/next, volume, and (in Run mode) the tempo-lock pill with the pulsing beat dot. Uses the Document Picture-in-Picture API (Chromium desktop); **clicking the Run page's cover pops it out** (the button also sits in the player bar), it's hidden where the API isn't available, and opening it as an installed PWA tucks the main window away where the runtime allows. Playback stays in the main tab — the window just drives it — and it follows the app's light/dark theme
- **Listen mode** — the regular, non-cadence player (`/listen`): play the whole library or any playlist, in order or shuffled, at native speed — no BPM required — with a **radio** that keeps the queue going, either from the same source or with **similar** tracks from your library. See [Listen](#listen-listen)
- **People: players and members** — named accounts besides the admin, each with its own ratings, stars, plays and runs (Settings → Player access → People). A **player** is the locked-down Run/Listen kiosk, limited to the playlists you pick or given the whole library. A **member** gets the regular app without the admin tools: browse the library, artists, albums and playlists, play, rate and dislike, and see the Related panel, but no scanning, tag or artwork editing, BPM review, duplicates, editing other people's playlists, stats or settings (enforced server-side, default-deny). Changing an account's kind signs it out.
- **Preferences per account** — run presets, max stretch, half/double time, *use my ratings*, volume levelling and the target loudness are each person's own. The admin's Settings set the **defaults**; a member changes theirs under **Account → My preferences**, and the admin sets a player's from People (*Preferences*). A value left at the default keeps following it. They reach everything that account does: the Run page and Home cadence cards, the rating-weighted picks, volume levelling and that account's Subsonic Run playlists. **Can request music** is also per member (People → *Preferences and permissions*; `MUSIC_GRABBER_MEMBERS_REQUEST` is the default). The **theme** follows the account to every device. The look-ahead, offline-cache size and *Prepare offline* count stay **per device**: set them under *This device* on the Account page, or leave them to the server's values. Everything else is install-wide
- **A library per account** — all the music is one pool, and each account has its own library inside it: *everything*, chosen **folders** or **playlists**, or *empty* (they add songs themselves). The admin chooses when creating a member and can change it later in the account's row; a player keeps the playlists / whole-library choice it always had. The admin has a library too: it starts as *everything* (so nothing changes) and is changed from the Library page (**My library → Change what it holds**). The Library page of the admin and of every member has an **All music / My library** switch, and each row gets **+ / −** to add a song to their library or take it out (a removal sticks even when a rule would bring the song back). *All music* is where the admin's tools work, whatever the admin's own library holds. Run, Listen radio, Related and Subsonic draw from the account's library; playlists still show and play every entry for the admin. A player can only stream songs in its library. Existing accounts keep exactly what they saw before.
- **Member playlists** — members make their own Local playlists (Playlists page or *Add to playlist*), private until they press **Share**. A shared playlist shows each person only the songs in their own library. The admin's playlists are visible to everyone; only a playlist's owner (or the admin) can change it.
- **Player mode (kiosk)** — a locked-down login for handing someone a phone or dedicating a device to running: **named players** scoped to chosen playlists or given the whole library, confined server-side (default-deny) to the player endpoints. (The shared **Guest login**, `RUN_PASSWORD`, is deprecated: Settings converts it to a named player with the same password.) A four-level setting decides whether the kiosk gets Listen next to Run — up to a pure jukebox — and each named user can override it individually (inherit / off / on / default / only). See [Player mode](#web-ui)
- **Installable PWA with offline audio** — add to the home screen, control from the lock screen (Media Session), and ride out network dead zones: the player fully downloads the next few queue tracks ahead of the playhead, and per-preset **Prepare offline** buttons pin a whole run's queue into a capped per-device cache. See [Offline preloading](#offline-preloading)

### The library companion

Everything around the music itself — useful daily, running or not. It works on your own library and on Navidrome; nothing here needs another service.

- **Subsonic API (optional, `SUBSONIC_ENABLED=true`)** — serve the library to Subsonic apps (Symfonium, Feishin, DSub, play:Sub…) straight from BPM Tagger: browse artists and albums, search, stream, cover art, stars and scrobbles, with the detected **BPM in every song** (OpenSubsonic `bpm` field). It uses its **own credentials** (an API key and/or a generated Subsonic password from **Settings → Subsonic API**), never your web password. With it on, Navidrome becomes optional for people who listen through those apps. See [Subsonic API](#subsonic-api-optional)
- **MCP server for AI assistants (optional, `MCP_ENABLED=true`)** — let Claude Code, Claude Desktop or another MCP client work on your library: find tracks that need review or lack a genre or ISRC, compare every detector's BPM, fix half/double-time tempos, fill in tags, look up ISRCs and metadata, rate tracks and build playlists. Read-only or read-and-edit keys, a dry run for every edit, and the same tools as a plain REST API (`/api/v1/tools`) for scripts. See [MCP server](#mcp-server-optional)
- **Web UI** — browser interface to browse all tracks, review flagged ones, play audio, and correct BPM with a tap-tempo button; live search and BPM ± tolerance filter; Prev/Next navigation moves through the review queue without returning to the list; back navigation preserves filter, page, and search state
- **"Problems" library filter** — a filter pill (with a live count) for tracks whose analysis was degraded because part of the audio would not decode. These are *not* errors: the track has a BPM and plays fine, but the result rests on less of the file than usual, which usually means a truncated or damaged download. A small **decode** badge marks the rows, with the specifics on hover — e.g. *"2 of 3 analysis windows decoded to nothing"* — and the track page repeats them. The Stats page carries a matching count. Worth checking because a partly-unreadable file can still produce a plausible-looking tempo.
- **"No playlist" library filter** — a filter pill (with a live count) that shows every track not in *any* playlist — Navidrome or Local — so you can find orphaned tracks and file them; removed (tombstoned) playlist rows don't count as coverage
- **Play counts in the library** — a sortable **Plays** column in the Tracks table (most-played first, toggling back to the default order) and play counts on playlist rows; **Play all** queues exactly the sort you see
- **Lyrics** — fetch plain or synced (LRC) lyrics from [LRCLIB](https://lrclib.net) (free, community-run, no account) per track or in bulk, view/edit them on the track page, and store them embedded in the tag or as a `.lrc` sidecar; Navidrome and most players pick them up
- **Image editing** — change any track's cover, set an album cover across **all** of its tracks at once, or pick a custom artist image — searching Deezer for candidates, pasting a URL, or uploading a file
- **Related panel** — every Artist, Album and Track page carries a collapsible **Related · powered by Deezer** panel: similar artists (with in-library ones linking straight to their library page, and track counts showing what you own) and similar tracks, looked up live from the keyless Deezer catalog only when you expand it. Read-only. The artist page also gets a **Browse Deezer** button that opens the artist's full catalog — top tracks and complete discography (albums + singles/EPs) with 30-second previews
- **30-second previews** — related and catalog tracks show a ▶ **preview** button that streams Deezer's 30 s clip through the normal player: starting one while music is playing ducks the queue and auto-resumes when the clip ends, so you can audition before you go looking for a track
- **Artist detail popup** — clicking a related artist, or the **Browse Deezer** button on a library artist page, opens a popup with a short description, top tracks, and the full discography split into albums and singles/EPs; expand any release for its tracklist and preview its tracks. The description is a best-effort lookup via MusicBrainz → Wikidata → Wikipedia (all keyless)
- **Metadata editor** — edit tags + cover on any track and optionally rename it to the path template (the watcher won't re-analyze the edited file)
- **m3u export & duplicate resolution** — export a playlist's on-disk tracks; a dedicated **Duplicates** page lists library duplicates (same normalized artist+title or shared ISRC) to step through side-by-side and move unwanted copies to a recoverable **trash** (purged from Settings)
- **ISRC lookup & fill** — a **Find ISRC** button on the track-detail and compare views looks up a track's ISRC from Deezer / MusicBrainz; a **bulk fill** (Settings → ISRC) fills every track missing one — auto-writing confident, duration-matched results and listing the rest for you to choose. ISRCs sharpen duplicate detection and library matching.
- **Navidrome auto-rescan** — optionally triggers a Navidrome library rescan via the Subsonic API after every scan, and also when the watch-mode queue drains after tagging new files, so new BPM tags appear immediately
- **Navidrome star sync** — two-way: stars set in BPM Tagger push to Navidrome as favourites, stars set in Navidrome pull in. A star is a rating of 4★ or more: a star pulled from Navidrome rates an unrated or lower track 4★, an un-star drops a 4–5★ track to 3★. A per-track baseline keeps "starred here" and "un-starred there" apart; **Sync stars now** lives in Settings → Navidrome
- **Navidrome sync per account** — each account can link its **own Navidrome user** (members on their **Account** page, a player's set by the admin under Settings → Navidrome → *Other accounts*). Its stars, ratings and play counts then sync with that user, with their own baselines, and its plays are scrobbled there. The admin's Navidrome login is the one in Settings. The background sync goes through every linked account in turn; a failing login is shown on that account and never holds up the others. An account without a linked login syncs nothing and scrobbles nothing to Navidrome (its plays are still counted here). Passwords are stored on the server, never shown again, and errors are cleaned of the request's sign-in token before they are stored or shown
- **Navidrome scrobbling & play counts** — opt-in: tracks played in the built-in player (Run mode included) scrobble to Navidrome once they pass the halfway mark, so play counts and "last played" stay accurate everywhere (and reach Last.fm/ListenBrainz if Navidrome forwards there); **Pull play counts** imports Navidrome's play counts per track, shown on the track page and usable as a run-queue preference (**prefer familiar tracks**)

**Playlists are first-class** — from Navidrome or built by hand, and any of them can be a Run source:

- **Playlist stats strip** — every playlist detail page opens with its matched tracks' total runtime, a mini BPM histogram, total plays with the top played tracks, per-preset runnable counts (computed by the exact rule the run queue uses — the strip and the playlist cards can never disagree), and when the playlist last changed
- **Compare, merge & split** — **diff** two playlists into *both / only in A / only in B* (tracks matched by library file, ISRC, or normalized artist+title, so the same song in two different files still lands in *both*), **merge** several playlists into a Local one (deduped by the same identity chain, with an added / already there / not in library report), or **split** a playlist into Local playlists **by cadence** (one per run preset, using the exact run-queue eligibility rule) or **by artist** (groups of 3+). Every output is a Local playlist — these operations never write back to Navidrome
- **Multi-source playlists** — the Playlists page lists playlists from **Navidrome** (pick from your own Navidrome playlists over Subsonic) and your own **Local** playlists (see below). Each Navidrome playlist is reconciled against your library on a schedule (watch mode) or on demand, and any playlist can be used as a **Run-mode source**. Spotify playlists added by an older release stay as static playlists: playable, but no longer synced
- **Local playlists + "Add to playlist"** — build a playlist by hand: create one by name, then add any library track from an **"Add to playlist"** button on its track page, a Library row, or a row of any playlist's detail page (pick an existing local playlist or create one inline). Added tracks are on-disk by definition, so they count as **have** immediately — no sync, no missing tracks; remove a track or delete the playlist whenever you like.
- **Copy a whole playlist into a local one** — any playlist's detail page (Navidrome, an older Spotify one, or another Local) has an **"Add all to playlist…"** action that copies every library-backed (**have**) track into a local playlist you pick or create inline. Duplicates are skipped and tracks you don't own yet can't be copied, so the result is reported as *added / already there / not in library*
- **Save a run as a playlist** — the Run page's queue panel has a **Save…** action that writes the queue you just ran — in its exact order — into a local playlist you pick or create inline, reporting *added / already there / not in library*. A good run is otherwise gone the moment you build the next one
- **Reorder a local playlist** — drag rows by their grip, or use the per-row **↑ / ↓** buttons on touch; the new order saves atomically and is what **▶ Play** follows. Local-only (a synced playlist takes its order from its source), and available only on the unsorted, unfiltered **All** view — reordering a projection of the playlist has no single meaning
- **Sort, search and de-duplicate inside a playlist** — a search box and a sort control (playlist order, title, artist, BPM, length — unanalyzed tracks last) narrow and reorder the view; **▶ Play** / **⇄ Shuffle** / **+ Add to queue** follow exactly what's on screen, the same contract the status tabs already have. Rows that point at the **same library file** (or share an **ISRC**) are flagged as duplicates with a count and a **duplicates-only** view — on a Local playlist the row's ✕ removes the extra, and on a synced one it's informational, since the source owns membership
- **Cover art everywhere** — playlist rows show each track's artwork: the **embedded cover of your own file** for tracks you have, the source's own image for ones you don't, and a ♪ placeholder otherwise (so the column stays aligned). It follows the global **artwork toggle** in the page header — switch it off and the layout is exactly as before. **Local playlists get a cover too**: pick one from the built-in Deezer image search, paste a URL, or upload a file — and with none set, the page builds an automatic **2×2 collage** from the playlist's own tracks (one tile per album; a single cover when there are fewer than four). Custom covers are Local-only, since a synced playlist's art belongs to its source
- **Rename, describe and pin** — give any playlist a **description** (shown on its card and detail page) and **pin** it so it sorts to the top of the Playlists page and the Run source picker; both stick to Navidrome playlists too, because a sync never touches them. **Renaming** is Local-only — a synced playlist takes its name from its source, and would silently revert on the next sync
- **Have / missing + change tracking** — every synced playlist track is matched to your library by metadata (Navidrome), and each sync flags **new** tracks and tombstones **removed** ones so the detail view shows what changed since you last looked (Local playlists don't sync — their membership is just what you added)

### Deployment & security

- **Login brute-force protection** — layered rate limiting locks out repeated failed logins **per IP, per account, and globally**, so a distributed attack (many IPs) can't slip under the per-IP cap
- **Admin two-factor (TOTP)** — optionally require a 6-digit authenticator-app code on top of the admin password (Settings → Two-factor), with one-time recovery codes and a `MODE=disable_2fa` escape hatch
- **Health check endpoint** — `/healthz` returns DB statistics as JSON; no login required, suitable for Docker/k8s probes
- **ntfy notifications** — batched and rate-limited; scan summaries include a "N need review" count
- **Slim and full Docker images** — the default `:latest` image (~400 MB, no PyTorch) uses essentia + librosa; the `:full` image (~1.8 GB) adds deeprhythm CNN for maximum accuracy
- **Fully Docker-native** — all settings via environment variables in `docker-compose.yml`

---

## Quick Start

1. Clone this repository and edit `docker-compose.yml`:
   - Set `volumes` → point `/music` at your Navidrome music directory
   - Set `NTFY_TOPIC` to your ntfy topic (or leave blank to disable)
   - Set `UI_PASSWORD` if you want to enable the web UI
   - Uncomment `user:` and set it to match your Navidrome user/group if you see permission errors

2. Build and run:
   ```bash
   docker compose up -d --build
   ```

3. Follow the logs:
   ```bash
   docker compose logs -f
   ```

4. Open the web UI (if enabled):
   ```
   http://your-host:5000
   ```

> **⚠️ LAN / local access only by default.** The web UI has no TLS. If you want to reach it from outside your home network, put a reverse proxy (nginx, Caddy) with HTTPS in front of port 5000 — do not expose it to the internet over plain HTTP.

### Core only (no UI, no Docker)

The core — BPM detection, tag writing and the SQLite record — runs on its own. Everything else (web UI, players, Navidrome, ntfy) is an optional layer, and the core installs and runs without any of their packages:

```bash
pip install -r requirements-core.txt
MODE=scan_unscanned MUSIC_DIR=/path/to/music DB_PATH=./bpm.db python -m bpm_tagger
```

`requirements.txt` is the core plus every optional layer, which is what the Docker image installs. CI runs the core test suite against `requirements-core.txt` alone, so the core never grows a dependency on an optional layer.

---

### Upgrading from a release with the grabber

The optional music grabber (Spotify playlist watching and downloading) was removed in v2.19 and now lives in a separate project, **Music Grabber**. Navidrome stays your server of record, and BPM Tagger still picks up new files from the music folder as before (watch mode), BPM-tags them and indexes them. Upgrading is safe:

- **Settings are ignored, not erased.** `GRABBER_ENABLED`, `SPOTIFY_*`, `DEEZER_*`, `MONOCHROME_*`, `PROVIDER_ORDER`, `OUTPUT_FORMAT`, `GRAB_WORKERS`, `GRAB_DRY_RUN`, `AUTO_ACCEPT_THRESHOLD` and `ASK_THRESHOLD` no longer do anything (with `GRABBER_ENABLED=true` the app logs one warning at startup). Old keys already in `/data/settings.json` are left in place, just not read.
- **Old Spotify playlists stay as static playlists.** Tracks already matched to your library remain playable (Run, Listen, `.m3u` export); they simply stop syncing. Navidrome and Local playlists are unaffected.
- **Gone from the UI:** the Add Music, Suggestions, Queue and Inbox pages, Spotify connect, **Download missing**, and the grabber block on Stats. Cover, metadata and ISRC lookups now use Deezer (and MusicBrainz for ISRCs) with no account.
- **Your database is untouched.** The old grabber tables stay in `bpm_tagger.db`, unused and never dropped, so you can roll back (a fresh install doesn't create them).

## Hardware / Memory

Two image variants are published to Docker Hub:

| Image tag | Detectors | Peak RAM | Build |
|---|---|---|---|
| `latest` _(default)_ | essentia + librosa | ~400 MB | slim, no PyTorch |
| `full` | deeprhythm (CNN) + essentia + librosa | ~1.8 GB | with PyTorch CPU |

For the `full` image, peak RAM scales with workers:

| `WORKERS` | Peak RAM |
|---|---|
| 1 | ~870 MB |
| 2 | ~1 350 MB |
| 4 | ~2 300 MB |

**Beta builds.** Upcoming features are published first as betas: `:beta` (slim) and `:beta-full`, which always point at the newest beta, plus a pinned tag per build such as `:v2.18.0-beta.1`. Each beta has a GitHub **pre-release** listing what's in it and how to report problems (include the version shown in Settings). They're for testers: back up `/data` before switching, and switch back to `:latest` any time. `:latest` and `:full` only ever move on a stable release.

Set `deploy.resources.limits.memory` in `docker-compose.yml` to at least the peak RAM for your configuration. The defaults (`latest` image, limit `800M`) are sized for NAS devices. Switch to `:full` and raise the limit if you want CNN accuracy.

---

## Operating Modes

Set the `MODE` environment variable to one of the following:

| Mode | Description |
|---|---|
| `watch` | Scans all unscanned/changed files on startup, then watches the music directory for new or modified files using filesystem events. A 10-second debounce prevents processing files still being copied. **Recommended default.** |
| `watch_all` | Re-analyzes every file on startup (overwriting existing results), then enters watch mode for new/changed files. Use when you want a full re-analysis pass followed by continuous watching. |
| `scan_all` | One-shot: re-analyze every audio file, overwriting all existing results regardless of whether the file has changed |
| `scan_unscanned` | One-shot: only analyze files not yet in the database, files whose content has changed (detected via size+mtime hash), and files with `status='error'`. Locked tracks are always skipped. |
| `scan_review` | One-shot: re-analyze only tracks that are flagged for review (`needs_review=1`), have `status='error'`, or were only analyzed by the librosa fallback. Useful for a quick follow-up pass after you've tuned detection settings. |
| `report` | Queries the database for suspicious tracks (detector disagreement, low confidence, fallback-only, out-of-range BPM), logs them, writes a CSV to `REPORT_PATH`, and sends an ntfy summary if configured. Does not analyze any files. |
| `lock` | Locks a single track so it is never re-analyzed. Requires `LOCK_FILE` (absolute path inside the container). Optionally provide `LOCK_BPM` to set a corrected BPM value and write it to the file tag at the same time. |
| `unlock` | Removes the lock from a track so it will be re-analyzed on the next scan. Requires `UNLOCK_FILE` (absolute path inside the container). |

### Lock / Unlock Examples

```bash
# Lock a track and correct its BPM to 128
docker compose run --rm --no-deps bpm-tagger \
  env MODE=lock LOCK_FILE="/music/Artist/Album/track.mp3" LOCK_BPM=128 \
  python -m bpm_tagger

# Lock a track at its current BPM (just prevent future re-analysis)
docker compose run --rm --no-deps bpm-tagger \
  env MODE=lock LOCK_FILE="/music/Artist/Album/track.mp3" \
  python -m bpm_tagger

# Unlock a track
docker compose run --rm --no-deps bpm-tagger \
  env MODE=unlock UNLOCK_FILE="/music/Artist/Album/track.mp3" \
  python -m bpm_tagger
```

---

## Configuration Reference

All settings are environment variables. Every variable has a default and is documented with a comment in `docker-compose.yml`.

### Several music folders

Music can come from more than one folder (another disk, a NAS share). They all feed **one library**: you browse, search and run from all of them together. Add them in **Settings → Library & scanning → Folders** with the path *as the server sees it*. In Docker, mount each one first:

```yaml
    volumes:
      - /mnt/music:/music          # MUSIC_DIR: folder 1
      - /mnt/nas/more:/music2:ro   # then add /music2 in Settings → Folders
```

- **The main folder** is where new music goes (Music Grabber, uploads). It starts as `MUSIC_DIR`; **Make main** moves the role to another folder.
- **Disabling a folder** hides its tracks and keeps their plays, ratings and playlist matches; enabling it brings them back with no rescan. **Forget** is final: its tracks become missing files (their plays stay in your history). Files on disk are never touched.
- **A missing or empty folder is skipped, not deleted.** If a drive isn't mounted when a scan runs, the folder shows as *offline* and its tracks stay as they are.
- Folders can't be inside one another. After adding one, run a scan to pick up its files; watch mode starts watching it within a minute.
- The **Library** page gets a folder filter once there is more than one folder. Subsonic apps that browse by folder see one top-level directory per folder.
- Moving or renaming a file inside the library keeps its plays, ratings and playlist matches.

### Copies of the same song

With several folders (or one untidy one) the same song often exists twice: an MP3 and a FLAC, or the same album ripped twice. BPM Tagger **links** such copies instead of listing both. The best file becomes the song (lossless first, then bitrate, then a locked or reviewed BPM, then the main folder, then fuller tags), and the others are hidden behind it. Their plays and ratings move to the song (per account, the higher rating wins), and playlist entries follow. Nothing is deleted from disk.

- **Linking needs strong evidence**: the same ISRC with lengths within 2 s, or the same audio by [Chromaprint](https://acoustid.org/chromaprint) fingerprint with lengths within 2 s. The same artist and title alone is never enough, since remixes, live versions and radio edits share it.
- **Fingerprints** are taken during analysis (the first 2 minutes of each file). After upgrading, existing libraries get a one-off background pass, shown in the activity feed; audio matches join in once it finishes. Both Docker images include `fpcalc`. Without it (a bare local install), linking uses the ISRC only. `FINGERPRINT_ENABLED=false` turns fingerprinting off on slow hardware.
- **Duplicates → Linked copies** lists every link. **Unlink** undoes one, and **Use this copy** makes a copy the song instead (a choice made by hand sticks). In a duplicate group, **Keep, link others** links the rest of the group to the file you pick.
- **Clean up duplicates on disk.** Linked copies still take space. **Trash copies** (on a linked song), **Keep, trash others** (on a duplicate group, or **Keep** on the compare page) keep the file you pick as the song and move the others to the trash; picking the better file of a pair is also how you replace an MP3 with a FLAC. **Keep the best copy everywhere…** does it for every linked song at once. **To main folder** moves a song's file into the main folder, named by `PATH_TEMPLATE`; the track keeps its ratings, plays and BPM. Every action first shows what it will do (files, space freed, locked files skipped, accounts affected). Locked files are never trashed, and an account that would lose the song from its library keeps it. Trashed files are listed under **Duplicates → Trash** with **Restore** until you purge the trash.
- Linking runs after every scan, in watch mode after new files settle, and on demand with **Link copies now**.

### Core

| Variable | Default | Description |
|---|---|---|
| `MODE` | `watch` | Operating mode (see above) |
| `MUSIC_DIR` | `/music` | Path to the music directory inside the container. It is the first (and main) music folder; add more in **Settings → Library & scanning → Folders** (see [Several music folders](#several-music-folders)) |
| `DB_PATH` | `/data/bpm_tagger.db` | SQLite database path inside the container |
| `WRITE_TAGS` | `true` | Write the detected BPM back to each audio file's metadata tag |
| `PRESERVE_MTIME` | `true` | Restore each file's modified time after any write — BPM tags, lyrics, metadata edits and cover art — so Navidrome, backups and sort-by-date aren't disturbed. Setting this in docker-compose locks the toggle in the web UI |
| `COMPUTE_WAVEFORMS` | `auto` | Store waveform peaks during the scan, for the player's scrubber and the track pages. That is a second decode per track, so `auto` does it only when the web UI is on (`ENABLE_UI=true`). `true` always computes them (e.g. a headless scan you'll browse later), `false` never does. Tracks without stored peaks are computed on demand when played, and **Settings → Scan → Fill missing waveforms** back-fills them all |
| `AUDIO_EXTENSIONS` | `.mp3,.flac,.ogg,.m4a,.aac,.wav,.opus,.wv` | Comma-separated list of file extensions to process |
| `WORKERS` | `1` | Number of parallel worker threads for BPM analysis. Each worker loads its own deeprhythm model instance (~500 MB RAM each). Keep at `1` on NAS/low-memory devices; raise to `2`–`4` on a server with ample RAM. |
| `REFRESH_HASHES` | `false` | Before the scan starts, recompute the stored `size:mtime` hash for every already-analyzed track. Set to `true` after upgrading from a version that saved the pre-tag hash (causing every tagged file to be re-analyzed on every restart). Safe to leave enabled permanently — it adds a few seconds on large libraries but never triggers re-analysis by itself. |
| `LOG_LEVEL` | `INFO` | Log verbosity: `DEBUG`, `INFO`, `WARNING`, `ERROR` |

### BPM Detection Quality

| Variable | Default | Description |
|---|---|---|
| `BPM_MIN` | `60` | Plausibility floor — BPM values below this are doubled until in range. Narrow to `90` for pop/rock; widen to `40` for very slow music. |
| `BPM_MAX` | `200` | Plausibility ceiling — BPM values above this are halved until in range. Raise to `220` for fast electronic music. |
| `OCTAVE_CORRECTION` | `true` | When any two detectors return a value that is approximately double/half the other, pick the one inside `[BPM_MIN, BPM_MAX]`. Fixes the most common class of detection errors. |
| `USE_DEEPRHYTHM` | `false` | Enable deeprhythm (PyTorch CNN) as a primary detector. **Only has an effect on the `:full` Docker image** — the default `:latest` image does not include PyTorch and silently ignores this setting. Set to `true` on the `:full` image to activate the CNN detector; set to `false` to save ~500 MB RAM per worker even on the full image. |
| `USE_ESSENTIA` | `true` | Enable essentia `RhythmExtractor2013` as the second primary detector. Set to `false` to revert to librosa-only mode. |
| `MULTI_SEGMENT` | `true` | Run librosa on N evenly-spaced windows across the track instead of a single 180s block. Reduces the influence of quiet intros and outros. |
| `MULTI_SEGMENT_COUNT` | `3` | Number of windows for multi-segment librosa analysis |
| `SEGMENT_DURATION` | `45` | Duration in seconds of each analysis window |

### Loudness & Volume Levelling

| Variable | Default | Description |
|---|---|---|
| `MEASURE_LOUDNESS` | `true` | Measure each track's integrated loudness (LUFS, ITU-R BS.1770) during the BPM scan. Files that already carry a ReplayGain tag are read rather than re-measured, so an already-tagged library costs nothing extra. Set to `false` to skip loudness entirely. |
| `NORMALIZE_PLAYBACK` | `true` | Apply the levelling during playback. Tracks louder than the target are attenuated; quieter ones and unmeasured ones play untouched. |
| `LOUDNESS_TARGET_LUFS` | `-14` | Target playback loudness in LUFS (`-14` is the streaming-service norm). Range `-30`…`-5`. Lower attenuates more tracks. |

All three are also editable live in **Settings → Playback**, which additionally has a **Measure missing loudness** back-fill for libraries scanned before this existed.

### Review & Flagging

| Variable | Default | Description |
|---|---|---|
| `REVIEW_CONFIDENCE_THRESHOLD` | `0.4` | Tracks with a librosa confidence score below this value are flagged `needs_review` in the database |
| `REVIEW_DISAGREE_THRESHOLD` | `15` | BPM difference between the two primary detectors (after octave correction) that triggers a `needs_review` flag |
| `REPORT_PATH` | `/data/review_report.csv` | Path where `MODE=report` writes the CSV export of suspicious tracks |

### ntfy Notifications

| Variable | Default | Description |
|---|---|---|
| `NTFY_URL` | `https://ntfy.sh` | ntfy server base URL. Leave `NTFY_URL` or `NTFY_TOPIC` empty to disable all notifications. |
| `NTFY_TOPIC` | _(empty)_ | ntfy topic name. Leave empty to disable. |
| `NTFY_BATCH_SIZE` | `10` | Maximum number of tracks to include in a single tagging notification |
| `NTFY_MIN_INTERVAL` | `300` | Minimum seconds between batched tagging notifications (anti-spam) |
| `NTFY_NOTIFY_REVIEW` | `true` | Include a "N need review" count in the scan-complete summary notification |

### Navidrome Integration

BPM Tagger runs either **with Navidrome** (companion: Navidrome serves your apps, BPM Tagger tags, rescans and syncs with it) or **standalone** (BPM Tagger is your music server, through the [Subsonic API](#subsonic-api-optional), and you don't run Navidrome at all, which saves a second server indexing the same files). Choose under **Settings → Integrations → Navidrome → Server mode**, or with `SERVER_MODE`. Standalone ignores a saved Navidrome login, so switching back needs nothing re-entered. Play counts, stars and ratings are kept by BPM Tagger in both modes.

| Variable | Default | Description |
|---|---|---|
| `SERVER_MODE` | `auto` | `auto` = with Navidrome when `NAVIDROME_URL`, `NAVIDROME_USER` and `NAVIDROME_PASS` are all set, standalone otherwise · `companion` · `standalone` (no rescans, syncs or scrobbles to Navidrome, even with a login saved). Also in Settings; the UI choice wins after the first save. |
| `NAVIDROME_URL` | _(empty)_ | Base URL of your Navidrome instance, e.g. `http://navidrome:4533`. Leave empty to disable. |
| `NAVIDROME_USER` | _(empty)_ | Navidrome admin username |
| `NAVIDROME_PASS` | _(empty)_ | Navidrome admin password |
| `NAVIDROME_STAR_SYNC` | `false` | Initial state of the **two-way star sync** toggle (Settings → Navidrome). |
| `NAVIDROME_SYNC_RATINGS` | `false` | Initial state of the **two-way rating sync** toggle (Settings → Navidrome): the admin's 1–5 star ratings ⇄ Navidrome's ratings for the configured user. While it's on, star sync only pushes (Navidrome's stars mirror your ratings). |
| `NAVIDROME_SCROBBLE` | `false` | Initial state of the **Scrobble plays** toggle (Settings → Navidrome). |

### ListenBrainz scrobbling

Independent of Navidrome: BPM Tagger can submit your plays to [ListenBrainz](https://listenbrainz.org) itself — from the built-in player and from Subsonic apps — so it works when BPM Tagger is your only server.

**Every account has its own token**, so each person's plays land on their own ListenBrainz profile. The admin sets theirs in **Settings → Integrations → ListenBrainz** (paste your user token from listenbrainz.org → Settings → User token); members set theirs on their **Account** page; the admin sets a player (kiosk) account's from the same Settings card, which also lists every account's status. An account without a token sends nothing, and the shared guest login never sends. A token is stored on the server and never shown again: the field shows a mask, and plays rejected for a bad token wait until it is fixed.

| Variable | Default | Description |
|---|---|---|
| `LISTENBRAINZ_ENABLED` | `false` | Seeds the admin's **Submit plays** toggle on first start (moved to the admin's account once; the UI owns it afterwards). |
| `LISTENBRAINZ_TOKEN` | _(empty)_ | Seeds the admin's ListenBrainz user token on first start, the same way (a secret: never shown, never logged). |

Each counted play is sent as it happens, in the background; if ListenBrainz is unreachable it is kept and retried after the next successful play. **Export past plays** (same card) sends that account's plays recorded earlier as an import, in batches; it remembers what was sent, so running it again — or turning live submission on alongside it — never sends a play twice. Subsonic "now playing" reports are forwarded as ListenBrainz *playing now*.

When URL/user/password are set, BPM Tagger calls Navidrome's Subsonic-compatible `/rest/startScan` endpoint:
- At the end of every `scan_all`, `scan_unscanned`, and `scan_review` one-shot run
- In `watch` / `watch_all` mode: once when the pending-file queue drains after tagging new files (60-second cooldown between rescan calls)

This triggers a Navidrome library rescan automatically so the new BPM tags appear in your music player without a manual rescan step.

**Two-way star sync** (enable in Settings → Navidrome, then **Sync stars now**): each pass fetches Navidrome's starred songs in one `getStarred2` call and reconciles them with the app's starred flags via a per-track three-way merge against the last-synced baseline — a star set on either side since the last sync propagates to the other, and an un-star on one side is never mistaken for a star on the other. Songs are matched by file path (differing roots between the two containers are tolerated) with a title/artist/duration fuzzy fallback; resolved Navidrome song ids are cached for later passes. Pushing a locally-starred track that Navidrome hasn't starred uses a `search3` lookup. A failed remote write leaves that track's baseline untouched, so it simply retries on the next sync; the result toast reports pulled / pushed / unmatched / failed counts.

**Two-way rating sync** (enable in Settings → Navidrome, then **Sync ratings now**; also runs on the background sync interval): reconciles the **admin's** 1–5 star ratings with Navidrome's ratings for the configured user, riding the same full-library `search3` walk as the play-count pull and pushing with `setRating`. It uses the same per-track three-way merge as star sync; when both sides changed a track to different ratings, BPM Tagger's rating wins. Other accounts' ratings sync with their own linked Navidrome user (see *Navidrome sync per account*); an account without one keeps its ratings here. While rating sync is on, star sync becomes push-only, so Navidrome's stars simply mirror ratings of 4★ and up.

**Play counts** are tallied **locally** by the built-in player: every play — player bar and Run mode alike — bumps the track's count once it passes the halfway mark (previews and 30-second clips never count). This works with no Navidrome at all, and the counts persist while Navidrome is disconnected. They show on the track detail page, feed the Stats **Most played** card, and power the Run-mode **prefer familiar tracks** option (most-played matches first, within the starred preference).

**Scrobbling** (enable in Settings → Navidrome): when configured, the same plays are also forwarded to Navidrome, to the playing account's own Navidrome user (the admin's login for the admin, a linked login for anyone else) (which feeds its own Last.fm/ListenBrainz forwarding), matched by the cached-id / path / fuzzy chain shared with the star sync. Forwarding is best-effort — an unmatched track or a rejected scrobble never undoes the local count.

**Pull play counts** (Settings → Navidrome → **Pull play counts**): imports Navidrome's per-song counts and last-played timestamps. The pull **merges** with the local tally — it takes `MAX(local, remote)`, so it never discards plays counted locally (e.g. while disconnected) yet still picks up higher counts from other Subsonic clients, and a play it already forwarded is never double-counted.

#### Smart playlists on your BPM tags

No BPM Tagger feature at all — just a consequence of the tags it writes. Navidrome's [smart playlists](https://www.navidrome.org/docs/usage/smartplaylists/) can filter on the `bpm` field, so once your library is tagged, a `.nsp` file dropped anywhere in the music folder becomes a live cadence playlist in **every** Subsonic client (phone apps, car head units — no BPM Tagger required):

```json
{
  "name": "Cadence 170–180",
  "any": [
    { "inTheRange": { "bpm": [170, 180] } },
    { "inTheRange": { "bpm": [85, 90] } }
  ],
  "sort": "bpm",
  "order": "asc"
}
```

Save it as e.g. `cadence-170-180.nsp`, let Navidrome rescan, done. The second range mimics Run mode's octave folding — an 85 BPM track steps at 170 with a foot on every beat; drop that block if you only want true-tempo matches. (Unlike Run mode, a smart playlist can't tempo-lock: tracks play at native speed.)

### Music Grabber link (optional)

Connect a [Music Grabber](https://hub.docker.com/r/gatoserio/music-grabber) to ask it for the tracks a playlist is missing, or for a track in the Related panel. A **Request** button then appears on a playlist's missing rows (plus **Request N missing** at the top) and on Related tracks that aren't in your library, followed by the request's state (*requested*, *downloading*, *needs a choice*, which links to Music Grabber's Inbox, *downloaded*, *failed* with a Retry). The track arrives through the music folder like any new file; once it's in the library, the playlist row turns *have*, and the song is added to the library of every account that asked for it (a member whose library is a selection gets it without the admin's help; removing it later sticks). Before asking Music Grabber, BPM Tagger looks for the song in the library it already has (same ISRC, or the same artist and title once normalised). If it's there, nothing is downloaded: the request shows *already here* and the song joins the requester's library. With a background sync interval set, finished requests are settled even when nobody has the page open. The admin and members can request (Settings → Music Grabber can limit it to the admin); players can't. BPM Tagger's server makes every call, so the key never reaches a browser.

| Variable | Default | Description |
|---|---|---|
| `MUSIC_GRABBER_URL` | _(empty)_ | How this server reaches Music Grabber, e.g. `http://music-grabber:8099`. Also in **Settings → Music Grabber** |
| `MUSIC_GRABBER_API_KEY` | _(empty)_ | A Music Grabber API key with the `request` scope (create it in Music Grabber: Settings → API keys). Masked in Settings |
| `MUSIC_GRABBER_PUBLIC_URL` | _(empty)_ | The address people open (links to its Inbox); defaults to `MUSIC_GRABBER_URL` |
| `MUSIC_GRABBER_MEMBERS_REQUEST` | `true` | Whether members may request tracks, unless the admin sets a member's own *Can request music* in People |

### Ingest API (optional)

Other programs can upload finished files straight into the library: `POST /api/v1/ingest`, authenticated with an API key that has the `ingest` scope (keys can also carry the `mcp` / `mcp:write` scopes of the [MCP server](#mcp-server-optional)). Create one in **Settings → Integrations → API keys** (admin only). The key is shown once; only a fingerprint of it is stored. Each key shows when it was last used, can be set to expire (1 hour to a year, or never), and **Revoke** ends it at once. Send it as `Authorization: Bearer <key>`; there is no session and no CSRF token.

The request is `multipart/form-data` with:

- `file` (required): the audio file. Its extension must be one the scanner handles, and its size at most `INGEST_MAX_MB`.
- `title`, `artist`, `album`, `album_artist`, `track_no`, `disc_no`, `year`, `isrc` (optional): written into the file's tags and used for its path, winning over what the file already says. A title and an artist are needed, from the form or the file.
- `for_owner` (optional): an account's username, `player:<id>` or `admin`. The song is added to that account's library.

The upload is written to a temporary file next to the database first, so the watcher never sees half a file. It then goes into the **main folder** at the path `PATH_TEMPLATE` gives it (`" (2)"` when the name is taken). It is analysed right away (BPM, tags, loudness, fingerprint) and goes through the same identity check as the rest of the library: when it is a copy of a song the library already has (same ISRC and length, or the same fingerprint), it becomes a linked copy, or the song's file if it is the better one. The answer is `201` with `{track_id, canonical_id, linked, path, bpm, status, for_owner}`; `linked` is true when it became a copy. Uploads are analysed one at a time. Errors come back as `{error, message}` (`401` bad key, `413` too large, `415` unsupported type, `400` missing file, missing title or artist, or an unknown `for_owner`).

```bash
curl -H "Authorization: Bearer $KEY" -F file=@song.flac -F title="Song" -F artist="Artist" \
     -F for_owner=ana https://bpm.example/api/v1/ingest
```

The same key answers two calls that attribute music to an account without uploading anything (for an app that writes into the shared music folder itself, or for songs the library already has):

- `GET /api/v1/accounts` lists who `for_owner` may name: `{accounts: [{owner, username, role, enabled, whole_pool}]}`. The admin is listed too, with a library like anyone else's; `whole_pool` says whether an account's library is currently everything (claims are recorded either way, so they stay if it is narrowed later).
- `POST /api/v1/library-items` with JSON `{for_owner, tracks: [...]}` (at most 500; one track's fields may also sit at the top level) adds songs the pool already holds to that account's library. Each track is found by `path` (relative to the main folder), else `isrc`, else the exact normalised `title` + `artist` (no fuzzy match). Each answers `added`, `whole_pool` (the admin), `removed_by_owner` (the account removed that song itself; it stays removed) or `not_found` (not in the library, or not scanned yet: try again later).

```bash
curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"for_owner": "ana", "tracks": [{"path": "Artist/Album/01 Song.flac"}, {"isrc": "USAAA0000001"}]}' \
     https://bpm.example/api/v1/library-items
```

Songs that end up in no one's library show under **Library → More filters → No owner** (admin), with a box to add them all to an account's library.

| Variable | Default | Description |
|---|---|---|
| `INGEST_MAX_MB` | `300` | The largest file the ingest API accepts |

### MCP server (optional)

BPM Tagger can serve the [Model Context Protocol](https://modelcontextprotocol.io), so an AI assistant such as **Claude Code** or **Claude Desktop** can read and edit your library: classify tracks, fix BPMs, fill in tags and genres. It is off by default. Turn it on in **Settings → Integrations → MCP server** (takes effect at once) or with `MCP_ENABLED=true`, then create a key in **Settings → Integrations → API keys** with one of two scopes:

- `mcp` — read only: `library_stats`, `search_tracks` (text, `filter` = review / locked / no_isrc / problems / unplaylisted / starred / disliked / unrated / ratedN, `missing` = bpm / isrc / genre / year / album / artist / title / lyrics / loudness, artist, album, genre, folder, playlist, BPM window with half/double time, a confidence ceiling, sort and paging), `get_track` (BPM per detector and confidence, every tag, genres, the admin's rating, plays, lyrics and loudness state, decode warnings, audio quality, playlists, linked copies), `list_playlists`, `get_playlist_tracks`, `find_duplicates`, and `lookup_isrc` / `lookup_metadata` (Deezer and MusicBrainz candidates).
- `mcp:write` — all of that plus `set_bpm` (lock at a BPM and write the tag), `unlock_bpm`, `mark_reviewed`, `edit_tags` (title, artist, album, album artist, track and disc number, year, ISRC, genre; optionally rename by `PATH_TEMPLATE`), `rate_track` (stars and dislike), `add_to_playlist` (a local playlist, or a new one), `reanalyze_track` and `fetch_lyrics`.

Every write tool takes `dry_run: true`, which reports what would change and touches nothing. Edits go through the same code as the web UI: paths must be tracks inside an enabled music folder, ISRCs are checked, tags are written to the file and the library with the watcher's hash refreshed, and ratings and dislikes land on the **admin** account. Write tools are not even listed for a read-only key. The endpoint is `POST /api/mcp` (Streamable HTTP, stateless JSON); requests from a browser on another origin are refused. Since a write key can change your files' tags, give it only to an assistant you are watching, and prefer `mcp` when reading is enough.

Connect Claude Code (the command is also shown in the Settings card):

```bash
claude mcp add --transport http bpm-tagger https://bpm.example.com/api/mcp \
  --header "Authorization: Bearer bpt_…"
```

Then ask, for example, *"List the tracks waiting for review whose detectors disagree by about a factor of two, and propose the right BPM for each"* or *"Which tracks have no genre? Suggest one from the artist and album, and apply it after I confirm"*. For Claude Desktop, add the same URL and header as a custom connector (or through `mcp-remote`).

#### The same tools as a REST API

For scripts and programs that don't speak MCP (a cron job, Home Assistant, n8n, `curl`), the same tools are plain HTTP, with the same keys, the same switch and the same checks:

- `GET /api/v1/tools` lists the tools this key may call, with each one's arguments as a JSON schema (`can_write` says whether the key can edit).
- `POST /api/v1/tools/<name>` calls one, with the arguments as a JSON object (an empty body means none). The answer is the tool's result as JSON with `200`; errors are `{error, message}`: `400` bad arguments or a refused edit (unknown path, invalid ISRC…), `403` a write tool with a read-only key, `404` an unknown tool, `401` no valid key.

```bash
KEY=bpt_…
curl -H "Authorization: Bearer $KEY" -d '{"filter":"review","limit":20}' https://bpm.example.com/api/v1/tools/search_tracks
curl -H "Authorization: Bearer $KEY" -d '{"path":"/music/a/b.flac","bpm":174,"dry_run":true}' https://bpm.example.com/api/v1/tools/set_bpm
```

#### Keys

Keys are created by the admin in **Settings → Integrations → API keys**: give it a name and pick its scope (`ingest`, `mcp` = read only, `mcp:write` = read and edit, or `jobs` = start the [bulk jobs](#scheduled-jobs)). The key is shown once; only its SHA-256 is stored, with a short prefix so you can tell keys apart. The list shows when each key was last used and when it expires. A key can be set to **expire** after 1, 4 or 8 hours (handy for a one-off session with an assistant), 30 or 90 days, or a year, or never; an expired key stops working at once and stays listed as *expired*. **Revoke** ends a key at any time. Make one key per program, and prefer a short expiry for a write key you only need for an afternoon. Over the API, `POST /api/api-keys` takes `expires_in_hours` (1 to 8760).

| Variable | Default | Description |
|---|---|---|
| `MCP_ENABLED` | `false` | Serve the MCP server at `/api/mcp` and the same tools at `/api/v1/tools` (needs `ENABLE_UI=true` and an API key with the `mcp` or `mcp:write` scope). Also a toggle in **Settings → Integrations → MCP server** |

### Subsonic API (optional)

| Variable | Default | Description |
|---|---|---|
| `SUBSONIC_ENABLED` | `false` | Serve the Subsonic / OpenSubsonic API at `/rest` (needs `ENABLE_UI=true`). Off means the routes don't exist at all. Also a toggle in **Settings → Subsonic API**, which takes effect on restart |
| `SUBSONIC_ALLOW_PLAIN_PASSWORD` | `false` | Accept clients that send the password itself (`p=`) from any address. Off: plain passwords are only accepted over https or from a private network; token auth and API keys always work |
| `SUBSONIC_TRANSCODE` | `false` | Re-encode on the fly (ffmpeg, Opus or MP3) when an app asks for a format or a bitrate below the file's, e.g. on mobile data. Costs CPU per play; at most 4 at once, beyond that files stream as-is. Off: files always stream as-is |
| `UI_THREADS` | `0` (auto) | Web server worker threads. Auto is 12, or 24 while the Subsonic API is on, because apps make many parallel requests (cover grids, look-ahead streams) and a request that finds every thread busy has to wait |
| `SUBSONIC_ARTIST_INFO` | `true` | Biography (MusicBrainz → Wikipedia) and similar artists from your library (Deezer) on apps' artist pages. Online lookups, cached for a day; artist photos also need **Fetch artist images online** |
| `SUBSONIC_FETCH_LYRICS` | `false` | When an app asks for lyrics a song doesn't have, look them up on LRCLIB and save them (embedded or `.lrc`, per Settings → Lyrics). Writes to your files. A slow lookup finishes in the background and is ready next time |
| `SUBSONIC_RUN_PLAYLISTS` | `true` | Show each Run preset as a read-only **Run · <name> (<bpm> BPM)** playlist: tracks within 4 % of the preset's BPM (half and double time included), weighted by the listening account's ratings and skipping its dislikes. Subsonic apps can't tempo-lock, so these play at native speed, hence the tight band |

**Client setup:** in the app, choose the **OpenSubsonic** (or Subsonic) server type, **not "Navidrome"**. An app's Navidrome mode talks to Navidrome's own internal API, which BPM Tagger doesn't provide. Server address = your BPM Tagger URL (the same as the web UI), username = the account's username: your admin username (or `admin` if you log in with a password only), or a player user's name. Then either paste an **API key** (apps with OpenSubsonic API-key support) or the generated **Subsonic password** (classic token auth). Generate both per account in **Settings → Subsonic API**; each is shown once, can be regenerated or revoked, and is separate from web passwords. Failed sign-ins count towards the same lockout as the web login (by default 5 failures lock that address out for 5 minutes, `UI_MAX_LOGIN_ATTEMPTS` / `UI_LOCKOUT_SECONDS`). An app that retries a wrong password on its own can trigger it, and then even the right password is refused until the lockout ends. The error then reads "Too many failed attempts".

**Accounts.** The admin sees their own library (everything unless they narrowed it; then apps that offer music folders show **My library** and **All music**) and can create and edit Local playlists. A **player user** or **member** has no Subsonic access until you generate credentials for it. A player then sees only the tracks of the playlists it's associated with (the same rule as Run mode), unless you gave it the whole library; a member sees their library, and when that isn't everything, apps that offer music folders show two: **My library** and **All music**. It can rate (`setRating`), star and scrobble those tracks. A member can create, edit and delete their own playlists (`public` shares one with everyone); a player can't edit playlists. Ratings are per account in Subsonic apps too: each account sees its own `userRating`, a star is a rating of 4★ or more, and random songs, similar songs and the Run playlists are weighted by the caller's ratings and skip its dislikes. Disabling or deleting the player user cuts its Subsonic access off on the next request.

**What's covered:**
- Browsing by tags: artists, albums (every `getAlbumList2` sort order, including by genre), songs, genres (a tag like "House; Techno" counts as both), search (including the empty-query full sync some apps use), random songs (optionally by genre).
- Browsing by folder (`getIndexes` / `getMusicDirectory`) for older apps like DSub.
- Playlists: all playlists are listed; Local ones can be created, edited and deleted, while Navidrome mirrors (and any older Spotify ones) are read-only.
- Lyrics: synced or plain, from the embedded tag or a `.lrc` sidecar (OpenSubsonic `songLyrics` + legacy `getLyrics`).
- "Similar songs": the same artist first, then tracks at a nearby tempo (±5 %, octave-folded like Run mode). Top songs by play count.
- Streaming and download with range requests, and cover art (embedded, else `cover.jpg`/`folder.jpg` beside the files).
- Stars on songs, albums and artists. Song stars are the library's own stars (the ones Run mode prefers); album and artist stars are stored separately and are library-wide too. Scrobbles count as local plays, and are forwarded to Navidrome when `NAVIDROME_SCROBBLE` is on.
- **Run presets as playlists**, so a Subsonic app can play a cadence-matched list (see `SUBSONIC_RUN_PLAYLISTS`). A player user's Run playlists draw only from its own playlists.
- **Transcoding** when turned on (`SUBSONIC_TRANSCODE`): the app's `format` / `maxBitRate` decide; `timeOffset` seeks into a transcoded stream; downloads are always the original file.
- **Resume on another device**: the play queue and position are saved per account (`savePlayQueue` / `getPlayQueue`, and the index-based pair).
- **Artist pages**: biography, similar artists from your library, and the artist photo (see `SUBSONIC_ARTIST_INFO`).
- **Browser-based apps** (Feishin's web version, Airsonic Refix and the like) can connect from their own address: `/rest` answers cross-origin requests (CORS, including the preflight), as Navidrome does. Only `/rest` does; the web UI's own API stays same-origin.
- `startScan` / `getScanStatus` drive BPM Tagger's own scan (admin only), the same pass as the web UI's Scan button.

**Connected apps.** Settings → Subsonic API lists the apps that used the API in the last hour, grouped by account: app and version, address, when it connected and was last seen, how many requests it made, and what each one is playing right now (cover, album, BPM and a progress bar), or what it last played. **Recent** opens the last ten tracks each app moved on from. The admin's **Home** page shows the same thing in short (a **Subsonic** card with who is connected and what's playing) whenever an app has connected in the last hour. "Now playing" comes from the app's own reports; for an app that never sends them, it's inferred from its last stream, marked as such, since some apps download upcoming tracks ahead. The same data serves Subsonic's `getNowPlaying`: the admin sees everyone, and a player user sees only its own apps. The list is live and in memory, so it isn't kept across restarts.

**Cover art** is resized once per size and cached under `/data/subsonic_covers`, so a busy cover grid can't hold up audio streams.

Album lists come from a precomputed album index that's kept up to date while the API is on (during a scan it refreshes at most every 15 seconds). With the API off, nothing maintains it and scans pay nothing for it. Every implemented method, with its parameters and behaviour, is listed in [`docs/subsonic-api.md`](docs/subsonic-api.md). The design history is in `docs/plans/subsonic-api.md`.

### Library & sync

| Variable | Default | Description |
|---|---|---|
| `SYNC_INTERVAL_MINUTES` | `0` | Minutes between automatic background sync passes for **Navidrome playlists, two-way star sync, and play-count pulls**. `0` = off (use the manual buttons). Floored to 5 when set. Runs only in watch mode; each job self-gates on its own toggle/credentials. Also settable in **Settings → Navidrome → Background sync**. |
| `UI_PUBLIC_URL` | _(empty)_ | Public base URL of this UI. An `https://` value marks the session cookie `Secure`, and it is the base of the links in ntfy notifications. |
| `INDEX_TAGS` | `true` | Read file tags into the DB for library matching, the Subsonic API and the Related panel. Leave on. |
| `FINGERPRINT_ENABLED` | `true` | Take a Chromaprint fingerprint of each file (needs `fpcalc`, included in both images) so copies of one song can be linked by their audio. See [Copies of the same song](#copies-of-the-same-song). |
| `PATH_TEMPLATE` | `{AlbumArtist}/{Album}/{TrackNo:02d} - {Title}.{ext}` | Layout used when editing a track's tags renames its file. |

#### Stats feed for dashboards

Set `STATS_API_TOKEN` and `GET /api/stats/summary` returns the library and listening numbers a dashboard such as
[Glance](https://github.com/glanceapp/glance) (`custom-api` widget) wants, as flat JSON. It takes
`Authorization: Bearer <STATS_API_TOKEN>` and nothing else: a login session does not open it, and the token opens no other
route. Unset, the route answers 404. Ten wrong tokens in a minute from one address lock it out for a minute (429).

Calendar windows use Europe/Lisbon (`week` starts on Monday), durations are minutes, sizes are bytes, timestamps are UTC.
Listening comes from the per-play journal (`play_events`, the halfway scrobble) summed over **all accounts**; each play
counts the length the player reported, else the track's own length.

| Key | Meaning |
|---|---|
| `library_tracks`, `library_artists`, `library_albums` | library totals (deleted tracks excluded) |
| `library_size_bytes`, `library_minutes` | total file size (from the scan's `size:mtime`, no disk walk) and total playing time |
| `tracks_analysed`, `tracks_pending`, `tracks_errors`, `tracks_needs_review` | tagging state |
| `plays_week`, `plays_month`, `plays_year`, `plays_all` | tracks played |
| `minutes_week`, `minutes_month`, `minutes_year`, `minutes_all` | minutes listened (one decimal) |
| `artists_week`, `artists_month`, `artists_year`, `artists_all` | distinct artists listened to (plays of files no longer in the library have none) |
| `top_artist_month`, `top_artist_month_plays` | most-played artist this month (`""` / 0 when none) |
| `top_track_month`, `top_track_month_artist`, `top_track_month_plays` | most-played track this month |
| `generated_at`, `timezone` | when computed (UTC) and the window time zone |

Query parameters: `owner=admin|guest|player:<id>` limits the listening numbers to one account (adds `owner`);
`by_owner=1` adds `owners`, one row per account with a play: `name`, `plays_<window>`, `minutes_<window>`,
`artists_<window>`.

## Web UI

| Variable | Default | Description |
|---|---|---|
| `ENABLE_UI` | `false` | Set to `true` to start the web interface. Runs as a thread inside the same container alongside the scanner/watcher. |
| `UI_PORT` | `5000` | Port the web UI listens on inside the container |
| `STATS_API_TOKEN` | _(empty)_ | Turns on the read-only dashboard feed `GET /api/stats/summary` ([Stats feed](#stats-feed-for-dashboards)). Its own bearer token, env only; empty = the route answers 404. Needs `ENABLE_UI=true` |
| `UI_PASSWORD` | _(empty)_ | **Required** — password for the web UI login page. The UI will not start if this is blank. |
| `UI_USERNAME` | _(empty)_ | Optional **username for the admin login**. Empty keeps the historical password-only sign-in (leave the login form's username field blank). Set one and you can sign in with username + password — which is what password managers expect. A blank username **always keeps working** for the admin, so this can never lock you out. Also settable at runtime in **Settings → Admin sign-in**. |
| `UI_SECRET_KEY` | _(empty)_ | Flask session secret key. Auto-generates a random key if empty — sessions are invalidated on each container restart. Set explicitly to persist sessions across restarts. Generate one with: `python -c "import secrets; print(secrets.token_hex(32))"` |
| `UI_SESSION_HOURS` | `24` | Admin session length — you're signed out after this many hours of inactivity (sliding: each request refreshes it). Raise it (e.g. `168` for a week) if the default logs you out too often. |
| `UI_MAX_LOGIN_ATTEMPTS` | `5` | Failed login attempts allowed **per IP** within a 60-second window before that IP is locked out |
| `UI_LOCKOUT_SECONDS` | `300` | How long (in seconds) a locked-out IP (or account) must wait before login is re-enabled |
| `UI_ACCOUNT_MAX_LOGIN_ATTEMPTS` | `15` | Failed attempts allowed **per account** (per username, plus a shared key for the admin/guest password) within 60s before that account is locked. Catches a *distributed* attack (many IPs targeting one identity) that the per-IP cap alone can't see. Higher than the per-IP cap on purpose, so a few requests can't lock the single admin out from every IP. |
| `UI_GLOBAL_MAX_LOGIN_ATTEMPTS` | `50` | Failed attempts allowed **across all IPs and accounts** within 60s before a short global cooldown — a coarse backstop against a broad sweep. Kept high so a legit crowd never trips it. |
| `UI_GLOBAL_LOCKOUT_SECONDS` | `60` | How long (in seconds) the global cooldown lasts once `UI_GLOBAL_MAX_LOGIN_ATTEMPTS` is hit. Short on purpose, so an attacker can't cheaply lock everyone out. |
| `UI_TRUSTED_PROXIES` | `0` | Number of reverse proxies in front of the UI. Leave `0` when port 5000 is reached directly; set `1` behind nginx/Caddy/Traefik so the login lockout keys on the real client IP (from `X-Forwarded-For`) instead of the proxy's — otherwise one user's failed logins lock out everyone. |
| `UI_FORCE_SECURE_COOKIE` | `false` | Force the session cookie's `Secure` flag on. The cookie is already marked `Secure` automatically when `UI_PUBLIC_URL` is an `https://` origin; set this to `true` for a TLS-terminating reverse proxy that forwards plain HTTP and where you haven't set a public URL. Leave `false` for direct HTTP / local use, or login will break there. |
| `RUN_PASSWORD` | _(empty)_ | **Deprecated; will be removed in a future release.** The shared, nameless **Guest login** to the player kiosk, with the whole library. It keeps working for now, but a new one can't be switched on from Settings, and startup logs a warning while it's set. To move off it, open **Settings → People & security → People & player access → Convert to a named player**: that creates a whole-library player (default name `guest`) with the **same password** and turns the guest login off. Then remove `RUN_PASSWORD` from your environment. |
| `RUN_SESSION_DAYS` | `30` | How long a **player** login stays signed in, in days (sliding). Applies to the shared Guest login and named player users alike. A running kiosk is low-privilege and opened repeatedly, so it defaults far longer than the admin session. Also settable in **Settings → Player access**. |
| `PLAYER_LISTEN_MODE` | `off` | What player logins get besides Run mode: `off` keeps the original Run-only kiosk; `on` adds a **Listen** tab (a regular playlist player at native speed); `default` also makes Listen the kiosk's landing page; `only` is a pure jukebox — Listen replaces Run entirely. Applies to the Guest login, and to named player users unless a **per-user override** says otherwise (set per user in **Settings → Player access → Player users**); your own admin login always has the Listen page. Also settable at runtime in **Settings → Player access → Music player (Listen)**. |
| `FETCH_ARTIST_IMAGES` | `false` | Fetch artist images for artists without a local `artist.jpg` from Deezer's public API (no account needed) and cache them on disk. Off by default because it sends artist names to Deezer. Also toggleable at runtime in **Settings → Artwork**. All Deezer API calls (this, the image-picker search) share an app-wide rate limiter (25 requests / 5 s — half of Deezer's public quota), so bulk page loads queue briefly instead of tripping quota errors. |
| `ARTIST_IMAGES_TO_LIBRARY` | `false` | Save fetched or hand-picked artist images as `artist.jpg` in the artist's own folder, so Navidrome and other players see them too. Only writes to a folder that **exclusively** contains that artist's tracks — flat or shared (compilation) layouts keep using the app cache. Also toggleable in **Settings → Artwork**. |

### Lyrics

| Variable | Default | Description |
|---|---|---|
| `LYRICS_MODE` | `embed` | Where fetched/saved lyrics go: `embed` writes them into the file's tag (`USLT` / `LYRICS=` / `©lyr` — travels with the file); `sidecar` writes a `.lrc` text file next to the audio file instead. Synced lyrics are stored as LRC text either way, which Navidrome parses for timed display. |

### Scheduled jobs

Two bulk jobs can run by themselves: **Fetch missing lyrics** (LRCLIB) and **Fill missing ISRCs** (Deezer + MusicBrainz; only sure matches are written, unclear ones wait in **Settings → ISRC**). Set them in **Settings → Library & scanning → Scheduled jobs**, where changes apply at once, or start from these values:

| Variable | Default | Description |
|---|---|---|
| `LYRICS_FILL_SCHEDULE` | `off` | `off`, `daily`, `weekly` or `monthly` (every 30 days) |
| `ISRC_FILL_SCHEDULE` | `off` | The same, for missing ISRCs |
| `FILL_RETRY_DAYS` | `30` | A scheduled run looks again at tracks nothing was found for once their last check is this many days old. `0` = never |
| `FILL_NOTIFY` | `false` | Send an ntfy summary after each scheduled run that had something to do (needs `NTFY_URL` and `NTFY_TOPIC`) |

The time counts from a job's last run, however it was started, and is kept in the database, so restarts don't reset it. A job that has never run starts about a minute after you schedule it. If a service isn't answering, its tracks stay on the list, the run stops after ten in a row, and it is tried again six hours later. The first ISRC run on a large library takes hours: MusicBrainz allows one request per second.

#### Start them from a script

An API key with the `jobs` scope (**Settings → Integrations → API keys**) can start, follow and cancel these jobs, and nothing else:

- `GET /api/v1/jobs`: both jobs, with progress, last run and schedule.
- `POST /api/v1/jobs/lyrics-fill` or `/isrc-fill`: start one. `202` when started, `409` when it is already running. Send `{"retry_not_found": true}` to look again at every earlier miss.
- `GET /api/v1/jobs/<name>/status` and `POST /api/v1/jobs/<name>/cancel`.

```bash
# crontab: every Monday at 03:00
0 3 * * 1  curl -fsS -X POST -H "Authorization: Bearer bpt_…" https://bpm.example.com/api/v1/jobs/isrc-fill
```

### Run Mode

All of these are editable at runtime in **Settings → Run Mode**; the env vars only set the initial values.

| Variable | Default | Description |
|---|---|---|
| `RUN_PRESETS` | `Warmup:120,Easy:155,Steady:165,Tempo:175` | The four named one-tap cadence presets on the Run page, as `Name:bpm` pairs (bare `bpm` allowed) |
| `RUN_OCTAVE_FOLD` | `true` | Count half- and double-time tracks as matches (at a 150 cadence a 75 BPM song plays at native speed) |
| `PICK_USE_RATINGS` | `true` | Weight Run, Listen shuffle/radio, similar and Subsonic picks by each account's ratings (Settings → Ratings & picking). `false` = every non-disliked track equally likely |
| `PICK_WEIGHTS` | `0.1,0.5,1,1,3,6` | Relative pick weights, in order **1★, 2★, 3★, unrated, 4★, 5★**. `0` = only when nothing else fits |
| `PICK_NEW_FACTOR` | `1` | Multiplier on **new** tracks (unrated *and* never played by that account): `0` never (unless nothing else fits), `0.5` less, `1` neutral, `2` more, `4` much more |
| ~~`RUN_PREFER_STARRED`~~ | — | **Deprecated** (replaced by ratings): `false` still turns `PICK_USE_RATINGS` off for one release, with a log warning |
| ~~`RUN_PREFER_FAMILIAR`~~ | — | **Deprecated**: `true` still sets `PICK_NEW_FACTOR` to `0.5` ("less") for one release, with a log warning |
| `RUN_QUEUE_SIZE` | `20` | How many tracks a run queue preloads |
| `RUN_STRETCH_LIMIT_PCT` | `15` | How far (%) a track may be sped up or slowed down to reach the target cadence. The single rule behind a run queue: a track that can't get there within this limit isn't queued, and playback is clamped to the same bound |
| `RUN_PRELOAD_TRACKS` | `10` | How many tracks a per-preset **Prepare offline** download grabs on the Run page (see [Offline preloading](#offline-preloading)) |

### Offline preloading defaults

Editable at runtime in **Settings → Playback**; the env vars only set the initial values. Requires the UI to be served over **HTTPS** (or `localhost`) — the browser's Cache API doesn't exist on plain-HTTP origins, in which case the player simply streams as before. See [Offline preloading](#offline-preloading) under Web UI.

| Variable | Default | Description |
|---|---|---|
| `PRELOAD_AHEAD` | `5` | How many upcoming queue tracks the player fully downloads while playing, so the music rides out network dead zones. `0` disables the look-ahead |
| `PRELOAD_CACHE_MB` | `500` | Per-device cap on cached audio; past it the tracks untouched longest are evicted first |

### Anonymous install count

On first run the web UI asks — once — whether you'll allow an anonymous "courtesy ping" so I can gauge roughly how many installs exist. If you opt in it fires **once per version** — on install and once more after each update (never on a timer), so upgrades are counted too. It contains **only the app version** — no identifier, no library data, no usage data, no cookies — and the receiver ([GoatCounter](https://www.goatcounter.com)) does not log IP addresses. Declining sends nothing and changes nothing; every feature works either way. You can change your mind anytime under **About**, and the whole mechanism is one small [auditable file](bpm_tagger/install_ping.py).

| Variable | Default | Description |
|---|---|---|
| `INSTALL_PING` | _(unset)_ | Preset the choice for headless installs (no UI to ask in): `true` opts in, `false` opts out. Left unset, the UI asks on first run. |
| `INSTALL_PING_URL` | _(the author's GoatCounter endpoint)_ | Where the ping goes (GoatCounter's credential-free `/count` pixel). Point it at your own endpoint, or set `""` to disable the feature entirely (no prompt, nothing sent). |

---

## Web UI

Enable the web UI by setting `ENABLE_UI: "true"` and a strong `UI_PASSWORD` in `docker-compose.yml`, then open `http://your-host:5000`.

> **Security note:** The web UI runs over plain HTTP. It is designed for access on a trusted local network. If you need to reach it remotely, place a reverse proxy (nginx, Caddy, Traefik) with TLS in front of it. See the [Security](#security) section for the full recommendations.

**Player mode (optional):** add a **named player** under **Settings → People & security → People & player access**; signing in as it opens a locked-down view showing **only the Run page** (plus a player-specific About) — ideal for handing a phone or tablet to someone for a run, or a dedicated running device. It can play, star/dislike, and scrobble, but can't reach your library, settings, or downloads (enforced server-side). Player logins stay signed in far longer than admin ones (`RUN_SESSION_DAYS`, default 30) so the running kiosk rarely re-asks. On desktop it keeps a slim sidebar with just **Run** and a runner-focused **About** page; on phones that collapses to a compact top bar with the same two tabs, and the Run page uses a one-screen layout with the waveform and transport pinned to the bottom.

**Music player for player logins (optional):** by default the kiosk is Run-only, but **Settings → Player access → Music player (Listen)** can hand player logins the regular **Listen** player too — their playlists at native speed, no cadence lock (see [Listen](#listen-listen)). Four levels: `off` (Run only), `on` (a Listen tab next to Run), `default` (Listen is also the kiosk's landing page), or `only` (a pure jukebox — Listen replaces Run entirely). Each **named player user** can override the global choice individually — pick a per-user mode (or *inherit*) in **Settings → Player access → Player users**; the shared Guest login always follows the global setting. The gate is enforced server-side against the user's effective mode: while it's off, that kiosk can't reach the Listen API at all.

**Named players (optional):** create **individual player accounts** under **Settings → People & security → People & player access**, each with its own username + password. Sign in with the **username** field on the login screen (leave it blank for the shared Guest login, or for the admin when no `UI_USERNAME` is set). A player is scoped to the playlists you check for them unless you switch on **Whole library** — their Run source picker offers each of those playlists plus an **All my music** option that pools them all into one run (shown once they have two or more), and the server refuses the library/starred pool and any other playlist. Reset a password, disable, or delete a user and their sessions end at once. Accounts live in BPM Tagger's own database (no Navidrome credentials are involved); an existing `RUN_PASSWORD` keeps working for now as the shared Guest login, but it is deprecated: convert it to a named player (same password) in Settings. Playlist scoping is a curation boundary, not a lock on the audio — media streaming stays path-validated as before.

### Install as an app (PWA)

The UI is an installable web app: open it on your phone and add it to the home screen (**Android/Chrome**: ⋮ menu → *Install app*; **iOS/Safari**: Share → *Add to Home Screen*). It launches standalone with its own icon and **reopens the last page you had open** (first launch: the Run page; the browser version's bare address does the same, first landing on the library) — deep links and typed URLs always win, and signing back in after a session expiry returns you to the page you were on, not the library. The player exposes **lock-screen / headset controls** (play, pause, next, previous, with title/artist/cover art) via the Media Session API — handy for controlling playback mid-run without unlocking the phone.

Two things to know:

- **Install requires HTTPS.** Any TLS reverse proxy works; for a zero-config private option, `tailscale serve --bg 5000` on the host gives you a `https://<machine>.<tailnet>.ts.net` URL that proxies to the UI and is reachable only from your tailnet (enable *HTTPS Certificates* once in the Tailscale admin console under DNS).
- **The app shell and API are never cached** — by design, so the UI and its data can never go stale. The one thing that *is* cached is audio you preload: the player's look-ahead and the Run page's **Prepare offline** downloads store whole tracks on the device so playback rides out network dead zones — see [Offline preloading](#offline-preloading). Opening the app still needs connectivity to your server.

#### On a desktop (Windows / macOS / Linux)

The same install works on a computer — there is no separate download, and none is needed. In **Chrome or Edge**, open the UI and either click the install icon in the address bar or use ⋮ → *Cast, save and share* → *Install page as app*. You get a standalone window with no browser chrome, an entry in the Start menu / Dock / Launchpad, its own taskbar icon, and the same Media Session controls — so the media keys on your keyboard drive playback. Safari on macOS does the same via *File → Add to Dock*. It still needs HTTPS, exactly as on a phone.

**There is deliberately no Electron or Tauri build.** BPM Tagger is a server you already run; a desktop shell would be a window pointing at it, offering essentially what the installed PWA already offers. What it would add — a tray icon, global hotkeys beyond the media keys — does not pay for what it costs to keep honest: code signing on two platforms, an auto-update channel, and a three-OS build matrix shipping alongside the Docker images. If you want the app pinned to your taskbar, install it from the browser and you are done.

### Run mode (`/run`)

A full-screen tempo-run player, like the cadence apps — but drawing on your own library and your own BPM tags. Top to bottom: the playing track's **cover art** (on phones it flexes to exactly the leftover screen height — the page never scrolls, like a native player, whether in a browser or the installed PWA), its **title and artist** (on desktop with the track's **play count** just below) — the title links to the track page, so a wrong BPM can be fixed mid-run — the big **target BPM** readout with the **tempo-lock toggle** beside it, then a line showing exactly what you're hearing — `NATIVE 78 · 0.99× ×2 → 155 BPM` (native BPM, stretch factor, octave multiplier, resulting cadence) with a dot pulsing on your step. Below that, a **waveform** with elapsed/remaining time, big **play / prev / next** buttons and a **lyrics** drawer. The global player bar stays hidden on this page — the run player *is* the transport, and connection trouble surfaces right on the page: a **Buffering · N%** indicator when a stream stalls and a clear **Offline** state when the connection drops, shown as a note floating just above the waveform (one at a time, together with queue notices like a stale target or a source change), so a slow link never looks like an app fault and a note can never push the controls off a phone screen. To fight the stalls, an **adaptive rebuffer hold** waits for a growing amount of buffered-ahead before resuming after an underrun (more on each repeated stall), turning constant stutter into a few clean pauses; and the player **fully downloads the next few tracks** ahead of the playhead so they play from the device with no track-boundary stalls — see [Offline preloading](#offline-preloading).

1. **Pick a target cadence** — a three-way switcher: **Presets** (four one-tap presets with a name and a BPM each; define them in Settings → Run Mode, defaults Warmup 120 / Easy 155 / Steady 165 / Tempo 175), **± Steps** (big −5/−1/+1/+5 buttons), or **Queue**, which swaps the cover and pickers for the run queue itself — jump to any track, **star the keepers** or **dislike ones you never want to hear again** as you run, and read each row's `native · octave · stretch → result` math. A queue restored after a reload shows here too. The queue header's **≈ Similar** button lists tracks in the style of the playing artist (Deezer artist radio): in-library matches whose folded BPM fits the target get a **Queue** button (ones that can't stretch onto the cadence show **off cadence** instead) — extend a run with more of what's working without leaving the page.
2. **Start run** — builds a queue of every track that can reach the target within your **max stretch** limit (default ±15%; one setting, in Settings → Run Mode). Anything inside the limit is eligible, and the queue is drawn from them **weighted by your ratings**. With **octave matching** on (default), half- and double-time tracks count too: at a 150 cadence a 75 BPM song plays untouched and you step on every beat. Higher-rated tracks turn up more often and 1★ ones rarely; **your disliked tracks are never picked at all** (toggle the dislike on a queue row, the track page, or the library — reversible any time). Rate tracks straight from the queue. When the **last queued track starts playing, a fresh batch for the same target is fetched and appended automatically**, favoring tracks not already in the queue — the music never runs out mid-run (with repeat on, the queue loops instead).
3. **BPM lock** — the lock button beside the target stretches every queued track onto the exact target using the browser's pitch-preserving time-stretcher (`playbackRate`). Only the post-fold remainder is stretched, and never past the **max stretch** limit the queue was built under, so tracks keep sounding natural. Changing the target mid-run re-stretches the current track instantly — and so does **saving a corrected BPM** on the track page; the lock follows the fixed value without a rebuild. On other pages, the player bar shows a lock icon with the target BPM, pulsing on your step.

Unlock to keep the BPM-matched queue but hear every track at native speed.

**Playing something else ends the run.** Hitting **Play** or **Shuffle** anywhere — an album, an artist, a playlist, the library — replaces the run queue, so it also releases the tempo lock and stops the mid-run auto-refill. Without that, the new queue would be stretched onto your cadence and quietly padded with tracks from the *previous* run's source. **Adding** to the queue doesn't end anything (**+ Add to queue**, **Play next**, **≈ Similar**), and neither does a 30-second preview — a run keeps its lock and keeps refilling. To run *to* a playlist, pick it as the Run source instead: that path is cadence-aware, a raw Play-all isn't.

**One knob decides what you hear.** **Max stretch** is how far a track may be pulled from its native speed to land on your cadence, and it does both jobs: tracks that can't get there are never queued, and playback is clamped to the same bound. Raise it for a fuller queue on a small library, lower it to keep everything close to native — browser time-stretching starts to sound artificial past about ±15%. If a queue drifts out of spec afterwards (you moved the target without rebuilding, or lowered the limit mid-run), the affected rows carry a ⚠ showing the cadence they actually top out at.

On the desktop admin view, the track-info column lists the playing track's facts — album, native BPM, detector + confidence, length, and **file audio quality** (format with bit depth / sample rate for lossless files, or bitrate for lossy ones). It also carries a **Cover / Tap** toggle: choose **Tap** and a **tap-tempo pad** swaps into the cover art's place — tap along (or press **Space**) at a track's true speed to set and lock its real BPM without leaving the run, then choose **Cover** for the artwork again. The pad takes the cover's slot (rather than stacking below) so the cockpit never shifts, and it's disabled while the tempo lock is stretching playback — release the lock to tap a track's real BPM. (Player mode has no tap-tempo; mobile keeps its own **Tap** tab.)

### Listen (`/listen`)

Run and Listen share one page: a **Run | Listen** switch beside the title (a full-width row on a phone) flips between them. Run → Listen releases the tempo lock and keeps your queue playing at normal speed; Listen → Run, with a queue playing, asks whether to **build a queue for a pace** (the song playing carries on, the rest is replaced with tracks that fit) or **keep this queue and stretch it** (it tells you how many tracks can reach the pace); it remembers your last answer. Both addresses still work as direct links. Radio carries across the switch: after a run it keeps topping up from the run's playlist or library. Player logins keep their own Run and Listen tabs instead of the switch.

The regular music player, for everything that isn't a tempo run. It's a full-screen now-playing view over the same playback engine as everywhere else: big **cover art** (with the ambient glow), **title / artist** (linked to their pages on the admin view), the track's **BPM** pulsing on the beat, a **seekable waveform** with elapsed/remaining time, big **play / prev / next** buttons flanked by **star** and **dislike**, and a row with **shuffle / repeat / radio / lyrics** (+ volume on desktop). The global player bar hides here (this page *is* the transport), and connection trouble (offline / buffering) surfaces right above the waveform, just like on Run. On desktop the page uses the same **two-column layout** as Run's cockpit: the player owns the left column — the cover grows with the window height — and the **queue** (the same drag-to-reorder list as the player bar's drawer) lives in a full-height panel beside it, ending level with the transport, with the source picker on board so switching sources never covers the artwork. On phones the page fits **one screen without scrolling**, like Run: the cover flexes to the leftover height, the transport pins low, and a **bottom Playing / Queue switcher** swaps the cover for the queue (where the source picker lives mid-playback).

- **Play the whole library or a playlist** — pick a source and hit **Play** (shelf/playlist order) or **Shuffle**. **Whole library** is offered to full-access sessions (admin + the shared Guest login) and plays everything in artist → album → track order. Unlike a run queue, **no BPM is required**: un-analyzed tracks play too, at native speed, exactly as filed. Admins can equally start playback from any album, artist, playlist or library page and use Listen purely as the now-playing screen.
- **Radio** — keeps the queue going as it nears its end, the non-cadence sibling of Run's auto-refill. With radio on, pick what it refills from:
  - **Source**: more of the source you started (recent tracks avoided, recycling once a small pool is exhausted, weighted by your ratings, your disliked tracks never picked). **Shuffle** on a playlist or the whole library is rating-weighted too (favourites tend to come earlier, everything still plays); an album or artist shuffle stays a plain shuffle, minus your dislikes.
  - **Similar**: tracks like the one playing, from your library: the same artist first, then a similar tempo. It needs no source, so it keeps any queue going (an album, a search result, one track). Each batch starts from the queue's last track, so the music drifts gradually instead of looping one artist. It's offline and never picks disliked tracks.
- **Offline note** — when tracks are saved for offline use, the queue shows a quiet "10 tracks saved offline · 82 MB" line (the per-pace downloads themselves stay on Run).
- **Run-aware** — if a tempo lock is active, a chip warns that tracks are playing stretched and links back to Run; starting playback from Listen ends the run cleanly (lock released, run refill stopped), exactly like pressing Play anywhere else.
- **On the kiosk** — for player logins the page appears per the admin's **Music player (Listen)** setting (see [Player mode](#web-ui) above); a named player user sees only its own playlists, with an **All my music** pooled source once it has two or more. The endpoint behind the page (`GET /api/listen/queue`) is in the default-deny player allowlist *and* re-checks the setting per request, so "off" really is off.

### Offline preloading

Built for places where the network dies mid-run — a trail with dead zones, a basement gym, a phone that drops Wi-Fi at the door. The player's `<audio>` element always streams the same `/audio` URL; a service worker serves those URLs from a **per-device audio cache** whenever the track was preloaded, and falls through to the network otherwise. Playback is byte-for-byte identical either way — being cached just means the network is no longer needed for that track.

Two things fill the cache:

- **Automatic look-ahead** — while a queue is playing (Run *or* Listen), the next few tracks (default 5, **Settings → Playback → Preload ahead**, `0` = off) download in full at low priority. Short outages and track boundaries stop mattering: whatever is in the window keeps playing.
- **Prepare offline** (Run page) — a row of per-preset chips under the BPM presets (on phones they show before playback starts, keeping the one-screen mid-run layout intact; desktop shows them always). Tapping one builds a queue for that preset's cadence and source, shows the download size (e.g. `Steady · 82 MB?`), and a second tap downloads it (default 10 tracks, **Settings → Run Mode → Prepare offline size**). Because queue builds are randomized, the exact queue is **pinned** with the download — if you hit **Start run** at that preset's BPM while the server is unreachable, the pinned queue starts and plays entirely from the cache. A ✓ on the chip means every pinned track is cached; tap again anytime for a fresh queue.

Housekeeping is automatic: the cache is capped (default 500 MB, **Settings → Playback → Offline cache cap**) and the tracks untouched longest are evicted first; **Settings → Playback → This device's cache** shows the current usage with a **Clear** button. Notes: preloading needs **HTTPS** (or `localhost`) — on plain-HTTP origins the Cache API doesn't exist and the player streams exactly as before; the cache is **per device** (prepare on the phone you run with); and signing in is still needed to *open* the app — preloading keeps music playing through dead zones, it doesn't make the whole app offline.

### Navigation & scan controls

On desktop the UI uses a **sidebar** grouped by intent — **Play** (Home, Listen — Run is the **Run | Listen** switch on that page), **Library** (Library, Playlists, Cadences), **Maintain** (BPM Review, Duplicates, Stats), and **System** (Settings, About). A member account sees Play, Library and About. A button at the bottom **collapses it to an icon-only rail** (remembered across visits); the player bar always starts past the sidebar so nothing is covered. Small screens get a top bar with a hamburger menu carrying the same sections.

**Home** is where the browser opens (or the last page you had open). When a run or listening queue is waiting it leads with a **Resume** card — what's playing, the preset and your place in the queue ("Easy 155 · track 14 of 38"), with Resume/Pause and a link to Run or Listen. Below it is a card per run preset with how many tracks are ready at that cadence — tap one to open **Run** already set to it — and your **Recent runs** (when, how long, average cadence, target and source; **All runs** opens the full journal on Stats), plus a **Needs attention** list (tracks waiting for a BPM check, files with decode problems, a scan in progress) that disappears when there's nothing to do. On a brand-new library it offers to scan instead. The installed app still reopens on **Run**.

The first time the admin UI opens on a **new version** it shows a one-time **What's new** popup with that release's notes; the **About** page shows the running version with a **What's new** link that opens the full in-app changelog anytime. It's per-device, never shown to the player kiosk, and never pops over an actively-playing run.

The sidebar footer shows the current scan state at all times and lets you control the scanner without touching the container:

- **Stopped** (red dot) — no scan running; **▶ Start Scan** button triggers a pass using the configured mode
- **Analysing** (pulsing green dot) — scan in progress; **⏸ Pause** and **■ Stop** buttons are shown
- **Stopping…** (pulsing red dot) — stop requested; the current track is finishing before the scan exits
- **Paused** (yellow dot) — scan is suspended; **▶ Resume** resumes from where it left off
- **Analysing a new file** (pulsing dot, no buttons) — in watch mode, files that arrive in the music folder are analysed without a scan: the card shows the batch count, a thin bar and the file being analysed. It's read-only, so there's nothing to pause or stop; the card returns to **Stopped** when the batch is done

Pausing and stopping both take effect between tracks, not mid-file, so the current track always completes cleanly.

**Background activity.** Under the scan card, a quiet list shows whatever else is running and disappears when nothing is: **Measuring loudness**, **Building waveforms**, **Fetching lyrics** and **Looking up ISRCs** (the bulk fills in Settings, with a count and a thin bar once they know their total), **Syncing with Navidrome** (a manual or scheduled sync of playlists, stars, ratings and play counts), and the one-off jobs you start yourself: **Re-analysing** a track, **Re-reading file tags**, **Refreshing file hashes** and **Measuring loudness** of a single track. On a small screen the top-bar dot pulses while any of it runs, and the menu lists it. Admin only; the player kiosk doesn't see it.

### Settings (`/settings`)

The page is split into tabs: **General**, **People & security**, **Library & scanning**, **Playback & Run**, **Integrations** (Notifications, Navidrome, ListenBrainz, Music Grabber, API keys, MCP & tools API, Subsonic API) and **Maintenance**, with the open tab's sections listed under it (a scrolling tab strip on phones). A link to a section (for example `/settings#sec-run`) opens the tab that holds it.

All settings can be changed at runtime — no container restart required. Changes are saved to `/data/settings.json` and survive restarts. Configurable from the UI:

- **Library** — the tag-index toggle and the public URL (used for the `Secure` cookie flag and ntfy links)
- **Password** — change the web UI login password
- **Notifications** — ntfy server URL, topic, batch size, interval, and whether to include review counts
- **Scan behavior** — worker count, detector toggles (deeprhythm, essentia), tag writing, preserve-mtime, BPM range, review confidence threshold
- **Operating mode** — controls both container startup behaviour and what **▶ Start Scan** does: `watch`/`scan_unscanned` scan new/changed files; `watch_all`/`scan_all` re-analyze everything; `scan_review` re-runs flagged and error tracks; `report` writes a CSV with no analysis
- **Navidrome integration** — URL, username, and password for auto-rescan (with a **Test** button), plus the **two-way star sync** and **two-way rating sync** toggles with their **Sync stars now** / **Sync ratings now** actions
- **Playback** — seconds of audio to buffer before the detail-page player starts
- **Ratings & picking** (admin) — whether ratings weight the picks, the six relative weights (1★ … 5★ and unrated), and the **new songs** setting (Never · Less · Neutral · More · Much more, or a custom multiplier), with a live preview of the share of picks each rating level would get from your library. Weights are global; ratings are per account. The Run stretch limit and dislikes stay hard rules
- **Run Mode** — the four named BPM presets (name + value each), octave matching, queue size, and **max stretch %** — the single limit that decides which tracks a run queues and how far they're stretched
- **Player access** — the shared Guest password, named player users and their playlist scopes, session length, and the **Music player (Listen)** mode that decides whether player logins get the regular Listen player next to (or instead of) Run
- **Artwork** — opt-in online fetching of artist images (Deezer public API, rate-limited, cached on disk), and an optional **save into the library** mode that files fetched/picked artist images as `artist.jpg` in the artist's folder (Navidrome-visible; only folders exclusive to the artist)
- **Lyrics** — embed-vs-sidecar storage, and a **Fetch missing lyrics** bulk job that fills the whole library from LRCLIB (tracks already carrying lyrics are indexed, not re-fetched; a checkbox retries previous not-founds)
- **ISRC** — **Fill missing ISRCs** across the library (auto-writes confident duration-matched results; tracks with several possible ISRCs stay listed until you choose, and ones nobody has are remembered and skipped)
- **Scheduled jobs** — run the lyrics and ISRC fills every day, week or month, with each one's last and next run ([details](#scheduled-jobs))
- **Trash** — current count + size of deleted files (duplicates, or a track deleted from its page by an admin), moved to trash, with a **Purge** button to delete them permanently
- **Deleted tracks** — permanently purge the database records for tracks whose files are gone from the library (removed from disk, or moved to the trash during duplicate resolution). Clears stale entries only — no files on disk are touched. **Unrecoverable**, so it asks for confirmation first
- **Version** — shows the current version with a **Check for latest** button that queries GitHub releases
- **Restart** — restarts the application process in-place (re-reads env vars and `settings.json`); any active scan is stopped first; the page reconnects automatically

### Stats (`/stats`)

Summary statistics and charts for your library:

- Total / analyzed / needs review / errors / locked / reviewed / unscanned track counts
- Mean, median, min, and max BPM across analyzed tracks
- **BPM histogram** — bar chart showing track distribution across 5-BPM buckets; the peak bucket is highlighted and a vertical median line is shown
- **Detector breakdown** — share of tracks analyzed by each detector combination
- **Most played** _(once tracks have plays)_ — top artists and top tracks by play count (15 at a time, **Show more** pages through the rest), plus total plays and the library track total; every entry links to its **artist / album / track** page, where the *related suggestions* (similar artists and tracks) live. Play counts are tallied locally by the built-in player, so this works even without Navidrome
- **Run mode** _(after your first run)_ — cumulative tempo-run totals: tracks played, total time on feet (with native audio duration covered), the share of time tempo-shifted vs at native speed, average cadence, and a time-per-cadence breakdown — now with an **account filter** (All / Admin / Guest / each named player user; runs recorded before this version have no account and show under All, with a visible *(unattributed)* bucket where material)
- **Run journal** _(after your first run on this version)_ — recent tempo runs, 15 at a time with Show more: date, account, duration, source (library or playlist), tracks played, average cadence, and % of time tempo-shifted; live runs are marked while they're still open

### Pages

- **Playlists** (`/playlists`) — pick Navidrome playlists, or create a **Local** playlist by name and fill it from the **"Add to playlist"** buttons on track pages and Library rows. Navidrome playlists sync on demand (or on the background schedule), with per-playlist ✓ have / ✗ missing counts; older Spotify playlists stay listed as static ones. Each playlist detail lists tracks by status, plays the playlist (**▶ Play** / **⇄ Shuffle** / **+ Add to queue**, over the tracks you own — and over the status tab you're on), exports an `.m3u`, and — for Local playlists — lets you remove individual tracks. The Playlists page also carries **Compare** (diff two playlists) and **Merge** actions, and every playlist detail page a **Split…** action and the stats strip — see the playlist features under [The library companion](#the-library-companion).

The player bar shows the current track's **BPM with a beat-pulsing dot** — the dot flashes once per beat while playing (and sits still when paused), so you can eyeball whether the detected tempo actually matches the music without leaving whatever page you're on. When a run's **tempo lock** is active, the readout switches to the locked target cadence with a lock icon, and tapping it opens the Run page.

A **lyrics drawer** on the player bar (mic icon) shows the current track's lyrics: synced (LRC) lyrics **follow the music** — the active line is highlighted and kept centered, clicking a line seeks to it, and scrolling by hand pauses the auto-follow for a few seconds; plain lyrics are stepped manually (click a line or use ▲/▼). An **S / M / L / XL** text-size stepper (remembered per browser) sets the line size — the XL step is large enough to read at arm's length mid-run — and the drawer can be **maximized or drag-resized** like the queue. Tracks without lyrics get a **Fetch from LRCLIB** button right in the drawer.

A **persistent player bar** at the bottom keeps a track playing as you move between pages (play / **add-to-queue** / **play-next** buttons appear on every library row). **Play all** / **Shuffle** queue the current filtered view (labelled with each track's tag title, not its filename); the bar has prev/next, shuffle, repeat (off/all/one) and volume controls (with **loudness levelling** applied on top, so a hot master doesn't jump out — the slider stays yours), and a **queue viewer** drawer showing **cover art and BPM per row** with **drag-to-reorder** (↑/↓ still work), a one-click **Clear**, an **S / M / L / XL** text-size stepper, and — like the lyrics drawer — a **maximize** button and a **drag handle** to resize it (size remembered per browser; a full-width bottom sheet on phones). The queue **persists across reloads** — restored at the same track and position, resuming playback where the browser allows it — and **follows your account across devices**: the whole player state (queue, position in the track, shuffle/repeat, tempo lock, run/listen source, radio) is snapshotted server-side per account, so signing in on another device shows the same queue, paused where you left off — one tap resumes. Last writer wins (no merging); a device that's actively playing keeps its own state and overwrites the server instead of adopting, sign-out clears only that device (never the account's copy), and volume stays per-device. Admin sessions share one snapshot, each named player user gets their own, and the shared Guest login stays per-browser. **Keyboard shortcuts** work anywhere (`k` play/pause, `q` queue drawer, `l` lyrics, `←/→` prev/next, `+/-` volume, `m` mute). Playing a track from a detail or compare view **previews** it and resumes the queue afterwards; the title links to the track detail, and the artist links to a per-**artist page** (with album links → per-**album pages**). The track detail page also has a **Metadata editor** (edit tags + cover, optionally rename to the path template). A **light/dark toggle** lives in the navbar, and **Settings → Appearance** lets you recolor the whole interface — pick from a row of accent swatches or dial in any hue with the slider, and everything (logo, buttons, focus rings, progress bars, and the login screen's glow + animated bars) recolors instantly. Your accent is **saved to your account**, so it follows you across browsers and devices (the shared Guest login stays per-browser). Settings also has connection-test buttons for ntfy / Navidrome / Deezer.

#### Library (`/tracks`, `/artists`, `/albums`)
A **Tracks | Artists | Albums** switcher at the top of the Library picks the view. **Tracks** is a paginated table of every analyzed track, sorted by most-recently analyzed. Columns show title (with artist · album), BPM, confidence bar, plays, rating, and a status badge that only appears for tracks that need a look (review, error, locked, decode problems) — a track that is simply fine says nothing. Queue, play-next and add-to-playlist buttons appear when you hover a row (always on touch screens). The detector that produced a BPM is on the track page. A per-page dropdown lets you show 10, 50, or 100 rows (default 50). Four filters sit on the toolbar — **All**, **Starred**, **Unrated**, **Review** (needs human check) — and **More filters** holds the rest: star thresholds and **Disliked**, then the library-health checks **Locked**, **Problems** (see below), **No ISRC**, **No playlist** (not in any playlist), **No owner** (in no account's library, with a box to add them all to one account) and **Deleted**; live counts update automatically during a scan. When one of the hidden filters is active, the button names it.

Above the table, the **Tempo** strip is the BPM filter with a face: a histogram of your whole library with the current window lit. Click a bar to centre the window on that tempo, tap a run preset (Easy, Steady, …) to jump to its cadence, or type an exact BPM and allowance; **Any** clears it. The readout says how many tracks fit.

**Artists** is a list built around tempo: each artist shows a small **tempo mix** (where their tracks sit between 70 and 190 BPM) with the current tempo window lit, and **how many of their tracks fit it** ("12 of 61"). The same **Tempo** strip sits on top and carries over from the Tracks tab, so picking Easy 155 once shows both the tracks and the artists for that pace; by default only artists with something at that tempo are listed, best fit first (**All artists** shows everyone). With no tempo set it's an A–Z index with each artist's average BPM, plus a letter rail down the side for long libraries. **Albums** works the same way as a cover grid: the Tempo strip on top, a badge on each cover saying **how many of its tracks fit** ("3 of 14 fit", or "1 half-time" when the only matches are slow or fast songs reached by the half / double time switch), a bar for the share that fits, and the same fit filter and sort menu. With no tempo set the badge shows the album's average BPM. Both link into the per-artist and per-album pages. A multi-artist credit (e.g. `Argy, SOLANCE`) is split so **every credited artist** — including a feature on someone else's track — gets their own page listing it, not just the primary one.

Every browse page (Tracks, an Artist, an Album) carries the same **▶ Play** / **⇄ Shuffle** / **+ Add to queue** trio — Play and Shuffle replace the current queue, Add to queue appends without disturbing what's already playing. Each row's own add-to-queue button reflects the track's real queue membership — a checkmark once it's queued, click again to remove it — instead of looking the same whether or not the click landed.

**Artwork** — embedded cover art shows as thumbnails on library rows and browse cards, an artist image and per-album covers on the artist page, and a cover header on the album and track detail pages. A **show/hide artwork** toggle next to the search box (remembered per browser) turns all of it off for slow libraries; covers are served with long-lived cache headers.

#### Related & previews
Every **artist, album and track page** has a collapsible **Related · powered by Deezer** panel — similar artists and similar tracks, looked up live only when you expand it (nothing hits Deezer from merely opening a page). In-library artists link to their library page and show how many tracks you own; the rest can be explored. Clicking any related artist opens an **artist popup**: a short description (best-effort via MusicBrainz → Wikidata → Wikipedia), the artist's top tracks, and the full discography split into **albums** and **singles/EPs** — expand any release for its tracklist. Related and catalog track rows carry a ▶ **30-second preview** (a Deezer clip) that plays through the normal player: starting one while music is playing ducks the queue and auto-resumes when the clip ends. The Related panel and previews are read-only. All catalog data comes from Deezer's keyless public API (no account or key).

**Artist images** resolve in privacy-preserving order: a **custom image you picked** (stored under `/data/artist_images/`) → an `artist.jpg` / `artist.png` next to the artist's files (the same convention Navidrome uses) → a disk cache under `/data/artist_images/` → an online Deezer lookup (**opt-in** via `FETCH_ARTIST_IMAGES` or Settings → Artwork; each artist is fetched at most once, and lookups are rate-limited app-wide to stay under Deezer's public quota). Anything unresolved falls back to the artist's album art. With `ARTIST_IMAGES_TO_LIBRARY` on, fetched and hand-picked artist images are additionally written as `artist.jpg` into the artist's own folder (only when that folder exclusively holds the artist's tracks), so Navidrome picks them up and the app never needs to fetch that artist again.

**Image editing** — an **Image** button on the artist page and a **Cover** button on the album page open a picker that searches **Deezer** for candidates, and also accepts a pasted image URL or an uploaded file. The album picker embeds the chosen cover into **every track of the album** in one go; the artist picker sets the custom artist image (with a **Remove custom image** action to fall back to the automatic resolution). Track covers are edited the same way from the track detail page. Every embed refreshes the stored file hash, so the watcher never re-analyzes an edited file.

- **Live search** — the search box filters tracks as you type (300 ms debounce); no Enter required
- **BPM ± filter** — the **Tempo** strip above the table: click the library histogram, pick a run preset, or enter a target BPM and an allowance (e.g. `120 ± 5`) to narrow the list to a specific tempo range; a **half / double time** switch also matches half- and double-time tracks (a 170 SPM running cadence surfaces 85 BPM songs), and those bars are drawn softer in the histogram
- **Error tooltips** — hovering an `error` badge shows the full error message
- **Back-navigation state** — navigating into a track detail and pressing Back returns to the exact same filter, page, and search query

#### BPM Review (`/review`)
Filtered view showing only tracks that meet one or more of these criteria:
- `needs_review = 1` — the primary detectors disagreed beyond the threshold
- Librosa confidence below `REVIEW_CONFIDENCE_THRESHOLD`
- Only the fallback detector (`librosa`) was used
- BPM is outside `[BPM_MIN, BPM_MAX]` after normalization
- `status = 'error'`

The raw `bpm_dr` (deeprhythm), `bpm_es` (essentia), and `bpm_lb` (librosa) values are shown so you can see exactly what each detector returned.

#### Duplicates (`/duplicates`)
Lists likely copies of the same recording — grouped by normalized artist + title or a shared ISRC. **Compare** opens each group side-by-side (stacked cards on mobile) with metadata, BPM and waveforms; differing fields are highlighted and the best copy gets a *suggested keep* hint. A **Folder / Size / Bitrate / Role / Same audio** block shows where each file lives and, when fingerprints exist, how alike the audio is. **Keep** makes the file the song and trashes the other copies in one click (their plays and ratings move to it), **Not a duplicate** dismisses the group, and resolving a group jumps straight to the next one. Trashed copies stay recoverable (Duplicates → Trash → **Restore**) until purged from Settings.

#### Track Detail (`/track`)
Full detail page for a single track with:

- **Audio player** — streams the file directly from the container; real waveform visualization with click/drag scrubbing. Waveform peaks are computed during BPM analysis (while the audio is already in the OS page cache) and stored in the database, so the track detail page loads them instantly. Tracks processed before this version have their waveform computed on the first visit and back-filled into the DB automatically.
- **BPM metadata** — current final BPM, raw deeprhythm, essentia, and librosa results, confidence score, detector used, and status badges
- **Prev / Next navigation** — when arriving from the review queue, a navigation bar at the top shows your position (e.g. `3 / 47`) and lets you step through the queue without returning to the list. Saving or skipping a track and clicking Next moves you to the next flagged track in order.
- **Tap-tempo** — tap the large TAP button (or press **Space**) to the beat while the track is playing. The app keeps the last 8 intervals and shows a live BPM estimate that updates on every tap. Press **Apply** to copy the tap BPM into the edit field, then **Save & Lock** to write it to the file tag and lock the DB record.
- **Re-analyze** — re-runs BPM detection for this track immediately without starting a full library scan; available any time no other scan is running
- **Save & Lock** — manually enter any BPM value, click Save & Lock to write the tag and prevent future scans from overwriting it
- **Unlock** — removes the lock so the track is re-analyzed on the next scan
- **Find metadata** — fills the whole metadata form from **Deezer**: resolved directly **by ISRC** when the field is set, otherwise by artist + title (falling back to the filename). Candidates show cover, album, year, track #, duration Δ against the file, and ISRC; clicking one opens a **detail view** with a large cover and a field-by-field comparison highlighting what would change (with the current value shown alongside). **Use** fills the fields for review before saving. **Find ISRC** still does the ISRC-only lookup (Deezer / MusicBrainz).
- **Lyrics** — shows the track's lyrics (embedded tag or `.lrc` sidecar) with a synced/plain indicator; **Fetch from LRCLIB** looks them up by artist + title + album + duration (synced preferred), **Edit / Add manually** opens a text editor (paste LRC lines for synced lyrics), and **Remove** clears the tag and sidecar
- **Edit cover** — under the header artwork; opens the same Deezer image picker used on the artist and album pages

#### Health Check (`/healthz`)
A lightweight JSON endpoint with no authentication required, suitable for Docker or Kubernetes probes:

```json
{"status": "ok", "total": 3124, "done": 3118, "errors": 4, "needs_review": 12, "locked": 8}
```

To wire it up as a Docker health check, uncomment the `healthcheck` block in `docker-compose.yml`.

### Tap-Tempo Workflow

1. Open a track from the review queue
2. Press play on the audio player
3. Tap **TAP** (or hold **Space**) to the beat — the live BPM appears after the second tap
4. When the reading stabilizes, click **Apply →** to copy it to the input field
5. Click **Save & Lock** — the tag is written immediately and the track is locked

The tap timer resets automatically after 3 seconds of silence so you can restart a count without clicking Reset.

---

## BPM Detection Pipeline

Every file goes through this pipeline:

```
deeprhythm (CNN) ────────────────────────────┐
                                              ├─► reconcile ─► normalize ─► final BPM
essentia RhythmExtractor2013 ────────────────┤
                                              │
librosa multi-segment (confidence/tiebreaker)─┘
```

1. **deeprhythm** — a CNN trained on HCQM (Harmonic Constant-Q Modulation) features. Loads its pre-trained weights on first use per worker thread; fast at inference time.
2. **essentia** — calls `RhythmExtractor2013(method="multifeature")` at 44 100 Hz. A DSP multifeature beat tracker from the MTG Barcelona research group; gives an independent second opinion with no shared assumptions with deeprhythm.
3. **librosa** — always runs regardless of the above. In multi-segment mode N evenly-spaced windows are analyzed and the median BPM and a beat-consistency confidence score are returned. Used as confidence metric and as tiebreaker when the primary detectors disagree.
4. **Reconciliation** — the three values are compared:
   - deeprhythm and essentia agree (within `REVIEW_DISAGREE_THRESHOLD`) → average of the two, no review flag
   - Ratio ≈ 2.0 between any pair → octave correction picks the value inside `[BPM_MIN, BPM_MAX]`
   - Primary detectors disagree → librosa acts as tiebreaker; the winner is chosen but the track is flagged `needs_review`
   - One primary detector failed → remaining one is reconciled against librosa using the same rules
   - Both primary detectors failed → librosa result used alone, track flagged `needs_review`
5. **Normalization** — the chosen BPM is halved/doubled until it lands inside `[BPM_MIN, BPM_MAX]`

### Detector strings stored in the database

| `detector` value | Meaning |
|---|---|
| `deeprhythm+essentia` | Both primary detectors succeeded and agreed (or octave-corrected) |
| `deeprhythm+librosa` | essentia failed; deeprhythm reconciled against librosa |
| `essentia+librosa` | deeprhythm failed; essentia reconciled against librosa |
| `librosa` | Both primary detectors failed; librosa fallback only |

---

## Library Evaluation

Six Python BPM detection libraries were considered before choosing this stack. The goal was maximum accuracy for a diverse music library with clean Docker deployment and active maintenance.

| Library | Algorithm | ~Accuracy | Last release | pip install | Verdict |
|---|---|---|---|---|---|
| **deeprhythm** | CNN (HCQM features) | Excellent | Dec 2024 | Clean | ✅ Primary detector |
| **essentia** | DSP multifeature | ~70 % | Sep 2024 | Clean wheels | ✅ Second primary detector |
| **librosa** | DSP (onset strength) | ~71 % | Mar 2025 | Clean | ✅ Confidence + tiebreaker |
| **madmom** | RNN beat tracking | ~71 % | Nov 2017 | Needs C compiler | ❌ Stale, build fragile |
| **TempoCNN** | CNN | Very good | Oct 2024 | Pulls TensorFlow (~500 MB) | ❌ Too heavy |
| **aubio** | Causal beat tracking | OK | Feb 2019 | Needs system libaubio | ❌ Dead project, 2× BPM errors |

### Why deeprhythm

- Fast CNN inference using HCQM features — designed specifically for tempo estimation in modern music
- Lightweight: PyTorch only, ~5 MB weight file downloaded once on first run
- `DeepRhythmPredictor.predict(filename)` is a single-line call
- No system-level dependencies beyond PyTorch

### Why essentia

- Produced by the Music Technology Group (MTG) at Universitat Pompeu Fabra — one of the leading MIR research labs; `RhythmExtractor2013(method="multifeature")` is a well-validated algorithm with a long publication record
- Completely independent algorithmic approach from deeprhythm (no shared CNN, no shared feature extraction) — when both agree, confidence is genuinely high
- Returns confidence-per-beat, making it a natural complement to librosa's beat-consistency score
- Active maintenance (September 2024 beta release), pre-built manylinux wheels on PyPI — `pip install essentia` works cleanly inside Docker on Linux x86_64
- Requires 44 100 Hz audio — handled automatically via `EasyLoader`

### Why librosa (kept as third detector)

- Already present in the stack for multi-segment confidence scoring
- Pure Python after install — always available even if the other two fail
- Its multi-segment median approach is resilient to quiet intros/outros
- Serves as an independent tiebreaker when deeprhythm and essentia disagree

### Why madmom was rejected

madmom has excellent academic benchmarks (RNN beat tracking, consistently top-ranked in MIREX evaluations) but has not had a release since November 2017. It requires Cython and a C++ compiler at install time, making Docker builds fragile. Its license (CC BY-NC-SA for the pre-trained models) also restricts commercial use.

### Why TempoCNN was rejected

TempoCNN is a modern CNN alternative with a clean pip install, but it pulls in TensorFlow as a dependency (~500 MB image size increase). That overhead is unjustified when deeprhythm already provides the CNN perspective with only PyTorch.

### Why aubio was rejected

aubio has not been released since February 2019, requires `libaubio` system packages, and is known to return BPM values that are double or half the true tempo without reliable correction.

---

## Supported Formats & Tag Fields

| Extension | Tag written |
|---|---|
| `.mp3` | ID3 `TBPM` frame |
| `.flac` | Vorbis comment `BPM` |
| `.ogg`, `.opus` | Vorbis comment `BPM` |
| `.m4a`, `.aac` | MP4 atom `tmpo` (integer) |
| `.wav`, `.wv`, others | Generic mutagen `BPM` tag |

---

## SQLite Database

Default path: `/data/bpm_tagger.db`. Mount the `/data` volume to persist it across container restarts.

### Schema

| Column | Type | Description |
|---|---|---|
| `file_path` | TEXT | Absolute path to the audio file (unique key) |
| `file_hash` | TEXT | `size:mtime` fingerprint — used to detect file changes without hashing content |
| `bpm` | REAL | Final reconciled and normalized BPM (1 decimal place) |
| `bpm_dr` | REAL | Raw deeprhythm result before reconciliation (`NULL` if deeprhythm failed) |
| `bpm_es` | REAL | Raw essentia result before reconciliation (`NULL` if essentia failed or disabled) |
| `bpm_lb` | REAL | Raw librosa result before reconciliation |
| `bpm_confidence` | REAL | librosa beat-interval consistency score (0–1) |
| `detector` | TEXT | `deeprhythm+essentia`, `deeprhythm+librosa`, `essentia+librosa`, or `librosa` |
| `analyzed_at` | TEXT | ISO-8601 UTC timestamp of last analysis |
| `status` | TEXT | `done`, `error`, or `pending` |
| `needs_review` | INTEGER | `1` if flagged for manual review, `0` otherwise |
| `locked` | INTEGER | `1` if manually locked (never re-analyzed), `0` otherwise |
| `reviewed` | INTEGER | `1` if a flagged track was approved or locked via the UI (excluded from review queue), `0` otherwise |
| `error_message` | TEXT | Exception detail when `status = 'error'` |
| `lyrics_status` | TEXT | `embedded` (found/saved on the file), `fetched` (written from LRCLIB), `not_found`, `instrumental`, or `NULL` (never checked) |
| `lyrics_synced` | INTEGER | `1` when the stored lyrics are synced (LRC timestamps), `0` otherwise |
| `lyrics_checked_at` | TEXT | When `lyrics_status` was last set (ISO-8601 UTC) |

### Useful Queries

```sql
-- All tracks that need review
SELECT file_path, bpm, bpm_dr, bpm_es, bpm_lb, bpm_confidence, detector
FROM tracks WHERE needs_review = 1 AND status = 'done';

-- Tracks where only the fallback detector worked (both primary detectors failed)
SELECT file_path, bpm, bpm_confidence FROM tracks WHERE detector = 'librosa';

-- Tracks where the two primary detectors disagreed (tiebreaker was used)
SELECT file_path, bpm, bpm_dr, bpm_es, bpm_lb
FROM tracks WHERE needs_review = 1 AND detector = 'deeprhythm+essentia';

-- Tracks with errors
SELECT file_path, error_message FROM tracks WHERE status = 'error';

-- Locked tracks
SELECT file_path, bpm FROM tracks WHERE locked = 1;

-- Summary statistics
SELECT
  COUNT(*) AS total,
  COUNT(CASE WHEN status='done'   THEN 1 END) AS done,
  COUNT(CASE WHEN status='error'  THEN 1 END) AS errors,
  COUNT(CASE WHEN needs_review=1  THEN 1 END) AS needs_review,
  COUNT(CASE WHEN locked=1        THEN 1 END) AS locked,
  ROUND(AVG(bpm), 1) AS avg_bpm
FROM tracks;
```

---

## ntfy Notifications

Notifications are batched to avoid flooding your channel:

- A batch message fires when `NTFY_BATCH_SIZE` tracks accumulate **or** `NTFY_MIN_INTERVAL` seconds have elapsed since the last send — whichever comes first
- At the end of every scan a single summary is sent: *"Scan complete — 142 tagged, 5 need review, 0 errors (312 total in DB)"*
- In watch mode the buffer flushes every 60 seconds
- `MODE=report` sends a dedicated `⚠️ warning`-priority message listing the suspicious tracks
- Leave `NTFY_URL` or `NTFY_TOPIC` empty to disable all notifications

---

## Security

### Web UI hardening

The web UI implements multiple layers of protection:

- **CSRF protection** — every state-changing request requires a per-session CSRF token. Forms include a hidden `csrf_token` field; JavaScript API calls include an `X-CSRF-Token` header. Requests without a valid token are rejected with HTTP 403.
- **Hashed password storage** — once you change the UI password from **Settings**, only a salted [Werkzeug](https://werkzeug.palletsprojects.com/) hash is stored (in `settings.json`), never the plaintext. A legacy plaintext password from an older version is migrated to a hash automatically on first start. New passwords must be at least 8 characters. `settings.json` is written with `0600` permissions since it holds secrets (Navidrome password, Deezer ARL, session key).
- **Password change revokes other sessions** — changing the password immediately invalidates every session except the one that made the change, so a stolen cookie or a forgotten logged-in device is cut off.
- **Login brute-force protection (layered)** — failed logins are throttled at three levels: **per IP** (`UI_MAX_LOGIN_ATTEMPTS` in 60s → locked for `UI_LOCKOUT_SECONDS`), **per account** (per username, plus a shared key for the admin/guest password — `UI_ACCOUNT_MAX_LOGIN_ATTEMPTS`), and a **global** backstop across all IPs/accounts (`UI_GLOBAL_MAX_LOGIN_ATTEMPTS` → a short `UI_GLOBAL_LOCKOUT_SECONDS` cooldown). The per-account layer catches a distributed attack (many IPs on one identity) the per-IP layer can't see; it's tuned higher than the per-IP cap so a handful of requests can't lock the single admin out from every IP, and the global cooldown is short so it can't be used to cheaply lock everyone out. A wrong two-factor code is throttled by the same machinery. Behind a reverse proxy, set `UI_TRUSTED_PROXIES` so the per-IP layer keys on the real client IP.
- **Optional admin username** — the admin account can be *named* (**Settings → Admin sign-in**, or `UI_USERNAME`) so password managers have a user field to save; it's an identifier, not a second secret. Signing in with a blank username keeps working, so setting one can't lock you out, and it can't collide with a named player user in either direction.
- **Admin two-factor (TOTP)** — the admin login can require a time-based authenticator code (RFC 6238) in addition to the password. Enrol under **Settings → Two-factor** (scan or type the secret, confirm one code) and save the one-time **recovery codes** shown once. The TOTP secret and recovery-code hashes are stored in `settings.json` at the same trust level as the password hash. A lost authenticator is recoverable with a recovery code, or — if those are gone too — by running the app once with `MODE=disable_2fa`. Implemented with the standard library (no added dependency). Two-factor applies to the admin only. The code field lives in the same form as the username and password (rather than replacing them), so a password manager can autofill the one-time code as part of the login.
- **Player role is default-deny** — the shared `RUN_PASSWORD` and named **run users** (Settings → Player Access) grant a restricted *player* session that the server confines to the Run page's endpoints via an explicit allowlist. A player may play, star/dislike, and scrobble; everything else — the library, settings, downloads, tag/BPM edits, and the whole user-admin API — is refused with HTTP 403 server-side, not merely hidden in the UI. Any endpoint added later is off-limits to players until deliberately allowlisted. Changing or disabling the run password, and resetting/disabling/deleting a run user, immediately invalidates the affected player sessions.
- **Per-user run scoping** — a named run user can be restricted to a set of playlists: the server filters the run-source list and refuses `/api/run/queue` for any playlist they aren't scoped to, as well as the whole-library/starred pools (those stay full-access only). This is a **curation** boundary, not a DRM wall — audio streaming remains gated by path-validation against the music folders alone, so a scoped user who learns a path can still stream it. Scope decides what a user is *offered*, not a lock on the bytes.
- **SSRF protection** — when the image picker fetches a cover/artist image from a URL, the target host must resolve to a publicly routable address, so the fetch can't be pointed at LAN services or cloud metadata endpoints. Redirects are **not** followed, so a public URL can't bounce the fetch to a private address after the check either.
- **Open redirect prevention** — the `?next=` parameter accepted after login is validated to ensure it points to this host only; external URLs are silently ignored.
- **Path traversal prevention** — the Save BPM and Unlock API endpoints validate that the supplied file path resolves within an enabled music folder before touching any file or database record.
- **SameSite=Lax cookie** — session cookies are set with `SameSite=Lax` and `HttpOnly`, blocking cross-site POST forgery and JavaScript cookie theft. They're also marked `Secure` over HTTPS — automatically when `UI_PUBLIC_URL` is an `https://` origin, or via `UI_FORCE_SECURE_COOKIE` for a TLS-terminating proxy — so the cookie is never sent over plain HTTP.
- **Security response headers** — every response includes `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, and a `Content-Security-Policy` that restricts resource loading to the same origin (except album/playlist art, which is allowed from Spotify's and Deezer's image CDNs — older Spotify playlists keep their covers).
- **Production WSGI server** — the UI runs on [Waitress](https://docs.pylonsproject.org/projects/waitress/) rather than Flask's development server, providing proper threading, signal handling, and no debug-mode risk.
- **Logout via POST** — the logout button submits a POST form with a CSRF token, preventing one-click logout attacks from external pages.

### Recommendations for production

- Set a strong, unique `UI_PASSWORD` — the UI will refuse to start if this is blank.
- Optionally set `UI_USERNAME` (or **Settings → Admin sign-in**) so your password manager can store a username alongside the password. The password still does the authenticating.
- Set `UI_SECRET_KEY` to a stable random value so sessions survive container restarts:
  ```bash
  python -c "import secrets; print(secrets.token_hex(32))"
  ```
- If you don't need external access to the UI, bind the port to localhost in `docker-compose.yml`:
  ```yaml
  ports:
    - "127.0.0.1:5000:5000"
  ```
- Put a reverse proxy (nginx, Caddy) with TLS in front of port 5000 before exposing it to the internet — and set `UI_TRUSTED_PROXIES` to the number of proxies so the login lockout keeps working per real client IP.
- The Navidrome password is transmitted using Subsonic token authentication (MD5 hash + random salt) rather than as plaintext in the URL, keeping it out of server access logs.

---

## Navidrome Integration

```yaml
services:
  navidrome:
    image: deluan/navidrome:latest
    volumes:
      - /srv/music:/music:ro   # read-only for Navidrome

  bpm-tagger:
    build: ./BPM-Tagger
    environment:
      MODE: watch
      MUSIC_DIR: /music
      NTFY_TOPIC: my-music-alerts
      ENABLE_UI: "true"
      UI_PASSWORD: "your-secret-password"
    volumes:
      - /srv/music:/music      # read-write for tag writing
      - bpm_tagger_data:/data
    ports:
      - "5000:5000"
    user: "1000:1000"          # match Navidrome's UID:GID

volumes:
  bpm_tagger_data:
```

**Tips:**
- Set `user:` in `docker-compose.yml` to match Navidrome's user/group so both containers can read and write the same files without permission conflicts
- Set `NAVIDROME_URL`, `NAVIDROME_USER`, and `NAVIDROME_PASS` to trigger an automatic library rescan after every scan — and also when the watch-mode queue drains — so new BPM tags appear in Navidrome immediately without a manual *Administration → Rescan Library* step. A pass that re-analyzes files already in the library (`scan_all` / `watch_all`, `scan_review`, Retry Errors) asks for a **full** rescan instead: Navidrome spots changes by modification time, and `PRESERVE_MTIME` restores it after every tag write, so a quick rescan would skip the very files that were just re-tagged
- With the same credentials, enable **two-way star sync** (Settings → Navidrome) to reconcile BPM Tagger's starred tracks with Navidrome's favourites in both directions — stars set in either app reach the other, and Run-mode queues keep preferring them
- Also enable **Scrobble plays** so runs count in Navidrome (and Last.fm/ListenBrainz through it), and hit **Pull play counts** occasionally so the Run queue's *prefer familiar tracks* option knows what you actually play
- Your BPM tags also power **Navidrome smart playlists** — see [Smart playlists on your BPM tags](#smart-playlists-on-your-bpm-tags) for a drop-in `.nsp` cadence playlist every Subsonic client can use
- Use `MODE=watch` (the default) so newly added albums are tagged automatically within seconds of being added to the library; it scans all unprocessed files on startup before entering watch mode
- After adjusting detection settings, run `MODE=scan_review` to re-analyze only the flagged and error tracks instead of the full library

---

## Support this project

If BPM Tagger has been useful to you, consider supporting its development:

- ☕ [Ko-fi](https://ko-fi.com/paulojf)
- 💜 [GitHub Sponsors](https://github.com/sponsors/PauloJf)

Every bit helps keep this project maintained and open source.

---

## License

BPM Tagger is licensed under the **GNU Affero General Public License v3.0 or later** (AGPL-3.0-or-later). See [LICENSE](LICENSE) for the summary and a link to the full text at [gnu.org](https://www.gnu.org/licenses/agpl-3.0.html).

---

See [CHANGELOG.md](CHANGELOG.md) for the full release history.
