// Shapes returned by the Flask JSON API (see bpm_tagger/web/api/).

export interface Track {
  id: number;
  file_path: string;
  file_hash: string | null;
  bpm: number | null;
  bpm_dr: number | null;
  bpm_es: number | null;
  bpm_lb: number | null;
  bpm_confidence: number | null;
  detector: string | null;
  analyzed_at: string | null;
  status: string;
  error_message: string | null;
  needs_review: number;
  reviewed: number;
  locked: number;
  waveform_peaks?: string | null;
  // Tag-index columns
  title?: string | null;
  artist?: string | null;
  album?: string | null;
  album_artist?: string | null;
  track_no?: number | null;
  disc_no?: number | null;
  year?: number | null;
  isrc?: string | null;
  duration_ms?: number | null;
  managed?: number;
  spotify_track_id?: string | null;
  lyrics_status?: string | null;
  lyrics_synced?: number;
  starred?: number;
  disliked?: number;
  /** Members only (step 5): whether the track is in their own library. */
  in_library?: boolean;
  // Caller's own 1-5 rating; null/absent = unrated. On the Tracks page this is
  // the admin's rating (that page has no other viewer).
  rating?: number | null;
  // Navidrome play data (null until pulled)
  play_count?: number | null;
  last_played?: string | null;
  // Integrated loudness (LUFS) + where it came from ('tag' | 'measured').
  // null = never measured, which the player treats as "play at full volume".
  loudness_lufs?: number | null;
  loudness_source?: string | null;
  // Non-fatal: the track still analyzed and has a BPM, but part of the audio
  // wouldn't decode, so the result rests on less of the file than usual.
  // Empty (or absent, for older cached responses) means clean.
  decode_warnings?: DecodeWarning[];
}

export type DecodeWarningCode = "empty_windows" | "no_decodable_audio" | "decode_failed";

export interface DecodeWarning {
  code: DecodeWarningCode;
  detail: string;
}

// ── Run mode ──────────────────────────────────────────────────────────────
export interface RunTrack {
  path: string;
  title: string;
  artist: string;
  bpm: number;
  starred: boolean;   // derived: rating >= 4 (kept for compat)
  rating: number | null;
  play_count?: number | null;
  run_bpm: number;   // BPM after octave fold (×½/×1/×2)
  rate: number;      // playbackRate that lands run_bpm on the target (always in-limit)
  from_playlist?: boolean;  // from the selected playlist itself, vs a library top-up
  loudness_lufs?: number | null;  // for the player's volume levelling
}

export interface RunQueueResponse {
  tracks: RunTrack[];
  target: number;
  count: number;
  octave_fold: boolean;
  stretch_limit_pct: number;  // the max-stretch limit this queue was selected under
  use_ratings: boolean;
  recycled?: boolean;   // true when every non-excluded match ran out and the full pool was reshuffled
  topped_up?: boolean;  // true when a playlist run was filled out with library tracks (too few matched)
  playlist?: number | null;   // playlist id the pool was scoped to, or null for the whole library
}

// A playlist offered as a run source, with how many tracks are actually runnable.
export interface RunPlaylistOption {
  id: number;
  name: string;
  source: PlaylistSource;
  image_url: string | null;
  available: number;
  total: number;
}

export interface LyricsResponse {
  lyrics: string;
  synced: boolean;
  source: "embedded" | "sidecar" | "none";
  status: string;
}

export interface ImageCandidate {
  source: string;
  name: string;
  detail: string;
  image_url: string;
  thumb_url: string;
}

export interface MetadataCandidate {
  source: string;
  title: string;
  artist: string;
  album: string;
  album_artist: string;
  track_no: number | null;
  disc_no: number | null;
  year: number | null;
  isrc: string;
  duration_ms: number | null;
  cover_url: string;
  url: string;
}

export interface TracksPage {
  tracks: Track[];
  total: number;
  page: number;
  pages: number;
  per_page: number;
  filter: string;
  // The listing order actually applied — "" (newest analyzed), "plays" or
  // "plays_asc". Normalized server-side, so an unknown ?sort= comes back as "".
  sort: string;
  all_count: number;
  review_count: number;
  locked_count: number;
  deleted_count: number;
  no_isrc_count: number;
  starred_count: number;
  disliked_count: number;
  unplaylisted_count: number;
  problems_count: number;
  // Songs in no account's library (admin only; 0 for everyone else).
  orphan_count?: number;
  // The library-health and listening filters' counts ({no_art: 12, …}); members
  // get the listening ones only.
  health_counts?: Record<string, number>;
}

export interface AudioQuality {
  format: string | null;        // container/codec label from the file extension
  bitrate: number | null;       // bits per second
  sample_rate: number | null;   // Hz
  bits_per_sample: number | null;
  channels: number | null;
  lossless: boolean | null;
}

export interface TrackDetailResponse {
  track: Track;
  back: string;
  prev_path: string | null;
  next_path: string | null;
  queue_pos: number | null;
  queue_total: number | null;
  quality?: AudioQuality | null;
  playback_buffer: number;
}

export interface ReviewPage {
  tracks: Track[];
  conf_threshold: number;
  total: number;
  page: number;
  pages: number;
  per_page: number;
}

export type Role = "admin" | "member" | "player";

export interface Me {
  authenticated: boolean;
  role: Role | null;
  version: string;
  csrf_token: string;
  review_count: number;
  install_ping_ask?: boolean;
  // Player identity (Phase 5). username is null for admin + the shared Guest login;
  // full_access is true only for admin and the Guest login. Named player users are
  // always playlist-scoped (full_access false → the Run source picker hides
  // library/starred for them).
  username?: string | null;
  full_access?: boolean;
  // Per-user accent hue (0–360), persisted server-side so it follows the account
  // across devices. null = no preference → the SPA keeps its localStorage value.
  accent_hue?: number | null;
  theme?: "light" | "dark" | null;
  // Loudness levelling, server-configured and sent to every role's player.
  normalize_playback?: boolean;
  loudness_target_lufs?: number;
  // Offline preloading, likewise sent to every role's player: how many upcoming
  // queue tracks the look-ahead caches (0 = off) and the cache cap in MB.
  preload_ahead?: number;
  preload_cache_mb?: number;
  // Whether Navidrome is in use (false = standalone server).
  navidrome?: boolean;
  // Kiosk Listen mode (admin setting): which tabs a player-role session gets
  // and where it lands. Admin/guest always have the Listen page regardless.
  listen_mode?: ListenMode;
}

export type ListenMode = "off" | "on" | "default" | "only";

// One playable playlist track from /api/listen/queue (regular, non-cadence
// playback — a detected BPM is not required, unlike the run queue).
export interface ListenTrack {
  path: string;
  title: string;
  artist: string;
  bpm: number | null;
  starred: boolean;
  disliked: boolean;
  rating: number | null;
  duration_ms: number | null;
  loudness_lufs: number | null;
}

export interface ListenQueueResponse {
  tracks: ListenTrack[];
  playlist: number | "mine" | "library";
  count: number;
  recycled?: boolean;
}

/** POST /api/listen/pick response — a weighted batch for the radio refill,
 *  the caller's dislikes already excluded. */
export interface ListenPickResponse {
  tracks: ListenTrack[];
  playlist: number | "mine" | "library";
  recycled: boolean;
}

// Player-user account, as returned by the admin /api/players endpoints.
export interface PlayerUser {
  id: number;
  username: string;
  full_access: boolean;
  enabled: boolean;
  playlist_ids: number[];
  last_login_at: string | null;
  // Per-user Listen-mode override; null = inherit the global player_listen_mode
  // setting. /api/me already reports the resolved (effective) mode, so nothing
  // but this admin editor needs to know the difference.
  listen_mode: ListenMode | null;
  // 'player' = the Run/Listen kiosk; 'member' = the regular UI without admin tools.
  role: "player" | "member";
}

export interface Waveform {
  peaks: number[];
  duration?: number;
  error?: string;
}

export interface Progress {
  is_scanning: boolean;
  is_paused: boolean;
  is_stopping: boolean;
  completed: number;
  total: number;
  cumulative_completed: number;
  current_file: string;
  current_step: string;
  step_index: number;
  step_total?: number;
  last_file: string;
  last_bpm: number | null;
  /** Watch mode is analysing newly arrived files (read-only: no scan to pause/stop). */
  watching?: boolean;
  batch_total?: number;
  batch_done?: number;
  batch_file?: string;
}

/** One running background job from /api/activity. `total` is null while it is still counting. */
export interface ActivityItem {
  id: string;
  label: string;
  done: number | null;
  total: number | null;
}

export interface Stats {
  total: number;
  done: number;
  pending: number;
  error: number;
  needs_review: number;
  locked: number;
  decode_problems: number;
  [k: string]: unknown;
}

export type SettingsMap = Record<string, unknown>;

export type PlaylistSource = "spotify" | "navidrome" | "local" | "smart";

export interface Playlist {
  id: number;
  source: PlaylistSource;
  spotify_id: string | null;
  navidrome_id: string | null;
  name: string;
  // User-authored and never touched by sync, so both persist on synced mirrors.
  description: string;
  pinned: number;
  snapshot_id: string | null;
  enabled: number;
  image_url: string | null;
  track_count: number;
  last_synced_at: string | null;
  have_count: number;
  missing_count: number;
  queued_count: number;
  new_count: number;
  removed_count: number;
  indexed_count: number;
  /** Step 6 (member playlists): null = global; else the owning account. */
  owner?: string | null;
  shared?: boolean;
  /** For the viewer: their own playlist / they may change it / who owns it. */
  mine?: boolean;
  editable?: boolean;
  owner_name?: string | null;
  /** Smart playlists: the saved Library filter (JSON). */
  rule?: string | null;
  /** For the Playlists page filters: kiosk players it is given to, the last play of any of its tracks. */
  assigned_count?: number;
  last_played?: string | null;
  play_count?: number;
}

export interface NavidromePlaylist {
  navidrome_id: string;
  name: string;
  track_count: number;
  image_url: string;
  watched: boolean;
}

// ── Related (Deezer-derived) ───────────────────────────────────────────────
export interface RelatedArtist {
  dz_id: string;
  name: string;
  image_url: string;
  track_count: number;   // library tracks with this artist as primary (0 = not owned)
  library_name?: string; // library's display spelling, present when track_count > 0
  fans?: number;         // Deezer follower count (artist search only) — tells same-named artists apart
}

export interface RelatedTrack {
  dz_track_id: string;
  title: string;
  artist: string;
  album: string;
  duration_ms: number | null;
  cover_url: string;
  preview_url: string;
  in_library?: boolean;
  file_path?: string;
  bpm?: number | null;   // set when in_library — lets "queue similar" feed the play queue
}

/** A similar track from the library itself (/api/related/library): always
 *  playable. `reason` says why it was picked. */
export interface LibraryRelatedTrack {
  path: string;
  title: string;
  artist: string;
  bpm: number | null;
  starred: boolean;
  rating?: number | null;
  loudness_lufs: number | null;
  reason: "artist" | "tempo";
}

// ── Ratings & weighted picking ─────────────────────────────────────────────
/** The six weights, in the order the API expects: 1★,2★,3★,unrated,4★,5★. */
export type PickWeights = [number, number, number, number, number, number];

export interface PickPreviewResponse {
  counts: Record<"1" | "2" | "3" | "4" | "5" | "unrated" | "new", number>;
  share: Record<"1" | "2" | "3" | "4" | "5" | "unrated" | "new", number>;
  use_ratings?: boolean;
  weights?: PickWeights;
  new_factor?: number;
}

export interface RatingsDistribution {
  "1": number; "2": number; "3": number; "4": number; "5": number;
  unrated: number; disliked: number; total: number;
}

/** GET /api/stats/ratings?owner=<key> */
export interface RatingsStatsResponse {
  owner: string;
  distribution: RatingsDistribution;
}

/** GET /api/runs/<id>/tracks — a finished run's tracks for the Run journal. */
export interface RunJournalTrack {
  path: string;
  title: string;
  artist: string;
  played_at: string | null;
  rating: number | null;
  disliked: boolean;
}

export interface DeezerArtistInfo {
  dz_id: string;
  name: string;
  image_url: string;
  nb_fan: number;
  nb_album: number;
}

export interface DeezerAlbumMeta {
  dz_album_id: string;
  title: string;
  cover_url: string;
  record_type: string;   // album | single | ep | compilation
  year: number | null;
  release_date: string;
  nb_tracks: number;
  explicit: boolean;
}

export interface DeezerArtistResponse {
  artist: DeezerArtistInfo;
  top_tracks: RelatedTrack[];
  albums: DeezerAlbumMeta[];
  singles: DeezerAlbumMeta[];
}

export interface DeezerAlbumDetail extends DeezerAlbumMeta {
  artist: string;
  tracks: RelatedTrack[];
}

export interface PlaylistTrack {
  id: number;
  source_track_id: string | null;
  spotify_track_id: string | null;
  position: number;
  title: string;
  artist: string;
  album: string;
  album_artist: string;
  duration_ms: number | null;
  isrc: string | null;
  track_no: number | null;
  cover_url: string | null;
  match_status: string;
  matched_file_path: string | null;
  derived_status: "have" | "missing" | "queued" | "removed";
  is_new: number;
  first_seen_at: string | null;
  removed_at: string | null;
  // Enriched from the matched local library track ('have' rows only; null otherwise).
  local_bpm?: number | null;
  local_duration_ms?: number | null;
  local_detector?: string | null;
  local_artist?: string | null;
  local_album?: string | null;
  local_album_artist?: string | null;
  // Feeds PlayerTrack.loudnessLufs so playlist playback gets the same volume
  // levelling as album/library playback (null = never measured → no attenuation).
  local_loudness_lufs?: number | null;
  // Local play count (Navidrome-merged), shown on matched rows. null = never played.
  local_play_count?: number | null;
}
