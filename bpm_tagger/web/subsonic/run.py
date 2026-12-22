"""OpenSubsonic extension ``bpmTaggerRun`` v1: Run mode over ``/rest``.

The web Run page's engine (``web/api/run.py``) for Subsonic apps: the same
eligibility rule, the same rating-weighted picking, the same run journal. The
handlers call those functions instead of copying them, so the web player and
an app can never disagree about what is runnable at a cadence.

Advertised in ``getOpenSubsonicExtensions`` while ``SUBSONIC_RUN_API`` is on
(default). Off, the methods answer like any unsupported method (error 0).
Every method takes the caller's Subsonic scope: a scoped player sees only its
own playlists' tracks, here as everywhere else in ``/rest``.

Reference: ``docs/subsonic-api.md`` (Run mode), design notes in BPM Run's
``docs/plans/bpmtagger-run-extension.md``.
"""

from flask import request

from .. import playlist_access as access
from ..prefs import prefs
from . import ids
from .envelope import E_GENERIC, E_MISSING_PARAM, E_NOT_FOUND, SubsonicError, ok

EXTENSION = {"name": "bpmTaggerRun", "versions": [1]}

MIN_BPM, MAX_BPM = 30, 300
MAX_COUNT = 200          # same cap as the web queue
MAX_EXCLUDE = 500        # same cap as the web queue
MAX_PAGE = 500

# reportRun's camelCase counters → the snake_case keys db.add_run_stats stores.
_DELTA_KEYS = {"wallMs": "wall_ms", "shiftedMs": "shifted_ms", "nativeMs": "native_ms",
               "cadenceWeighted": "cadence_weighted", "tracksPlayed": "tracks_played"}


def enabled(st) -> bool:
    return bool(st.config.get("subsonic_run_api", True))


def _require_enabled(st):
    if not enabled(st):
        raise SubsonicError(E_GENERIC, "Method not supported by this server.")


# ── Parameters ────────────────────────────────────────────────────────────────

def _bpm(raw, name: str) -> float:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        raise SubsonicError(E_GENERIC, f"{name} must be a number.")
    if not MIN_BPM <= val <= MAX_BPM:
        raise SubsonicError(E_GENERIC, f"{name} must be between {MIN_BPM} and {MAX_BPM}.")
    return val


def _target() -> float:
    raw = request.values.get("targetBpm")
    if raw in (None, ""):
        raise SubsonicError(E_MISSING_PARAM, "Required parameter is missing: targetBpm")
    return _bpm(raw, "targetBpm")


def _int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(request.values.get(name, default))))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool = False) -> bool:
    raw = request.values.get(name)
    if raw in (None, ""):
        return default
    return str(raw).lower() in ("1", "true", "yes", "on")


def _playlist(st, who, raw) -> int | None:
    """``playlistId`` → a playlist id the caller may run, or None for its
    library. ``mine`` and ``library`` both mean the caller's own pool: for a
    scoped player that already is its playlists, never the whole library."""
    if raw in (None, "", "library", "mine"):
        return None
    pid = ids.parse_playlist_id(str(raw))
    pl = st.db.get_playlist(pid) if pid is not None else None
    if (not pl or not access.can_see(pl, who.owner)
            or (who.playlists is not None and pid not in who.playlists)):
        raise SubsonicError(E_NOT_FOUND, "Playlist not found.")
    return pid


def _playlist_filter_scope(who):
    # The admin curates every playlist and runs what it shows (web: playlist_scope).
    return None if who.is_admin else who.scope


def _settings(cfg):
    from ..api.run import _presets, _run_settings
    octave, limit = _run_settings(cfg)
    return _presets(cfg), octave, limit


# ── Views ─────────────────────────────────────────────────────────────────────

def _entries(st, who, found, target: float, playlist_paths=frozenset()) -> list:
    """Full song objects for ``(track, folded, dev)`` tuples, in order, each
    with the run fields an app needs to play it on the cadence."""
    from .handlers import _songs
    paths = [t["file_path"] for t, _f, _d in found]
    rows = st.db.subsonic_tracks_by_paths(paths)
    live = [(rows[t["file_path"]], folded) for t, folded, _d in found if t["file_path"] in rows]
    songs = _songs(st, who, [r for r, _f in live])
    out = []
    for song, (row, folded) in zip(songs, live):
        song["runBpm"] = round(folded, 2)              # BPM after octave fold
        song["rate"] = round(target / folded, 4)       # playbackRate to land on target
        song["fromPlaylist"] = row["file_path"] in playlist_paths
        out.append(song)
    return out


def _counts(cands, bpms, octave, limit) -> list:
    from ..api.run import _eligible
    return [{"bpm": b, "count": len(_eligible(cands, float(b), octave, limit))} for b in bpms]


# ── Methods ───────────────────────────────────────────────────────────────────

def get_run_settings(st, who):
    _require_enabled(st)
    cfg = prefs(st, who.owner)
    presets, octave, limit = _settings(cfg)
    return ok(runSettings={
        "preset": [{"index": i, "name": p["name"], "bpm": p["bpm"]} for i, p in enumerate(presets)],
        "stretchLimitPct": round(limit * 100, 2),
        "octaveFold": octave,
        "queueSize": int(cfg.get("run_queue_size", 20)),
        "useRatings": bool(cfg.get("pick_use_ratings", True)),
        "minBpm": MIN_BPM,
        "maxBpm": MAX_BPM,
    })


def update_run_settings(st, who):
    """The caller's own presets, stretch limit and octave fold. The admin's
    values are the install-wide ones (Settings → Run), as on the web; every
    other account stores its own over them (prefs.py)."""
    _require_enabled(st)
    from ...config import save_settings
    from .. import prefs as pf
    names = request.values.getlist("presetName")
    bpms = request.values.getlist("presetBpm")
    if len(names) != len(bpms):
        raise SubsonicError(E_GENERIC, "presetName and presetBpm must come in pairs.")
    raw = {}
    if bpms:
        raw["run_presets"] = [{"name": n, "bpm": _bpm(b, "presetBpm")}
                              for n, b in zip(names[:4], bpms[:4])]
    if request.values.get("stretchLimitPct") not in (None, ""):
        raw["run_stretch_limit_pct"] = request.values.get("stretchLimitPct")
    if request.values.get("octaveFold") not in (None, ""):
        raw["run_octave_fold"] = _bool("octaveFold")
    try:
        clean = {k: pf.clean(k, v, admin=who.is_admin) for k, v in raw.items()}
    except (ValueError, PermissionError) as e:
        raise SubsonicError(E_GENERIC, str(e))
    if clean:
        if who.is_admin:
            st.config.update(clean)
            save_settings(st.settings_path, clean)
        else:
            st.db.set_account_settings(who.owner, clean)
    return get_run_settings(st, who)


def get_run_queue(st, who):
    """``/api/run/queue`` over Subsonic: the first fill and every refill."""
    _require_enabled(st)
    from ..api.run import build_queue
    cfg = prefs(st, who.owner)
    target = _target()
    count = _int("count", int(cfg.get("run_queue_size", 20)), 1, MAX_COUNT)
    playlist_id = _playlist(st, who, request.values.get("playlistId"))
    exclude = []
    for sid in request.values.getlist("excludeId")[:MAX_EXCLUDE]:
        tid = ids.parse_song_id(sid)
        if tid is not None:
            exclude.append(tid)
    exclude_paths = [t["file_path"] for t in st.db.subsonic_tracks_by_ids(exclude, who.scope).values()]
    max_stretch = None
    if request.values.get("maxStretchPct") not in (None, ""):
        try:
            max_stretch = float(request.values.get("maxStretchPct")) / 100.0
        except ValueError:
            raise SubsonicError(E_GENERIC, "maxStretchPct must be a number.")
    q = build_queue(st, cfg, who.owner, target=target, count=count, playlist_id=playlist_id,
                    exclude=exclude_paths, library_scope=who.scope,
                    playlist_filter_scope=_playlist_filter_scope(who), max_stretch=max_stretch)
    body = {
        "targetBpm": target,
        "octaveFold": q["octave_fold"],
        "stretchLimitPct": round(q["limit"] * 100, 2),
        "useRatings": q["use_ratings"],
        "recycled": q["recycled"],
        "toppedUp": q["topped_up"],
        "entry": _entries(st, who, q["picked"], target, q["playlist_paths"]),
    }
    if playlist_id is not None:
        body["playlistId"] = ids.playlist_id(playlist_id)
    return ok(runQueue=body)


def get_runnable_songs(st, who):
    """``/api/run/ready`` over Subsonic, scoped to the caller: every track
    runnable at the target, closest first, in pages."""
    _require_enabled(st)
    from ..api.run import _eligible
    cfg = prefs(st, who.owner)
    _presets, octave, limit = _settings(cfg)
    target = _target()
    playlist_id = _playlist(st, who, request.values.get("playlistId"))
    scope = who.scope if playlist_id is None else _playlist_filter_scope(who)
    cands = st.db.filter_visible(st.db.get_run_candidates(playlist_id, owner=who.owner), scope)
    found = sorted(_eligible(cands, target, octave, limit), key=lambda x: x[2])
    size = _int("size", 100, 1, MAX_PAGE)
    offset = _int("offset", 0, 0, 10_000_000)
    return ok(runnableSongs={
        "targetBpm": target, "octaveFold": octave, "stretchLimitPct": round(limit * 100, 2),
        "totalCount": len(found),
        "entry": _entries(st, who, found[offset:offset + size], target),
    })


def get_run_readiness(st, who):
    """How many tracks are runnable at each preset (and any extra
    ``targetBpm``), for the caller's library and each playlist it may open."""
    _require_enabled(st)
    from .handlers import _visible_playlists
    cfg = prefs(st, who.owner)
    presets, octave, limit = _settings(cfg)
    extra = [_bpm(v, "targetBpm") for v in request.values.getlist("targetBpm")[:8]]
    bpms = list(dict.fromkeys([p["bpm"] for p in presets] + extra))
    library = st.db.filter_visible(st.db.get_run_candidates(None, owner=who.owner), who.scope)
    playlists = []
    for p in _visible_playlists(st, who):
        cands = st.db.filter_visible(st.db.get_run_candidates(p["id"], owner=who.owner),
                                     _playlist_filter_scope(who))
        playlists.append({"id": ids.playlist_id(p["id"]), "name": p["name"],
                          "songCount": len(cands), "counts": _counts(cands, bpms, octave, limit)})
    return ok(runReadiness={
        "stretchLimitPct": round(limit * 100, 2), "octaveFold": octave,
        "preset": [{"index": i, "name": p["name"], "bpm": p["bpm"]} for i, p in enumerate(presets)],
        "library": {"songCount": len(library), "counts": _counts(library, bpms, octave, limit)},
        "playlist": playlists,
    })


def _source(raw) -> str | None:
    """A run source as the journal stores it: library | mine | playlist:<id>."""
    if raw in (None, ""):
        return None
    raw = str(raw)
    if raw in ("library", "mine"):
        return raw
    pid = ids.parse_playlist_id(raw)
    return f"playlist:{pid}" if pid is not None else None


def run_context():
    """The run a request reports for, from ``runSource`` / ``runTargetBpm`` —
    what ``scrobble`` passes to the journal so a play during a tempo-locked
    run is attributed to it. None when the request names no run (an ordinary
    play), or when the extension is off."""
    from ..state import state
    if not enabled(state()):
        return None
    source = _source(request.values.get("runSource"))
    raw_target = request.values.get("runTargetBpm")
    if source is None and raw_target in (None, ""):
        return None
    target = None
    if raw_target not in (None, ""):
        try:
            target = float(raw_target)
        except ValueError:
            target = None
    return {"source": source or "library", "target": target}


def report_run(st, who):
    """``/api/run/stat`` over Subsonic: counter deltas since the last report,
    folded into the Stats totals, the account's totals and its run journal —
    one transaction (db.add_run_stats). ``end=true`` closes the run."""
    _require_enabled(st)
    deltas = {}
    for param, key in _DELTA_KEYS.items():
        if request.values.get(param) not in (None, ""):
            deltas[key] = request.values.get(param)
    bins = request.values.getlist("cadenceBin")
    bin_ms = request.values.getlist("cadenceBinMs")
    if len(bins) != len(bin_ms):
        raise SubsonicError(E_GENERIC, "cadenceBin and cadenceBinMs must come in pairs.")
    for b, ms in zip(bins[:64], bin_ms[:64]):
        try:
            deltas[f"cad_{int(round(float(b)))}"] = ms
        except ValueError:
            continue
    target = request.values.get("targetBpm")
    source = _source(request.values.get("source"))
    run = None
    if source is not None or target not in (None, ""):
        run = {"source": source or "library", "target": target}
    run_id = st.db.add_run_stats(deltas, owner=who.owner, run=run)
    if _bool("end"):
        st.db.close_run(who.owner)
        run_id = None
    return ok(runReport={"runId": run_id} if run_id is not None else {})


def get_run_history(st, who):
    """The caller's run journal, newest first; with ``id``, one run and the
    songs played in it."""
    _require_enabled(st)
    from ..api.stats import _run_row
    playlists = {str(p["id"]): p["name"] for p in st.db.list_playlists()}

    def view(r):
        row = _run_row(r, {}, playlists)
        out = {"id": row["id"], "startedAt": row["started_at"], "endedAt": row["ended_at"],
               "open": row["open"], "durationMs": row["duration_ms"],
               "playedMs": row["played_ms"], "source": _subsonic_source(row["source"]),
               "sourceName": row["source_label"], "tracksPlayed": row["tracks"],
               "stretchedPct": row["stretched_pct"]}
        if row["target_bpm"] is not None:
            out["targetBpm"] = row["target_bpm"]
        if row["avg_cadence"] is not None:
            out["avgCadence"] = round(row["avg_cadence"], 1)
        return out

    rid = request.values.get("id")
    if rid not in (None, ""):
        run = st.db.get_run(int(rid)) if str(rid).isdigit() else None
        if run is None or run["owner"] != who.owner:
            raise SubsonicError(E_NOT_FOUND, "Run not found.")
        from .handlers import _songs
        events = st.db.get_run_track_events(run["id"])
        rows = st.db.subsonic_tracks_by_paths([e["file_path"] for e in events])
        played = [(rows[e["file_path"]], e["played_at"]) for e in events if e["file_path"] in rows]
        songs = _songs(st, who, [r for r, _p in played])
        for song, (_r, at) in zip(songs, played):
            song["playedAt"] = at
        return ok(runHistory={"run": [{**view(run), "entry": songs}]})

    size = _int("size", 20, 1, 100)
    offset = _int("offset", 0, 0, 1_000_000)
    return ok(runHistory={"run": [view(r) for r in
                                  st.db.list_runs(limit=size, offset=offset, owner=who.owner)]})


def _subsonic_source(source: str) -> str:
    if source and source.startswith("playlist:"):
        return ids.playlist_id(int(source.split(":", 1)[1]))
    return source or "library"


def set_dislike(st, who):
    """The caller's own dislike, which no Subsonic verb covers: a hard
    exclusion from its Run queues, random and similar picks and Run
    playlists. Never hides the song from another account."""
    _require_enabled(st)
    from .handlers import _song_or_404
    sids = request.values.getlist("id")
    if not sids:
        raise SubsonicError(E_MISSING_PARAM, "Required parameter is missing: id")
    if request.values.get("disliked") in (None, ""):
        raise SubsonicError(E_MISSING_PARAM, "Required parameter is missing: disliked")
    flag = _bool("disliked")
    for sid in sids:
        track = _song_or_404(st, who, sid)
        st.db.set_owner_disliked(who.owner, track["file_path"], flag)
    return ok()


METHODS = {
    "getRunSettings": get_run_settings,
    "updateRunSettings": update_run_settings,
    "getRunQueue": get_run_queue,
    "getRunnableSongs": get_runnable_songs,
    "getRunReadiness": get_run_readiness,
    "reportRun": report_run,
    "getRunHistory": get_run_history,
    "setDislike": set_dislike,
}
