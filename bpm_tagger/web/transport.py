"""How responses and request bodies travel: compression, caching, size limits.

* JSON and other text responses are gzipped. On a big library the browse
  endpoints are megabytes of repetitive JSON, and people run with this app over
  mobile data.
* The built SPA's files carry a content hash in their name, so browsers may keep
  them for good; they are compressed once and kept in memory.
* Request bodies are capped before anything reads them.
"""

import gzip
import mimetypes
import os
from functools import lru_cache

from flask import Response, abort, jsonify, request, send_file
from werkzeug.utils import safe_join

# Below this the gzip header and the CPU cost more than they save.
MIN_GZIP_BYTES = 1024
# On library JSON, level 6 saves another 15% or so for nearly twice the CPU.
_GZIP_LEVEL = 4
_GZIP_TYPES = ("application/json", "application/javascript", "application/xml",
               "application/manifest+json", "image/svg+xml")

# Never compressed: they carry the CSRF token, and compressing a secret together
# with anything a third party can influence leaks it through the length (BREACH).
_NO_GZIP_ENDPOINTS = {"api_auth.api_me", "api_auth.api_login"}

IMMUTABLE = "public, max-age=31536000, immutable"

# The largest upload the UI makes is a 15 MB cover image.
MAX_BODY = 16 * 1024 * 1024
# Anyone can post to the login, so it gets no room at all.
MAX_LOGIN_BODY = 16 * 1024
# Audio uploads have their own, configurable limit (web/api/ingest.py).
_OWN_LIMIT_ENDPOINTS = {"api_ingest.api_v1_ingest"}


def _compressible(mimetype: str) -> bool:
    return mimetype.startswith("text/") or mimetype in _GZIP_TYPES


def _accepts_gzip() -> bool:
    return request.accept_encodings["gzip"] > 0


def compress(resp: Response) -> Response:
    """after_request: gzip a text response held in memory."""
    if (resp.status_code != 200 or resp.is_streamed or resp.direct_passthrough
            or resp.headers.get("Content-Encoding") or request.method == "HEAD"
            or not _compressible(resp.mimetype or "")
            or request.endpoint in _NO_GZIP_ENDPOINTS):
        return resp
    data = resp.get_data()
    if len(data) < MIN_GZIP_BYTES:
        return resp
    resp.vary.add("Accept-Encoding")
    if _accepts_gzip():
        resp.set_data(gzip.compress(data, _GZIP_LEVEL, mtime=0))
        resp.headers["Content-Encoding"] = "gzip"
    return resp


@lru_cache(maxsize=128)
def _gzipped_file(path: str, mtime: float) -> bytes:
    with open(path, "rb") as f:
        return gzip.compress(f.read(), 9, mtime=0)


def send_asset(directory, filename: str) -> Response:
    """One hashed file of the built SPA, compressed when that helps."""
    path = safe_join(str(directory), filename)
    if path is None or not os.path.isfile(path):
        abort(404)
    mimetype = mimetypes.guess_type(path)[0] or "application/octet-stream"
    if _compressible(mimetype) and _accepts_gzip():
        resp = Response(_gzipped_file(path, os.path.getmtime(path)), mimetype=mimetype,
                        headers={"Content-Encoding": "gzip"})
    else:
        resp = send_file(path)
    if _compressible(mimetype):
        resp.vary.add("Accept-Encoding")
    resp.headers["Cache-Control"] = IMMUTABLE
    return resp


def limit_body():
    """before_request: refuse an oversized body without reading it."""
    if request.endpoint in _OWN_LIMIT_ENDPOINTS:
        return None
    limit = MAX_LOGIN_BODY if request.endpoint == "api_auth.api_login" else MAX_BODY
    if (request.content_length or 0) > limit:
        return jsonify(ok=False, error="request body too large"), 413
    return None
