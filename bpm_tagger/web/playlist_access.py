"""Who may see and who may edit a playlist (docs/plans/users-and-libraries.md,
step 6, D5).

``playlists.owner``: NULL = global (the admin's, every account sees it), or
``player:<id>`` for a member's own playlist. ``playlists.shared``: a member's
playlist is private (0) until they share it (1). The admin sees and edits every
playlist. Navidrome / old Spotify playlists are always global and never edited
here. Entries are filtered by the *viewer's* library wherever they are listed,
so sharing a playlist never shows tracks outside the viewer's library.
"""

from typing import Optional

ADMIN = "admin"


def can_see(pl: dict, owner: str, allowed: Optional[list] = None) -> bool:
    """``allowed``: a playlist-scoped kiosk player's assigned playlist ids."""
    if owner == ADMIN:
        return True
    if allowed is not None and pl["id"] not in allowed:
        return False
    return pl.get("owner") in (None, owner) or bool(pl.get("shared"))


def can_edit(pl: dict, owner: str) -> bool:
    if pl.get("source") not in ("local", "smart"):
        return False
    return owner == ADMIN or (pl.get("owner") is not None and pl.get("owner") == owner)


def can_create(role: str) -> bool:
    return role in ("admin", "member")


def annotate(pl: dict, owner: str, names: dict) -> dict:
    """Add ``mine`` / ``editable`` / ``owner_name`` for the viewer."""
    o = pl.get("owner")
    return {**pl, "mine": o is not None and o == owner, "editable": can_edit(pl, owner),
            "owner_name": names.get(o) if o else None, "shared": bool(pl.get("shared"))}


def owner_names(db) -> dict:
    return {f"player:{p['id']}": p["username"] for p in db.list_players()}
