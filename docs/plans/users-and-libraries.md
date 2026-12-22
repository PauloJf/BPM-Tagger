# Plan: Song pool, user libraries, duplicates, and running without Navidrome

> Current status of all plans is tracked in [STATUS.md](STATUS.md).

Status: **Proposal, rev. 2** (2026-12-09), open questions decided (see
[Decisions](#decisions-2026-12-09)). Nothing built. Rev. 1 (2026-10-26) made
each folder an access boundary ("a member sees only their folders"). Rev. 2 drops
that: **folders feed one shared pool, and each account has its own library drawn
from the pool.** The roles and 2FA steps of rev. 1 are kept, unchanged, under
[Later: accounts](#later-accounts).

## Why

1. **Navidrome optional.** BPM Tagger works alongside Navidrome when one is
   configured. On a small box it can *replace* it, so you don't run two servers that
   index the same files. Navidrome is chosen at configuration time, not as a runtime
   failover: a client points at one server.
2. **One pool, many libraries.** Music arrives from several folders. Each song is
   stored, analysed and tagged once. Each account sees its own library with its own
   stars, ratings and plays.
3. **Duplicates handled in two layers.** *Logical* dedup is automatic: copies of
   one song act as one song. *Physical* cleanup is a separate, optional tool: see
   the candidates, compare them, keep the best file, and have every library point
   to it.
4. **One place for new music.** One folder is the *main* folder. Music Grabber
   writes there today by dropping files. Later it uploads through an API, and the
   upload goes into the requesting user's library.

## Where we are (2026-12)

- **One folder.** `MUSIC_DIR` is a single root: `scan/scanner.py` walks it with
  `os.walk`, the watcher schedules it, `web/state._assert_in_music_dir` is the path
  check, and about 20 files reference it. Subsonic `dir-` ids hash paths relative
  to it.
- **Navidrome is already optional at runtime.** `hooks.library_changed`, every
  `PeriodicSync` job and the playlist source check `navidrome_configured()` and
  do nothing without credentials. With Navidrome unconfigured and
  `SUBSONIC_ENABLED=true`, BPM Tagger already serves Subsonic clients alone, for
  a single user.
- **Per-account state exists.** `track_ratings(owner, track_id)` (stars are
  rating ≥ 4), `play_events(owner, …)`, `runs`, `run_stats_owner`, `player_state`,
  `subsonic_play_queue`, `subsonic_credentials`. The `owner` key is
  `'admin' | 'player:<id>'`.
- **Scope is by playlist.** A non-full-access player sees the tracks of their
  `player_playlists`. Every `db/subsonic.py` query takes `scope` (a list of
  playlist ids, or `None`), via `scope_sql()`. A new file is invisible to a scoped
  player until someone adds it to a playlist.
- **Duplicates.** `db.get_duplicates()` groups tracks by normalised artist + title
  **or** ISRC (union-find). "Not a duplicate" stores a group signature in
  `dismissed_dupes`. Resolving a group means trashing a file (`trash.py` moves it to
  `<data>/trash`, outside the music folder).
- **Identity gaps.** `tracks` is one row per file (`file_path UNIQUE`).
  `play_events.file_path` and `playlist_tracks.matched_file_path` refer to tracks by
  **path**, not id. `file_hash` is `size:mtime`, which can't identify copies.
  Subsonic song ids are `tr-<tracks.id>`.
- **Grabber link.** `integrations/music_grabber.py` sends requests (attributed to an
  account through `who`) and links a finished file, a path relative to
  `music_dir`, to its playlist row.

## Concepts

### Folders and the pool

```
music_folders(id, name, path, is_main, enabled, created_at)
tracks.folder_id   -- the folder the file sits under (indexed)
```

- Folders are **sources only, never access boundaries.** Roots must be disjoint
  (none inside another, compared after `realpath`). That's checked when saving.
- **Exactly one main folder.** Grabbed and uploaded files, and the optional
  "consolidate" action, write there using the existing `path_template.py`. When
  upgrading, `MUSIC_DIR` becomes folder 1, main, named "Music", so a single-folder
  install keeps working unchanged.
- **Disabling or removing a folder hides it and keeps its history (D6).** Its
  tracks leave the pool, because pool queries join enabled folders, but their rows,
  plays, ratings and library entries stay as they are. Re-enabling the folder
  brings everything back. *Forget folder* is a separate, confirmed action: it marks
  the tracks `deleted` and drops their library items. Files are never touched.
- **An offline mount is not a deletion.** If a folder's root is missing or empty at
  scan time (an unmounted drive, a NAS that is down), the scanner marks the folder
  *offline* and skips it, instead of marking thousands of tracks deleted. It comes
  back on its own when the root reappears.
- **The pool** is every live, *canonical* track in every enabled folder (see
  below). The admin and any account with the "all" rule see the whole pool.

### Song identity and logical dedup

One row per file stays, since BPM, tags, waveform and loudness are all per file.
Copies of the same song are linked rather than collapsed:

```
tracks.canonical_id   -- NULL = this row is the song; else the row it is a copy of
track_aliases(old_id PRIMARY KEY, new_id, reason, created_at)
```

- **Pool queries show canonical rows only** (`canonical_id IS NULL`). A copy stays
  in the database (so the scanner doesn't rediscover it) but is never listed,
  picked, counted or streamed in its own right.
- **Everything per account refers to the canonical id:** library items, ratings,
  plays, playlist matches and queues. Linking a copy *moves* its references to the
  canonical row (see [Repointing](#repointing)).
- **Automatic linking needs strong evidence.** Either the same ISRC with durations
  within 2 s, or matching Chromaprint fingerprints (D3). Artist + title alone is
  never enough: remixes, live versions and radio edits share it. Weak matches go to
  the [Duplicates](#physical-cleanup-the-duplicates-workbench) review list, as today.
- **Fingerprints (D3).** Each file is fingerprinted with `fpcalc` (first 120 s), and
  the result is stored as `tracks.fingerprint` plus `fingerprint_hash`, the file hash
  it was computed from. This happens during analysis: the audio is already being
  decoded for BPM, so it costs little, and existing libraries get a one-off
  background pass with progress on the activity feed. The same recording encoded
  differently yields *similar* fingerprints, not identical ones. So fingerprints
  only *confirm* candidate pairs: pairs from the existing artist + title / ISRC
  grouping, or with durations within 2 s and the same first fingerprint block. A pair
  is linked when the bit-error rate over the overlapping part is under a threshold
  (tuned on real copies, starting around 0.15). That avoids comparing every pair in
  the library. Same fingerprint with durations that differ a lot (a radio edit or an
  extended mix) → review, never auto-link.
- **Choosing the canonical copy.** The best copy wins: lossless before lossy, then
  higher bitrate, then a locked or reviewed BPM, then the main folder, then fuller
  tags. It can be overridden by hand.
- **`track_aliases`** keeps old ids working. A `tr-<old>` that a Subsonic client or
  the iOS app cached still resolves, a queue snapshot holding an old track still
  plays, and a merge can be undone.

### User libraries

An account's library is **rules plus exceptions**, computed in SQL:

```
library_rules(owner, kind, ref)     -- kind: all | folder | playlist ; ref = folder/playlist id
library_items(owner, track_id, state, added_at, via)
                                    -- state: added | removed ; via: manual | request | upload | import
PRIMARY KEY (owner, track_id) on library_items
```

`visible(owner) = (rules ∪ added items) − removed items`, canonical tracks only.

| Today's account | Becomes |
|---|---|
| admin | rule `all` |
| member, or a full-access player | rule `all` |
| playlist-scoped player | one `playlist` rule for each of their `player_playlists` |
| new account | **the admin chooses on the create form (D2):** *Everything* (`all`), *Empty*, or *Specific folders/playlists* (`folder` / `playlist` rules) |

**Who edits a library (D1):**

| Role | Sees the pool? | Edits own library |
|---|---|---|
| admin | yes, always | edits every account's rules and items |

*Update (after step 11):* the admin has a library of their own too, edited the same way
(rules + items, starting as `all`). The admin's tools (the Library page's default *All music*,
Duplicates, stats, playlists' entries) keep working on the whole pool; *My library*, Run and Listen's
*Library* source, Similar and Subsonic follow the admin's library. The *No owner* count still
ignores it, since an `all` admin library would leave nothing to find.
| member | yes: a **Pool** view (Library page filter "All music" vs "My library") | yes: "Add to my library" / "Remove" on any track, album or selection |
| player (kiosk) | no | no: only what the admin assigns |

The rules themselves (all / folder / playlist) are admin-only. A member's own edits
are always `library_items`.

This keeps every existing account exactly as it is, removes the "new file is
invisible" problem (use a `folder` or `all` rule), and allows a hand-curated
library ("Add to my library" / "Remove from my library" on any pool track).
A `removed` item stops a rule from bringing a song back.

- **Scope object.** One `LibraryScope` per request, built from the session,
  replaces the playlist-id list everywhere it's passed today: the `scope_sql()` hook
  in `db/subsonic.py`, the Run and Listen queue builders, Library, search, artists,
  albums, Related and Similar, stats. It renders as one `EXISTS (…)` clause. Should
  a large pool make it slow, the visible set can later be cached in a table.
- **Paths.** `_assert_in_music_dir` becomes `_assert_in_pool(path)`: the path must
  be under an enabled folder, and for non-admin accounts the track must be visible
  to them. This covers audio, images, lyrics, loudness and waveform.
- **Shared tags.** Tag edits change the file, and the file is shared. That's
  intended. Per-user tag overrides are a non-goal.
- **Playlists (D5).** A new `playlists.owner` column: `NULL` = admin/global, as today,
  or `player:<id>` for a member's own playlist. Also `playlists.shared`: 0 = private
  (the default for member playlists), 1 = visible to other accounts. Members create,
  edit and delete only their own local playlists. Navidrome-source playlists stay
  admin/global. Every viewer sees a playlist's entries filtered by their own scope,
  so a shared playlist never leaks tracks outside the viewer's library. Subsonic
  `createPlaylist` / `updatePlaylist` / `deletePlaylist` open up to members for their
  own playlists, and `public` maps to `shared`. A `playlist` library rule may point
  only at a global or shared playlist.

### Repointing

Any merge (logical link, canonical swap or physical delete) runs one routine,
`identity.repoint(old_id, new_id)`, in one transaction:

| Table | Action |
|---|---|
| `library_items` | move; on conflict keep the earliest `added_at` |
| `track_ratings` | move; on conflict per account keep the **higher** rating, and `disliked` if either copy was disliked |
| `play_events` | rewrite `track_id` (new column, see step 2) |
| `playlist_tracks.matched_file_path` | rewrite to the new path |
| `subsonic_play_queue`, `player_state` | left alone; resolved through `track_aliases` when read |
| `grabber_requests.path` | rewrite |
| `track_aliases` | insert `old → new`; existing aliases that point at `old` are re-pointed to `new` |

### Physical cleanup: the Duplicates workbench

An extension of today's Duplicates page. Nothing happens to files without an
explicit action.

- **Lists:** *Linked copies* (auto or manual, each wasting disk), *Possible
  duplicates* (weak matches, as today), *Dismissed*.
- **Compare:** side by side: format, bitrate, size, duration, folder, BPM per
  detector, tags, waveform, and an A/B player at one position.
- **Actions per group:**
  - *Same song*: link without touching files (logical only).
  - *Keep this one*: make it canonical, repoint, trash the others (`trash.py`; still
    recoverable until purged).
  - *Replace*: a better file appears (e.g. FLAC for an MP3). It becomes canonical,
    every library picks it up through repointing, and the old one goes to the trash.
  - *Consolidate*: move the kept file into the main folder using the path template.
    The app updates `file_path` and `folder_id` in place, so ratings, plays and BPM
    are kept. This answers rev. 1's "moved files" question for moves the app makes.
  - *Not a duplicate*: dismiss, as today.
- **Bulk:** "keep the best copy in every linked group", with a dry-run summary
  first (files, bytes freed, libraries affected).

### Navidrome modes

One setting, `server_mode`:

- **`companion`**: Navidrome configured. Rescan hook and Navidrome playlists as
  today. **Sync is per account (D4):** each account can link its own Navidrome
  login, and its stars, ratings and play counts sync with that Navidrome user. The
  admin's existing settings become the admin account's link. Navidrome isn't told
  about BPM Tagger's per-user libraries. Sync only touches tracks both sides know
  (matched by `nd_song_id`, which is the same for every Navidrome user).

  What per-account sync needs, since today it is single-user by design:
  - A Navidrome row in `account_links` (see
    [Per-account connections](#per-account-connections-and-preferences)) holding the
    username and password. The password is stored readable, because Subsonic token
    auth needs it, like `subsonic_credentials.password`. It is masked in the UI and
    never sent to a browser. Members link their own account in their profile; the
    admin can link anyone's.
  - **Per-account baselines.** The star baseline moves from `tracks.starred_base`
    (global) to the per-account `track_ratings` row, which already has `rating_base`.
    The admin's existing baselines are copied over once.
  - **Per-account play counts.** Pulled counts go to
    `nd_play_counts(owner, track_id, play_count, last_played)`, not
    `tracks.play_count`. That column stays as the admin's value for existing readers,
    the same pattern as the `tracks.starred` projection.
  - `PeriodicSync` loops over enabled links, one account at a time, with per-account
    errors on the Settings page. A failing link never blocks the others.
  - Scrobbles go to the playing account's own Navidrome user (as ListenBrainz does
    today).
- **`standalone`**: no Navidrome. Requires the Subsonic API, turns the sync jobs
  off and hides their settings. Play counts shown to an account come from their own
  `play_events` (`tracks.play_count` remains the companion-mode pull).

`auto` (the default) picks `companion` when Navidrome credentials are set, and
otherwise `standalone`. It's a config mode, not a health check.

**Gaps to close for standalone** (checked against what Navidrome clients actually
call):
- `getMusicFolders` returns one fixed folder. It should return **"My library"**
  (the account's scope) and, for accounts with the `all` rule, **"All music"**, and
  honour `musicFolderId` on list, search and random calls. These are *views*, not
  disk folders, so clients see libraries rather than mount points.
- `getUser` and `getUsers`: report the real folder list and roles.
- Folder browsing (`getIndexes` / `getMusicDirectory`, `dir-` ids): one top-level
  directory per pool folder, with ids hashed from `folder_id` + relative path.
- Not planned: podcasts, shares, jukebox, video. (Internet radio and the user
  methods were added later; see docs/subsonic-api.md.)

### Per-account connections and preferences

Today every setting is install-wide, apart from `accent_hue` and `listen_mode` on
`players`. A review of all 89 config keys sorts them three ways.

**Connections: one per account (D7).**

```
account_links(owner, service, username, secret, enabled, created_at,
              last_sync_at, last_error)      PRIMARY KEY (owner, service)
              -- service: navidrome | listenbrainz
```

- **ListenBrainz.** Each account sets its own user token and its own on/off. A play
  is sent with *its owner's* token. `play_events` already records the owner, and the
  per-row `lb_state` keeps working unchanged. The "now playing" notice uses the
  playing account's token, and *Export past plays* runs per account, over that
  account's own plays. The install-wide `listenbrainz_token` / `listenbrainz_enabled`
  become the admin's link once. `listenbrainz_owners` ("Whose plays") is dropped: an
  account with no token sends nothing. If it was set to `all`, the upgrade note says
  that other accounts' plays used to go to the admin's profile and now need their own
  token.
- **Navidrome**, as above (D4).
- **Secrets.** Shown masked, never returned to a browser, and set only by the
  account itself or the admin. They're stored like the existing secrets (readable,
  because the services need the raw value), so the DB file's permissions matter.

**Preferences: per account, with the install-wide value as the default (D8).**

```
account_settings(owner, key, value_json, updated_at)   PRIMARY KEY (owner, key)
```

Only keys on an explicit allowlist can be stored. Missing = inherit the global value,
the same rule `listen_mode` already follows. The admin's Settings page edits the
**defaults**. Each account gets a **My preferences** page (players: set by the admin
from People, since the kiosk has no settings page).

| Key | Why per person |
|---|---|
| `run_presets` | Cadences are personal: one runner's "Easy 155" is another's "Easy 170". Also feeds that account's Subsonic Run playlists. |
| `run_stretch_limit_pct` | How much tempo change someone tolerates before it sounds wrong to them. |
| `run_octave_fold` | Whether half/double-time tracks count for that runner. |
| `pick_use_ratings`, `pick_weights`, `pick_new_factor` | How strongly *my* ratings steer *my* picks; ratings are already per account. |
| `normalize_playback`, `loudness_target_lufs` | Volume levelling is a listening preference (the measured loudness per track stays shared). |
| theme (light/dark) | Today per browser (`localStorage`); following the account means it is the same on every device. |

One permission moves with them: `music_grabber_members_request` becomes a per-account
**Can request music** flag (the global value is the default for new accounts), since
it is about who, not the install.

**Per device: stays in the browser.** `playback_buffer`, `preload_ahead`,
`preload_cache_mb` and `run_preload_tracks` depend on the phone's storage and
network, not the person. They keep their install-wide defaults and get a per-device
override in the browser, next to the offline cache they size. The Run page's
remembered source, target and mode stay per device as today (the account's queue
already syncs through `player_state`).

**Install-wide: stays global.** Everything else: detection and scanning (`bpm_*`,
`multi_segment*`, `use_*`, `write_tags`, `extensions`, `path_template`, `lyrics_mode`,
artwork fetching), security and sign-in (`ui_*`, TOTP, lockouts), the server itself
(`server_mode`, `subsonic_*`, `ui_port`, threads), and admin integrations (ntfy,
Music Grabber URL and key, `sync_interval_minutes`). These describe the install or
its files, which everyone shares.

**Reading them.** One helper, `prefs(owner)`, merges the account's rows over the
config. Every reader of a per-account key goes through it: the Run queue builder,
`/api/settings` for the session, the weighted pickers, and the Subsonic Run
playlists. A test lists the allowlist against the config so a new key has to be
classified (per account / per device / install-wide) before it ships.

### Getting music in: the main folder and the ingest API

- **Now (file drop):** Music Grabber writes into the main folder, and the watcher
  picks the file up. When a finished `grabber_requests` row is linked, the track is
  added to the requesting account's library (`via = 'request'`).
- **Ask the pool first:** before sending a request to the grabber, look the song up
  in the pool (ISRC, then normalised artist + title). If it's already there, just
  add it to the requester's library. Nothing is downloaded.
- **Later (upload):** `POST /api/v1/ingest` with an API key scoped `ingest`. It takes
  a multipart file, optional metadata and an optional `for_owner`. It writes into the
  main folder using the path template and analyses the file right away (BPM, tags,
  loudness). It runs the identity check: a strong match becomes a copy of the existing
  song, or the new canonical if it's better. Then it adds the track to the requester's
  library and returns `{track_id, canonical_id, linked}`. This needs a matching change
  in Music Grabber.

## Core vs optional

- **Core** (`scan/`, `db/`, root modules): `music_folders`, the multi-root scanner and
  watcher, `folder_id`, `canonical_id`, `track_aliases`, auto-linking by ISRC +
  duration, `repoint`. Single-user installs benefit from all of it, and none of it
  imports `web/` or `integrations/`.
- **Fingerprinting** is core identity, but the core doesn't require it: `fpcalc` is
  installed in both Docker images (the `libchromaprint-tools` package, about 1 MB) and
  called by subprocess, with no Python dependency. When it's missing (a bare local
  install, the core-only CI job), linking falls back to ISRC + duration, and the
  tests that need it are skipped. A `FINGERPRINT_ENABLED` toggle, on by default in
  Docker, allows turning it off on slow hardware.
- **Optional** (`web/`, `integrations/`): libraries and scope, the Duplicates
  workbench, the ingest API, `server_mode`, Subsonic folder views, member playlists,
  per-account links (Navidrome, ListenBrainz) and per-account preferences.
- `tests/test_core_isolation.py` stays green, and new core tests get
  `pytest.mark.core`.

## Steps

Each step ships alone and leaves existing installs behaving the same.

1. **Standalone mode, explicit.** ✅ Built 2026-12-09 on `feature/standalone-mode`.
   `server_mode` (auto / companion / standalone) with `config.navidrome_active()` as
   the one gate (rescan hook, manual and background syncs, scrobble forwarding,
   Navidrome playlist source). Settings show the mode and hide the Navidrome settings
   in standalone, and the README documents running without Navidrome. *Correction to
   rev. 2:* play counts needed no change. `tracks.play_count` is already bumped
   locally on every play (web player and Subsonic scrobble), so it works without
   Navidrome. Per-account counts from `play_events` belong to step 5.
2. **Identity groundwork (core).** Add `play_events.track_id` (filled from
   `file_path`, written on every new play) and make readers use it. Add
   `track_aliases` and resolve through it on `tr-` lookups and queue loads. App-made
   moves update rows in place. No visible change.
   ✅ *Built* on `feature/standalone-mode` (`db/identity.py`): `play_events.track_id`
   (backfilled, filled on insert by a trigger, indexed) with every reader joining on
   it; `track_aliases` kept flat, followed by `get_track_by_id` and
   `subsonic_tracks_by_ids` (so saved play queues and `tr-` ids survive);
   `move_track_path` used by the tag-edit rename and by the watcher's move events
   (a file moved inside the library keeps its id, plays, ratings and playlist
   matches instead of becoming a new track).
3. **Multiple folders (core).** `music_folders`, `tracks.folder_id` (filled in),
   multi-root scanner and watcher, `_assert_in_pool`, Settings → Folders (add,
   rename, remove, set main, overlap check), a folder filter on the Library page,
   folder-aware Subsonic `dir-` ids, Docker docs for several mounts. `MUSIC_DIR`
   becomes folder 1 (main).
   ✅ *Built* on `feature/standalone-mode` (`db/folders.py`, `web/api/folders.py`,
   Settings → Folders). Disabling sets the tracks' status to `deleted` and keeps the
   old one in `tracks.hidden_status`, so every existing live filter drops them with
   no query changes, and enabling restores them without re-analysis; purge and the
   missing-files count skip them. `folder_id` is kept by triggers. The scanner walks
   each enabled folder and spares offline ones; watch mode re-checks the folder list
   every minute. Subsonic `getMusicFolders` still returns one folder; step 5 turns it
   into "My library" / "All music".
4. **Logical dedup with fingerprints.** ✅ Built 2026-12-09 on `feature/standalone-mode`.
   *Notes on what was built:* a copy is hidden the same way as a disabled folder's
   tracks (`status = 'deleted'`, real status in `hidden_status`), so every existing
   live filter drops copies with no query changes and a scan leaves them alone; a
   folder re-enabled keeps its linked copies hidden. Raw fingerprints (`fpcalc -raw`)
   are compared by bit-error rate at the best offset within ±8 frames; the threshold
   is 0.15 and still needs tuning on real copies. A song whose file goes missing hands
   over to its best remaining copy at the next pass. `repoint` covers ratings, plays,
   playlist matches, `grabber_requests.path` and aliases; `library_items` joins in
   with step 5. A hand-picked song is pinned (`canonical_pinned`).
   Original scope: `fpcalc` in both images,
   `tracks.fingerprint`, fingerprinting during analysis plus a one-off backfill
   pass, `canonical_id`, auto-linking (ISRC + duration, or a fingerprint match), the
   canonical-choice rule, `repoint`, pool queries filtering out copies. The first
   linking pass runs only after the backfill finishes. It ends with a summary on
   the Duplicates page so you can review what was linked, and any link can be undone.
5. **User libraries.** ✅ Built 2026-12-09 on `feature/standalone-mode`.
   *Notes on what was built:* `db/library.py` (`LibraryScope.sql()` is one
   `AND col IN (…)`; `library_scope()` returns None for an `all` rule with nothing
   removed, so most accounts pay nothing). `scope_sql()` takes a `LibraryScope` as
   well as the older playlist list, so every Subsonic query, the dir and artist
   caches and Similar take it unchanged. Subsonic's `Principal` splits `scope`
   (tracks) from `playlists` (which playlists the account may open); a member's
   playlist lookups no longer 404. Kiosk players are still edited through
   whole-library + playlists, mirrored into `all` / `playlist` rules; the rule
   editor is for members. The path guard enforces the library for players only:
   members browse the pool by design (D1). `repoint` moves `library_items` (earliest
   `added_at` wins). Not done here: stats per account and albums/artists pages
   filtered to "My library" (the Library page's track list is).
   Original scope: `library_rules`, `library_items`, `LibraryScope` everywhere
   (web and Subsonic), migration of existing accounts, the member Pool view with
   "Add to / Remove from my library" (D1), the admin rule editor and the
   create-account library choice (D2), an endpoint-wide leak test (an account cannot
   list, stream or read a track outside its scope), and Subsonic "My library" /
   "All music" folders.
6. **Member playlists (D5).** ✅ Built 2026-12-09 on `feature/standalone-mode`.
   *Notes on what was built:* `web/playlist_access.py` holds the rules
   (`can_see`, `can_edit`, `can_create`, `annotate`). `playlists.owner` is NULL for
   the admin's (global) playlists, else the owner key; `shared` makes a member's
   playlist visible to everyone. A `before_request` guard on the playlists
   blueprint 404s a playlist the session can't see and 403s writes by anyone but
   the owner (the admin passes). Entries are filtered by the viewer's library in
   the track list, stats, `.m3u` export, Run, Listen and Subsonic, so sharing never
   leaks a song outside someone's library; Subsonic's `songIndexToRemove` counts in
   that filtered list. Members create Local playlists only (no Navidrome mirrors).
   A library rule can't target someone's private playlist (400). Subsonic
   `public` maps to `shared`; `owner` is the account name. Players still can't
   edit playlists.
   Original scope: `playlists.owner` and `shared`, member create, edit
   and delete in the SPA and over Subsonic, and per-viewer filtering of entries.
7. **Duplicates workbench.** ✅ Built 2026-12-09 on `feature/standalone-mode`.
   *Notes on what was built:* `web/dedup_workbench.py` (plan + do for each action,
   so the dry run and the action share one code path) and endpoints in
   `web/api/dedup.py`. *Keep* (`/api/dedup/keep`, optional `link` to fold in a
   possible-duplicate group) also covers *Replace*: pick the better file. *Clean up*
   keeps every linked song's file and trashes its copies. *Consolidate* moves the
   song with `PATH_TEMPLATE` into the main folder through `move_track_path` (same row
   id) and sets `folder_id`. A library holds songs and folder rules match the song's
   own folder, so when an action changes the song's file or folder, accounts that
   would lose it get a `library_items` row (`via='dedup'`); the dry run reports how
   many. `trash_items` records every trashed file (also the track page's Delete) with
   the row's previous status; *Restore* puts the file back and the row returns as it
   was (a linked copy hides behind its song again). Purging the trash clears the
   ledger. Locked files are never trashed. Compare shows folder, size, bitrate, role
   and fingerprint similarity. Not done here: a *Dismissed* list and an A/B player at
   one position (the compare page's per-column previews remain).
   Original scope: Compare view (with the fingerprint similarity), Keep,
   Replace, Consolidate, the bulk dry-run, and trash integration.
8. **Per-account connections (D4, D7).** `account_links`. ListenBrainz first (small:
   the owner is already on every play): per-account token, on/off, now-playing and
   export, migration of the global token to the admin, `listenbrainz_owners` retired.
   ✅ *ListenBrainz half built* on `feature/standalone-mode`: `db/links.py`
   (`account_links`, cleared when a player is deleted), `migrate_global_token`
   (once, `app_counters` marker `lb_links_migrated`), `/api/account/listenbrainz`
   (own link; the admin may pass `owner`), `/accounts` overview for the admin, a
   members' `/account` page, and the Settings card listing every account.
   ✅ *Navidrome half built* 2026-12-09 on `feature/standalone-mode`:
   `integrations/navidrome_accounts.py` (`creds(owner)`, `linked_owners`, `scrub`),
   `db/nd_sync.py` (`track_ratings.star_base`, `nd_play_counts`, per-owner readers
   and writers). `sync_stars` / `sync_ratings` / `pull_play_counts` take an `owner`;
   the admin's path still uses `tracks.starred_base` / `tracks.play_count`. Another
   account's star is its rating ≥ 4, so a pulled star moves its rating.
   `PeriodicSync` syncs playlists once, then each linked account in turn and records
   its `last_error`. `forward_scrobble` uses the playing account's login. One
   deviation: the admin's settings were **not** copied into an `account_links` row.
   The admin's link *is* the Settings login (it also drives rescans and playlist
   syncs), so there is one place to edit it and nothing to migrate. Errors are
   scrubbed of query strings (the Subsonic token and salt) before they are stored
   or returned. Member Library rows show their pulled counts; other readers still
   use `tracks.play_count`.
   Original scope: per-account star baselines and play counts, per-account scrobbles,
   `PeriodicSync` looping over links, migration of the admin's settings into the
   admin's link. Profile page section "Connections".
9. **Grabber flow per user.** Check the pool before requesting, and add finished
   requests to the requester's library.
   ✅ *Built* 2026-12-09 on `feature/standalone-mode`: `music_grabber.find_in_pool`
   (ISRC, then exact normalised artist + title; hidden copies never match) and
   `take_from_pool` (status `in_pool`, playlist row *have*, library add). A new
   `grabber_requesters (source_ref, owner, added)` table records every account
   that asked for a ref, so a request shared by two accounts lands in both
   libraries; `added` makes it once, so a later removal sticks. `_settle` (was
   `_link_finished`) resolves a file that has since become a linked copy to its
   song. `refresh_active` runs from `PeriodicSync` when the link is set up. The
   admin and the guest have the whole pool, so nothing is written for them.
   Left out: a fuzzy pool match (exact normalised only, to avoid adding the
   wrong song).
10. **Ingest API** (with Music Grabber). `POST /api/v1/ingest` and its key scope.
    ✅ *BPM Tagger side built* 2026-12-09 on `feature/standalone-mode`: `db/api_keys.py`
    (`api_keys` table; key shown once, SHA-256 stored, `bpt_` prefix, scopes, revoke
    keeps the row), `web/ingest.py` (upload to `<data dir>/ingest-tmp` first, so the
    watcher never sees a partial file; form metadata written to the tags and wins
    over the file's; path template + `unique_path` into the main folder; then
    `process_file(force=True)`, a tag-index update for that file and `link_copies()`
    under one lock), `web/api/ingest.py` (`/api/v1/ingest`, CSRF-exempt, key in
    `Authorization: Bearer`; `/api/api-keys` admin-only), the Settings card.
    `for_owner` takes a username, `player:<id>` or `admin`, and adds with
    `via='upload'`. Linking reuses `run_linking`, so "a copy, or the new canonical
    if better" is the same `_score` as everywhere else. Not done here: the Music
    Grabber side (uploading instead of writing into the folder), which belongs in
    that repository; a content-hash check for re-uploading the very same file
    (it becomes a `(2)` copy and is linked).
    *Account link for Music Grabber* (2026-12-10, `claude/eager-johnson-o2l4io`):
    a Music Grabber **account** maps to one BPM Tagger account. Music Grabber
    derives it from the account's library login when that points at this
    server's Subsonic API (same username), else the Music Grabber admin picks it
    from `GET /api/v1/accounts`. It then uploads with `for_owner`, and claims
    songs the pool already has with `POST /api/v1/library-items` (path, ISRC or
    exact title + artist; an account's own removal wins; `via='request'`).
    Songs in nobody's library show under the admin's **No owner** filter
    (`ORPHAN_SQL` in `db/library.py`), with a bulk "add to an account's library".
11. **Per-account preferences (D8).** `account_settings` with its allowlist,
    `prefs(owner)` in every reader listed above, **My preferences** for members, the
    admin editing a player's preferences from People, per-device overrides for the
    buffer and offline-cache keys, theme following the account, and the per-account
    *Can request music* flag. A classification test over every config key.
    ✅ *Built* 2026-12-09 on `feature/standalone-mode`: `db/account_settings.py`,
    `web/prefs.py` (`ACCOUNT_KEYS` with validators, `PERMISSION_KEYS`
    = `can_request`, `DEVICE_KEYS`, `INSTALL_WIDE`; `prefs(st, owner)` returns the
    config itself when nothing is overridden, so most requests pay nothing). Routed
    through it: Run queue/ready/readiness, playlist cadence stats and split
    (`playlist_ops`), Listen and radio picks, Related "similar", Subsonic random,
    similar and Run playlists (`_run_presets(st, who)`), `/api/settings` for
    non-admins, `/api/me` (levelling, `theme`). `/api/account/prefs` (own, or any
    account for the admin; the admin's own are the Settings page, so only a theme
    is kept for it) and `/api/account/theme` (every role). Deviations: the
    per-device overrides live only in the browser (`lib/devicePrefs.ts`) and cover
    `preload_ahead`, `preload_cache_mb` and `run_preload_tracks`; `playback_buffer`
    is classified per device but nothing in the player reads it today. The
    My preferences form leaves out the six rating weights and the new-songs
    factor (the API takes them). The admin's pick-preview still shows the
    defaults.

Steps 1–3 can be built in any order. 4 needs 2. 5 needs 2 and is simpler after 4.
6 and 9 need 5. 7 needs 4. 8 needs 2 and is independent of the rest. 11 needs
nothing and can come any time; the ListenBrainz half of 8 needs nothing either.

## Later: accounts

Unchanged from rev. 1, and separate from this plan: role presets (admin / member /
kiosk; migrate the shared `RUN_PASSWORD` guest to a kiosk account), per-account TOTP
with a policy setting (optional / required for admin / required for all),
self-service password change, a session list with revoke, and eventually moving the
admin into the account table.

## Verification

Backend: `pytest -q`, `ruff check bpm_tagger/ tests/`, the core-isolation test, and
the core-only CI job. Frontend: typecheck, `npm test`, build. Per step, on a copy of
a real database:

- **Steps 2–4:** the counts of ratings, plays and playlist matches before and after
  match exactly, and a cached `tr-<old>` still streams.
- **Step 3:** a single-folder install is unchanged.
- **Step 5:** with two accounts and disjoint libraries, check Library, Run, Listen,
  search, stats, Related, direct audio URLs and Subsonic (Symfonium, Feishin, the
  iOS app) for leaks.
- **Step 6:** a dry run matches what the action actually does, and every trashed
  file is recoverable.

User-facing steps update `README.md`, `DOCKERHUB_README.md` and `CHANGELOG.md` in
the same commit. Step 1 also changes the positioning in `CLAUDE.md` (from "companion,
never a replacement" to "companion or standalone").

## Risks

- **Wrong auto-links.** These merge plays and ratings across different recordings.
  Mitigation: strong evidence only, aliases make it reversible ("unlink" restores
  the copy and moves back the references made since), and the first-pass summary.
- **Leaks.** An endpoint returns track data without a scope. Mitigation: one scope
  object and the endpoint-wide test. A new endpoint in `_PLAYER_ALLOWED` without a
  scope check fails it.
- **Breadth.** `MUSIC_DIR` appears in about 20 files, and scope reaches every
  track query.
- **Speed.** The scope is an `EXISTS` subquery on every query. It needs measuring
  on a 50k-track pool, with a materialised visible set held in reserve.
- **Fingerprint backfill.** One decode of 120 s per file across the whole library:
  hours on a big library on a small CPU. It runs in the background, throttled, can be
  resumed, and is skipped for files whose `fingerprint_hash` still matches. The
  threshold needs tuning on real copies before auto-linking goes on.
- **Stored Navidrome passwords.** Per-account links keep readable passwords in the
  database (Subsonic token auth requires it). The DB file's permissions matter more,
  and the README should say so.
- **Positioning.** Standalone mode makes BPM Tagger a full music server, with all
  the support that brings. The README should say plainly what isn't covered.

## Decisions (2026-12-09)

| # | Question | Decision |
|---|---|---|
| D1 | Who adds to a library? | **Members** browse the whole pool and add or remove songs in their own library. **Players** (kiosk) never see the pool, only what the admin assigns. The admin edits anyone's rules and items. |
| D2 | A new account's library | **The admin picks when creating the account:** *everything* (`all` rule), *empty*, or *specific folders/playlists*. No silent default. |
| D3 | Fingerprinting | **From the start.** Chromaprint (`fpcalc`) is a strong auto-link signal in step 4, not a late extra. |
| D4 | Navidrome sync with several users | **Per account.** Each account can hold its own Navidrome login. Stars, ratings and play counts sync between that account and its Navidrome user. |
| D5 | Member playlists | **Yes, private by default.** Members own their local playlists and can share them. Admin playlists stay global. |
| D6 | Removed or disabled folder | **Keep history, hide tracks.** Rows, plays, ratings and library entries stay, and re-enabling the folder brings everything back. A separate *Forget folder* action purges. |
| D7 | ListenBrainz with several users | **One token per account**, like the Navidrome links. Each account's plays go to its own ListenBrainz profile; "Whose plays" is retired. |
| D8 | Which other settings are per user | Run presets, max stretch, octave fold, rating weights, volume levelling and theme become **per-account preferences** that inherit the install-wide value; the "members can request" flag becomes per account. Buffer and offline-cache sizes are **per device**. Everything else stays install-wide. |
