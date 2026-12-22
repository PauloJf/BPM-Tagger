# Subsonic API — endpoint reference

BPM Tagger can serve the [Subsonic](http://www.subsonic.org/pages/api.jsp) /
[OpenSubsonic](https://opensubsonic.netlify.app/) API, so Subsonic apps
(Symfonium, Feishin, DSub, play:Sub, Amperfy…) can browse and stream your library
directly. This page lists what's implemented and how each method behaves.
Design notes and history are in [`plans/subsonic-api.md`](plans/subsonic-api.md).

> `tests/test_subsonic_docs.py` checks that every method the server implements
> is listed here, so this page can't fall behind the code.

## Turning it on

| Variable | Default | |
|---|---|---|
| `SUBSONIC_ENABLED` | `false` | Serve `/rest`. Needs `ENABLE_UI=true`. Off means the routes don't exist (404). Also a toggle in **Settings → Subsonic API**, applied on restart. |
| `SUBSONIC_ALLOW_PLAIN_PASSWORD` | `false` | Accept `p=` (plain or `enc:` hex) from any address. Off: only over https (`UI_PUBLIC_URL` https) or from a private/loopback address. |
| `SUBSONIC_TRANSCODE` | `false` | Re-encode `stream` on request (ffmpeg → Opus/MP3). |
| `SUBSONIC_RUN_PLAYLISTS` | `true` | Expose each Run preset as a read-only playlist. |
| `SUBSONIC_RUN_API` | `true` | The `bpmTaggerRun` extension: Run mode for apps (see Run mode below). Off, its methods answer error `0` and it isn't advertised. |
| `SUBSONIC_ARTIST_INFO` | `true` | Biography and similar artists for `getArtistInfo2` (online lookups, cached 24 h). |
| `SUBSONIC_FETCH_LYRICS` | `false` | Look up lyrics a file doesn't have on LRCLIB when an app asks, and save them. |
| `SUBSONIC_USER_MANAGEMENT` | `false` | Let the admin's Subsonic login create, change and delete accounts (`createUser`, `updateUser`, `deleteUser`, another account's `changePassword`). Off: a leaked admin app password can stream but not touch accounts. Also a toggle in **Settings → Subsonic API**. |
| `UI_THREADS` | `0` (auto) | Server threads: 12, or 24 while the API is on. |

In the app, choose **OpenSubsonic** (or Subsonic) as the server type, **not
"Navidrome"**. An app's Navidrome mode uses Navidrome's own internal API, which
BPM Tagger doesn't provide.

## Requests and responses

- **URL:** `/rest/<method>` or `/rest/<method>.view`, with `GET` or `POST`
  (form body: OpenSubsonic `formPost`).
- **Common parameters:** `v` (API version, accepted but not enforced), `c` (the
  app's name, shown under Connected apps), `f` (`xml` default, `json`, `jsonp` +
  `callback`).
- **Envelope:** `version="1.16.1"`, `type="bpm-tagger"`, `serverVersion`,
  `openSubsonic=true`. Errors are HTTP 200 with `status="failed"` and
  `error{code,message}`, as the spec requires. Binary methods (`stream`,
  `download`, `getCoverArt`) return the bytes on success, or the error envelope
  on failure.
- **Stateless:** no session, no cookie, no CSRF. Every request authenticates.

### Authentication

Subsonic credentials are **separate from the web login**. Generate them per
account in **Settings → Subsonic API**; each is shown once and can be revoked.

| Mode | Parameters | Notes |
|---|---|---|
| API key (OpenSubsonic `apiKeyAuthentication`) | `apiKey` | Preferred. Stored sha256-hashed. Sending `u` as well is error 43. |
| Token | `u`, `t` = md5(password + `s`), `s` | Uses the account's generated Subsonic password. |
| Password | `u`, `p` (or `p=enc:<hex>`) | Only over https / from a private network unless `SUBSONIC_ALLOW_PLAIN_PASSWORD`; otherwise error 42. |

The admin's username is the admin username, or `admin` when the web UI uses a
password only. Player users log in with their own username.

Failed attempts count toward the same per-IP / per-account / global lockout as
the web login (Settings → Login protection).

### Accounts and scope

| | Admin | Player user |
|---|---|---|
| Sees | the whole library | only tracks of its assigned playlists (the Run-mode rule): every browse, search, list, and by-id lookup |
| Stream / star / scrobble | anything | only in-scope songs (error 70 otherwise) |
| Playlists | read all; create/edit/delete **Local** ones | read its own; no writes (error 50) |
| `startScan` | yes | no (error 50) |
| `getNowPlaying` | every account's apps | its own apps |

A player has no Subsonic access until the admin generates credentials for it.
Disabling or deleting the player cuts access on its next request.

### IDs

| Prefix | Meaning | Stable? |
|---|---|---|
| `tr-<n>` | song (`tracks.id`) | yes, across rescans |
| `al-<hash>` | album: normalized (album artist, album) | yes, while the tags don't change |
| `ar-<hash>` | artist: normalized credited name | yes, while the tags don't change |
| `dir-<hash>` | folder (path relative to the music folder) | yes, while the file isn't moved |
| `pl-<n>` | playlist | yes |
| `pl-run-<i>` | Run preset *i* as a virtual playlist | while the presets don't change |

Music folder id: `1` (a single folder).

### Error codes used

`0` generic / unsupported method · `10` missing parameter · `40` wrong
credentials (also while locked out) · `42` auth mechanism not allowed (plain
password over an insecure connection) · `43` conflicting auth parameters · `44`
invalid API key · `50` not authorized · `70` not found.

### OpenSubsonic extensions

`apiKeyAuthentication` v1 · `formPost` v1 · `songLyrics` v1 · `indexBasedQueue` v1 ·
`bpmTaggerRun` v1 (BPM Tagger's own, while `SUBSONIC_RUN_API` is on). Song objects also
carry OpenSubsonic fields: **`bpm`** (the detected tempo), `genres[]`, `isrc[]`, and
`replayGain.trackGain` (from the measured loudness, `-18 − LUFS` dB; omitted until
measured). With `bpmTaggerRun`, `disliked: true` marks a song **you** disliked.

## Methods

### System

| Method | Notes |
|---|---|
| `ping` | |
| `getLicense` | Always `valid=true`. |
| `tokenInfo` | OpenSubsonic: the username an API key belongs to (apps call it after an API-key login). |
| `getOpenSubsonicExtensions` | The extensions above. |
| `getMusicFolders` | One folder, id `1`. |
| `getScanStatus` | `scanning` + `count` (tracks visible to you). |
| `startScan` | Admin. Starts BPM Tagger's own incremental scan (the web UI's Scan button). `fullScan=true` forces a re-analysis. |

### Browsing by tags (ID3)

| Method | Notes |
|---|---|
| `getArtists` | Indexed A–Z (`#` for the rest), ignoring the articles `The El La Los Las Le Les`. Every credited artist counts ("A, B" lists both). |
| `getArtist` | The artist + albums (sorted by year). |
| `getAlbum` | The album + songs (disc/track order). Case/accent variants of one album are merged. |
| `getSong` | |
| `getAlbumList2` | `type`: `random`, `newest`, `recent`, `frequent`, `starred`, `alphabeticalByName`, `alphabeticalByArtist`, `byYear` (`fromYear`/`toYear`; from > to sorts newest first), `byGenre` (`genre`). `size` ≤ 500, `offset`. Admin lists read the precomputed album index; its `starred` type and the album `starred` timestamp are still the **admin's** star (`tracks.starred`) — album lists are global and not per-account, unlike song stars below. |
| `getAlbumList` | Same as `getAlbumList2`, legacy element name. |
| `getGenres` | Name, `songCount`, `albumCount`. A tag like "House; Techno" counts under both. |
| `getSongsByGenre` | `genre` (case-insensitive), `count` ≤ 500, `offset`. |
| `getRandomSongs` | `size` ≤ 500, `fromYear`, `toYear`, `genre`. Analyzed tracks only, rating-weighted for the caller and skipping its own dislikes (see Ratings below). |
| `search3` | `query` across title/artist/album; separate artist/album/song `*Count` / `*Offset`. **An empty query (or `""`) pages through everything**, the full-library sync some apps use. |
| `search2` | Same as `search3`, legacy element name. |
| `search` | Subsonic 1.x: `artist`, `album`, `title`, `any` (each a substring; all given ones must match), `newerThan` (ms since epoch, against when the track was analyzed), `count` ≤ 1000, `offset`. Returns `searchResult` with `totalHits` and `match`… songs. |
| `getArtistInfo2` / `getArtistInfo` | `biography` (MusicBrainz → Wikidata → Wikipedia), `similarArtist`… (Deezer's related artists that are **in your library** and visible to you; `count` ≤ 100), and `small`/`medium`/`largeImageUrl` (the artist's Deezer photo, only when **Fetch artist images online** is on in Settings → Artwork, because apps load it straight from Deezer). Shares the web UI's 24 h cache. Waits up to 3 s for a lookup; a slower one finishes in the background for the next visit. Off with `SUBSONIC_ARTIST_INFO=false`. |
| `getAlbumInfo2` / `getAlbumInfo` | Empty info. |
| `getNowPlaying` | What connected apps are playing, from their now-playing scrobbles, or inferred from streams for apps that don't send them. |

### Browsing by folder

| Method | Notes |
|---|---|
| `getIndexes` | Top-level folders as the index, and any files at the root as `child`. Built from the library, never from files outside it. |
| `getMusicDirectory` | A `dir-` id lists subfolders + songs. Also accepts `al-` (the album's songs), `ar-` (the artist's albums) and `1` (the root). Songs' `parent` is their folder, so apps can navigate up. |

### Playlists

| Method | Notes |
|---|---|
| `getPlaylists` | Your visible playlists (`readonly` = not a Local playlist, or you're a player), then one read-only **"Run · <name> (<bpm> BPM)"** playlist per Run preset (tracks within ±4 % of the preset, half/double time included, rating-weighted for you and skipping your own dislikes — see Ratings below). Each `getPlaylist` on a Run preset draws fresh, so its songs and order can differ between calls; it isn't cached. |
| `getPlaylist` | Entries are the playlist's tracks you have in the library. |
| `createPlaylist` | Admin. `name` + `songId`… creates a Local playlist. With `playlistId`, replaces an existing Local playlist's songs. A song appears once per Local playlist. |
| `updatePlaylist` | Admin, Local only. `name`, `comment`, `songIdToAdd`…, `songIndexToRemove`… |
| `deletePlaylist` | Admin, Local only. Spotify/Navidrome mirrors and Run playlists give error 50. |

### Play queue (resume on another device)

| Method | Notes |
|---|---|
| `savePlayQueue` | `id`… (the queue, in order; repeats allowed), `current` (song id), `position` (ms). Replaces this account's saved queue; no `id` clears it. Songs outside a player's scope are dropped. |
| `getPlayQueue` | The saved queue: `entry`…, `current`, `position`, `changed`, `changedBy` (the app that saved it), `username`. No `playQueue` element when nothing is saved. |
| `savePlayQueueByIndex` | OpenSubsonic `indexBasedQueue`: like `savePlayQueue`, but `currentIndex` names the current *position*, which stays right when a song is queued twice. |
| `getPlayQueueByIndex` | The same saved queue with `currentIndex`. Both pairs read and write one queue per account. Songs deleted since are dropped, and the current position moves to the next surviving song. |

### Bookmarks

| Method | Notes |
|---|---|
| `createBookmark` | `id` (a song), `position` (ms), optional `comment`. One bookmark per song per account; saving again replaces it. |
| `getBookmarks` | This account's bookmarks, newest first: `position`, `comment`, `created`, `changed`, `username`, `entry` (the song). Songs deleted since or outside a player's scope are left out. |
| `deleteBookmark` | `id`. |

### Internet radio

The server only keeps the list of stations; apps play `streamUrl` straight from
the station, so no audio passes through BPM Tagger. One list for every account.

| Method | Notes |
|---|---|
| `getInternetRadioStations` | `id`, `name`, `streamUrl`, `homePageUrl`, sorted by name. Every account. |
| `createInternetRadioStation` | Admin. `name`, `streamUrl`, optional `homepageUrl`. Addresses must be `http` or `https`. |
| `updateInternetRadioStation` | Admin. `id` plus the same fields (all replaced). |
| `deleteInternetRadioStation` | Admin. `id`. |

### Users

Accounts are the admin and the named accounts in **Settings → Users**. Subsonic
passwords are separate from the web login (see Authentication), and a new password
sent here follows the same rule as `p=`: https, a private network, or
`SUBSONIC_ALLOW_PLAIN_PASSWORD`, otherwise error 42. `enc:` hex is accepted.
Passwords need 8 characters and must differ from the admin's web password.

| Method | Notes |
|---|---|
| `getUser` | Your own user; the admin may look up anyone. Roles reflect the account (`adminRole`, `playlistRole` for the admin). |
| `getUsers` | Admin. The admin and every enabled account. |
| `changePassword` | `username`, `password`. Changes the **Subsonic** password only, never the web login. Your own always works; another account's needs `SUBSONIC_USER_MANAGEMENT`. |
| `createUser` | Admin, needs `SUBSONIC_USER_MANAGEMENT`. `username`, `password` (`email` and role flags are accepted and ignored). Creates a **member** (whole library, no admin tools); the password becomes both its web login and its Subsonic password. `adminRole=true` gives error 50: there is one admin. |
| `updateUser` | Admin, needs `SUBSONIC_USER_MANAGEMENT`. `username` + optional `password` (Subsonic password). Role flags are ignored; the admin account can't be changed here. |
| `deleteUser` | Admin, needs `SUBSONIC_USER_MANAGEMENT`. Deletes the account with its ratings, queue, bookmarks and credentials. Not the admin. |
| `getAvatar` | `username`. A generated PNG: the initial on a colour stable per user (no uploaded avatars). |

### Lyrics

| Method | Notes |
|---|---|
| `getLyricsBySongId` | OpenSubsonic `structuredLyrics`: synced lines carry `start` (ms), plain lyrics are line by line. Empty list when the track has none. |
| `getLyrics` | Legacy: `artist` + `title` → plain text (timestamps removed). |

Lyrics come from the file's embedded tag or a `.lrc` sidecar, the same place
the web player reads. With **`SUBSONIC_FETCH_LYRICS`** (or the toggle in
Settings → Subsonic API), a song without lyrics is looked up on LRCLIB when an
app asks, and saved per Settings → Lyrics (embedded or sidecar), so every app
and the web player have them from then on. The request waits up to 4 s. A
slower lookup finishes in the background and is served next time. At most 2
lookups run at once, and a song LRCLIB has nothing for (or marks instrumental)
isn't looked up again (retry it from the web UI). Without the setting, fill
lyrics from the web UI's per-track fetch or **Settings → Lyrics** bulk fill.

### Similar and top

| Method | Notes |
|---|---|
| `getSimilarSongs` | Seed: `tr-`, `al-` or `ar-` id. The seed's artists first, then tracks within ±5 % of its tempo (octave-folded). Offline, from the library only; rating-weighted for the caller, whose own dislikes are excluded (see Ratings below). `count` ≤ 500. |
| `getSimilarSongs2` | Same rule. |
| `getTopSongs` | `artist` (name): their tracks by play count. |

### Media

| Method | Notes |
|---|---|
| `stream` | The file, with HTTP range support. With `SUBSONIC_TRANSCODE`, `format` (`mp3`, `opus`, `raw`) and `maxBitRate` may re-encode it on the fly (no ranges; `timeOffset` seeks; `estimateContentLength=true` sets a length estimate). At most 4 transcodes run at once; beyond that the original is served. |
| `download` | Always the original file. |
| `getCoverArt` | `id`: song, album, artist, playlist or folder; optional `size`. For an artist, the artist's own photo when there is one locally (a custom pick in the web UI → `artist.jpg` beside the music → the downloaded cache). Otherwise, and for everything else: embedded art first, then `cover.jpg`/`folder.jpg`/`front.jpg` beside the files. Resized covers are cached under `/data/subsonic_covers`, with at most 2 first-time resizes at once (beyond that the original is sent). 404 when there's no art. |

### Annotation

| Method | Notes |
|---|---|
| `star` / `unstar` | `id` (songs), `albumId`, `artistId` (all repeatable). A song star/unstar sets **your own** derived star (rating ≥ 4 / 3 — see Ratings below); `albumId` / `artistId` stars are stored separately in `subsonic_stars` and stay library-wide. |
| `setRating` | OpenSubsonic. `id` (a song only — `tr-`) + `rating` 0–5, `0` clears it. Sets **your own** rating (`db/ratings.py`); an album or artist id, or an out-of-range/missing `rating`, is error `0` or `10`. |
| `getStarred2` / `getStarred` | Artists and albums starred library-wide, plus songs **you've** starred (your rating ≥ 4). |
| `scrobble` | `id`… with `time`… (ms). `submission=true` (default) counts a play (play count + per-account play event, forwarded to Navidrome when `NAVIDROME_SCROBBLE` is on, and submitted to ListenBrainz when `LISTENBRAINZ_ENABLED` is on). `submission=false` is "now playing": nothing recorded, but it feeds Connected apps and `getNowPlaying` (and ListenBrainz's *playing now* when enabled). With `bpmTaggerRun`, `runSource` and/or `runTargetBpm` (see Run mode) attribute the play to your open run in the Run journal. |

### Run mode (`bpmTaggerRun` extension)

The web Run page for running apps such as BPM Run, built on the same engine: a track is
*runnable* at a target cadence when its BPM (halved or doubled with the octave fold) can
be stretched onto the target within your max-stretch limit, and among runnable tracks the
pick is rating-weighted for you and skips your dislikes. Scoped like everything else: a
player draws only from its own playlists. Presets, stretch limit and octave fold are
**per account** (the admin's are the install-wide Settings → Run values). `playlistId`
takes `pl-<n>`, or `mine` / `library` / nothing for your whole pool.

| Method | Notes |
|---|---|
| `getRunSettings` | `runSettings`: `preset[]` (`index`, `name`, `bpm`; up to 4), `stretchLimitPct`, `octaveFold`, `queueSize`, `useRatings`, `minBpm`/`maxBpm` (30/300). |
| `updateRunSettings` | Your own settings: `presetName`…/`presetBpm`… pairs (up to 4, in order; missing ones fall back to the defaults), `stretchLimitPct` (1–50), `octaveFold`. Omitted ones stay as they are. Returns `runSettings`. |
| `getRunQueue` | `targetBpm` (30–300, required), `count` (1–200, default your queue size), `playlistId`, `excludeId`… (≤ 500 songs already queued, so a refill brings new ones), `maxStretchPct` (may only tighten your limit). `runQueue`: `entry`… in playback order, each a song plus `runBpm` (after the octave fold), `rate` (the playback rate that lands it on the target) and `fromPlaylist` (false for a top-up). A playlist that can't fill the queue is topped up from your pool (`toppedUp`); if `excludeId` leaves nothing, the exclusion is dropped (`recycled`). Also `targetBpm`, `octaveFold`, `stretchLimitPct`, `useRatings`, `playlistId`. Each call draws fresh. |
| `getRunnableSongs` | Every song runnable at `targetBpm` (in `playlistId`, if given), closest tempo first: `size` ≤ 500, `offset`, `totalCount`. Entries carry `runBpm` and `rate`. |
| `getRunReadiness` | How many songs are runnable at each preset (plus up to 8 extra `targetBpm`…), for your pool (`library`) and each playlist you can see (`playlist`…): `counts` of `{bpm, count}`, and `songCount` (songs with a BPM). |
| `reportRun` | Run statistics since the last report, as the web player sends them every ~20 s: `wallMs`, `shiftedMs`, `nativeMs`, `cadenceWeighted`, `tracksPlayed`, and `cadenceBin`…/`cadenceBinMs`… pairs (ms spent at each cadence). `source` (`library`, `mine` or `pl-<n>`) and `targetBpm` name the run; a run idle for 30 min, or a report from another source, starts a new one. `end=true` closes it. Counts toward Stats and your Run journal. `runReport`: `runId` while the run is open. |
| `getRunHistory` | Your Run journal, newest first (`size` ≤ 100, `offset`): each `run` has `id`, `startedAt`, `endedAt`, `open`, `durationMs`, `playedMs`, `source`, `sourceName`, `targetBpm`, `avgCadence`, `tracksPlayed`, `stretchedPct`. With `id`, that one run and its songs (`entry`…, each with `playedAt`). |
| `setDislike` | `id`… (songs) + `disliked` (`true`/`false`). Your own dislike (see Ratings below). |

### Ratings and rating-weighted picking

Ratings are **per account** (`docs/plans/ratings-weighted-picking.md`): your `setRating` /
`star` / `unstar` never touch another account's view, and a song's `userRating` and
`starred` on every song object (`search3`, `getAlbum`, `getSong`, `getRandomSongs`,
playlists, `getStarred(2)`, `getSimilarSongs(2)`, `getTopSongs`, the play queue,
`getNowPlaying`…) are always **yours** — a star is a rating ≥ 4, and `userRating` is
omitted when you haven't rated the song. Dislike is a separate, per-account flag; it
excludes a song from `getRandomSongs`, `getSimilarSongs(2)`, the "Run · <preset>"
playlists and `getRunQueue` for you (set it with `setDislike`), but never hides it from another account, and doesn't stop you playing
it directly.

`getRandomSongs`, `getSimilarSongs(2)` and the "Run · <preset>" playlists all draw from a
pool and then **sample it weighted by your rating** (unrated tracks get a neutral weight;
higher ratings are more likely, 1★ tracks less so; admin-configured in Settings → Ratings
& picking) — so repeated calls needn't return the same songs, and a Run playlist's
`getPlaylist` isn't cached between calls. The one exception is the **album/artist index**:
`getAlbumList2 type=starred` and every album/artist `starred` timestamp stay the **admin's**
library-wide star, since album and artist browsing isn't per-account.

## Not implemented

Any other method returns error `0` ("not supported by this server"). Notably:
podcasts, shares, jukebox control, chat, HLS, video, and rating albums or artists.
`getAlbumInfo2` returns no content yet. Shares are left out on purpose: each one is a
public link that streams without a login.
