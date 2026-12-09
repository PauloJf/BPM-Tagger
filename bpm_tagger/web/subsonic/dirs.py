"""Folder view of the library, for clients that browse by directory
(getIndexes / getMusicDirectory — DSub, older Subsonic apps).

Built from the DB's file paths, not a filesystem walk: it lists exactly what the
library holds, never anything else under a music folder, and a player user's view
is built from only the tracks their playlists hold.

With one music folder the tree is that folder, exactly as before (same ids). With
several (step 3 of docs/plans/users-and-libraries.md) the root lists one
directory per enabled folder, named after it, and everything sits under those.
"""

import os
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from ...db.subsonic import scope_key
from . import ids

_TTL = 10.0
_MAX_CACHED_SCOPES = 32
_roots_cache: dict = {}
_roots_lock = threading.Lock()


def library_roots(db) -> tuple:
    """((root path, virtual prefix), ...) for the enabled folders, longest root
    first. The prefix is "" when there is one folder, else the folder's name
    (made unique), which becomes a top-level directory."""
    with _roots_lock:
        hit = _roots_cache.get(db.db_path)
        if hit and time.monotonic() - hit[0] < _TTL:
            return hit[1]
    folders = db.enabled_folders()
    if len(folders) <= 1:
        roots = tuple((f["path"], "") for f in folders)
    else:
        seen: set = set()
        out = []
        for f in folders:
            name = (f["name"] or f"Folder {f['id']}").replace("/", "-").strip() or f"Folder {f['id']}"
            if name.lower() in seen:
                name = f"{name} ({f['id']})"
            seen.add(name.lower())
            out.append((f["path"], name))
        roots = tuple(sorted(out, key=lambda r: -len(r[0])))
    with _roots_lock:
        _roots_cache[db.db_path] = (time.monotonic(), roots)
    return roots


def virtual_rel(path: str, roots) -> Optional[str]:
    """The "/"-separated path the folder view shows for a file, or None when it
    is under no enabled folder."""
    for root, prefix in roots:
        rel = _rel(path, root)
        if rel:
            return f"{prefix}/{rel}" if prefix else rel
    return None


def real_dir(rel: str, roots) -> Optional[str]:
    """The disk directory behind a virtual directory path ("" = root: None)."""
    if not rel:
        return None
    for root, prefix in roots:
        if not prefix:
            return os.path.join(root, *rel.split("/"))
        if rel == prefix or rel.startswith(prefix + "/"):
            rest = rel[len(prefix) + 1:]
            return os.path.join(root, *rest.split("/")) if rest else root
    return None


@dataclass
class Folder:
    rel: str                                         # "" = root, "/"-separated
    subdirs: set = field(default_factory=set)        # child rel paths
    files: list = field(default_factory=list)        # absolute file paths

    @property
    def name(self) -> str:
        return self.rel.rsplit("/", 1)[-1] if self.rel else ""

    @property
    def parent_rel(self) -> Optional[str]:
        if not self.rel:
            return None
        return self.rel.rsplit("/", 1)[0] if "/" in self.rel else ""


def _rel(path: str, music_dir: str) -> Optional[str]:
    try:
        rel = os.path.relpath(path, music_dir)
    except ValueError:
        return None
    rel = rel.replace(os.sep, "/")
    return None if rel.startswith("../") or rel == ".." else rel


class DirIndex:
    def __init__(self):
        self._lock = threading.Lock()
        self._cache: dict = {}   # scope key → (built_at, {dir_id: Folder})

    def folders(self, db, roots, scope) -> dict:
        key = (db.db_path, roots, scope_key(scope))
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < _TTL:
                return hit[1]
        tree: dict[str, Folder] = {"": Folder("")}
        for path in db.subsonic_all_paths(scope):
            rel = virtual_rel(path, roots)
            if not rel:
                continue
            parts = rel.split("/")
            for depth in range(len(parts) - 1):
                parent = "/".join(parts[:depth])
                child = "/".join(parts[:depth + 1])
                tree.setdefault(parent, Folder(parent)).subdirs.add(child)
                tree.setdefault(child, Folder(child))
            tree.setdefault("/".join(parts[:-1]), Folder("/".join(parts[:-1]))).files.append(path)
        by_id = {ids.dir_id(f.rel): f for f in tree.values()}
        with self._lock:
            if len(self._cache) >= _MAX_CACHED_SCOPES:
                self._cache.clear()
            self._cache[key] = (time.monotonic(), by_id)
        return by_id

    def get(self, db, roots, scope, did: str) -> Optional[Folder]:
        return self.folders(db, roots, scope).get(did)

    def root(self, db, roots, scope) -> Folder:
        return self.folders(db, roots, scope)[ids.dir_id("")]


dir_index = DirIndex()
