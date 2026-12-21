"""Read tags out of a file's name and folders, for files that were never tagged.

A pattern names the parts of the path, from the end: ``{Artist} - {Title}``
reads the file name only; ``{AlbumArtist}/{Album}/{TrackNo} - {Title}`` also
reads two folders up. ``{*}`` skips a part. Stdlib only.
"""

import os
import re

FIELDS = {"Artist": "artist", "AlbumArtist": "album_artist", "Album": "album",
          "Title": "title", "TrackNo": "track_no", "DiscNo": "disc_no",
          "Year": "year", "Genre": "genre"}
_NUMBER = {"track_no": r"\d{1,3}", "disc_no": r"\d{1,2}", "year": r"\d{4}"}
_TOKEN = re.compile(r"\{([A-Za-z*]+)\}")


class PatternError(ValueError):
    pass


def compile_pattern(pattern: str) -> re.Pattern:
    """The regular expression for a pattern, matched against the end of a path."""
    pattern = (pattern or "").strip().strip("/").replace("\\", "/")
    if not pattern:
        raise PatternError("Type a pattern, like {Artist} - {Title}.")
    out, seen, pos = [], set(), 0
    for m in _TOKEN.finditer(pattern):
        out.append(re.escape(pattern[pos:m.start()]))
        name = m.group(1)
        if name == "*":
            out.append(r"[^/]*?")
        elif name in FIELDS:
            key = FIELDS[name]
            if key in seen:
                raise PatternError(f"{{{name}}} appears twice.")
            seen.add(key)
            out.append(f"(?P<{key}>{_NUMBER.get(key, '[^/]+?')})")
        else:
            raise PatternError(f"Unknown field {{{name}}}. Use " + ", ".join(
                "{" + f + "}" for f in FIELDS) + " or {*}.")
        pos = m.end()
    out.append(re.escape(pattern[pos:]))
    if not seen:
        raise PatternError("The pattern needs at least one field, like {Title}.")
    return re.compile(r"(?:^|/)" + "".join(out) + "$")


def _tidy(value: str) -> str:
    value = value.strip()
    if " " not in value and "_" in value:      # My_Song_Title
        value = value.replace("_", " ")
    return re.sub(r"\s+", " ", value).strip()


def parse(regex: re.Pattern, file_path: str) -> dict | None:
    """{field: value} read from the path, or None when it does not fit."""
    stem = os.path.splitext(file_path.replace("\\", "/"))[0]
    m = regex.search(stem)
    if not m:
        return None
    out: dict = {}
    for key, value in m.groupdict().items():
        if value is None:
            continue
        value = _tidy(value)
        if not value:
            continue
        out[key] = int(value) if key in _NUMBER else value
    return out or None
