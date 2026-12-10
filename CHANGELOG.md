# Changelog

## v2.24.0 — 2026-12-10

- **Songs with no owner.** On a multi-user install, **Library → More filters → No owner** (admin) lists every song that is in no account's library — for example music another app filed without saying who it is for — with a live count and a box to add them all to one account's library. `/api/tracks` takes `filter=orphan` and returns `orphan_count` (admin only).
- **Attribute music to an account from another app.** Two calls for an API key with the `ingest` scope: `GET /api/v1/accounts` lists the accounts `for_owner` may name, and `POST /api/v1/library-items` adds songs the library already holds (found by path in the main folder, ISRC, or exact title + artist) to an account's library, up to 500 at once. A song the account removed itself stays removed. This is how Music Grabber will attach what it downloads for one of its users to the matching BPM Tagger account.

## v2.23.3 — 2026-12-10

- **Renaming to the path template no longer duplicates a file that's already in place.** A tag edit with *rename to template* (web UI) or `rename_to_template` (MCP `edit_tags`) on a file already at its template path renamed it to `… (2)`, because the file itself counted as being in the way. It now stays put; a different file at the target still gets the ` (2)` suffix as before.
- **MCP tools find files whose path mixes accent encodings.** A folder stored decomposed (NFD) holding a file stored composed (NFC), or the other way round, matched neither form v2.23.2 tried and stayed "No track at …"; the lookup now compares normalized paths.

## v2.23.2 — 2026-12-10

- **Tag edits reach `.m4a` files that carry an ISRC.** Writing any tag (title, genre, year…) to an `.m4a` with an ISRC failed with `'isrc' is not a valid key`, so the library changed but the file didn't; this hit the tag editor, the ISRC fill and the MCP `edit_tags` tool. The ISRC is now written to the standard `----:com.apple.iTunes:ISRC` atom, the one the scanner already reads.
- **MCP tools find files with accented names however the accents are encoded.** A path whose accents are stored decomposed (NFD) on disk was "No track at …" when sent composed (NFC), and the other way round.
- **MCP `edit_tags` always writes the file.** It used to skip the write when the library already held the values, so a file whose earlier write had failed could never catch up; it now rewrites the tags (the reported `changes` still compares against the library).

## v2.23.1 — 2026-12-10

- **See who's listening over Subsonic.** The admin's **Home** page gets a **Subsonic** card whenever an app has used the API in the last hour: how many users and apps, and what each one is playing (cover, title, artist, account, app and BPM), with a link to the details. **Settings → Subsonic API → Connected apps** is now grouped by account and shows more per app: cover, album and BPM of the current track, a progress bar, when it connected, how many requests it made, and a **Recent** list of the last ten tracks it played. Still live and in memory only. `/api/subsonic/clients` adds `bpm` and `cover_url` to each track and a `history` list per client.
- The sidebar's background-activity rows no longer wrap their count onto a second line (which cut labels like *Building waveforms* short); a long label is truncated with its full text on hover.
- **Pages use the width of a desktop screen.** Content used to stop at 1180 px and sit centred with empty bands either side; it now runs to 1680 px. Side columns (Home's side panel, the Run/Listen queue, a track's side panel) grow a little with it, Home's run cards and the Statistics tiles stretch to the full row so their edges line up with the blocks below, and Settings' label column widens with the card (so hints no longer wrap into tall narrow stacks) while drop-downs and long descriptions keep a readable width.
- **Settings → Folders:** the *Add a folder* name and path boxes use the dark input style instead of plain white boxes, and the *main* tag uses the accent colour.

## v2.23.0 — 2026-12-10

- **MCP server for AI assistants.** An optional [Model Context Protocol](https://modelcontextprotocol.io) endpoint at `POST /api/mcp` lets Claude Code, Claude Desktop or another MCP client read and edit the library. Off by default: `MCP_ENABLED` or the new **Settings → Integrations → MCP & tools API** card (takes effect at once; the card shows the `claude mcp add` command). It authenticates with an API key: the **API keys** card now picks a scope, and two new ones join `ingest`: `mcp` (read) and `mcp:write` (read and edit). Read tools: `library_stats`, `search_tracks` (review / gaps such as missing genre or ISRC / artist / genre / folder / playlist / BPM window / confidence), `get_track` (BPM per detector, tags, genres, rating, plays, lyrics, loudness, copies), `list_playlists`, `get_playlist_tracks`, `find_duplicates`, `lookup_isrc`, `lookup_metadata`. Write tools, each with `dry_run`: `set_bpm`, `unlock_bpm`, `mark_reviewed`, `edit_tags`, `rate_track` (as the admin), `add_to_playlist`, `reanalyze_track`, `fetch_lyrics`. They reuse the web UI's checks and write paths (tracks inside an enabled folder, ISRC format, tag writes with the hash refresh). Stateless Streamable HTTP, JSON responses, no new dependency; cross-origin browser requests are refused. **The same tools as a REST API** for scripts and anything that isn't an MCP client: `GET /api/v1/tools` lists what the key may call, `POST /api/v1/tools/<name>` calls one with a JSON object (`200` result, `400`/`403`/`404` `{error, message}`), same keys, switch and checks.
- **API keys can expire.** When creating a key, pick how long it lives: 1, 4 or 8 hours, 30 or 90 days, a year, or never (the default, and what existing keys keep). An expired key stops working at once and is listed, greyed, as *expired*. `POST /api/api-keys` takes `expires_in_hours` (1 to 8760); keys gain `expires_at` and `expired`. New column `api_keys.expires_at` (additive).
- **Genre in tag edits.** The tag writer now writes a genre (ID3 `TCON`, Vorbis/MP4 `genre`), and a tag edit that carries `genre` updates the genre index; an edit without it leaves the genre alone. `PUT /api/track/tags` accepts `genre`.

## v2.22.0 — 2026-12-09

- **React Router 7.** The frontend moves from react-router-dom 6.30 to 7.18 for the high-severity open-redirect and ReDoS advisories that have no 6.x fix. No change in how the app behaves.
- **Preferences per account.** Run presets, max stretch, half/double time, *use my ratings* (plus the rating weights and new-songs factor, through the API), volume levelling and the target loudness can be set per account over the install-wide defaults, which the admin's Settings still edit. Members use the new **My preferences** card on their Account page; the admin sets a player's (or a member's) under People → *Preferences*. A value equal to the default is stored as "inherit". Every reader goes through one `prefs(owner)` merge: the Run queue, readiness and ready lists, playlist cadence stats and splits, Listen and radio picks, Similar, Subsonic random/similar songs and Run playlists, `/api/settings` for non-admins and `/api/me`. **Can request music** is now per member (`MUSIC_GRABBER_MEMBERS_REQUEST` is the default). The **theme** follows the account across devices. The look-ahead, offline-cache size and *Prepare offline* count get per-device overrides kept in the browser (*This device*). New table `account_settings`; new endpoints `/api/account/prefs` and `/api/account/theme`. Every config key is now classified (per account / per device / install-wide) in `web/prefs.py`, and a test fails on an unclassified one.
- **Ingest API.** `POST /api/v1/ingest` uploads a file into the library: it goes into the main folder by `PATH_TEMPLATE`, is analysed at once (BPM, tags, loudness, fingerprint), becomes a linked copy when the library already has the song (or the song's file when it is better), and can be added to an account's library (`for_owner`). Optional form fields set its tags. It answers `{track_id, canonical_id, linked, path, bpm}`. It authenticates with an **API key** with the `ingest` scope, created and revoked in the new **Settings → Integrations → API keys** card (shown once, stored as a SHA-256). New table `api_keys`, new setting `INGEST_MAX_MB` (300). Music Grabber needs a matching change to use it; until then it keeps dropping files into the music folder.
- **Music Grabber requests per account.** Before a request goes to Music Grabber, the library is checked for the song (same ISRC, else the same normalised artist and title). If it's there, nothing is requested: the request shows *already here* and the song is added to the requester's library. A finished request adds its song to the library of every account that asked for it, once (a later removal sticks), including accounts that asked while it was in flight or after it finished. The background sync (when `SYNC_INTERVAL_MINUTES` is set) refreshes requests in flight and settles finished ones without the page open. New table `grabber_requesters`; a catalogue request may carry an `isrc`.
- **Navidrome sync per account.** Each account can link its own Navidrome user: members on their **Account** page, a kiosk player's by the admin under **Settings → Navidrome → Other accounts**. Stars, ratings and play counts then sync with that user (each account has its own baselines), and its plays are scrobbled there. The admin's login stays the one in Settings, which still drives rescans and playlist syncs. Background sync goes through every linked account, one at a time, recording each account's last error; **Sync now** runs it for one account. Play counts pulled for an account are kept apart (`nd_play_counts`) and shown on a member's Library rows; `tracks.play_count` stays the admin's. *Behaviour change:* plays by members, players and the guest login used to be scrobbled to the admin's Navidrome user; they now go to the account's own linked user, or nowhere. Errors shown or stored for these links have the Subsonic sign-in token removed. New column `track_ratings.star_base`, new table `nd_play_counts`; new endpoints `/api/account/navidrome` (`/test`, `/sync`, `/accounts`).
- **Duplicates workbench.** Linked copies can now be cleaned up on disk: **Trash copies** on a linked song, **Keep, trash others** on a duplicate group (and **Keep** on the compare page) make the chosen file the song and move the rest to the trash; **Keep the best copy everywhere…** does every linked song at once; **To main folder** moves a song's file into the main folder with the path template, keeping its row, ratings, plays and BPM. Each action shows a dry run first (files, bytes, locked files skipped, accounts affected). Locked files are never trashed, and accounts that would lose a song from their library get it added. Every trashed file is recorded and can be restored from **Duplicates → Trash** (including files trashed from a track's page). The compare page shows each file's folder, size, bitrate, role and audio similarity. New table `trash_items`; new endpoints `/api/dedup/keep`, `/consolidate`, `/cleanup` (all with `dry_run`), `/compare`, `/trash`, `/trash/restore`.
- **Member playlists.** Members create their own Local playlists from the Playlists page or the *Add to playlist* menu, rename, reorder, set covers and delete them, and **Share** one to make it visible to every account (private until then). Each viewer only sees the songs of a shared playlist that are in their own library, in the SPA, Run, Listen, the `.m3u` export and Subsonic. Playlist cards say *yours · private*, *yours · shared* or *by <name>*. Subsonic `createPlaylist` / `updatePlaylist` / `deletePlaylist` work for members on their own playlists, and `public` sets sharing. The admin's playlists stay global. New columns `playlists.owner` and `playlists.shared`; `PATCH /api/playlists/<id>` takes `shared`.
- **A library per account.** All the music is one pool; each account's library is rules (everything, a folder, a playlist) plus the songs it added or removed. Creating a member asks what goes in their library (*Everything*, *Empty*, or *Specific folders or playlists*), and the account's row in Settings → People edits it. Members get an **All music / My library** switch on the Library page and **+ / −** on each row. Run and Listen pools, the Related panel, Similar and the Subsonic API draw from the account's library; Subsonic apps show a member **My library** and **All music** folders. A player (kiosk) can only stream songs in its library. Existing accounts keep what they saw: members and whole-library players get *everything*, a playlist-scoped player its playlists (and editing a player's playlists keeps its library in step). New tables `library_rules` and `library_items`; new endpoints under `/api/library`; `POST /api/players` takes `library` (`all` / `empty` / `custom` with `library_rules`).
- **Copies of one song are linked, not listed twice.** Files with the same ISRC, or the same audio by Chromaprint fingerprint, and lengths within 2 s are linked: the best copy (lossless, then bitrate, then a locked or reviewed BPM, then the main folder, then fuller tags) is the song, and the others are hidden behind it, still on disk. Their plays, ratings (the higher one wins per account) and playlist matches move to the song, and their old ids keep resolving. Artist and title alone never link. A fingerprint match with very different lengths (a radio edit) is left for review. **Duplicates → Linked copies** lists every link with **Unlink** and **Use this copy**, and each duplicate group gains **Keep, link others**. Fingerprints are taken during analysis; existing libraries get a one-off background pass on the activity feed, and audio matches join in when it finishes. Both Docker images now include `fpcalc` (`libchromaprint-tools`); without it, linking uses the ISRC only. New `FINGERPRINT_ENABLED` (default `true`). `tracks` gains `fingerprint`, `fingerprint_hash`, `canonical_id`, `linked_reason`, `linked_at`, `canonical_pinned`; new endpoints under `/api/dedup`.
- **Several music folders, one library.** **Settings → Library & scanning → Folders** adds more folders (another disk, a NAS share mounted into the container) next to `MUSIC_DIR`, which becomes folder 1. Scans and watch mode cover every enabled folder, and the Library page gets a folder filter. One folder is the **main** one, where new music goes. **Disable** hides a folder's tracks and keeps their plays, ratings and playlist matches (enabling brings them back with no re-analysis); **Forget** turns them into missing files. A folder whose root is missing or empty at scan time is marked *offline* and skipped instead of having every track marked deleted. Folders can't overlap. Subsonic folder browsing shows one top-level directory per folder once there are several (with one folder, ids and paths are unchanged). New table `music_folders`; `tracks` gains `folder_id` (kept by triggers) and `hidden_status`; new endpoints under `/api/folders`.
- **Moving or renaming a file keeps its history.** A file moved or renamed inside the library (by hand while watch mode runs, or by **Edit tags → apply the path template**) stays the same track: its plays, ratings and playlist matches follow it. Before, a move looked like a deletion plus a new track, and a rename from the tag editor left playlist entries pointing at the old path. Plays are now tied to the track rather than its path (`play_events.track_id`, filled in for existing plays), and an old Subsonic song id keeps working when its track is replaced (`track_aliases`), so a saved play queue survives.
- **Subsonic API works with browser-based apps.** `/rest` now sends CORS headers and answers the browser's preflight request, so web clients such as Feishin's web version can connect from another address, as they do with Navidrome. The origin is `*` with no credentials, which is safe because the API uses no cookies (every request carries its own credentials). The web UI's `/api` is unchanged and stays same-origin. The README also explains the shared sign-in lockout, which can make a correct Subsonic password fail for a few minutes after an app retried a wrong one.
- **Run without Navidrome.** A new **Server mode** on **Settings → Integrations → Navidrome** (or `SERVER_MODE`): **With Navidrome** (companion, as before), **Standalone** (BPM Tagger is your music server through the Subsonic API, and nothing talks to Navidrome, even with a login saved) or **Auto** (the default: with Navidrome when its URL, username and password are set, standalone otherwise, so existing installs behave exactly as before). In standalone the Navidrome settings are hidden, the manual sync buttons answer that Navidrome isn't in use, and the card points out when the Subsonic API is still off. The startup log names the mode. `GET /api/settings` adds `server_mode_effective` and `navidrome_credentials_set`; new `POST /api/settings/server-mode`. First step of [the user-libraries plan](docs/plans/users-and-libraries.md).
- **ListenBrainz scrobbling, without Navidrome, with a token per account.** Every counted play (built-in player and Subsonic apps) goes to ListenBrainz in the background, with artist, title, album, duration and ISRC; Subsonic "now playing" is forwarded too. Each account sends with **its own** token, to its own profile: the admin sets theirs in **Settings → Integrations → ListenBrainz**, members on a new **Account** page, and the admin can set a player account's from the Settings card, which lists every account's status and last error. An account without a token sends nothing; the guest login never sends. A failure never affects the play or its count: unsent plays wait and go out after the next successful one, and a rejected token keeps them waiting until it is fixed. **Export past plays** sends an account's earlier history as an import in batches and never repeats a play already sent. Env vars `LISTENBRAINZ_ENABLED` and `LISTENBRAINZ_TOKEN` seed the admin's link on first start. *Beta testers:* the install-wide token from v2.22.0-beta.1/2 moves to the admin's account once, and `LISTENBRAINZ_OWNERS` / **Whose plays** is gone (with `all`, other accounts now need their own token; the startup log says so). New table `account_links`; `play_events` gains an additive `lb_state` column; new endpoints under `/api/account/listenbrainz` replace `/api/settings/listenbrainz*`.
- **One Listen entry in the sidebar.** The sidebar and the phone menu no longer list Run and Listen separately: there is a single **Listen** entry (it stays lit while you're on Run), and the **Run | Listen** switch on the page takes you between them. Home's run cards, the Cadence page's "Open in Run" and the installed app's start page still open Run directly. Player logins keep their own Run and Listen tabs.
- **Listen keeps its shape during a preview.** Starting a preview from Related tracks and coming back to Listen used to leave a page with no cover, no waveform and rating buttons that pointed at the clip. The cover now stays on the track that will resume, the title shows a **Preview** tag with a **Back to …** button that ends the preview, and rating and dislike are hidden for the clip.
- On a phone, the cover no longer touches the Run | Listen switch above it, and the lyrics button stays with the other controls instead of wrapping (the Source | Similar pill is the one that drops to its own row).
- **Internal:** the Run | Listen switch slot's type is defined once (`ModeSwitchSlot`) instead of in both pages. The rest of the merge plan's clean-up turned out to be already done (Run and Listen share one set of layout CSS) or not worth a rewrite (their remaining differences are real behaviour).
- **Radio survives a run, and Listen shows what's saved offline.** Going from Run back to Listen now keeps Radio going from the playlist (or the library) the run was drawing from, instead of falling silent at the end of the queue. While a tempo lock is on, the queue header reads "radio tops up with tracks that fit the pace". And when tracks are saved for offline use, Listen's queue shows one quiet line, "10 tracks saved offline · 82 MB"; it isn't there when nothing is cached.
- **Run and Listen are one page with a switch.** A **Run | Listen** switch now sits beside the page title (a full-width row at the top on a phone), so you can flip between the cadence player and plain listening without going back to the sidebar. Going from Run to Listen releases the tempo lock and keeps your queue playing at normal speed; going from Listen to Run asks what to do with it (below). `/run` and `/listen` are still the same addresses, so bookmarks, the installed app's start page and Home's cards work as before. Player accounts and the guest login keep their own Run and Listen tabs and don't get the switch.
- **Switching from Listen to Run asks what to do with your queue.** With music playing, a short dialog offers a pace (your four presets) and two choices: **Build a queue for this pace** (the song that's playing carries on, the rest is replaced with tracks that fit, starred first, with how many are ready) or **Keep this queue and stretch it** (it says how many of your tracks can reach the pace; the others stretch as far as your limit allows and show the ⚠ they always do). It remembers your last answer and always asks, so repeating a choice is one tap on **Start**. With nothing queued, or a tempo lock already on, it just opens Run.

- **Home picks up where you left off, and shows your recent runs.** When a run or listening queue is waiting, a **Resume** card leads the page: the track, the preset and your place in the queue ("Easy 155 · track 14 of 38"), a Resume/Pause button, and a link to Run or Listen. It reads the player's own queue, so it follows the account's synced queue across devices. Below the run cards, **Recent runs** lists your last three from the run journal (when, how long, average cadence, target, source), and **All runs** opens the full journal on Stats.
- **The Run page's presets show how many tracks are ready.** Each preset button reads, for example, "Easy · 214 ready · 155", counted for the source you've picked (a playlist or the whole library), so you can see before you start that 175 has almost nothing to run to. A preset with nothing ready reads "0 ready" rather than hiding. Named player accounts don't see the numbers (the server doesn't share them with those accounts), and the buttons look as before.
- **Internal:** Home, Playlists and Run now share one run-readiness query and helper, so the three always agree.
- **Internal: Run and Listen share their player chrome.** The cover glow, lyrics drawer, waveform strip, previous/play/next buttons, queue card and the audio-time/waveform/glow wiring now live in one `PlayerShell` module and a `usePlaybackSurface` hook instead of being written twice. Nothing changes on screen: the two pages' rendered HTML was compared before and after across 45 states (empty, playing, paused, locked, offline, buffering, kiosk, guest, lyrics open, queue tab, desktop and phone) and is identical. First step of merging them into one player.

- **Albums is a cover grid that knows your pace.** The Tempo strip sits on top, and each cover carries a badge with how many of the album's tracks fit ("3 of 14 fit", or "1 half-time" when every match is a half/double-time one), with a thin bar for the share that fits. With a tempo set you see the albums that have something at that pace, best fit first, and **All albums** brings the rest back; without one it's A–Z with each album's average BPM. There's a sort menu (most tracks that fit, A–Z, most tracks), the tempo you pick follows you between **Tracks**, **Artists** and **Albums**, and the grid is two columns on a phone. `GET /api/albums` accepts `bpm`, `bpm_tol` and `bpm_cadence` and then adds `fit` and `fit_folded` to every album; existing fields are unchanged.
- **Artists shows who has music for your pace.** Each artist gets a small tempo mix (their tracks between 70 and 190 BPM) with your current tempo window lit, and a count of how many of their tracks fit ("12 of 61"). The Tempo strip from the Library now sits on this page too, and the tempo you picked follows you between **Tracks** and **Artists**. With a tempo set you see the artists that have something at that pace, best fit first, with **All artists** one click away; without one it's an A–Z list with each artist's average BPM, a sort menu (A–Z, most tracks, most that fit) and a letter rail for long libraries. `GET /api/artists` gains `mix` and `mix_range` on every artist, and accepts `bpm`, `bpm_tol` and `bpm_cadence` to add `fit` (the same window rule the track table uses); existing fields are unchanged.
- **The Library's tempo filter is a chart.** A **Tempo** strip above the table shows your whole library's BPM histogram with the current window lit. Click a bar to centre the window there, tap a run preset to jump to its cadence, or type an exact BPM and allowance as before; **Any** clears it, and the readout says how many tracks fit. The half/double-time switch lives in the strip, and the bars it brings in are drawn softer than direct hits. On phones the strip keeps the chart and presets and drops the number boxes. Same URL parameters as before, so saved links keep working.
- **A calmer track table.** The detector column is gone (it's on the track page), the green **ok** badge is gone (only review, error, locked and decode problems show), a play count of zero reads as a dash, and the queue / play-next / add-to-playlist buttons appear when you hover a row (always on touch screens), leaving the title more room. The folder line only shows for files with no artist or album.
- **Four filters on the toolbar, the rest under More filters.** **All**, **Starred**, **Unrated** and **Review** stay put; star thresholds, **Disliked**, **Locked**, **Problems**, **No ISRC**, **No playlist** and **Deleted** moved into a popover that names the active one on its button. The filter row no longer overflows on desktop.
- **Fixed: the Plays and Rating columns were swapped.** Star ratings sat under the *Plays* header and play counts under *Rating*. **Fixed:** on a phone the rating stars showed up in the track list (squeezing the status onto a second line) even though that column is meant to be hidden there.
- **A Home page: pick a pace and go.** The first item in **Play**, and where the browser now lands (it used to open on the library table; the page you last had open still wins, and the installed app still starts on Run). A card per run preset shows how many tracks are ready at that cadence and opens **Run** already set to it, with a **Custom** card for any other cadence. **Needs attention** lists tracks waiting for a BPM check, files with decode problems and a scan in progress, and is hidden when there is nothing to do. With nothing analysed yet it offers to start a scan instead. Admin and guest only; the player kiosk is unchanged. Built from existing data, so no server change.
- **The sidebar is grouped by what you want to do.** **Play** (Home, Listen), **Library** (Library, Playlists, Cadences), **Maintain** (BPM Review, Duplicates, Stats) and **System** (Settings, About); a member sees Play, Library and About. Same pages and addresses as before; Stats moved next to the tagging pages and Run and Listen moved out from under Library. The mobile menu follows.

## v2.21.1 — 2026-11-14

**The dashboard stats feed reaches the stable image.** It shipped only in v2.20.0-beta.6, so stable users (and Glance widgets pointed at it) got a 404. No other changes.

- **A read-only stats feed for dashboards.** Set `STATS_API_TOKEN` and `GET /api/stats/summary` returns flat JSON for a Glance-style `custom-api` widget: library totals (tracks, artists, albums, size in bytes, minutes), tagging state (analysed, pending, errors, needs review), and listening from the play journal across all accounts: plays, minutes and distinct artists for this week, month, year and all time (Europe/Lisbon calendar, weeks from Monday), plus the month's top artist and track. `?owner=` limits it to one account and `?by_owner=1` adds a per-account breakdown. It has its own bearer token (a login session does not open it and the token opens nothing else), answers 404 while the variable is empty, and locks an address out after ten wrong tokens in a minute. See the README's "Stats feed for dashboards".

## v2.21.0 — 2026-11-04

**The shared guest login starts its retirement, and members get a cleaner library.** No breaking changes: an existing `RUN_PASSWORD` keeps working this release. The Settings page is now built from one component per section (no visible change).

- **The shared guest login (`RUN_PASSWORD`) is being retired.** It is one nameless password, so everyone using it shares one bucket of ratings and runs, and named players can now have the whole library too. An existing guest login keeps working in this release, but a new one can't be switched on, and startup logs a warning while `RUN_PASSWORD` is set. **Settings → People & security → Convert to a named player** creates a whole-library player (default name `guest`) with the **same password** and turns the guest login off; people then sign in with that username. Remove `RUN_PASSWORD` from your environment afterwards. "Players stay signed in for" now shows whether or not a guest login exists, since it applies to every player.
- **Members see only the listening filters in the library** (All, ratings, Starred, Disliked). Review, Locked, Problems, No ISRC, No playlist and Deleted are admin tools; the server ignores them for other accounts too.

## v2.20.0 — 2026-11-04

**Request missing tracks from Music Grabber, member accounts, and a reorganised sidebar and Settings.** No breaking changes; the players table gains a `role` column on first start.

- **Request missing tracks from Music Grabber.** Connect a Music Grabber in **Settings → Music Grabber** (or `MUSIC_GRABBER_URL` + `MUSIC_GRABBER_API_KEY`; the key needs Music Grabber 1.6's `request` scope). A playlist's missing rows then get a **Request** button, and the page gets **Request N missing**. Related-panel tracks that aren't in your library get one too. Each row shows the request's state: *requested*, *downloading*, *needs a choice* (a link to Music Grabber's Inbox), *downloaded*, or *failed* with a Retry. The file arrives through the music folder as usual; once it's in the library, the playlist row turns *have* without waiting for a sync. The admin and members can request (`MUSIC_GRABBER_MEMBERS_REQUEST=false` keeps it to the admin), and requests show in Music Grabber's queue as "requested by BPM Tagger for <account>". Nothing changes until it's connected.

- **Members: a new kind of account between the admin and the kiosk.** Settings → Player access → People can now create a **member**: the regular app without the admin tools. A member browses the library, artists, albums and playlists, plays, rates and dislikes (their own ratings, like a player), and sees the Related panel, but can't scan, edit tags, artwork or playlists, review BPMs, resolve duplicates, or open Stats and Settings. It's enforced server-side with the same default-deny list as the kiosk. Use it instead of sharing the admin login, which mixed everyone's ratings into one account. Changing an account's kind signs it out.
- **A named player can be given the whole library.** Named player users used to be limited to their playlists, so the only full-library non-admin login was the shared, anonymous Guest password. Each player now has a **Whole library** switch (off by default, so existing accounts are unchanged). Subsonic apps follow the same rule.
- **Settings is split into tabs**: General, People & security, Library & scanning, Playback & Run, Integrations (Navidrome, Music Grabber, Subsonic, notifications) and Maintenance, instead of 21 sections on one long page. The open tab's sections are listed under it, a link to a section (such as Run's "Settings" link) opens the right tab, and `?tab=` reopens one directly.
- **The sidebar is grouped by what you do**: **Play** (Run, Listen), **Library** (Browse, Playlists, and Cadences, which used to be reachable only from the Playlists page), **Tagging** (BPM Review, Duplicates) and **System**. Members see Play, Library and About, and no scan controls.

## v2.19.0 — 2026-10-25

**The music grabber has moved out of BPM Tagger.**

Spotify playlist watching and downloading is no longer part of this project. It now lives in a separate project, **Music Grabber**, with its own releases, so BPM Tagger can stay focused on the tagger and the player. Music Grabber is published as a Docker image, [`gatoserio/music-grabber`](https://hub.docker.com/r/gatoserio/music-grabber) on Docker Hub. Nothing here changes for you if you never turned the grabber on, and if you did, upgrading is safe: your settings, playlists and database are left as they are.

- **BREAKING for grabber users: the music grabber is gone from BPM Tagger.** Spotify playlist watching and downloading now lives in a separate project, **Music Grabber**. Navidrome stays the server of record, and BPM Tagger still picks up new files from the music folder (watch mode), BPM-tags and indexes them. Gone from the UI and API: the **Add Music**, **Suggestions**, **Queue** and **Inbox** pages, connecting Spotify, adding or syncing Spotify playlists, **Download missing**, the grabber block on **Stats**, and **Settings → Grabber** (a small **Library** section keeps the tag-index toggle and the public URL). Everything else is untouched: the BPM engine, Run, Listen, Navidrome and Local playlists (compare / merge / split), the Related panel with Deezer previews and the artist catalog browser, lyrics, artwork, ratings, and the Subsonic API.
- **Re-analyse, tag reindex, hash refresh and loudness re-measure show in the activity list too.** They run inside the request, so the sidebar used to say nothing while they worked; each now appears (for example *Re-analysing Song.mp3*) until it finishes. The list refreshes every few seconds, so a job that takes about a second may finish before it is drawn.
- **The scan card no longer says Idle while new files are being analysed.** In watch mode the watcher analyses files that land in your music folder without starting a scan, so the sidebar card stayed on *Idle*. It now shows *Analyzing*, the batch count, a thin bar and the file in progress. It is read-only: there is nothing to pause or stop, so the Stop button can't end watch mode by accident.
- **A background-activity list under the scan card.** Loudness measuring, waveform building, lyrics and ISRC bulk fills (with a count and bar once they know their total) and Navidrome syncs, manual or scheduled, now show up while they run and disappear when they finish. On a small screen the top-bar dot pulses and the menu lists them. Admin only. New endpoint `GET /api/activity`; `/api/progress` gains `watching`, `batch_total`, `batch_done` and `batch_file`.
- **BREAKING for grabber users: the music grabber is gone from BPM Tagger.** Spotify playlist watching and downloading now lives in a separate project. Navidrome stays the server of record, and BPM Tagger still picks up new files from the music folder (watch mode), BPM-tags and indexes them. Gone from the UI and API: the **Add Music**, **Suggestions**, **Queue** and **Inbox** pages, connecting Spotify, adding or syncing Spotify playlists, **Download missing**, the grabber block on **Stats**, and **Settings → Grabber** (a small **Library** section keeps the tag-index toggle and the public URL). Everything else is untouched: the BPM engine, Run, Listen, Navidrome and Local playlists (compare / merge / split), the Related panel with Deezer previews and the artist catalog browser, lyrics, artwork, ratings, and the Subsonic API.
- **Upgrading is safe.** `GRABBER_ENABLED`, `SPOTIFY_*`, `DEEZER_*`, `MONOCHROME_*`, `PROVIDER_ORDER`, `OUTPUT_FORMAT`, `GRAB_WORKERS`, `GRAB_DRY_RUN`, `AUTO_ACCEPT_THRESHOLD` and `ASK_THRESHOLD` are ignored (`GRABBER_ENABLED=true` logs one startup warning). Old keys in `settings.json` are left in place, not read. Spotify playlists added earlier stay as **static playlists** — playable, no longer synced. The grabber's database tables are left alone and never dropped.
- **Spotify is no longer a source for cover, metadata or ISRC lookups.** Image search, **Find metadata** and **Find ISRC** use Deezer (and MusicBrainz for ISRCs), all keyless. The ISRC lookup no longer needs a Deezer ARL: it uses Deezer's public search.
- **`SYNC_INTERVAL_MINUTES` now covers Navidrome playlists, star sync and play counts** (the Spotify pass is gone). `LYRICS_ENABLED` no longer does anything: it only gated the automatic fetch for downloads. `UI_PUBLIC_URL`, `INDEX_TAGS` and `PATH_TEMPLATE` stay.
- **Smaller image.** `yt-dlp` and `streamrip` are no longer installed.
- **New databases no longer get the grabber's tables** (`grab_queue`, `grab_candidates`, `grab_events`, `oauth_tokens`, `suggestions`). An existing database keeps them exactly as they were, so rolling back to a release with the grabber still works. Playlists no longer show a *queued* state, since nothing downloads from here.
- **Re-analyse, tag reindex, hash refresh and loudness re-measure show in the activity list too.** They run inside the request, so the sidebar used to say nothing while they worked; each now appears (for example *Re-analysing Song.mp3*) until it finishes. The list refreshes every few seconds, so a job that takes about a second may finish before it is drawn.
- **The scan card no longer says Idle while new files are being analysed.** In watch mode the watcher analyses files that land in your music folder without starting a scan, so the sidebar card stayed on *Idle*. It now shows *Analyzing*, the batch count, a thin bar and the file in progress. It is read-only: there is nothing to pause or stop, so the Stop button can't end watch mode by accident.
- **A background-activity list under the scan card.** Loudness measuring, waveform building, lyrics and ISRC bulk fills (with a count and bar once they know their total) and Navidrome syncs, manual or scheduled, now show up while they run and disappear when they finish. On a small screen the top-bar dot pulses and the menu lists them. Admin only. New endpoint `GET /api/activity`; `/api/progress` gains `watching`, `batch_total`, `batch_done` and `batch_file`.
- **Internal:** `matching`, `tagging` and `path_template` moved out of `grabber/` to the package root; the Related endpoints moved from `web/api/suggestions.py` to `web/api/related.py`; a layering test now fails if any module imports the removed `bpm_tagger.grabber` package.

## v2.18.2 — 2026-10-09

- **Delete a track from its page (admin only).** The track-detail page has a **Delete track** button, shown only to admin accounts. It asks first, then moves the file to the trash folder (recoverable until you empty it in Settings), marks it deleted and asks Navidrome to rescan, the same soft delete the Duplicates page uses. A locked track refuses with a message to unlock it first. Player accounts can't delete: the server refuses the request, not just the UI.
- **A note when Deezer doesn't have the ISRC.** When a track has an ISRC but Deezer's catalogue doesn't (or lists it as unstreamable from your account's country, or the lookup couldn't reach Deezer), the item now says so — "ISRC … isn't in Deezer's catalogue; searched by title instead" — on the Queue row and the Inbox card, and in the item's history. The title search itself already ran as the fallback; the reason just wasn't visible. The note clears when the item is searched again.
- **Missing ISRCs are fetched from Spotify.** A queued item from a Spotify playlist sync that arrives without an ISRC now asks Spotify for it (one `GET /tracks/{id}`; Spotify removed the batch endpoint in February 2026) before searching, so the exact Deezer ISRC lookup and the instant-accept score can apply. Best effort: if Spotify isn't connected or the call fails, the grab proceeds exactly as before.

## v2.18.1 — 2026-10-09

- **Fixed: some tracks had no download candidates even though Deezer has them.** The grabber searched Deezer by free-text "artist title", which misses tracks whose title carries a suffix like "- Radio Edit", "(feat. X)" or "- 2011 Remaster", even though the preview (which resolves the track by ISRC) found them. When a track has an ISRC, the Deezer provider now looks it up by ISRC first, an exact match that auto-accepts, and keeps the text-search results behind it as fallbacks. A track Deezer lists but marks unstreamable from your country still falls through to the text search and yt-dlp.

## v2.18.0 — 2026-10-09

- **Search & grab finds artists too.** Searching now also lists matching Deezer artists above the Spotify tracks, with their fan count and how many of their tracks you own. Click one, or any artist credit on a track result, to open the same artist popup as **Browse Deezer** (top tracks, albums, singles, preview and add to queue). Artist search works even before Spotify is connected.
- **Fixed: Browse Deezer could open the wrong artist.** When several Deezer artists share a name, Deezer sometimes ranks a tiny namesake first. It (and the new artist search) now prefers the most-followed exact match.
- **Fixed: an expired Deezer ARL failed silently.** Grabs logged `Download failed (deezer/…):` with no reason, plus an `Unclosed client session` error. Now the queue item and the log say "Deezer rejected the ARL (expired or invalid)", one high-priority ntfy ping links to Settings (repeated at most every 6 hours), and the grabber stops retrying Deezer for that item and falls back to the next provider. The Settings **Test** button now says whether Deezer rejected the ARL or couldn't be reached, and a new **How do I get my ARL?** section beside the field walks through copying the `arl` cookie from deezer.com. Other failed downloads now include the last error too.
- **1–5 star ratings replace the star, and ratings decide what gets picked.** Rate any track 1–5 stars from the player bar, track page, library, Run queue or the Run journal; the dislike stays as its own button. Run queues, Listen's radio, the shuffle of a playlist or the whole library, and "similar" picks now **draw tracks weighted by your ratings** instead of putting starred tracks strictly first. By default a 5★ track turns up about 6× as often as an unrated one, a 4★ 3×, a 1★ a tenth as often. The Run cadence rule (max stretch) and dislikes stay hard rules: a disliked track is never picked or shuffled in, but playing its album or playlist in order still includes it. The new **Settings → Ratings & picking** section tunes the six weights and a **new songs** setting (unrated tracks you've never played: Never · Less · Neutral · More · Much more), with a live preview of each rating level's share of picks. See `docs/plans/ratings-weighted-picking.md`.
- **Ratings and dislikes are per account.** Each player user rates for themselves and starts from a clean slate, and one account's dislike no longer hides a song from everyone. The shared Guest login (`RUN_PASSWORD`) can't rate and picks without weighting. **Upgrading:** every starred track becomes **4★** and existing dislikes are kept, both as the admin's. ⚠ Behaviour changes: runs no longer fill with starred tracks first (a 4★ track is favoured, not guaranteed), tempo closeness inside the stretch limit no longer orders the queue, and the admin's existing dislikes stop hiding those songs from player users.
- **Stars are now "rated 4★ or more".** Starring from a Subsonic app or Navidrome rates an unrated or lower track 4★, and un-starring drops a 4–5★ track to 3★. Two-way star sync keeps working on that basis.
- **Subsonic apps can rate.** `setRating` and `userRating` are supported (songs, per account), and `getRandomSongs`, `getSimilarSongs` and the "Run · preset" playlists are weighted by the caller's ratings and skip the caller's dislikes.
- **Optional two-way rating sync with Navidrome.** A new **Two-way rating sync** toggle (Settings → Navidrome, `NAVIDROME_SYNC_RATINGS`, off by default) reconciles the admin's ratings with Navidrome's, on the background sync interval or with **Sync ratings now**. When both sides changed a track, BPM Tagger's rating wins. While it's on, star sync only pushes, so Navidrome's stars mirror your ratings.
- **Library, Stats and the Run journal know about ratings.** The library gains **Unrated** and **Rated ≥ N** filters, a Rating column and a Rating sort. Stats shows each account's rating distribution. A finished run in the journal expands to its tracks, so you can rate what you just ran to.
- **Deprecated: `RUN_PREFER_STARRED` and `RUN_PREFER_FAMILIAR`.** They're replaced by `PICK_USE_RATINGS`, `PICK_WEIGHTS` and `PICK_NEW_FACTOR`, and the Settings toggles are gone. For one release the old variables still apply, with a log warning: `RUN_PREFER_STARRED=false` turns rating weighting off, and `RUN_PREFER_FAMILIAR=true` sets new songs to "less". Saved settings are converted automatically.
- **Resume on another device.** Subsonic apps can save and restore the play queue and position per account (`savePlayQueue` / `getPlayQueue`, plus OpenSubsonic's index-based pair, which stays right when a song is queued twice), so you can stop on the phone and continue on the desktop.
- **Artist pages in Subsonic apps have content now.** `getArtistInfo2` returns a biography (MusicBrainz → Wikipedia), similar artists from your library (Deezer), and, when **Fetch artist images online** is on, the artist's photo. It shares the web UI's cache and has an **Artist info** toggle in Settings → Subsonic API. Artist covers in apps also use your own artist images (a custom pick, or `artist.jpg`) instead of the first album's cover.
- **Subsonic apps can fetch missing lyrics.** With the new **Fetch missing lyrics** toggle (Settings → Subsonic API, or `SUBSONIC_FETCH_LYRICS`), a song an app asks lyrics for, but that has none, is looked up on LRCLIB and saved the same way the web UI's fetch saves them, so every app and the web player have them from then on. Off by default because it writes to your files.
- **Fixed: API-key logins could fail in stricter apps.** The OpenSubsonic API-key extension requires a `tokenInfo` method (which user a key belongs to), and it was missing.
- **Connected Subsonic apps, and what they're playing.** Settings → Subsonic API now lists every app that used the API in the last hour: account, app and version, address, when it was last seen, and the track it's playing right now with elapsed time, or what it last played. `getNowPlaying` returns the same data to apps (the admin sees all, a player user sees only its own).
- **Fixed (beta.1): playback could stop while an app loaded cover art.** Apps like Feishin request dozens of covers at once, and every `getCoverArt` re-decoded and resized the full embedded image. That kept all of the server's threads busy, so the app's next audio request waited in the queue ("Task queue depth" warnings in the log) and playback stalled. Covers are now resized once per size and cached under `/data/subsonic_covers`, JPEGs are decoded at reduced scale, and at most two first-time resizes run at once (beyond that the original image is sent straight away). The server also runs 24 threads instead of 12 while the Subsonic API is on (`UI_THREADS` to override). With 60 large covers requested at once, an audio request made mid-burst now starts in about 0.1–0.26 s instead of 0.6–1 s on a desktop, and a NAS CPU gains proportionally more.
- **Optional Subsonic API.** With `SUBSONIC_ENABLED=true`, BPM Tagger serves the Subsonic / OpenSubsonic API at `/rest`, so apps like Symfonium, Feishin or DSub can browse, search, stream, star and scrobble your library straight from it, with the detected BPM in every song. It uses its own credentials: an API key and/or a generated Subsonic password, created in the new **Settings → Subsonic API** card, stored separately from the web login and never readable back. Failed attempts count toward the same lockout as the web login. Off by default; when off, `/rest` doesn't exist. Covers browsing by tags and by folder, search, playlists (Local ones editable; Spotify and Navidrome mirrors read-only), synced and plain lyrics, similar songs (same artist, then nearby tempo) and top songs, streaming with range requests, cover art, stars and scrobbles. **Player users** can get their own Subsonic credentials and then see only their playlists' tracks, the same rule as Run mode. Each **Run preset** shows up as a read-only "Run · Easy (155 BPM)"-style playlist of tracks within 4 % of its tempo, so a Subsonic app can play a cadence-matched list at native speed. Optional **on-the-fly transcoding** (`SUBSONIC_TRANSCODE`, ffmpeg to Opus or MP3) serves a lower bitrate when an app asks for one, with at most 4 transcodes at once. `startScan` starts BPM Tagger's own scan. Genres (browse, songs by genre, albums by genre), and album and artist stars, are supported too. Album lists come from a precomputed index kept current by database triggers while the API is on: about 6× faster than aggregating on the fly at 50,000 tracks (`docs/plans/subsonic-api.md`).
- **Similar tracks from your own library.** The player's Similar panel now has a **From your library** section above the Deezer results: offline picks that are always playable, starting with the same artist and then tracks at a similar tempo. During a run, the tempo band follows the run's cadence, so everything offered fits the run. Listen's **radio** gains a **Similar** mode next to **Source**: it keeps any queue going with tracks like the one playing, with no playlist needed. Subsonic's `getSimilarSongs` uses the same rule. Also fixed: the Similar panel's **Queue all** used to add only the last track of the batch; it now adds them all.
- **Genres are now read into the library.** The tag index stores each file's genre tag, split into individual genres ("House; Techno" is two). On the first start after upgrading, the tag index re-reads every file's tags once to fill them in. This is a quick metadata read with no audio analysis, and it doesn't change any BPM.
- **The core runs without the optional layers.** BPM detection, tag writing and the database no longer depend on the web UI, grabber, Navidrome or ntfy code, at runtime or at import time. `requirements-core.txt` lists what the core needs (librosa, numpy, mutagen, soundfile, watchdog, pyloudnorm); `requirements.txt` still installs everything, so the Docker image is unchanged. A new CI job installs only the core list and runs the core tests, plus two guards: one that scans a real file with every optional package blocked, and one that fails if a core module imports an optional layer at module level. See `docs/plans/core-decoupling.md`.
- **Headless scans skip waveforms.** Waveform peaks feed only the web UI, but every scan computed them, which is a second full decode per track. The new `COMPUTE_WAVEFORMS` setting (`auto` / `true` / `false`, also in **Settings → Scan**) defaults to `auto`, which computes them only when the web UI is on, so Docker setups with the UI behave exactly as before. Tracks without stored peaks are still computed on demand when played, and a **Fill missing waveforms** back-fill appears in Settings when any are missing.

## v2.17.5 — 2026-09-23

- **A re-analysis now reaches Navidrome.** Navidrome detects changed files by modification time, and `PRESERVE_MTIME` deliberately restores the mtime after every tag write — so the quick rescan the app triggered saw nothing changed and skipped every file. After an incremental pass that's correct (only genuinely new or changed files were touched), but after a forced re-analysis it meant rewriting every tag in the library and Navidrome reading none of them. A forced scan (`scan_all` / `watch_all`), `scan_review` and `retry_errors` now ask for a **full** Navidrome scan; incremental scans, the watcher and the grabber still ask for a quick one, since a full scan of a large library is expensive and pointless when the mtimes genuinely changed.

## v2.17.4 — 2026-09-23

- **The library flags tracks whose analysis was degraded by a decode problem.** A truncated download can still produce a plausible BPM: one track here scored 128.1 at 0.92 confidence off the single analysis window that had audio, because the file stops 40% of the way in — and nothing in the UI hinted at it. `status='error'` only catches total failures, so a partly-unreadable file looked perfectly healthy. Analysis now records decode problems (some or all analysis windows decoding to nothing, or a detector unable to decode at all) and the library shows them: a **Problems** filter pill with a live count, a **decode** badge on the row and track page with the specifics on hover — *"2 of 3 analysis windows decoded to nothing"* — and a matching Stats card. These are not errors and the track still plays; they mean the tempo rests on less of the file than usual, which usually points at a damaged or truncated download.
- **m4a files no longer end up advertising two different tempos.** BPM lives in two places in an m4a: the standard `tmpo` atom and, on many downloads, a freeform `----:com.apple.iTunes:BPM` one. Only `tmpo` was being written, so a file that arrived with both kept a stale value in the second — and readers disagree about which wins, so the same file could report 128 to one tool and 85 to another. Any existing freeform atom is now kept in step; none is added to a file without one. **Run `MODE=scan_all` once to correct files tagged by earlier versions.**
- **A failed tag write is no longer reported as a success.** The scanner ignored `write_bpm_tag`'s return value, so a file whose tag never landed was still counted and logged as tagged. It now logs a warning naming the file.
- **Docs:** the README covers installing the UI as a desktop app on Windows, macOS and Linux (Chrome/Edge, or Safari's *Add to Dock*) — and why there is deliberately no Electron or Tauri build.

## v2.17.3 — 2026-09-22

- **`.m4a` and `.aac` files can be analyzed again.** librosa used to fall back to audioread (and so ffmpeg) for anything libsndfile couldn't decode. That fallback was deprecated in librosa 0.10 and **removed in 1.0** — and with `librosa>=0.10.0` unpinned, the rollover silently broke every AAC file in the library: `Error opening '…': Format not recognised`, with no BPM, no loudness and no waveform. Decoding now goes through `bpm.audio.load_audio`, which tries libsndfile first and shells out to **ffmpeg** (already in the image) for whatever it refuses — so a future librosa release can't decide which formats work. Affected files are re-analyzed on the next scan; `MODE=scan_review` picks up the ones that errored.
- **DeepRhythm is running again.** The CNN had been failing on every single track with `'NoneType' object has no attribute 'to'`, so the `:full` image was quietly doing the work of the slim one. Same root cause: DeepRhythm's `predict()` loads the file with librosa itself, so it inherited the AAC gap, and a failed load returned `None` straight into a tensor call — an error that named nothing useful. It is now handed already-decoded samples, so it reads every format the rest of the pipeline can. Tracks shorter than its 8-second analysis window are skipped cleanly instead of raising the same opaque error.
- **The Spotify sync stops tripping over Local playlists.** The grabber's sync loop pulled every enabled playlist regardless of source and handed each to a Spotify-only sync, so each pass logged `Spotify GET /playlists/None → 400 Invalid base62 id` for every Local playlist and parked it in the last-error field, where the UI reported it as a Spotify problem. It now asks only for Spotify-sourced playlists, and skips any row without an id as a backstop.
- **A failed Docker Hub overview sync is now visible.** The sync step runs with `continue-on-error` so it can't fail a publish whose images already shipped, but GitHub reports a failed step's *conclusion* as success — so a 403 went unnoticed and the overview sat several releases out of date. The publish now reads back what Docker Hub actually serves and raises a red annotation when it doesn't match, without failing the run.

## v2.17.2 — 2026-09-22

- **Shuffle actually shuffles the first track.** Every "Shuffle" button — Listen's whole-library and playlist sources, and the Play / Shuffle / Add trio on Tracks, Artist, Album, Playlist and Cadence — pinned the first track of the list to the head of the queue and shuffled only the rest. That behaviour is right for "play from *this* row, shuffle the remainder", but the shuffle-all buttons were passing row 0, so the opening track was never in the draw: a whole-library shuffle always started with the alphabetically-first artist's first track, and the Tracks page always started with the most recently analyzed one. Anchoring is now opt-in, and a plain shuffle draws from everything. Run mode was never affected — it shuffles server-side.
- **Smaller upgrades.** The published images had no layer cache, so every release rebuilt the apt and pip layers from scratch and gave them new digests even when nothing in them had changed — a two-file bugfix meant re-pulling the whole ~420 MB image. Builds now reuse a registry layer cache, so future upgrades should pull only the app code. This release still pulls in full (it seeds the cache); the saving starts with the next one. The Docker Hub overview has also been trimmed to less than half its size, well clear of the 25,000-byte cap it was 222 bytes away from.

## v2.17.1 — 2026-09-22

- **`PRESERVE_MTIME` is now respected by the metadata editor too.** Saving tags from the track editor (and setting an ISRC, and embedding cover art) wrote through a code path that had no mtime handling at all — it came from the grabber, where the files are brand new and the timestamp doesn't matter — so every manual edit bumped the file's modified time even though BPM and lyrics writes preserved it. All of them now restore the timestamps like the rest of the app, and the behaviour is covered by tests. Thanks to [@saschabrockel](https://github.com/saschabrockel) for the precise report ([#5](https://github.com/PauloJf/BPM-Tagger/issues/5)).
- **The update check stops crying wolf.** It compares the running version against GitHub's latest release with a plain string match, so *any* difference read as "a newer version is available" — including a build **ahead** of the newest published release, which is what everyone saw while the releases page sat nineteen versions behind Docker Hub. The comparison is now numeric, and a build ahead of the latest release reads as up to date. Also reported in [#5](https://github.com/PauloJf/BPM-Tagger/issues/5).
- **GitHub releases are published automatically again.** Every release from v2.7.1 to v2.17.0 has been backfilled onto the releases page with its changelog notes, and the publish workflow now cuts a tagged GitHub release — notes taken from `CHANGELOG.md` — right after the Docker images land. CI fails the build if the current `VERSION` has no changelog entry, which is how v2.11.3 and v2.13.0 shipped undocumented; both now have entries.

## v2.17.0 — 2026-09-09

**The players show the beat.**

- **Beat-paced equalizer bars** — the classic "now playing" bars, but bouncing in time with what's actually audible: the locked cadence in Run mode, the track's native BPM otherwise (very fast cadences fold down an octave so the bars never flicker). They appear beside the title in the **floating mini player** and on the **current queue row** everywhere a queue is shown (player-bar drawer, Listen queue panel, Run queue). Paused, the bars freeze into a dimmed static pose; with *reduce motion* enabled they stay still entirely. Pure CSS — deliberately tempo-synced rather than audio-reactive, since a live audio analyser would route playback through a Web Audio context that browsers can silence in the background (mid-run, on a locked phone).

## v2.16.2 — 2026-09-02

- **iOS no longer zooms in when you tap an input field.** In the installed PWA, iOS auto-zooms any form control rendered under 16px and never zooms back out on blur — leaving the page stuck zoomed with the player bar unpinned until you pinch out. Form controls now render at ≥16px on touch devices, and on iOS (only) the app adds `maximum-scale=1` to the viewport at runtime, which iOS applies solely to that focus auto-zoom — manual pinch-zoom keeps working everywhere, and Android is untouched.

## v2.16.1 — 2026-09-01

- **Password managers can fill the two-factor code again.** The 2FA step used to *replace* the sign-in form with a lone code field. A password manager only fills a one-time-code input as part of filling a login form, so with no username or password field beside it — and the field appearing only after the manager had already run its fill — Bitwarden and friends never populated it. The code field now sits in the same form as the username and password, which stay mounted, so a fill on the second step works.

## v2.16.0 — 2026-09-01

**The admin account can have a name, so password managers stop complaining.**

### Optional admin username

- The admin login can now have a **username** — set it in **Settings → Admin sign-in** or with the `UI_USERNAME` env var. Password managers dislike a password-only form; giving the account a name means they can save and autofill a proper username + password pair.
- The username is an **identifier, not a second secret**: the password (and 2FA, if enabled) still does all the authenticating, matching is case-insensitive, and **signing in with a blank username keeps working**, so configuring one can never lock an admin out.
- Admin and player-user names can't collide in either direction — creating a player with the admin's name is rejected, and so is taking a player's name for the admin.
- Defaults are unchanged: with no `UI_USERNAME` set, the login is password-only exactly as before.

## v2.15.0 — 2026-08-29

**Multi-artist credits now link to every artist involved, and the queue actually feels like a queue.**

### Multi-artist track & artist linking

- A track credited to more than one artist (e.g. `Argy, SOLANCE`) used to only match whichever name matched the raw tag exactly, so a featured or collaborating artist never had a page listing it. Individual credits are now split (on `,`/`;`/`/` — real act names like `Chase & Status` are left intact) into a `track_artists` index, kept in sync on every scan, tag edit, and grab; every credited artist gets a real, working artist page, and existing libraries are backfilled once on upgrade.
- Fixed a related bug in the grabber's `normalize_artist()` matching key: it used to split on bare `x`/`and`/`ft`/`with` wherever they appeared, even mid-word — `Axwell` normalized to `A` + `well`, `Andrew` lost its `and`. Could cause real match misses in Spotify sync and duplicate detection; existing stored keys are recomputed once on upgrade.

### Queue actions everywhere

- Artist, Album, and Tracks pages only had **Play** / **Shuffle** (both replace the queue) — no way to add to what's already playing. All three, plus Playlist detail and Cadence, now share one **Play / Shuffle / Add to queue** control.
- Each row's own add-to-queue button now reflects whether the track is actually queued — a checkmark once it's in, click again to remove it — instead of looking the same before and after the click.

## v2.14.0 — 2026-08-15

**Playlists learn set operations, and Run mode gets a memory.**

### Playlist compare, merge & split (local-first)

- **Compare** — diff any two playlists into *both / only in A / only in B*. Tracks are matched by library file, then ISRC, then normalized artist+title (the same identity clustering the Duplicates page uses), so the same song in two different files still counts as *both*. Each bucket can be saved into a Local playlist with the familiar *added / already there / not in library* report.
- **Merge** — combine up to 25 playlists into a Local playlist (existing or created inline), deduped by the same identity chain, with per-source reporting. Large merges are written in chunks so a huge union never holds the database lock.
- **Split** — turn one playlist into Local playlists **by cadence** (one per run preset, using the *exact* run-queue eligibility rule — octave fold + your max-stretch limit; the dialog previews per-preset counts first) or **by artist** (groups of 3+). Outputs are named `<playlist> · <preset/artist>` and re-running tops them up idempotently.
- All three are admin-only and local-first: they never write back to Spotify or Navidrome.

### Playlist stats & play counts

- Every playlist detail page opens with a **stats strip**: matched runtime, a mini BPM histogram, total plays with the top played tracks, per-preset runnable counts (the same numbers as the playlist cards, computed by the same code), and when the playlist last changed.
- The library Tracks table gains a sortable **Plays** column (most → least → default), playlist rows show per-track play counts, and **Play all** queues exactly the sort on screen.
- The BPM histogram (Stats page and the new strip) now draws its x-axis from the data's actual range instead of a fixed 60–200 scale.

### Run journal & per-account stats

- Every tempo run is recorded as a **journal entry** — date, duration, source (library or playlist), tracks played, average cadence, % of time tempo-shifted — attributed to the account that ran it: admin, the shared Guest login, or a named player user. New additive tables (`runs`, `play_events`, per-account counters); no backfill, so history starts at this upgrade and older listening stays in the all-time totals (an *(unattributed)* bucket appears where material).
- The Stats page gains a **Run journal** card (15 at a time, live runs marked) and an **account filter** on the cumulative Run-mode card.
- Kiosk and player-user runs now count toward run stats at all — previously their stat reports were silently rejected by the player-role allowlist.

### Per-user Listen mode

- The four-level `player_listen_mode` (off / on / default / only) can now be **overridden per named player user** (Settings → Player access → Player users; unset = inherit the global setting). Enforced server-side against the effective mode; the shared Guest login keeps following the global setting.


**Music keeps playing where the network doesn't — and the app reopens where you left it.**

### Offline preloading

- **A service-worker audio cache** — the player's `<audio>` element always streams the same `/audio` URL; the service worker now serves those URLs from a **per-device Cache API store** whenever the track was preloaded (Range-aware 206s, as Safari demands), falling through to the network otherwise. Playback is byte-for-byte identical either way — which is the whole design: the previous preload attempt died on blob-vs-stream source switching, and that switching no longer exists. The app shell and API stay uncached, as before.
- **Automatic look-ahead** — while a queue is playing (Run *and* Listen), the next few tracks (default 5, `PRELOAD_AHEAD` / Settings → Playback, `0` = off) download in full at low priority, so track boundaries and short dead zones stop mattering. Downloads that fall out of the window are aborted; played tracks stay cached until the cap evicts them.
- **Prepare offline** (Run page) — per-preset chips under the BPM presets: one tap builds a queue for that preset's cadence and source and shows the download size (`Steady · 82 MB?`), a second tap downloads it (default 10 tracks, `RUN_PRELOAD_TRACKS` / Settings → Run Mode). The exact queue is **pinned** with the download — queue builds are randomized, so the cached audio is only guaranteed to match a saved queue — and **Start run falls back to the pinned queue when the server is unreachable**, playing entirely from the cache. On phones the chips show before playback starts (the one-screen mid-run layout stays intact); desktop shows them always.
- **Housekeeping** — the cache is capped (default 500 MB, `PRELOAD_CACHE_MB` / Settings → Playback) with the least-recently-touched tracks evicted first; Settings → Playback shows this device's usage with a **Clear** button. Preloading needs **HTTPS** (or localhost) — the Cache API doesn't exist on plain-HTTP origins, where the player simply streams as before. All roles get it, kiosk player users included.
- The old blob-URL run-mode prefetch (`PRELOAD_BLOBS`, disabled since it broke track advance under a tempo lock on real devices) is removed, replaced by the above.

### Reopen the last-used page

- A plain reload always stayed put, but three entries lost your place — all restored now: the **installed PWA** (always launches at `/run`) reopens the page you last had open; the **bare origin** `/` does the same instead of hardcoding the library; and **signing back in after a session expiry** returns to the page you were bounced from instead of `/tracks`.
- Deep links and typed URLs always win — only launcher entries are redirected (`/run?bpm=` links, browser tabs on `/run`, and everything else stay exactly where they point). The kiosk shell restores only within its own routable pages, per the admin's listen-mode setting.

## v2.13.0 — 2026-08-15

**Your music can come with you, even when the network doesn't.**

- **Offline preloading.** A service worker now serves `/audio` from a capped, per-device cache: the player's look-ahead fills it as you listen, and each Run preset gets a **Prepare offline** action that downloads its queue up front. HTTPS-only, since it rides the Cache API. The app shell and API stay uncached by design.
- **The PWA reopens where you left off** instead of always landing on the same page.
- Fixed the Prepare-offline chips appearing in the mid-run mobile layout, where they had no room.

## v2.12.0 — 2026-07-31

**The queue follows your account across devices.**

- **Cross-device player state** — the player's saved snapshot (queue, position in the track, shuffle/repeat, tempo lock, run/listen source, radio) is now also stored **server-side per account**: signing in on another device shows the same queue, positioned where you left off and **paused** (music never starts by itself because another device wrote a queue — one tap resumes). Admin sessions share one snapshot; each **named player user** gets their own; the shared **Guest login** (no account row) keeps today's per-browser behaviour.
- **Snapshot semantics, last writer wins** — every local change pushes (debounced ~2s; the playhead every ~15s while playing, plus a flush when the app is hidden/closed), and opening or foregrounding the app pulls. A device that is **actively playing never adopts** the server copy — it's the freshest truth and overwrites instead. No merging.
- **Sign-out stays device-local** — signing out drops that device's queue (as before) but never wipes the account's server copy, so your other devices keep their queue. Deleting a player user deletes their stored state. **Volume stays per-device** (speakers differ).
- New `GET`/`PUT /api/player/state` endpoint (login-gated, CSRF on writes, 512 KB cap, player-role allowlisted); new `player_state` table (additive migration).

**Listen mobile polish: the cover takes the space, the switcher takes the width.**

- The cover on the mobile Listen screen now absorbs **all** the leftover height instead of stopping at the 240px cap tuned for Run's denser cockpit — no more dead bands above the artwork and below the mode row. It stays a perfect square (capped by the screen width), and on the tallest phones any small remainder splits evenly around it.
- The bottom **Playing / Queue** switcher now stretches to the full content width — two equal, thumb-sized halves inside the page's normal side padding — instead of a small centered pill pair.

## v2.11.3 — 2026-07-29

- **Listen on a phone uses the whole screen.** The cover art now fills the height left over by the surrounding chrome instead of being sized independently, and the bottom mode switcher stretches to the full width.

## v2.11.2 — 2026-07-28

**Listen fits one phone screen — and learns to play the whole library.**

- **Whole-library source** — the Listen picker gains a **Whole library** option for full-access sessions (admin + the shared Guest), playing every track in shelf order (artist → album → disc → track) or shuffled; radio refills from the whole library too. Scoped player users keep seeing only their playlists — enforced server-side, like everything else on this endpoint.
- **One-screen mobile layout** — below 900px, Listen now uses the same no-scroll machinery as Run: the cover absorbs exactly the leftover height, the waveform + transport pin low, and a **bottom Playing / Queue switcher** (bottom rather than Run's top tabs — thumb-reachable, and the two players read differently at a glance) swaps the cover for the queue. The source picker lives in the Queue view mid-playback, the volume row is desktop-only (phones have hardware volume), and the transport stays reachable from both tabs.
- Fixed the kiosk top bar outgrowing its 52px budget when the brand text wrapped beside three tabs — every kiosk page (Run included) scrolled by the difference on narrow phones; the brand now shrinks with an ellipsis instead.
- The hold-then-swap, height-aware cover is now a shared component (`PlayerCover`) used by both Run and Listen.

## v2.11.1 — 2026-07-28

**Listen: the regular music player — and optionally a jukebox kiosk.**

### Listen (`/listen`)

- **A regular (non-cadence) player page** — full-screen now-playing over the same playback engine as everywhere else: cover art with the ambient glow, title/artist (linked on the admin view), the track's BPM pulsing on the beat, a seekable waveform, big play/prev/next flanked by **star** and **dislike**, shuffle/repeat/volume, a lyrics drawer (admin), and the same drag-to-reorder queue as the player bar's drawer (now a shared component). The global player bar hides here — the page is the transport — and offline/buffering states surface above the waveform, as on Run.
- **Play a playlist** in playlist order or shuffled, at native speed. Unlike a run queue, **no BPM is required** — un-analyzed tracks play too. Backed by a new `GET /api/listen/queue?playlist=<id|mine>` endpoint (a playlist's playable tracks, i.e. rows matched to a live library file).
- **Radio mode** — a toggle that keeps the queue topped up from the same playlist as it nears its end: recently queued tracks avoided, the pool recycled once a small playlist is exhausted, disliked tracks never picked. The non-cadence sibling of Run's auto-refill, and it survives a reload with the queue.
- **Run-aware** — an active tempo lock shows a warning chip linking back to Run; starting playback from Listen ends the run cleanly (lock released, refill stopped), exactly like pressing Play anywhere else. The player bar gains an **expand** button that opens Listen as the full now-playing view.

### Kiosk listen mode (`PLAYER_LISTEN_MODE` / Settings → Player access)

- A new four-level admin setting decides what **player logins** (the Guest login and named player users alike) get besides Run mode: `off` — the original Run-only kiosk (default, nothing changes on upgrade); `on` — a **Listen** tab appears next to Run; `default` — Listen is also the kiosk's landing page; `only` — a **pure jukebox**: Listen replaces Run entirely.
- Enforced server-side, not just hidden: `/api/listen/queue` sits in the default-deny player allowlist *and* re-checks the setting per request, so `off` really is off. Named player users see only their associated playlists (with the pooled **All my music** source once they have two or more); admin/guest sessions always have the Listen page regardless of the setting.
- Changeable at runtime — applies on the kiosk's next page load, no restart.

## v2.11.0 — 2026-07-26

**Playlists grow up, and your library learns to answer "what can I run at 165?"**

### Cadence-ready views

- **New `/cadence` page** — every library track you could run at a target cadence, listed closest-first with its `native → folded ×rate` math. It uses the *exact* eligibility rule the run queue uses (octave fold + your **Max stretch** limit), so what it promises and what a run actually queues can't drift apart. **▶ Play** / **⇄ Shuffle** / **+ Add to queue** them at native speed, **save the whole view to a playlist**, or **Open in Run** to run *to* that cadence with the tempo lock engaged.
- **A cadence strip on the Playlists page** — one card per run preset with a live count of how much of your library is runnable at it, linking into the matching cadence view.
- **Per-preset badges on every playlist card** — a quiet `155:11 · 165:8` line showing how much of *that* playlist is runnable at each preset. Clicking one starts a run at that cadence with the playlist preselected as the source. Presets with nothing runnable are omitted, so the line never appears empty.
- **`/run?bpm=` deep link** — the Run page accepts a target in the URL and adopts it, then strips the parameter so a later slider move survives a refresh.
- Two new endpoints behind it: `GET /api/run/ready?bpm=` and `GET /api/run/readiness`. Both are outside the player allowlist (which is default-deny), so they're admin/guest only — players already have the Run page.

### Playlist artwork

- **Cover art in playlist rows** — the embedded art of your own file for tracks you have, the source's own image for ones you don't, and a ♪ placeholder otherwise so the column stays aligned. Follows the global **artwork toggle**, now available in the playlist header: switch it off and the layout is exactly as it was.
- **Local playlists get covers.** Pick one from the built-in Spotify/Deezer image search, paste a URL, or upload a file. With none set, the server builds an automatic **2×2 collage** from the playlist's own tracks — first four distinct embedded covers in playlist order, deduped by album so one album can't fill the grid, degrading to a single cover when there are fewer than four (or when Pillow isn't present, as on the slim image).
- Custom covers are **Local-only** and never touch `image_url`: that column stays the synced sources' CDN URL, so a Spotify or Navidrome mirror keeps its own art and a sync can't clobber a cover you chose.

### Playlist management

- **Rename, describe and pin.** Any playlist can take a **description** and be **pinned** to the top of the Playlists page and the Run source picker — sync never touches either column, so both stick to Spotify and Navidrome mirrors. **Renaming is Local-only**: a synced playlist takes its name from its source and would silently revert on the next sync, so the API refuses it rather than lying.
- **Reorder a local playlist** — drag rows by their grip, or use the per-row **↑ / ↓** buttons on touch. The new order saves atomically (one endpoint takes the complete order, so a client that missed a concurrent change is rejected rather than dropping rows) and is what **▶ Play** follows. Offered only on the plain, unsorted, unfiltered view — reordering a projection of a playlist has no single meaning.
- **Sort and search inside a playlist** — by playlist order, title, artist, BPM or length (unanalyzed tracks last), plus a search box over title/artist/album across both the source's metadata and your library's. Playback follows exactly what's on screen, extending the contract the status tabs already had.
- **Duplicate detection** — rows pointing at the same library file, or sharing an ISRC, are flagged with a count, a ⧉ chip and a **duplicates-only** view. On a Local playlist the row's ✕ is the fix; on a synced one it's informational, since the source owns membership.
- **Save a run as a playlist** — the Run page's queue panel gains a **Save…** action that writes the queue you just ran, in its exact order, into a local playlist you pick or create inline. `POST /api/playlists/<id>/tracks` now accepts `{paths: [...]}` alongside the existing `{path: "..."}` (whose response is unchanged), capped at 500 per request.

## v2.10.0 — 2026-07-26

### Breaking

- **`RUN_TOLERANCE_PCT` and `RUN_FORCE_TEMPO` are removed.** Both env vars, both **Settings → Run Mode** fields ("Match tolerance", "Play everything (force tempo)"), and the Run page's **FORCE TEMPO** toggle are gone. **Max stretch** (`RUN_STRETCH_LIMIT_PCT`, default **15%**) is now the only setting that decides what a run plays.
  - **What to expect after upgrading.** If you had tolerance at its 4% default, your queues get **wider** — anything reachable within ±15% is now eligible, where before only tracks within ±4% of the target were. Tuned it down to 1%? Wider still. To get the old tight matching back, lower **Max stretch** to the value tolerance used to have. Queues will be shorter than your queue size on a small library, which is the honest answer rather than a silently padded one.
  - **Stale config is ignored, not fatal.** `RUN_TOLERANCE_PCT` / `RUN_FORCE_TEMPO` left in a compose file are no-ops (nothing validates them), and leftover keys in `/data/settings.json` are swept out of the config on load. No migration needed, nothing to edit before upgrading.
  - **A stale browser tab is safe too.** A tab that outlived the deploy still appends `?force=1` when building a queue; the server ignores the parameter instead of rejecting the request.

### Why

Match tolerance and max stretch were never two concepts. Both measured the same quantity — the fractional distance of `playbackRate` from 1 — in the same units, just at different stages: tolerance filtered which tracks got queued, max stretch capped how far playback could pull them. Nothing told you ±4% and ±15% were on the same scale.

Worse, **which one actually governed your queue flipped with the force toggle**. Off: tolerance (4%) was stricter than the cap (15%), so the cap never fired — it was inert. On: tolerance was bypassed, so the cap became the real filter, except it applied *after* selection — leaving tracks in your queue that could never reach your cadence, carrying a ⚠. And tolerance 20% with max stretch 15% was a reachable, silently broken configuration.

Max stretch is a real ceiling (past roughly ±20%, browser time-stretching smears transients), so it had to stay. Tolerance was only a preference — and selection already sorts closest-match-first and truncates to your queue size, so the queue was *already* best-matches-first. Tolerance's one remaining effect was making queues shorter than requested, which reads as a bug more often than a feature. With tolerance gone, force tempo had no filter left to bypass.

### Changed

- **Max stretch is enforced twice, consistently.** At **selection** (new): the server drops any candidate whose post-fold deviation exceeds the limit, so nothing unreachable ever enters a queue. At **playback** (unchanged): the client clamps `playbackRate` to the same bound. Ordering is untouched — closest-first, starred-first, familiar-first as configured.
- **The ⚠ "out of reach" badge stays**, because selection only guarantees in-limit *at build time*. Move the target slider without rebuilding, or lower Max stretch under a queue restored from a previous session, and a queued track can fall out of spec. The badge now names the drift ("queued for a different target… rebuild the queue") instead of telling you to raise a limit.
- The run queue header reads `built for 155 BPM · max ±15.0%`, and the **Max stretch** help text in Settings now carries the whole model: how far a track may be pulled, that unreachable tracks aren't queued, and where time-stretching starts to sound artificial.
- The `/api/run/queue` response returns `stretch_limit_pct` in place of `tolerance_pct`, and drops the per-track `clamped` flag and the top-level `forced` flag. The server's old 0.5–2.0 rate guard is gone too: with selection enforcing the limit, every returned rate is in-limit by construction.

### Playlist playback + queue hygiene

- **Play a playlist.** Every playlist's detail page now has **▶ Play**, **⇄ Shuffle** and **+ Add to queue** — it was the only track list in the app you couldn't play, while Album, Artist and Library all had Play all / Shuffle. Details:
  - Only **library-backed** rows are playable (status **have**, with a matched file). Each carries the matched track's **BPM, artist and loudness**, so a playlist queue gets the same **volume levelling** as an album queue rather than playing hot.
  - The actions follow the **status tab** you're on: on **Have** you play exactly the rows you see. On a mixed tab the button carries the playable count — `▶ Play (12)` for a 50-track Spotify playlist with 12 matched — instead of silently playing fewer tracks than the page lists.
  - All three disable, with an explanatory tooltip, when nothing in the playlist is in your library yet.
- **Starting a queue now ends a run in progress** — a bug fix, not just a new rule. Playing an album, an artist, a playlist or the library mid-run used to leave the run's **tempo lock** stretching the new queue onto your cadence, and left the run's **source** pinned — so the mid-run auto-refill kept appending tracks from the *previous* source at the *previous* target, quietly turning your album into a run queue. Both are now released whenever a new queue takes over. **Adding** to a queue is unaffected (**+ Add to queue**, **Play next**, **≈ Similar**), and so is a 30-second **preview**: a run keeps its lock and keeps refilling. To run *to* a playlist, pick it as the Run source — that path is cadence-aware, a raw Play-all isn't.
- **"Enqueue missing" is now "Download missing".** With a play queue on the same page, "queue" meant two unrelated things — one queues audio for playback, the other queues files for download. UI label only: the `enqueue-missing` endpoint is unchanged, so nothing scripted against the API breaks.

## v2.9.0 — 2026-07-26

- **Volume levelling between tracks.** Every track's perceived loudness is now measured during the BPM scan — integrated **LUFS** per ITU-R BS.1770 / EBU R128, the same measure streaming services level to — and the player uses it to bring loud masters down to a **target loudness**, so a hot track no longer blasts you mid-run. Details:
  - Files that already carry a **ReplayGain tag** (beets, Picard, foobar2000, loudgain) have it read from the header instead of being re-measured, so an already-tagged library costs no extra scan time. Opus `R128_TRACK_GAIN` headers are understood too.
  - Levelling only ever turns a track **down** — `HTMLMediaElement.volume` is capped at full, so there is no headroom to boost a quiet track without routing playback through Web Audio. Quiet tracks and unmeasured tracks play untouched.
  - Your **volume slider stays yours**: the levelling is a multiplier on top of it, so the slider still reads 0–100% of *your* chosen level.
  - **Settings → Playback** has the on/off toggle, the target (default **-14 LUFS**, range -30…-5), a measure-during-scans toggle, and a **Measure missing loudness** back-fill that walks everything scanned before this existed (one file at a time, so it won't starve a running scan). A track's detail page shows its loudness and where the value came from (tag vs. measured), with a **Measure loudness** button that re-measures from the audio and ignores the tag — the escape hatch for an old ReplayGain 1.0 tag that reads a few LU off.
  - New env vars: `MEASURE_LOUDNESS`, `NORMALIZE_PLAYBACK`, `LOUDNESS_TARGET_LUFS`. New dependency: `pyloudnorm` (pure Python; numpy/scipy already ship with librosa).

## v2.8.0 — 2026-07-23

- **Player queue drawer gets a text-size stepper, and both drawers gain an XL size.** The queue drawer now has the same **S / M / L** text-size stepper the lyrics drawer had — and both drawers get a new, larger **XL** step (so the S/M/L/XL scale is shared). Your choice is remembered per browser, per drawer.
- **Long artist/album names no longer break the player bar.** A track credited to many artists (e.g. an orchestra + soloists) overflowed the fixed-width title/artist area and overlapped the BPM readout and controls, because the artist line — rendered as a link — wasn't clipping. It now truncates with an ellipsis inside its box, keeping the rest of the bar aligned (the full name is still on the artist link's tooltip and its artist page).
- **Copy a whole playlist into a local one.** Any playlist's detail page — Spotify, Navidrome, or another Local — now has an **"Add all to playlist…"** action that copies every library-backed (**have**) track into a local playlist you pick or create inline. Duplicates are skipped and tracks you don't own yet have no file to copy, so the result is reported as *added / already there / not in library*; queue the missing ones separately with **Enqueue missing** when the grabber is on. Runs in one pass and is safe to repeat (re-copying adds nothing).
- **Add a single track to a playlist straight from any playlist page.** The **"Add to playlist"** button that library and track pages already had now appears on each **have** row of a playlist's detail page too, so you can cherry-pick one track into a local playlist without leaving the page.
- **"No playlist" library filter.** A new filter pill (with a live count) in the Library shows every track that isn't in *any* playlist — Spotify, Navidrome, or Local — making orphaned tracks easy to find and file. Removed (tombstoned) playlist rows don't count as coverage, and the filter also feeds **Play all** / **Shuffle**.
- **Playlist detail chips fixed.** A playlist detail page's header now shows its **have / missing / queued / removed** counts (and the **Export .m3u** button and change-tab list that depend on them) — the detail endpoint had been omitting those counts, leaving the chips blank.

## v2.7.4 — 2026-07-22

- **Player queue & lyrics drawers can be maximized and resized.** The queue and lyrics popovers above the player bar were a fixed size. Each now has a **maximize** button in its header that expands it to a near-fullscreen panel (the player bar stays put; **Esc** or the button restores), and a **drag handle** on the top-left corner to size it exactly how you like — your chosen size is remembered per browser. On phones the drag handle steps aside and maximize becomes a full-width bottom sheet. Both stay correct in light and dark themes.
- **Richer queue, with drag-to-reorder.** Every queue row now shows the track's **cover art** and **BPM** next to the title, and you can **drag rows to reorder** the queue (the ↑/↓ buttons stay for touch and keyboard). The header keeps the one-click **Clear queue**.
- **Lyrics text size + keyboard shortcuts.** The lyrics drawer gets an **S / M / L** text-size stepper (remembered per browser), and two new global shortcuts join play/pause (`k`): **`q`** toggles the queue drawer and **`l`** toggles lyrics (both ignored while you're typing).
- **Song titles in the player, not filenames.** Play All / Shuffle and the track-page preview were labelling queued tracks with the file name even when the file had a proper tag title — so the player bar, queue, mini player, and lock-screen controls showed `07 - track.mp3` instead of the song name. They now use the tag title (falling back to the file name only when there isn't one).
- **Suggestions for local playlists.** A local playlist's detail page now has a **Suggestions** panel (admin only): Deezer artist-radio picks seeded from the playlist's own most-frequent artists, with a picker to switch between the top few. Tracks already in your library add straight to the playlist; missing ones use the usual grabber download flow when it's enabled. Tracks already in the playlist are filtered out.
- **Your accent colour now follows your account.** The custom accent (v2.7.3) was saved only per browser; it's now stored on your account, so the colour you pick shows up on every browser and device you sign in from. Named player users and the admin each get their own; the shared Guest login stays per-browser. It's still applied before the first paint (no colour flash) and reconciled from the server once you're in.
- **The player waveform now recolors with the accent (and theme) immediately.** The waveform is drawn on a canvas, which can't read live CSS variables, so its played-portion colour stayed on the old accent until the track changed (a hangover from v2.7.3). It now repaints the moment you change the accent or the light/dark theme.

## v2.7.3 — 2026-07-21

- **Custom accent color.** The interface's purple accent is now yours to change under **Settings → Appearance** — pick from a row of accent swatches (violet, blue, teal, green, amber, rose, and more) or dial in any hue with the slider. Because the whole design system already derives every accent shade from a single OKLCH hue, the change is instant and covers everything at once: the logo tile, buttons, badges, focus rings, sliders, progress bars, and the login screen's ambient glow and animated equalizer bars all recolor together — and because lightness and chroma stay fixed, any hue you pick stays balanced and readable in both light and dark themes. The choice is saved per-browser (like the light/dark toggle) and applied before the first paint, so there's no flash of the old color — including on the pre-login screen. The white equalizer bars in the logo stay white on whatever accent you choose; the baked PWA home-screen icons are unchanged.

## v2.7.2 — 2026-07-20

- **Admin two-factor authentication (TOTP).** The admin login can now require a 6-digit code from an authenticator app (Google Authenticator, Authy, 1Password, …) on top of the password. Turn it on under **Settings → Two-factor**: scan the secret (or enter it by hand), confirm one live code, and save the **one-time recovery codes** shown once. At login, a correct password is followed by a code prompt; a recovery code works in a pinch (and is then spent). Implemented with the standard library — **no new dependency**. Applies to the admin only (the shared guest and player users are unchanged). Lost your authenticator *and* your recovery codes? `MODE=disable_2fa` turns it back off from the CLI. The TOTP secret and recovery-code hashes live in `settings.json` at the same trust level as the password hash.
- **Brute-force login throttling: per-account and global, on top of per-IP.** The login previously rate-limited by source IP only, which a *distributed* attack (many IPs) slips under. Two more layers now run alongside it: **per-account** (per username, plus a shared key for the admin/guest password) catches a spread-out attack on one identity, and a **global** backstop slows a broad sweep across many IPs and accounts. Thresholds are tuned so a legit crowd never trips them and an attacker can't cheaply lock the single admin out (`UI_ACCOUNT_MAX_LOGIN_ATTEMPTS`, `UI_GLOBAL_MAX_LOGIN_ATTEMPTS`, `UI_GLOBAL_LOCKOUT_SECONDS`). A wrong 2FA code is rate-limited by the same machinery. A new **Settings → Login protection** panel shows the active thresholds read-only (they stay env-tuned, deliberately not a footgun) and offers a **Reset login lockouts** button to clear a stuck lockout without changing the policy.
- **iOS Run page: cover art shows again + tighter bottom spacing.** Two iPhone-only Run-mode fixes (Android was already correct). The **cover art** was collapsing to nothing on iOS Safari — the height-driven square relied on `height:100%` inside a flexible slot, which iOS treats as indefinite and shrinks to zero; it now fills the slot by absolute positioning, which iOS resolves reliably. And the **empty space below the transport** is gone: the page's bottom padding was adding the ~34px iPhone home-indicator inset *on top of* its 24px design gap, so iOS got an oversized gap while Android sat right; it now takes the larger of the two (`max()`), clearing the indicator without the extra gap and leaving Android unchanged.

## v2.7.1 — 2026-07-20

- **Run mode auto-advance, hardened end-to-end.** A run of player fixes so tracks reliably advance under every network and playback condition — especially on mobile and under a tempo lock. The player now: **retries the boundary `play()`** when the browser loads the next track but refuses to start it (interrupted autoplay); **stops the "connecting" reload loop** that could restart a track instead of advancing; **falls back to streaming** when a preloaded blob won't decode; makes the manual/auto **advance mirror the full rebuild path** (fixing an Android boundary stall); **disables blob preload** entirely (it broke advance under a tempo lock); **recovers from transient track-boundary errors** instead of stopping the run; and adds **live buffer diagnostics** for tracking down advance hangs. On mobile, the **force-tempo toggle moved into the Queue view** so it isn't cut off. Backed by a new end-to-end auto-advance test guard across the buffer/preload paths.
- **"All my music" run source.** A scoped player with two or more playlists gets an **All my music** option in the Run source picker that pools every playlist they can run into one queue — instead of having to pick a single playlist each time. Full-access sessions (admin, Guest login) already have "Whole library"; this is the scoped equivalent, and the pooled run's mid-run auto-refill stays within their playlists.
- **Scoped players stay in scope.** Fixed a run-queue leak: when a restricted player ran one of their playlists and it was too thin to fill the queue at the target cadence, the top-up was drawn from the **whole library**, so out-of-scope tracks could land in (and play from) their run. A scoped player now tops up only from the union of its own assigned playlists — never the whole library. Full-access runs (admin, Guest login) are unchanged.
- **Player access simplified: Guest login + Player users.** The two overlapping halves of **Settings → Player access** are now clearly distinct roles instead of two ways to spell the same thing. The shared `RUN_PASSWORD` is presented as the **Guest login** — one password, full-library, on/off — and named accounts are **Player users**, which are now **always scoped** to the playlists you assign them (the full-access toggle is gone). A full-library non-admin login is the Guest login only; admin is unchanged. Existing named users keep working but are treated as scoped regardless of any previously-set full-access flag (assign them playlists if they had none). No database migration and no change to the `player` role, tables, or API — this is a role-clarity + UI cleanup.
- **CI: Docker Hub overview sync hardened.** The publish workflow's Docker Hub description sync is more robust (see `a8d9c56`, `4effb42`).

## v2.7.0 — 2026-07-19

- **Preview inbox candidates before choosing.** Each ambiguity-inbox candidate card gets a ▶ that plays the candidate's **30-second Deezer clip** through the ducking player — starting one while music is playing fades the queue down and auto-resumes when the clip ends, and nothing persists across a reload (same player path as the Suggestions/Related previews). A second ▶ next to the item title previews the **source track** the grabber is trying to fulfil (resolved from its ISRC via Deezer), so you can A/B the intended track against a candidate. Preview URLs are resolved lazily on first click and briefly cached — no schema change, no extra work at search time. **yt-dlp** candidates have no clip, so they show an **open-source-page** link instead; a candidate with no available Deezer preview dims to a disabled button. (`docs/plans/inbox-candidate-previews.md`.)
- **Per-user run access (local player users).** The single shared Run-only password is now joined by named **run users** — create accounts under **Settings → Player Access → Run users**, each with its own username + password. A user is either **full-access** (whole library, starred, and every playlist) or **restricted** to the playlists you check for them; a restricted user's Run source picker only offers their playlists, and the server refuses the library/starred pool and any other playlist. Log in with the new optional **username** field on the sign-in screen (leave it blank for the admin password or the shared guest, exactly as before). Reset a password, disable, or delete a user and their sessions end immediately. The existing **`RUN_PASSWORD`** keeps working unchanged as a shared, full-access **guest** — nothing to do on upgrade. Player accounts live in BPM Tagger's own database (no Navidrome credentials are relayed); playlist association is an organizational boundary for curation, not a lock on the audio (streaming stays path-validated as before). (`docs/plans/phase5-player-users.md`.)
- **"Play everything, force tempo".** A new Run toggle drops the BPM match tolerance and forces **every** track onto your target cadence via the tempo lock, so any track can fill the queue (extreme playback rates are clamped, and those tracks are flagged as not exactly on target). Set the default in **Settings → Run Mode**; flip it per-run on the Run page.
- **Queue missing tracks from any playlist.** "Enqueue missing" is no longer Spotify-only — a **Navidrome** playlist's missing tracks can be grabbed too (downloaded by metadata via the providers, adopting a confident Spotify match when connected). Queued tracks show a **queued** badge on the playlist however they were sourced.
- **Background sync scheduler.** An optional **Background sync** interval (**Settings → Navidrome**) automatically runs playlist sync (Spotify + Navidrome), two-way star sync, and play-count pulls on a timer — closing the manual-only gap for all three. `0` keeps everything manual (unchanged default); the manual buttons stay.
- **Local playlists + "Add to playlist".** Build a playlist by hand: create a **Local** playlist by name on the Playlists page, then add any library track to it from an **"Add to playlist"** button on the track's detail page or a Library row (a popover lists your local playlists, or creates a new one inline). Because a local track is on-disk by definition, added tracks count as **have** immediately — no sync, no missing tracks, nothing grabber-gated. Remove individual tracks from a Local playlist's detail page, or delete the whole playlist. Local playlists flow through the existing machinery unchanged — coverage counts, `.m3u` export, and the **Run-mode source picker** all treat them like any other source. (`docs/plans/playlists-integration.md` Phase 4.)

## v2.6.14 — 2026-07-18

- **Completed downloads link into the library.** In the grabber **Queue**, a completed item's **title, artist and album** now link straight to its library **track / artist / album** pages (in-flight and failed items stay plain — they aren't filed yet).
- **More library links.** The **track page** now links its **album** (next to the artist link, which already existed), and **Add Music**'s **✓ in library** chip links to the matching library track (as the Suggestions page already did).
- **Mobile consistency sweep.** Audited every page at phone width with long titles/artists: the only page-wide sideways scroll left was the **Library pagination** row (Prev 1 … 28 29 Next couldn't fit beside the "Showing X of Y" count) — both now wrap onto extra lines instead of widening the page. Everything else — queue rows, inbox cards, playlists, review cards, duplicates, search results — stays within the screen and ellipsizes.
- **Playlist cards aligned.** The cover now matches the card's two text lines exactly (a 44px square instead of one that overhung the name + chips beside it), and on phones the wrapped **auto-sync / Sync / Remove** row aligns **left** under the cover instead of floating detached to the right.
- **Full breakpoint audit (every page × 320→1280px).** Found and fixed a long-standing collision: Tailwind's built-in `.container` class was silently overriding the app's own — **capping every page at 768px on 768–1023px windows and 1024px up to 1279px** (it also collapsed the Run cockpit into one overflowing column on ~1000px windows). Pages now use their intended full 1180px width. Also fixed: the Settings layout could scroll sideways on narrow-desktop widths (grid columns now clamp; env-var/token hints wrap; the BPM-range inputs, quality+Test row and sliders fold instead of overflowing), and the Run cockpit accounts for the mobile top bar's height in the 901–1100px band so short windows don't scroll.

## v2.6.13 — 2026-07-18

- **Run mobile: true one-screen layout.** The phone Run page (admin and player mode alike) is now a fixed-height flex column: the transport pins to the bottom, the **cover art flexes to exactly the leftover height**, and the page never scrolls — like a native player. This replaces the hand-tuned viewport math that drifted every time a line was added or removed; safe areas (notch / home indicator), browser vs installed PWA, and iOS vs Android are all accounted for by construction. On very short screens (~2016-era phones) the artwork is dropped instead of pushing the controls off-screen, and the Queue view's list now shrinks to the available space the same way. The **play count** line is desktop-only now (on phones it was spending vertical budget mid-run), and a long artist list ellipsizes on one line instead of wrapping.
- **Stats: Most played pages through everything.** Top artists and top tracks now show **15 rows** with a **Show more** button that loads the next 15 (ranks continue across pages) until the leaderboard is exhausted, backed by a new `/api/stats/most_played` endpoint.
- **Stats: mobile width overflow fixed.** A long track title or artist name in the Most-played card forced the whole page wider than the phone screen (sideways scrolling); leaderboard columns now clamp to the screen and long names ellipsize.

## v2.6.12 — 2026-07-18

- **Signing out stops playback.** Sign out (admin or player kiosk, including the installed PWA) now immediately stops the player and clears the queue — audio no longer keeps playing behind the login screen, and a shared device no longer inherits the previous user's run. A session *expiry* is unchanged: the saved queue still restores after signing back in.
- **Admin mobile Run layout fits one screen again.** The phone Run layout now reserves the admin top bar's height when sizing the cover (player mode already reserved its own brand bar), so the transport no longer spills off the bottom of the screen.
- **Status notes float above the waveform.** Buffering / offline / stream-error notes and queue notices (stale target, source change, library top-up, build errors) now show **one at a time** as a pill pinned just above the waveform — always in the same spot, and out of the layout flow, so a note appearing can never push the transport off a phone screen (taps pass through it, so nothing underneath is blocked). Before a run starts they still show inline under the controls.
- **iOS background auto-advance on slow links.** The Run-mode look-ahead was being thrown away at every buffering stall *and at every track boundary*: it keyed on the audio element's momentary "playing" state, which flips off exactly then, aborting in-flight downloads and discarding already-downloaded next tracks. The next track then had to stream from the network at the boundary — and a backgrounded iOS PWA (suspended the moment audio stops) never got the data, so the run went silent instead of advancing. The look-ahead now keys on *intended* playback: it holds through stalls and boundaries (prefetched tracks stay in memory and the queue keeps advancing) and still switches off on a real pause, stop, or queue end.

## v2.6.11 — 2026-07-18

- **Play counts work without Navidrome.** Every play from the built-in player is now counted **locally** (once per track, at the halfway mark), independent of Navidrome — so play counts, the new Most-played card and Run-mode familiarity work before Navidrome is ever connected and keep accruing while it's disconnected. When Navidrome scrobbling is on, plays are still forwarded (feeding Last.fm/ListenBrainz too), and a play-count **pull now merges** with `MAX(local, remote)` instead of overwriting — it never discards locally-counted plays, still picks up higher counts from other devices, and never double-counts a play it already forwarded.
- **Stats: most-played + lifetime grabbed.** The Stats page gains a **Most played** card — top artists and top tracks by play count, each linking to its artist / album / track page (where the *related suggestions* live), with total plays and the library track total. The grabber's **Library sources** card now shows an **all-time "grabbed" tally** alongside the current count — a persistent lifetime counter that survives clearing the queue history (seeded from your current managed-track count on upgrade, then +1 per successful grab).
- **Delete / clear queue items.** Failed (and skipped) tracks in the download queue now have a **Delete** button beside Retry, so you can clear individual dead entries instead of only retrying them, and a **Clear completed** action removes every finished item from the history at once. Both drop only the queue record and its history; a file already downloaded and filed into the library is untouched. (In-flight items still use Cancel.) "Do we already have this?" now matches a grabbed file by its stamped **Spotify track id** first (then ISRC, then fuzzy), so recognising a grabbed track no longer depends on the queue history — **clearing completed can never cause a re-download** of something you already have.
- **Slow-connection visibility & smoothing.** Playback surfaces network trouble instead of looking like an app bug: a **Buffering · N%** indicator (with a spinner) shows when a stream stalls waiting for data, and a clear **Offline — waiting for connection** state appears when the browser reports the connection dropped — on both the player bar and the Run page (where the global player bar is hidden). To fight the stalls themselves: an **adaptive rebuffer hold** — when a stream underruns, playback pauses and waits for a *growing* amount of buffered-ahead before resuming (more on each repeated stall), turning constant stutter on a flaky link into a few clean pauses (foreground only; a backgrounded phone keeps the browser's native recovery). And in **Run mode** the next couple of tracks are now **fully downloaded** into local memory ahead of time (the queue is predictable there), so when the run reaches them they play with no network at all — no track-boundary stalls.
- **Mobile refinements.** The app now honours the device **safe area** (`viewport-fit=cover` + `env(safe-area-inset-*)`), so on notched phones and installed PWAs the **player bar's controls no longer sit under the home indicator** (they were getting clipped off the bottom of the screen) and the top bars clear the status bar. The **album/artist header no longer squishes** the title into one word per line when its image is hidden (the title keeps a readable width and the action buttons drop to their own full-width row on phones). The **Library toolbar** now collapses its BPM / tolerance / cadence and per-page controls behind a **Filters** button on phones — the default view is just search, the view tabs and the status pills, instead of a stack of one-control-per-line rows.

## v2.6.10 — 2026-07-18

- **Run mode consistency fixes.** The tempo-lock toggle now reflects the **restored** lock after a reload — it used to default to "on", so reopening a run whose lock was off showed a tempo stretch that wasn't actually happening. Star toggles now work on tracks the queue **auto-refilled** mid-run (those rows previously showed no star control), and the queue header's count follows the live queue instead of the initial build. Changing the **run source** after a queue is built now prompts a Rebuild rather than silently doing nothing until you rebuild.
- **Library top-ups stand out in the run queue.** In a topped-up playlist run, tracks pulled from your library are now **dimmed** (as well as italic), so they read as clearly secondary to the playlist's own tracks; the currently playing row stays full-strength.
- **Beat pulse shows double-time tracks.** In a locked run, when a track plays at **×2** (its beat is half your cadence), the cadence pulse alternates a strong on-beat ping with a smaller muted in-between one — a schematic cue that you're stepping twice per musical beat.
- **"What's new" after an update.** The first time the admin UI opens on a new version it shows a one-time **What's new** popup with that release's notes (served from the in-app changelog); a **What's new** link beside the version on the About page opens the full changelog anytime. It's per-device, never shown to the player kiosk, and never pops over an actively-playing run.
- **Mobile fixes.** The run-source picker moved **off the cover art** into the Queue view (a long playlist name no longer spills across the artwork); the mobile Run **queue no longer overflows** the screen when you switch to it; and the mobile **nav menu now scrolls** instead of running under the player bar — so the last items (Logout, Support) are always reachable.
- **Security hardening.** Server-side image fetches no longer **follow redirects**, closing an SSRF bypass past the public-host check; the session cookie can be forced `Secure` for a TLS-terminating proxy via `UI_FORCE_SECURE_COOKIE` (already automatic for an `https://` `UI_PUBLIC_URL`); a too-short plaintext `UI_PASSWORD` is flagged at startup; and `/healthz` library stats are shown to an admin only (never a player kiosk).
- **Reliability & maintenance.** The grabber's **ffmpeg** transcode runs with a timeout so a malformed/hostile file can't hang a worker; the in-memory **waveform cache** is lock-guarded against a concurrent-eviction crash; the database now **enforces foreign keys** (with `ON DELETE CASCADE` on grabber/playlist child tables and a one-time orphan sweep); the grabber's per-item **audit-event log is capped**; a top-level React **error boundary** stops one page's crash from white-screening the app; and CI now runs **dependency vulnerability scans**. Internally, the 1.8k-line `db.py` was split into a `db/` package of domain modules (no behaviour change).

## v2.6.9 — 2026-07-17

- **Run cover: reliably square and centered.** Rebuilt the cover as a fixed-aspect box with the artwork absolutely filling it, so it's always a centered square (a wide image is cropped, never letterboxed or left-aligned) regardless of screen size — fixing the off-center / non-square cover on the desktop cockpit and on mobile.
- **Track details no longer jump on track change.** The desktop info column (album, native BPM, detector, length, quality) and the play-count line now hold the previous track's values until the next track's detail finishes loading — matching the cover's hold-then-swap — instead of blanking and shifting the layout on every change.
- **Tell playlist tracks from library top-ups in the run queue.** When a playlist run is topped up from your library, the library-added tracks show their title in *italic* (the playlist's own tracks stay upright), so the two are distinguishable at a glance.

## v2.6.8 — 2026-07-17

- **Playlist runs top up from the library.** A run built from a playlist now prefers that playlist's matching tracks and **fills the rest from your whole library at the same cadence** when the playlist has too few tracks matching your target BPM. This fixes a small playlist degenerating into **one song looping** — which also looked like the **"next" button being stuck / only one song playing**, especially in player mode on a phone. A note on the Run page flags when a run was topped up. (Replaces the strict playlist-only refill introduced in 2.6.6.)
- **Playlist detail shows run-readiness.** On a playlist's page, each track matched to a local file now shows its **real BPM and length** and links straight to the **track, artist, and album** pages — so you can see at a glance which tracks are runnable, and at what cadence. Unmatched tracks stay as plain source metadata.

## v2.6.7 — 2026-07-17

- **Fix: Run page cover art went missing (regression in 2.6.6).** The new load-then-swap cover wrapped the image in a `<div>` whose `width: min(size, 100%)` collapsed to zero inside the cockpit's shrink-to-fit cover slot (a non-replaced box can't resolve the `100%` there), so only the mini-player pop-out overlay was left showing. Restored the original replaced-`<img>` sizing while keeping the deferred-swap behaviour, so the cover renders again and still doesn't blank/jump on track change.

## v2.6.6 — 2026-07-17

- **Mini player polish:** the floating window now fills its background with the **blurred cover art** behind a glass now-playing card (dark scrim keeps the controls legible in either theme). On the Run page the **cover itself is the pop-out button** — click the artwork to open or close the floating window (an overlay hint fades in on hover), replacing the separate corner button. And when the app is running as an installed **PWA**, opening the mini player tucks the main window away where the runtime supports it (the web platform has no standard `window.minimize()`, so it's a no-op in a plain browser tab).
- **Run page:** the playing track's **play count** now shows right under the title/artist, so it's visible in **both** the mobile and desktop layouts (it previously only appeared in the desktop info column). The **cover no longer blanks or jumps when the track changes** — it holds a fixed square box and swaps the artwork only once the next image has decoded. In mobile **player (kiosk) mode** the top brand bar is now **sticky** and shared across Run + About, so it stays pinned on scroll and no longer shifts position when switching pages. The **run-source / playlist picker** moves to a compact chip overlaid on the cover once a run is playing, so it costs no vertical height.
- **Playlist runs stay scoped:** a run built from a playlist now **stays inside that playlist as it auto-refills** — reshuffling the playlist's own tracks once the unplayed matches run out, instead of silently drifting back to the whole library.
- **Run-mode stats (new Stats card):** Run mode now keeps cumulative usage totals, shown in a **Run mode** card on the Stats page — **tracks played**, **total time on feet** (with the amount of native audio covered), the share of time **tempo-shifted vs played at native speed**, **average cadence**, and a **time-per-cadence** breakdown. Timing is derived from the audio element's own progress so it stays accurate even with a backgrounded/locked phone; totals are recorded by the player role and viewed on the admin Stats page.

## v2.6.5 — 2026-07-17

- **Floating mini player (Picture-in-Picture):** pop the now-playing card out into an always-on-top floating window that survives tab switches and route changes — cover, title/artist, a **seekable progress bar** with elapsed/remaining time, prev/play/next transport, a **volume** slider, and (in Run mode) the **tempo-lock pill** with the pulsing beat dot that toggles the cadence lock. Built on the Document Picture-in-Picture API (Chromium desktop); a pop-out button appears in the player bar and on the Run page's cover, and is hidden where the API isn't available. Playback stays in the main tab — the floating window only reads and drives it — and it mirrors the app's light/dark theme.

## v2.6.4 — 2026-07-17

- **Playlists from Spotify _and_ Navidrome:** the Playlists section is no longer Spotify-only. Add a **Navidrome** playlist by picking from your own Navidrome playlists (over the Subsonic API) and it's reconciled against your library just like a Spotify one — matched by metadata, with have/missing coverage and m3u export. Navidrome (and future local) playlists need only your Navidrome credentials; the grabber and a Spotify connection are required only for Spotify playlists and for downloading missing tracks. Each playlist now carries a **source** badge in the UI.
- **New / removed change tracking:** playlist sync is now a **diff** instead of a wipe-and-reload, so it can show what changed. Freshly-added tracks get a **new** badge (cleared once you open the playlist), and tracks removed from the source are kept as struck-through **tombstones** in a "Removed" group until the next sync — added and removed counts show on the playlist card. Under the hood the playlists tables were generalized to carry a source and per-track membership state; existing playlists migrate in place.
- **Run from a playlist:** Run mode gains a **source picker** — build the queue from your whole library or a specific playlist. The pool is scoped to that playlist's matched, BPM-tagged, non-disliked tracks (removed tracks never resurface), and a per-playlist **"N of M available"** count shows how much of it is actually runnable at your cadence. Playlists are shared to the **player** role too, so a run-only kiosk can pick one.

## v2.6.3 — 2026-07-17

- **Run page (desktop cockpit):** the track-info column now shows two more facts about the playing track — its **play count** (when Navidrome play data has been pulled; hidden otherwise) as its own line, and its **file audio quality**: format with bit depth / sample rate for lossless copies (e.g. `FLAC · 16-bit/44.1 kHz`) or the bitrate for lossy ones (e.g. `MP3 · 320 kbps · 44.1 kHz`). Properties are read from the file's stream header on demand (mutagen, header-only — no full decode) and fail silently, so an unreadable file just falls back to the format label and never breaks the detail view.
- **Run page (desktop layout fixes):** fixed the desktop cockpit crowding and premature scrolling on short or mid-width windows. The two-column cockpit now collapses to one column based on its **own** width via a CSS container query, instead of a viewport breakpoint that couldn't see the sidebar — so with the sidebar expanded it no longer squeezes the target/cover into a too-narrow pair (the `NATIVE → cadence` pill used to spill its column between ~1040–1260px wide). The run page also drops the global player-bar padding reserve it never uses (it has no player bar), the run queue panel is pinned to fill its column so its bottom always lines up with the transport instead of drifting as the window shrinks, and the cover floor is a touch smaller so short screens fit without scrolling a little longer.
- **Sidebar (short viewports):** only the nav sections scroll now — the logo, collapse button, and footer (scan status + Support / theme / logout) stay pinned and reachable instead of sliding below the fold, and the scrollbar that appears is a thin overlay rather than a full-width bar that crowded the collapsed icon rail.

## v2.6.2 — 2026-07-16

- **Player-only login (Run mode kiosk):** an optional second password (`RUN_PASSWORD`, or set at runtime in **Settings → Player Access**) logs into a locked-down **player** role that shows **only the Run page** — the tempo player, nothing else. Hand a phone or tablet to someone for a run, or dedicate a device to it, without exposing your library, settings, or downloads. A player may play, star/dislike, and scrobble; every other endpoint is refused **server-side** with HTTP 403 via a **default-deny allowlist** (any endpoint added later is off-limits to players until deliberately allowlisted), and `/api/settings` is filtered to just the run-related keys so nothing else leaks. Login auto-detects the role from whichever password matches (single field, unchanged UX). Feature is dormant until a run password is set; changing or disabling it immediately invalidates existing player sessions.
- **Player kiosk UI:** the player role gets its own stripped-down nav — a slim sidebar on desktop with just **Run** and a **player-specific About** page (a runner-focused explanation of the tempo player, not the admin's build/stack details), collapsing below 1100px to a compact top bar carrying the same two tabs and sign-out. On phones the Run page also uses a **one-screen layout** — the waveform and transport controls are pinned to the bottom while the cockpit above (cover, target, presets) distributes the remaining space, so nothing scrolls off.
- **Session lengths:** player logins stay signed in far longer than admin ones — `RUN_SESSION_DAYS` (default **30**, sliding) — so the running kiosk rarely re-asks for the password. The admin session length (`UI_SESSION_HOURS`, default **24**) is now **actually enforced** as a sliding idle timeout: previously sessions were browser-session cookies and the setting had no effect. Raise `UI_SESSION_HOURS` (e.g. `168`) if 24h logs you out too often. Both are per-role via a custom session interface.
- **Opt-in anonymous install count:** on first run the UI asks — once — whether to send an anonymous "courtesy ping" so the author can gauge roughly how many installs exist. If you opt in it fires **once per version** (on install and after each update, never on a timer), so upgrades are counted. It carries **only the app version** — no identifier, no library or usage data, no cookies — and the receiver (GoatCounter) does not log IP addresses. Declining sends nothing and changes nothing; you can change your mind anytime under **About**. Headless installs can preset the choice with `INSTALL_PING=true|false`; `INSTALL_PING_URL=""` disables it entirely.
- **Run page (admin desktop):** the **tap-tempo** card no longer sits permanently in the track-info column — it's tucked behind a **Cover / Tap** toggle. Pick **Tap** and the card swaps into the cover art's slot (reserving the same height, so nothing else on the cockpit moves); **Cover** brings the artwork back. Tap is disabled while a run's tempo lock is stretching playback — you'd be tapping the shifted tempo, not the real BPM — and reverts to the cover when a run starts. Mobile (its own Tap tab) and player mode are unchanged.
- **Run page (desktop cockpit):** the player column now fills the height of the run queue beside it — the **cover art is larger** and, with the **target BPM and presets, vertically centred**, while the **waveform and transport buttons drop to the bottom**, level with the foot of the queue (previously they floated mid-column with dead space below). The cover caps at its column width so a bigger size never overflows the layout, and its size is **height-aware** — it scales down on short screens (and up on tall ones) so the whole cockpit still fits without the transport spilling below the fold.

## v2.6.1 — 2026-07-15

- **Uniform page layout:** every top-level page now opens with the same header — a consistent title, optional subtitle, and right-aligned primary action — with search / filter / pagination moved out of the header into their own toolbar row. Repeated markup was consolidated into shared components (the page header, the logo mark, the "grabber disabled" gate, and the empty-state cards), so the pages read as one system and future tweaks land in one place.
- **Sidebar refinements:** the active menu item is clearer at a glance (accent bar + soft fill + a tinted icon), and the scan status is promoted from a cramped chip to a proper block — current state, a live `completed / total` count, a thin progress bar while analysing, and full-width Pause/Stop — degrading to a centered dot + stacked icon buttons when the sidebar is collapsed. Link spacing was eased slightly.
- **Run page alignment & polish:** on desktop the Run page now uses the exact same page container (width and vertical position) as every other page — previously its cockpit was capped narrower and inset. Below the desktop breakpoint the single-column layout fills the available width like the rest of the app instead of a fixed narrow column, and the **tap-tempo card holds a constant height across its states**, so it no longer jumps when you toggle the tempo lock or after saving a tapped BPM.
- **Build fix:** restored the `enabled` parameter the Run page passes to the tap-tempo hook, which had been missing from the committed source and broke the frontend type-check.

## v2.6.0 — 2026-07-14

- **Navidrome scrobbling (opt-in):** tracks played in the built-in player — player bar and Run mode alike — are reported to Navidrome once they pass the halfway mark (the Last.fm convention), so play counts and "last played" stay accurate everywhere, and your runs reach **Last.fm/ListenBrainz** when Navidrome forwards there. Previews and 30-second clips never scrobble; a replay after seeking back to the start counts again. Songs resolve through the same cached-id / path / fuzzy chain as the star sync, and each successful scrobble bumps the local play count immediately. Enable with the **Scrobble plays** toggle in **Settings → Navidrome** (env default `NAVIDROME_SCROBBLE`).
- **Play counts from Navidrome:** a **Pull play counts** button (Settings → Navidrome) imports every song's play count and last-played timestamp in one pass — Navidrome is the source of truth, since all your Subsonic clients scrobble into it. Counts show on the track detail page (`plays · N`) and feed a new Run-mode option, **prefer familiar tracks** (env default `RUN_PREFER_FAMILIAR`): within the starred preference, queues fill with your most-played matches first instead of purely closest-BPM. The pull also warms the star sync's song-id cache.
- **README:** documented how the written BPM tags power **Navidrome smart playlists** — a drop-in `.nsp` file with a `bpm` range (plus a half-time range mimicking Run mode's octave folding) gives every Subsonic client a native cadence playlist, no BPM Tagger involved.

## v2.5.3 — 2026-07-14

- **Security hardening for the web UI:**
  - **Hashed password storage.** Once you change the UI password from **Settings**, only a salted Werkzeug hash is stored in `settings.json` — never the plaintext. A plaintext password left in `settings.json` by an older version is migrated to a hash automatically on first start, and `settings.json` is now written with `0600` permissions since it also holds the Navidrome password, Deezer ARL and session key. New passwords must be at least 8 characters.
  - **Password changes revoke other sessions.** Changing the password immediately invalidates every session except the one that made the change, so a stolen cookie or a forgotten logged-in device is cut off.
  - **Reverse-proxy-aware login lockout.** New env var `UI_TRUSTED_PROXIES` (default `0`) — set it to the number of proxies in front of the UI so the brute-force lockout keys on the real client IP from `X-Forwarded-For` instead of the proxy's address (otherwise one user's failed logins could lock out everyone). Left at `0`, a forged header can't spoof the client IP.
  - **SSRF protection on image fetches.** When the image picker pulls a cover or artist image from a URL, the target host must resolve to a publicly routable address, so it can't be aimed at LAN services or cloud metadata endpoints.
  - **Smaller fixes:** the Run-queue POST now requires a CSRF token like every other mutating endpoint; embedded cover art with a non-`image/*` type is served as an inert download rather than its declared type; `/healthz` only includes library stats for authenticated callers (the bare liveness probe stays public); and the SPA static-file guard now requires an exact directory-boundary match.

## v2.5.2 — 2026-07-14

- **Two-way star sync with Navidrome:** stars now flow both ways — tracks you star in BPM Tagger are pushed to Navidrome as favourites, and tracks you star in Navidrome (or any Subsonic client) are pulled into BPM Tagger, feeding the Run-mode queue's starred preference. Enable it in **Settings → Navidrome** and hit **Sync stars now** (manual trigger in v1; each pass reports pulled / pushed / unmatched counts). Under the hood it's a per-track three-way merge against the last-synced baseline, so "starred here" and "un-starred there" are never confused; a failed remote write leaves that track's baseline untouched and retries on the next sync. Songs are matched by path (root differences tolerated) with a metadata fuzzy-match fallback, and resolved Navidrome ids are cached. New env var `NAVIDROME_STAR_SYNC` (default `false`) sets the initial toggle state.

## v2.5.1 — 2026-07-14

- **Queue similar from the player:** a new **similar-tracks** button on the player bar and a **≈ Similar** button on the Run page's queue view list tracks in the style of the now-playing artist (Deezer artist radio, keyless — same source as the Related panel). Tracks **you already have** get a **Queue** button that appends them straight to the **play queue** — "keep this vibe going" without leaving the player; tracks you're missing get a **Grab** button feeding the download queue (grabber only). During a tempo-locked run, in-library matches are **cadence-checked first**: a track whose octave-folded BPM can't stretch onto the active target within the stretch cap shows **off cadence** instead of a Queue button, so a run's queue never picks up a track your feet can't follow. A **Queue all** shortcut queues every eligible in-library match at once; rows already queued show **✓ in queue**, and the 30-second ▶ previews work here too.

## v2.5.0 — 2026-07-14

- **Suggestions page (grabber):** a new **Suggestions** page (`/suggestions`) recommends **artists you don't have yet** and **tracks worth grabbing**, derived from what's already in your library — your top and **starred** artists weigh heaviest as seeds. Each suggested artist expands to its top tracks, and any track is one click to **Add to queue** (feeding the existing grab pipeline). Artists you already own (3+ tracks) are filtered out; artists you've _sampled_ (1–2 tracks) still surface, badged with what you have; suggested tracks your library already resolves are dropped. Anything you dismiss stays gone across refreshes and restarts. Refresh on demand — it also auto-refreshes when stale (weekly). Powered by the **Deezer public catalog API** (keyless — no account or key, and it works even when Spotify isn't connected); Spotify, when connected, only enriches enqueues with a confident track match for better dedupe. All Deezer traffic shares the existing rate limiter.
- **Related panel:** every **Artist**, **Album** and **Track** page now has a collapsible **Related · powered by Deezer** panel — similar artists and similar tracks, looked up live only when you expand it (nothing fetched from merely opening a page). Similar artists you already have link straight to their library page and show how many tracks you own; clicking any artist opens the **artist detail popup** (below). It's read-only and works even with the grabber off (in-library links stay useful); with the grabber on, similar tracks you don't have get an **Add to queue** button. Results are cached server-side per artist for the process lifetime, so hopping between pages doesn't re-hit Deezer.
- **Artist detail popup:** clicking a suggested artist (or a related artist in any Related panel) opens a popup with a short **description** (best-effort, via the keyless MusicBrainz → Wikidata → Wikipedia chain), the artist's **top tracks**, and their **discography** split into **albums** and **singles/EPs**. Expand any release to see its tracklist, add individual tracks, or **Add all** to queue the whole album/single at once (tracks already in your library or queue are skipped). All catalog data is from Deezer's keyless public API.
- **30-second track previews:** suggested and related tracks show a ▶ **preview** button that plays Deezer's 30-second clip through the normal player — start one while the queue is playing and it ducks the music down, plays the clip, then fades back in exactly where it left off (a slim seekable progress bar replaces the waveform for preview clips). Preview clips never persist into your saved queue. (Deezer's preview hosts are allowed in the media CSP.)
- **Now licensed under AGPLv3:** BPM Tagger moves from MIT to the **GNU Affero General Public License v3.0 or later** (AGPL-3.0-or-later) — see the new `LICENSE` file, the README, and the About page. The About page also gets a small refresh (two-column intro noting the optional library/Run-mode/suggestions tools).

## v2.4.4 — 2026-07-14

- **Dislike toggle:** star's opposite number — dislike a track from the run queue, the track page, or the library so it's never picked for a run again. A **Disliked** filter pill in the library lists (and lets you undo) disliked tracks; the run-queue builder drops them before scoring, so they're excluded from both the initial queue and every auto-refill.

## v2.4.3 — 2026-07-14

- **Run mode, phone-first:** everything down to the transport now fits a single phone screen — the cover art scales with the viewport, the presets/steps are more compact, and the BPM Locked/Unlocked pill became a **lock icon beside the target BPM**. The global player bar hides on `/run` (the run player is the transport; stream errors surface on the page instead). A new **Queue** option on the Presets/± Steps switcher shows the run queue in place — jump to a track, star the keepers, per-row `native · octave · stretch → result` math — and also lists a queue restored after a reload. A **lyrics** button joins the transport, and the track title links to the track page; **saving a corrected BPM there re-stretches a live tempo lock instantly**, no rebuild needed.
- **Run queue auto-refill:** when the last queued track starts playing, a fresh batch for the same target is fetched and appended automatically, so the run never goes silent (skipped when repeat is on). The refill tells the server which tracks are already queued (a bounded recent-history window) so it fills in unplayed matches first instead of just reshuffling the same batch; if every eligible match is already queued — a small library on a long run — the server recycles the full pool rather than starving the refill.
- **Playback resilience:** a failed stream no longer leaves the player dead — pressing play reloads the source and retries; an expired session is told apart from a genuinely missing file, routes to the sign-in screen, and playback resumes with one tap after logging back in. On iOS, queue advance reuses the audio element synchronously so lock-screen playback survives track changes, and an auto-advance vetoed in the background resumes when the app is next visible.
- **Tag writing:** BPM tags now write correctly to ID3-backed containers (WAV, AIFF, DSF) using proper ID3 frames, and files without any tag header get one created instead of failing.

## v2.4.2 — 2026-07-13

- **Run mode:** a dedicated full-screen tempo-run player page (`/run`), like the cadence apps but built on your own library and BPM tags — cover art and track details up top, a big **target BPM** readout with a live `native · stretch × octave → result` breakdown, a **BPM Locked/Unlocked** pill, **± Steps** (−5/−1/+1/+5) or four **named presets** (name + value definable in Settings → Run Mode, defaults Warmup 120 / Easy 155 / Steady 165 / Tempo 175), a scrubbing **waveform** with elapsed/remaining time, and large play/prev/next buttons with the queue below. **Start run** queues the tracks whose **octave-folded** BPM (×½/×1/×2 — a 75 BPM song serves a 150 cadence at native speed) sits within a configurable tolerance, **preferring starred tracks**; each queue row shows the same native → result math. The **BPM lock** stretches every track onto the exact target with the browser's pitch-preserving time-stretcher, capped by a max-stretch setting; nudging the target mid-run re-stretches the current track instantly. The player-bar BPM readout switches to the locked cadence with a lock icon and links back to the Run page. Queue size, octave matching, tolerance, starred preference and stretch cap are all configurable. The installed PWA **opens straight on the Run page** (`start_url`); the browser version still lands on the library.
- **Starred tracks:** star favourites from the library rows, the track page, or the run queue itself; a **Starred** filter pill in the library, and run queues fill with starred tracks first.
- **Find metadata:** the track metadata editor can now fill every field from **Spotify** (when connected) and **Deezer** instead of hand-typing — resolved directly **by ISRC** when the field is set (both services support exact-recording lookup), otherwise by artist + title, falling back to the filename. Candidates show cover, album, year, track #, ISRC, and a duration Δ against the file; clicking a candidate opens a **detail view** (large cover, every field, differences vs the current form highlighted with the current value alongside). **Use** fills the form for review before saving. Deezer calls go through the shared rate limiter.
- **Installable web app (PWA):** the UI now ships a web-app manifest, home-screen icons and a minimal service worker, so it can be installed on a phone (Android: Chrome menu → *Install app*; iOS: Share → *Add to Home Screen*) and runs standalone. The service worker does **no caching** — the app and audio always stream from your server, so nothing can go stale. Install requires HTTPS (reverse proxy, or `tailscale serve` for a private tailnet URL). The player also wires the **Media Session API**: lock-screen / headset play-pause-next-prev controls with title, artist and cover art.

## v2.4.1 — 2026-07-13

- **Lyrics:** fetch plain or **synced (LRC)** lyrics from [LRCLIB](https://lrclib.net) (free, community-run, no account needed). A **Lyrics** card on the track page shows/edits them (paste LRC lines for synced), a **bulk fill** (Settings → Lyrics) covers the whole library — pre-existing embedded lyrics and `.lrc` sidecars are indexed rather than re-fetched, and not-founds are remembered so re-runs stay cheap (a checkbox retries them). Storage is configurable: **embed** in the file tag (`USLT` / `LYRICS=` / `©lyr`) or a **`.lrc` sidecar** — Navidrome reads both. `LYRICS_ENABLED` additionally auto-fetches lyrics for every track the grabber downloads. Lookups match on artist + title + album + **duration**, so a live/remix version's lyrics aren't grabbed for the studio cut.
- **Player BPM pulse:** the player bar shows the current track's BPM with the beat-pulsing dot from the track page — it flashes on every beat while playing (still when paused), a quick sanity check that the detected tempo matches the music.
- **Player lyrics drawer:** a mic button on the player bar opens the current track's lyrics. Synced (LRC) lyrics **follow playback** — active line highlighted and centered, click any line to seek there, hand-scrolling pauses the follow briefly; plain lyrics step manually (click a line or ▲/▼). Lyric-less tracks offer a one-click LRCLIB fetch in place.
- **Image editing:** an **image picker** (searches **Spotify** when connected + **Deezer**, or paste a URL / upload a file) is now available in three places — **track cover** (track detail), **album cover** (album page, embeds into *every* track of the album in one go), and **artist image** (artist page; sets a custom image that outranks `artist.jpg` and the auto-fetch, with a *Remove custom image* fallback). All embeds refresh the stored file hash so the watcher never re-analyzes edited files.
- **Deezer rate limiting:** every Deezer public-API call (artist-image auto-fetch, image-picker search) now goes through one app-wide sliding-window limiter (25 requests / 5 s — half of Deezer's quota), so a first-time load of a large Artists grid queues briefly instead of tripping quota errors that used to be mis-recorded as daily misses.
- **Artist images in the library:** new opt-in `ARTIST_IMAGES_TO_LIBRARY` (Settings → Artwork) saves fetched *and* hand-picked artist images as `artist.jpg` in the artist's own folder — Navidrome sees them too, and the app never re-fetches that artist. Only folders that exclusively contain the artist's tracks are written to; flat/shared layouts keep using the app cache.
- New env vars / settings: `LYRICS_ENABLED` (default `false`), `LYRICS_MODE` (`embed` | `sidecar`), `ARTIST_IMAGES_TO_LIBRARY` (default `false`); new **Settings → Lyrics** section.

## v2.4.0 — 2026-07-13

- **Navigation:** the top bar is now a **sidebar** with grouped sections — Library, Tagging, Grabber (when enabled) and System — so the tagging workflow, the grabber workflow and app chrome are no longer interleaved. Every entry has an icon and the sidebar **collapses to an icon-only rail** (state remembered), with the player bar starting past it either way. Two renames for clarity: **Review → BPM Review** and **Search → Add Music**. Small screens keep the top bar + hamburger menu, now with the same section headers.
- **Artwork:** embedded cover art now shows across the library — thumbnails on library rows and the Artists/Albums browse cards, an artist image and per-album covers on the artist page, a cover header on the album and track pages. A **show/hide artwork** toggle (remembered per browser) keeps things light on slow libraries; covers are served with cache headers so grids don't re-extract art on every visit.
- **Artist images:** resolved from an `artist.jpg`/`artist.png` beside the artist's files (Navidrome's convention), else — **opt-in** via `FETCH_ARTIST_IMAGES` or **Settings → Artwork** — fetched once from Deezer's public API (no account needed) and cached under `/data/artist_images/`. Unresolved artists fall back to their album art.
- **Library:** new **Artists** and **Albums** browse views (a Tracks | Artists | Albums switcher on the Library page) with per-entry track counts, years and average BPM, linking into the existing artist/album pages. Compilation guests are grouped under the album artist.
- **Playlists:** a **Browse my playlists** picker lists your Spotify account's playlists (owned + followed) so you can add one to watch without copy-pasting a URL; already-watched playlists are flagged.
- **Player:** reloading the page now restores the current track **at its saved position** and resumes playback if it was playing (browsers may block the auto-resume until you interact — it then stays paused at the right spot).
## v2.3.1 — 2026-07-07

- **Inbox:** a **Search all again** button re-runs the default search for every waiting item at once (e.g. after enabling a new provider).
- **Duplicates:** resolving a group (**Keep**, trash, or **Not a duplicate**) now jumps to the next group — trashing a single copy advances only once the group drops below two tracks — so you can work through them without returning to Stats.

## v2.3.0 — 2026-07-07

**Browse by artist & album**
- New **artist** and **album** pages — album-grouped track lists with Play all / Shuffle, reached from the player bar, track detail, and each other.

**Player & queue**
- **Queue viewer** — a drawer off the player bar shows the upcoming queue with jump-to, remove, and reorder.
- **Add to queue** / **Play next** buttons on library, artist and album rows.
- The queue **persists across reloads** (restored paused), a **volume** control, and **keyboard shortcuts** (`k` play/pause, `←/→` prev/next, `+/-` volume, `m` mute).

**Library & search**
- Search now matches indexed **title/artist/album**, not just the file path.
- A **No ISRC** filter pill, and a **cadence ½×/2×** BPM toggle so a running cadence also matches half/double-time tracks.

**Duplicates**
- **Keep** (trash the other copies in one click), **Not a duplicate** (dismiss a group), and a **suggested-keep** hint (best by format/BPM).

**ISRC**
- Format validation on writes, and the bulk fill is now **cancellable**.

## v2.2.0 — 2026-07-07

**ISRC tools**
- **Find ISRC** on the track-detail and duplicate-compare views — look up a track's ISRC from Deezer, Spotify and MusicBrainz and pick a candidate (an Open-in-Spotify search link when nothing matches).
- **Bulk fill** (Settings → ISRC) — look up every library track missing an ISRC and write it. A confident, **duration-matched** single result is filled automatically; anything uncertain or not found is listed with its candidates for you to choose. The duration guard avoids writing a remix/live version's ISRC.
- Editable ISRC field per column in the compare view, saved without disturbing other tags.

**Queue & player**
- **Retry all failed** re-queues every failed grab at once (e.g. after enabling a provider).
- The player bar's track title now links to that track's detail page.

## v2.1.0 — 2026-07-07

**Deezer download provider; Monochrome on hold**
- New **Deezer** provider (via [streamrip](https://github.com/nathom/streamrip)) using your own Deezer ARL. A free-tier ARL returns full-length tracks at MP3 128 kbps (MP3 320 / FLAC require a paid subscription). Deezer search also supplies ISRCs, improving library matching. Configure with `DEEZER_ARL` / `DEEZER_QUALITY`; a "Test" button in Settings validates the ARL.
- Default `PROVIDER_ORDER` is now `deezer,ytdlp`. The **Monochrome/Tidal** provider is on hold pending investigation and is skipped regardless of configuration (`MONOCHROME_ON_HOLD`).
- Added an `mp3-128` transcode profile; default `OUTPUT_FORMAT` is now `mp3-128` (matches the free Deezer source, avoiding a wasteful upscale — Deezer `.mp3` passes through without re-encoding).

**Player: queue, shuffle & ducking preview**
- **Play all** / **Shuffle** the current filtered library view; the player bar gains prev/next, shuffle and repeat (off/all/one) controls with a queue position indicator.
- Playing a track from a track detail, review or compare view now **previews** it — the queue fades and ducks, then resumes where it left off when the preview ends or you leave the page.

**Duplicates**
- Walk duplicate groups with **Prev/Next** directly in the compare view.
- **Resolve duplicates**: move the unwanted copy to a recoverable **trash** (a soft delete outside the library), which triggers a Navidrome rescan so it drops from the library. A **Trash** panel in Settings shows the current count + size and can **purge** it. Locked tracks are protected from deletion.

**Inbox**
- **Search again** re-runs a queued match's default search with the item's own metadata (e.g. after enabling a new provider), and the edit-search box is pre-filled with the original query.

**UI**
- The top navigation collapses to a hamburger below 1100 px (fixes the off-centre layout between 700–1024 px) and the header stays pinned while scrolling.

## v2.0.1 — 2026-07-07

**Preserve file modified time when tagging**
- Writing a BPM tag no longer bumps the file's modified time. The original timestamp is restored after the tag write, so Navidrome rescans, backup tools and sort-by-date views are left undisturbed.
- New `PRESERVE_MTIME` setting (default `true`), exposed as a "Preserve file date" toggle in the web UI. Setting it in docker-compose locks the toggle — the environment stays authoritative and the UI cannot override it.

## v2.0.0 — 2026-07-07

Major expansion into a Spotify→library sync + downloader, on a full UI rewrite.

**Architecture**
- Refactored the `bpm_tagger.py` / `web_ui.py` monoliths into the `bpm_tagger` package (config, db, bpm, scan, notify, integrations, grabber, web) with a characterization test suite.
- Web UI migrated from server-rendered Jinja to a **React SPA** (Vite + TypeScript + Tailwind); Flask now serves a JSON API + the built bundle. Tightened CSP; added a light/dark theme toggle.

**Music grabber (opt-in, `GRABBER_ENABLED=true`)**
- Spotify playlist sync (Authorization Code OAuth) → have/missing/queued reconciliation against the library by ISRC or fuzzy score.
- Download pipeline: Monochrome (Tidal) → yt-dlp fallback → ffmpeg transcode to one format → full tags + cover → path-template filing → 3-detector BPM analysis; grabbed files marked `managed` (watcher-safe).
- Ambiguity **inbox** (choose / re-search / skip) with ntfy pings; download **queue** with progress/retry/cancel/history.
- Metadata + cover editor with template rename; m3u export; duplicate report; dry-run.

## v1.1.0 — 2026-05-22

**Deleted file detection**
- Watch mode: when a file is deleted or moved while the container is running, the track is marked `deleted` in the database immediately via filesystem events
- Scan mode: at the start of every scan, the discovered file list is compared against all tracked paths; any file no longer on disk (and not locked) is marked `deleted` automatically
- Locked tracks are never marked deleted — if a volume is temporarily unmounted, locked tracks are preserved
- Deleted tracks automatically re-enter the analysis queue if the file reappears on disk

**Web UI**
- New **Deleted** filter pill on the Library page with a live count
- Deleted tracks are hidden from the default **All** view and the **Review** queue — visible only when the **Deleted** filter is active
- New **Deleted** summary card on the Statistics page

## v1.0.8 — 2026-05-21

**Library**
- Search field filters tracks as you type (300 ms debounce) — no Enter required
- New BPM ± tolerance filter: enter a target BPM and allowance to narrow the list to a specific range
- Going back from track detail returns to the exact library state — same filter, page, and search query
- Hovering an `error` badge shows the full error message as a tooltip

**Statistics**
- New **Reviewed** summary card
- Histogram: peak bucket highlighted in a distinct colour; vertical median line

**Watch mode**
- Navidrome rescan now triggers once when the file queue drains after tagging new files (60 s cooldown) — previously never fired in watch mode
- DeepRhythm model load and release logged at INFO level

**Bug fixes**
- Re-analyze spinner rotation axis corrected
- Review count badge and library "Review" filter no longer count locked or already-reviewed tracks
- Startup migration clears stale `needs_review` flags on locked tracks from pre-v1.0.4 databases
- Locking a track no longer triggers an infinite re-scan loop
- Re-analyze button on track detail page for on-demand single-track re-analysis

## v1.0.7 — 2026-05-21

**Bug fixes**
- Re-analyze spinner now rotates around its centre instead of the corner
- Review count badge and library "Review" filter no longer count locked or already-reviewed tracks
- Startup migration clears stale `needs_review` flags on locked tracks from pre-v1.0.4 databases

**Library**
- Search field filters tracks as you type (300 ms debounce)
- New BPM ± tolerance filter
- Going back from track detail returns to the exact library state
- Error badge tooltip shows the full error message

**Statistics**
- New Reviewed summary card
- Histogram peak and median marker

**Watch mode**
- Navidrome rescan triggered once when queue drains
- DeepRhythm model load/release logged at INFO level

## v1.0.6 — 2026-05-21

**Bug fix**
- File watcher no longer re-analyzes locked tracks — locking a track via the UI no longer triggers an infinite re-scan loop caused by repeated tag writes

**Track detail**
- Re-analyze button: re-runs BPM detection for a single track immediately, without starting a full library scan

## v1.0.5 — 2026-05-21

**Build fix**
- Docker publish workflow now always checks out `main` regardless of which commit a tag points to — prevents stale builds when a tag is pushed from an older branch or wrong commit

## v1.0.4 — 2026-05-20

**Reviewed status**
- Approving or locking a flagged track now sets status to `reviewed` (green badge) instead of silently clearing the flag
- Reviewed tracks are excluded from the review queue and from `scan_review` / report re-analysis
- Re-analyzing an unlocked track resets `reviewed` back to `ok` or `review` based on the new result

**Playback buffering**
- `preload="auto"` — browser begins buffering audio as soon as the track page loads
- New **Playback Buffer** setting (default 3 s): play button waits until that many seconds are buffered before starting; shows a spinner while waiting — prevents stuttering on NAS / slow storage
- Configurable in Settings → Playback (0–30 s), persisted to `settings.json`

**Rescan-after-upgrade fix**
- Scanner auto-detects stale pre-tag hashes on startup: if >50% of done tracks show mismatches on a non-forced scan, hashes are refreshed in-place before queuing — prevents a full library rescan after upgrading from an older version
- New **Refresh Hashes** button in Settings → Scan for manual triggering
- Warning banner in Settings → Mode when `watch_all` or `scan_all` is stored (both re-analyze everything on every restart)

**Other**
- SVG favicon (purple gradient square with EQ bars)
- Version check no longer shows a 404 error when no GitHub releases have been published yet

## v1.0.3 — 2026-05-20

**Docker image size**
- New slim (default) image ships without PyTorch — ~400 MB instead of ~1.8 GB; suited for NAS and low-memory devices
- New `:full` tag includes PyTorch CPU + deeprhythm CNN for maximum accuracy on servers with spare RAM
- `USE_DEEPRHYTHM` now defaults to `false` in code (was `true`), consistent with `docker-compose.yml`
- `docs/` (screenshots) excluded from Docker build context via `.dockerignore`
- GitHub Actions workflow moved to `main`; publishes both `:latest` (slim) and `:full` on every version tag

## v1.0.2 — 2026-05-20

**Mobile UI**
- Nav bar collapses to a hamburger menu at ≤700 px — links, scan controls (with labels), and Logout all accessible from the dropdown panel
- Scan-status dot always visible in the mobile top bar so you can see Analyzing / Paused / Idle without opening the menu
- Settings sidebar becomes a horizontal-scroll pill strip on mobile instead of a stacked list
- Segmented mode control, sliders, and text inputs all adapt to narrow viewports

## v1.0.1 — 2026-05-20

**Two-phase scan**
- Discovery phase now runs first: every audio file found on disk is immediately registered in the library with status `pending`, so the full library is visible in the UI before analysis begins
- Processing phase then works through all pending tracks; interrupted scans resume naturally — pending entries survive restarts
- Library table shows a `pending` badge for tracks not yet analysed
- Statistics page "Pending" card uses the explicit count instead of deriving it

## v1.0.0 — 2026-05-18

First stable release.

**UI redesign (all screens)**
- New design system: oklch colour tokens, Inter Tight + JetBrains Mono (self-hosted), card layouts, animated scan banner, detector-bar visualisation
- Login page: shake animation on wrong password, decorative waveform bars, lockout state
- Library: CSS grid table, confidence bars, filter pills (All / Review / Locked) with live counts during scan
- Review queue: card-based layout with two-column grid and DetectorBar SVG showing all three detector values
- Track detail: real waveform computed server-side and stored in the database; click/drag scrubbing with touch support; redesigned tap-tempo button with ripple animation
- Stats: CSS flex histogram replacing canvas, six-card summary grid
- Settings: two-column layout with sidebar nav, toggle switches, number steppers, segmented controls
- About page with project story, authors, and tech stack

**Scanner improvements**
- Fixed hash capture after tag write — prevents re-analysing already-tagged files on every restart
- Stop button now cancels in-flight futures immediately instead of waiting for the full batch
- `REFRESH_HASHES=true` option to recompute stored hashes before scanning (migration path for libraries processed by older versions)
- Waveform peaks computed during BPM analysis (while audio is in OS page cache) and stored in SQLite — track detail page loads waveform instantly on subsequent visits; concurrent waveform requests for the same file are deduplicated

**Other**
- Restart button in Settings — replaces the process in-place via `os.execv`; browser reconnects automatically
- `bpm_confidence` column added to the database
- Duplicate Jinja filter registration cleaned up
