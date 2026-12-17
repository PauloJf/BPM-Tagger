# BPM Tagger

**Cadence-synced running music from your own library.** BPM Tagger started as a tagger — auto-detect the BPM of every track in your [Navidrome](https://www.navidrome.org/) library and write it back to the file's metadata — and grew into what those tags make possible: a **tempo-locked running player**, and a full **library companion**, all behind a password-protected **React** web UI.

Three detectors cross-validate every track — **deeprhythm** (CNN), **essentia** RhythmExtractor2013, and **librosa** — so octave errors are caught automatically and disagreements are flagged for manual review.

One container, three jobs:

- **The BPM engine** — three-detector analysis, octave correction, tag writing, review queue, manual locks
- **Run — the cadence player** — pick a step cadence and run to your own music: octave-folded queue building weighted by your 1–5 star ratings, a pitch-preserving tempo lock, offline preloading for network dead zones (sized per device), run presets, stretch and volume levelling **per account** over the admin's defaults, and a locked-down player/kiosk login; **Listen** is the regular non-cadence player
- **The library companion** — playlists (Navidrome / Local) with compare / merge / split operations and per-playlist stats, lyrics, cover & artist art, duplicate resolution, ISRCs, and two-way star and rating sync + scrobbling back to Navidrome, per account (each account can link its own Navidrome user), and a library per account (the admin included) with an **All music / My library** switch

**New in v2.25:** the admin gets a library of their own with an **All music / My library** switch on the Library page, Settings tabs reordered with every field lined up, options hidden until their switch is on, and toggles instead of checkboxes.

**New in v2.23:** an optional MCP server so Claude Code or Claude Desktop can review BPMs, fix tags and genres, rate tracks and build playlists, the same tools as a plain REST API for scripts, and API keys that can expire after 1 hour to a year.

**New in v2.21:** a read-only stats feed for dashboards (`GET /api/stats/summary`, v2.21.1), the shared `RUN_PASSWORD` guest login is deprecated (Settings converts it to a named player with the same password), and members see only the listening filters in the library.

**New in v2.20:** request a playlist's missing tracks from a connected [Music Grabber](https://hub.docker.com/r/gatoserio/music-grabber), **member** accounts (the regular app without admin tools), named players with whole-library access, and a regrouped sidebar and tabbed Settings.

**The optional music grabber has moved out of BPM Tagger (v2.19).** It is now a separate project, **Music Grabber**, with its own releases, so BPM Tagger can stay focused on the tagger and the player; it is published here as [`gatoserio/music-grabber`](https://hub.docker.com/r/gatoserio/music-grabber). Navidrome stays your server of record and BPM Tagger still picks up new files from the music folder (watch mode). Upgrading is safe: `GRABBER_ENABLED` and the other grabber variables are ignored, old `settings.json` keys are left in place, and older Spotify playlists stay as static, playable playlists. See *Upgrading* in the full docs.

Source & full docs: [github.com/PauloJf/BPM-Tagger](https://github.com/PauloJf/BPM-Tagger) · Licensed under [AGPL-3.0-or-later](https://www.gnu.org/licenses/agpl-3.0.html)

---

## Image Tags

| Tag | Detectors | Peak RAM | Use when |
|---|---|---|---|
| `latest` _(default)_ | essentia + librosa | ~400 MB | NAS / low-memory devices |
| `full` | deeprhythm (CNN) + essentia + librosa | ~1.8 GB | Servers with spare RAM |
| `beta` / `beta-full` | as `latest` / `full` | as above | Testing the next release early (see the GitHub pre-releases; back up `/data` first) |

---

## Quick Start

```yaml
services:
  bpm-tagger:
    image: gatoserio/bpm-tagger:latest   # or :full for deeprhythm CNN
    restart: unless-stopped
    environment:
      MODE: watch
      MUSIC_DIR: /music
      WRITE_TAGS: "true"
      ENABLE_UI: "false"
      UI_PORT: "5000"
      UI_PASSWORD: ""        # required if ENABLE_UI=true
      NTFY_URL: https://ntfy.sh
      NTFY_TOPIC: ""
    volumes:
      - /path/to/your/music:/music
      - bpm_tagger_data:/data
    ports:
      - "5000:5000"          # only needed if ENABLE_UI=true
    # user: "1000:1000"      # match Navidrome's UID:GID

volumes:
  bpm_tagger_data:
```

```bash
docker compose up -d && docker compose logs -f
```

---

## Operating Modes

| Mode | Description |
|---|---|
| `watch` | Scan new/changed files on start, then watch in real time. **Default.** |
| `watch_all` | Re-analyze every file on start, then watch in real time |
| `scan_all` | One-shot: re-analyze every file |
| `scan_unscanned` | One-shot: analyze only new or changed files |
| `scan_review` | One-shot: re-analyze flagged, errored, or fallback-only tracks |
| `report` | Write a CSV of suspicious tracks; send ntfy summary |
| `lock` | Lock a track's BPM (`LOCK_FILE`; optional `LOCK_BPM`) |
| `unlock` | Unlock a track for re-analysis (`UNLOCK_FILE`) |

---

## Key Environment Variables

| Variable | Default | Description |
|---|---|---|
| `MODE` | `watch` | Operating mode |
| `MUSIC_DIR` | `/music` | Music directory inside the container (the first, main music folder; mount and add more in Settings → Folders) |
| `FINGERPRINT_ENABLED` | `true` | Chromaprint fingerprints link copies of one song (an MP3 and a FLAC) by their audio; `false` on slow hardware |
| `WRITE_TAGS` | `true` | Write BPM to audio file metadata |
| `PRESERVE_MTIME` | `true` | Keep each file's modified time after any write (tags, lyrics, metadata, cover art) |
| `COMPUTE_WAVEFORMS` | `auto` | Waveform peaks for the player; `auto` = only when the web UI is on |
| `WORKERS` | `1` | Parallel analysis threads (+~500 MB RAM each for deeprhythm) |
| `REFRESH_HASHES` | `false` | Recompute hashes before scanning (migration from pre-1.0.0) |
| `BPM_MIN` / `BPM_MAX` | `60` / `200` | BPM floor and ceiling — values below are doubled, above are halved |
| `USE_DEEPRHYTHM` | `false` | CNN detector (~500 MB/worker); **only effective on `:full`** — ignored on `:latest` |
| `USE_ESSENTIA` | `true` | Essentia RhythmExtractor2013 detector |
| `OCTAVE_CORRECTION` | `true` | Auto-fix 2× BPM errors between detectors |
| `MEASURE_LOUDNESS` | `true` | Measure loudness (LUFS) during the scan; existing ReplayGain tags are reused |
| `NORMALIZE_PLAYBACK` | `true` | Level playback volume so loud masters don't jump out |
| `LOUDNESS_TARGET_LUFS` | `-14` | Target playback loudness in LUFS (range -30…-5) |
| `REVIEW_DISAGREE_THRESHOLD` | `15` | BPM gap that flags a track for review |
| `ENABLE_UI` | `false` | Start the web UI |
| `UI_PASSWORD` | _(empty)_ | Web UI password — **required** when UI is enabled |
| `UI_USERNAME` | _(empty)_ | Optional admin username (for password managers); blank keeps password-only sign-in |
| `UI_SESSION_HOURS` | `24` | Admin session length — signed out after this many idle hours (sliding) |
| `RUN_PASSWORD` | _(empty)_ | **Deprecated.** The shared guest login to the player kiosk. Convert it to a named player (same password) in Settings → People & security, then remove the variable |
| `RUN_SESSION_DAYS` | `30` | How long a player login stays signed in (days) |
| `PLAYER_LISTEN_MODE` | `off` | What player logins get besides Run: `off` · `on` adds Listen · `default` lands on Listen · `only` pure jukebox. Named users can override |
| `PICK_USE_RATINGS` | `true` | Weight Run / Listen shuffle & radio / similar / Subsonic picks by each account's 1–5 star ratings |
| `PICK_WEIGHTS` | `0.1,0.5,1,1,3,6` | Relative pick weights for 1★, 2★, 3★, unrated, 4★, 5★ (`0` = only when nothing else fits) |
| `PICK_NEW_FACTOR` | `1` | Multiplier on new (unrated + unplayed-by-you) tracks: `0` never · `0.5` less · `1` neutral · `2` more · `4` much more |
| `RUN_STRETCH_LIMIT_PCT` | `15` | How far (%) a track may be sped up or slowed to reach the cadence — decides both queue eligibility and playback clamp |
| `SYNC_INTERVAL_MINUTES` | `0` | Minutes between background sync passes (Navidrome playlists, stars, play counts). `0` = manual only; floored to 5. Watch mode only |
| `INSTALL_PING` / `INSTALL_PING_URL` | _(ask on first run)_ | Opt-in anonymous install ping (version only; no identifier/data/cookies) |
| `NTFY_TOPIC` | _(empty)_ | ntfy topic (leave empty to disable) |
| `SERVER_MODE` | `auto` | `companion` (work with Navidrome), `standalone` (BPM Tagger is the music server, via the Subsonic API; Navidrome not used) or `auto` (companion when a Navidrome login is set) |
| `NAVIDROME_URL` | _(empty)_ | Trigger Navidrome rescan after each scan |
| `NAVIDROME_STAR_SYNC` | `false` | Two-way star sync toggle (Settings → Navidrome) |
| `NAVIDROME_SYNC_RATINGS` | `false` | Two-way sync of the admin's 1–5 star ratings with Navidrome (Settings → Navidrome) |
| `NAVIDROME_SCROBBLE` | `false` | Scrobble built-in-player plays to Navidrome (Settings → Navidrome) |
| `LISTENBRAINZ_ENABLED` | `false` | Seeds the admin's ListenBrainz toggle: plays go straight to ListenBrainz, no Navidrome needed. Each account has its own token (Settings → Integrations → ListenBrainz, or a member's Account page) |
| `LISTENBRAINZ_TOKEN` | _(empty)_ | Seeds the admin's ListenBrainz user token on first start (secret) |
| `SUBSONIC_ENABLED` | `false` | Serve the Subsonic API at `/rest` for Subsonic apps, browser-based ones (Feishin web) included; own credentials in Settings → Subsonic API, which (like the admin's Home) shows who's connected and what they're playing |
| `MUSIC_GRABBER_URL` / `MUSIC_GRABBER_API_KEY` | _(empty)_ | Optional link to a Music Grabber: request a playlist's missing tracks (key needs the `request` scope); a song the library already has is added to the requester's library instead of downloaded, and a finished one joins the library of each account that asked; also in Settings → Music Grabber |
| `INGEST_MAX_MB` | `300` | Largest file the ingest API (`POST /api/v1/ingest`, API key with the `ingest` scope from Settings → API keys) accepts; uploads go into the main folder, are analysed at once and are linked to an existing song when they are a copy. The same key can list accounts (`GET /api/v1/accounts`) and add songs already in the library to one (`POST /api/v1/library-items`) |
| `MCP_ENABLED` | `false` | Serve an MCP server at `/api/mcp` so Claude Code / Claude Desktop can search the library, compare detector BPMs, fix tempos and tags, rate and build playlists (API key with the `mcp` read or `mcp:write` scope from Settings → API keys; every edit has a dry run). The same tools are a plain REST API at `/api/v1/tools` for scripts. Also a toggle in Settings → Integrations → MCP & tools API |
| `STATS_API_TOKEN` | _(empty)_ | Turns on the read-only dashboard feed `GET /api/stats/summary` (own bearer token; empty = 404) |
| `SUBSONIC_TRANSCODE` | `false` | Let Subsonic apps request Opus/MP3 at a lower bitrate (ffmpeg, on the fly) |
| `LYRICS_FILL_SCHEDULE` / `ISRC_FILL_SCHEDULE` | `off` | Fetch missing lyrics / fill missing ISRCs by itself: `off`, `daily`, `weekly` or `monthly`. Also in Settings, or start them from a script with a `jobs` API key (`/api/v1/jobs`) |
| `FILL_RETRY_DAYS` | `30` | Scheduled runs look again at earlier misses after this many days (`0` = never) |
| `FILL_NOTIFY` | `false` | ntfy summary after each scheduled run |
| `LYRICS_MODE` | `embed` | Store lyrics in the file tag (`embed`) or as a `.lrc` sidecar (`sidecar`) |

All variables documented in [`docker-compose.yml`](https://github.com/PauloJf/BPM-Tagger/blob/main/docker-compose.yml).

---

## Web UI

Set `ENABLE_UI: "true"` and a strong `UI_PASSWORD`, then open `http://your-host:5000`.

> **⚠️ LAN access only by default.** The UI runs over plain HTTP. Place a reverse proxy (nginx, Caddy) with TLS in front of port 5000 before exposing it outside your local network — and set `UI_TRUSTED_PROXIES` to the number of proxies so the login lockout keys on the real client IP.

The UI password is stored as a salted hash once changed in **Settings** (never plaintext), a password change logs out all other devices, and `settings.json` is written `0600`.

**Library** — sortable table with BPM, confidence and detector, live search, BPM ± tolerance filter, and filter pills (Unrated / Rated ≥ N / Starred / Disliked / Review / Locked / No ISRC / No playlist / Deleted). Tracks | Artists | Albums browse views with cover art, per-artist and per-album pages, and a shared **Play / Shuffle / Add to queue** trio everywhere. Duplicate resolution: copies of one song are linked automatically, and a workbench trashes the extra files (with a preview first and **Restore** after) or moves a song into the main folder, bulk ISRC fill, and **Find metadata** to fill a track's whole tag set from Deezer.

**Ratings** — rate tracks 1–5 stars (per account: each player user has their own ratings and dislikes). Ratings weight how often a track is picked by Run, Listen shuffle/radio and similar, tunable in Settings → Ratings & picking with a live preview; a disliked track is never picked. 4★ and up counts as starred for Navidrome and Subsonic apps (`setRating` / `userRating` supported).

**Run mode** — a full-screen tempo-run player that fits one phone screen: big target-BPM readout with the tempo-lock toggle and a `native · stretch × octave → result` breakdown, four named presets, source picker (whole library or a playlist), and a queue that auto-refills before the last track ends. Picks are weighted by your ratings, your disliked tracks never come up, and every song is stretched onto your cadence with pitch preserved. Save a run queue as a playlist; the **Cadence** page answers "what can I run at 165?" by the same rule.

**Listen** — the regular non-cadence player: play any playlist in order or shuffled at native speed (no BPM required), with a **radio** that keeps refilling from the same playlist, or with similar tracks from your library. A **Run | Listen** switch on the page flips between the two, asking whether to rebuild or stretch your queue when you go from Listen to Run.

**Player** — the persistent player bar carries a drag-to-reorder queue, waveform scrubbing, tap-tempo, keyboard shortcuts, and a reload-persistent queue that **follows your account across devices**. Pop it out as a **floating mini player** (Document Picture-in-Picture), or open the **lyrics drawer** for synced LRC lyrics that follow along — click a line to seek.

**Playlists** — sync **Navidrome** playlists or build your own **Local** ones, reconciled against your library (have / missing / new / removed) and usable as Run sources; Spotify playlists from older releases stay as static ones. **Compare** two, **Merge** several, or **Split** one by cadence or artist — all outputs Local, nothing ever writes back. Each detail page opens with a stats strip (runtime, BPM histogram, plays, per-preset runnable counts). Covers, descriptions, pinning, search, sort and drag-reorder included.

**Navidrome integration** — two-way **star sync** and opt-in two-way **rating sync**, opt-in **scrobbling** at the halfway mark (reaching Last.fm/ListenBrainz through it), and **play-count import**. Your BPM tags also power Navidrome **smart playlists** (`.nsp` with a `bpm` range).

**Artwork & lyrics** — embedded covers everywhere, album-wide cover setting, custom artist images (or opt-in Deezer fetching, optionally saved as `artist.jpg` for Navidrome), and LRCLIB lyrics per track or in bulk, stored embedded or as sidecars.

**Related** — a panel on every artist/album/track page (similar artists and tracks from the keyless Deezer catalog) with 30-second previews and an artist catalog browser.

**Player mode** — a locked-down view showing only Run (and optionally Listen), enforced server-side. Sign in as a **named player** scoped to specific playlists or given the whole library (the shared `RUN_PASSWORD` guest login is deprecated). Ideal for a shared phone or a dedicated running device.

**Members** — named accounts that get the regular app without the admin tools: browse, play, rate and dislike with their own ratings, but no scanning, tag editing, review, duplicates or settings. Each account has its own **library** inside the shared pool (everything, chosen folders or playlists, or what they add themselves), and its own playlists, private until shared (a shared playlist shows each person only the songs in their library).

**PWA & offline** — installable to your home screen, or as a desktop app from Chrome/Edge (needs HTTPS), with lock-screen and media-key controls. The player preloads the next few queue tracks into a capped per-device cache, and per-preset **Prepare offline** chips download whole cadence queues in advance — so a run survives network dead zones.

**Also** — BPM review queue, per-track re-analyze, save & lock, Stats page (BPM histogram, detector breakdown, run totals, library sources), light/dark toggle with a custom accent colour saved to your account, live settings changes without restart, and a `/healthz` endpoint.

Full feature detail: [README on GitHub](https://github.com/PauloJf/BPM-Tagger#readme).

---

## Supported Formats

`.mp3` · `.flac` · `.ogg` · `.opus` · `.m4a` · `.aac` · `.wav` · `.wv`

---

## Support this project

If BPM Tagger has been useful to you, consider supporting its development:

- ☕ [Ko-fi](https://ko-fi.com/paulojf)
- 💜 [GitHub Sponsors](https://github.com/sponsors/PauloJf)

Every bit helps keep this project maintained and open source.

---

## Changelog

**v2.17.1** — `PRESERVE_MTIME` is now respected by the metadata editor, ISRC writes and cover embedding, not just BPM and lyrics. The update check compares versions numerically, so a build ahead of the newest release no longer reports itself out of date.

**v2.17.0** — Beat-paced equalizer bars in the mini player and on the current queue row, ticking to the locked cadence in Run mode and the track's native BPM otherwise.

**v2.16.0** — The admin login can have an optional **username**, so password managers can save and autofill a proper credential pair. Signing in with a blank username keeps working.

Every release: [GitHub Releases](https://github.com/PauloJf/BPM-Tagger/releases) · full history: [CHANGELOG.md](https://github.com/PauloJf/BPM-Tagger/blob/main/CHANGELOG.md)
