"""Resized cover art for the web UI (``?size=``) and Subsonic ``getCoverArt``,
cheap enough that a grid of covers can't starve audio streams.

Pages and apps load album/artist grids with dozens of parallel cover requests. Decoding and resizing a large embedded JPEG costs tens of milliseconds
per call on a desktop and several times that on a NAS, and Python runs that
work one core at a time — so an uncached grid used to occupy every server
thread for seconds, and the app's next audio request queued behind it
(playback stalled). Three things keep it cheap:

* **Disk cache** of resized covers under ``<data>/subsonic_covers``, keyed by
  the source file, its hash (size:mtime — so a cover edit invalidates it) and
  the requested size. Each cover is resized once, ever.
* **Fast resize**: JPEGs are decoded at reduced scale (PIL ``draft``) instead of
  decoding the full image and then shrinking it.
* **A cap on concurrent first-time resizes** (``MAX_RENDERS``). Over the cap the
  original image is sent — more bytes, no CPU — so a cold grid never ties up
  the threads streams need, and it's resized on a later request. Subsonic apps
  get it at once; a few web UI requests may wait for a slot first (``wait``).

"No art" results are remembered for a while too, so an unillustrated album
isn't re-parsed on every scroll.
"""

import hashlib
import io
import logging
import mimetypes
import os
import threading
import time
from typing import NamedTuple, Optional

log = logging.getLogger(__name__)

MAX_RENDERS = 2
_render_slots = threading.BoundedSemaphore(MAX_RENDERS)
# The web UI can wait a moment for a slot: a browser opens few connections, and a
# full-size original per thumbnail costs a phone far more than the wait. Few
# enough may wait at once that streams still find a free thread.
WAIT_S = 2.0
MAX_WAITERS = 5
_wait_slots = threading.BoundedSemaphore(MAX_WAITERS)
MIN_SIZE, MAX_SIZE = 32, 2048
MAX_CACHE_FILES = 20_000
NO_ART_TTL = 600

_FOLDER_COVERS = ("cover.jpg", "cover.jpeg", "cover.png", "folder.jpg", "folder.jpeg",
                  "folder.png", "front.jpg", "front.png")

_no_art: dict[str, float] = {}      # "path|hash" → expiry
_no_art_lock = threading.Lock()
_writes = [0]


def cache_dir(config: dict) -> str:
    return os.path.join(os.path.dirname(config.get("db_path") or "") or ".", "subsonic_covers")


def _folder_cover(directory: str):
    for name in _FOLDER_COVERS:
        p = os.path.join(directory, name)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                return f.read(), "image/png" if name.endswith(".png") else "image/jpeg"
    return None


def _source(path: str):
    """(bytes, mime) of a track's art — embedded first, then a folder image."""
    from ..tagging import read_cover
    cover = read_cover(path) or _folder_cover(os.path.dirname(path))
    if cover and not (cover[1] or "").lower().startswith("image/"):
        cover = (cover[0], "application/octet-stream")
    return cover


def _resize(data: bytes, size: int) -> Optional[bytes]:
    """JPEG bytes at most ``size`` px on the long edge, or None if the image is
    already that small (or unreadable) — then the original is served."""
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        if max(img.size) <= size:
            return None
        if img.format == "JPEG":
            img.draft("RGB", (size, size))   # decode at 1/2, 1/4 or 1/8 scale
        img = img.convert("RGB")
        img.thumbnail((size, size))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=85)
        return out.getvalue()
    except Exception:  # Pillow missing or an image it can't read
        return None


def _prune(directory: str) -> None:
    try:
        entries = [e for e in os.scandir(directory) if e.is_file()]
    except OSError:
        return
    if len(entries) <= MAX_CACHE_FILES:
        return
    entries.sort(key=lambda e: e.stat().st_atime)
    for e in entries[: len(entries) - int(MAX_CACHE_FILES * 0.9)]:
        try:
            os.remove(e.path)
        except OSError:
            pass


class Cover(NamedTuple):
    data: bytes
    mime: str
    # False: the original, sent because every render slot was busy. The next
    # request for this size may get the small one, so don't cache this for long.
    final: bool = True


def _clamp(size: Optional[int]) -> Optional[int]:
    return None if size is None else max(MIN_SIZE, min(MAX_SIZE, size))


def _cache_file(config: dict, ident: str, size: int) -> str:
    name = hashlib.sha1(f"{ident}|{size}".encode("utf-8")).hexdigest()
    return os.path.join(cache_dir(config), name + ".jpg")


def _cached(path: str) -> Optional[Cover]:
    try:
        with open(path, "rb") as f:
            return Cover(f.read(), "image/jpeg")
    except OSError:
        return None


def _take_render_slot(wait: bool) -> bool:
    if _render_slots.acquire(blocking=False):
        return True
    if not wait or not _wait_slots.acquire(blocking=False):
        return False
    try:
        return _render_slots.acquire(timeout=WAIT_S)
    finally:
        _wait_slots.release()


def _render(data: bytes, mime: str, size: Optional[int], cached: str, wait: bool) -> Cover:
    """The image at ``size``, stored in the disk cache as ``cached``; the
    original when no size is asked, it is small enough, or every slot is busy."""
    if size is None:
        return Cover(data, mime)
    if not _take_render_slot(wait):
        return Cover(data, mime, final=False)
    try:
        small = _resize(data, size)
    finally:
        _render_slots.release()
    if small is None:
        return Cover(data, mime)
    directory = os.path.dirname(cached)
    try:
        os.makedirs(directory, exist_ok=True)
        tmp = f"{cached}.{threading.get_ident()}.tmp"
        with open(tmp, "wb") as f:
            f.write(small)
        os.replace(tmp, cached)
        _writes[0] += 1
        if _writes[0] % 500 == 0:
            _prune(directory)
    except OSError as exc:
        log.debug("Cover cache write failed: %s", exc)
    return Cover(small, "image/jpeg")


def image_file(config: dict, path: str, size: Optional[int], wait: bool = False) -> Optional[Cover]:
    """An image file (an artist photo), resized and cached like track art. Keyed
    on the file's mtime, so replacing the photo refreshes it."""
    size = _clamp(size)
    try:
        cached = "" if size is None else _cache_file(
            config, f"file|{path}|{os.path.getmtime(path)}", size)
        hit = _cached(cached) if cached else None
        if hit:
            return hit
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    mime = mimetypes.guess_type(path)[0] or ""
    return _render(data, mime if mime.startswith("image/") else "image/jpeg", size, cached, wait)


def cover_for(config: dict, tracks: list, size: Optional[int], wait: bool = False) -> Optional[Cover]:
    """The cover of the first of ``tracks`` that has art, or None. ``wait``:
    queue for a render slot for up to WAIT_S rather than send the original."""
    size = _clamp(size)
    now = time.monotonic()
    for track in tracks:
        path = track["file_path"]
        ident = f"{path}|{track.get('file_hash') or ''}"
        with _no_art_lock:
            if _no_art.get(ident, 0) > now:
                continue
        cached = "" if size is None else _cache_file(config, ident, size)
        hit = _cached(cached) if cached else None
        if hit:
            return hit
        source = _source(path)
        if source:
            return _render(*source, size, cached, wait)
        with _no_art_lock:
            if len(_no_art) >= 50_000:
                _no_art.clear()
            _no_art[ident] = now + NO_ART_TTL
    return None
