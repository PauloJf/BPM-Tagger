"""Subsonic user methods: getUser(s), createUser, updateUser, deleteUser,
changePassword and getAvatar.

Accounts are the admin plus the named accounts in ``players``. Over Subsonic:

* Anyone may change **their own** Subsonic password (``changePassword``). It
  changes the Subsonic password only, never the web login, the same split as
  the credentials themselves (see auth.py).
* The admin may list and look up every account.
* Creating, changing and deleting other accounts is off unless the admin turns
  on ``subsonic_user_management``: without it a leaked admin Subsonic
  credential could stream music but never touch accounts.
* ``createUser`` makes a **member** (whole library, no admin tools). Its
  password becomes both the web login and the Subsonic password, since a new
  account needs a web password too. There is one admin, so ``adminRole`` is
  refused, and the admin account itself is managed in the web UI only.
* A new password sent in the request is plaintext (``enc:`` is only hex), so
  it follows the same rule as ``p=`` logins: https, a private network, or
  ``subsonic_allow_plain_password``.
"""

import io
import sqlite3
import threading
import zlib

from flask import Response, request

from ..auth import is_admin_username, verify_ui_password
from .auth import (ADMIN_OWNER, _decode_plain, plain_password_allowed, player_owner,
                   subsonic_username)
from .envelope import (E_AUTH_MECHANISM_UNSUPPORTED, E_GENERIC, E_NOT_AUTHORIZED, E_NOT_FOUND,
                       SubsonicError, ok)
from .handlers import _req

MIN_PASSWORD = 8
AVATAR_PX = 128


def _truthy(name: str) -> bool:
    return (request.values.get(name) or "").strip().lower() == "true"


def _user_view(username: str, admin: bool) -> dict:
    return {
        "username": username, "email": "", "scrobblingEnabled": True,
        "adminRole": admin, "settingsRole": False, "downloadRole": True,
        "uploadRole": False, "playlistRole": admin, "coverArtRole": True,
        "commentRole": False, "podcastRole": False, "streamRole": True,
        "jukeboxRole": False, "shareRole": False, "videoConversionRole": False,
        "folder": [1],
    }


def _all_users(st) -> list:
    users = [_user_view(subsonic_username(), True)]
    for p in st.db.list_players():
        if p.get("enabled"):
            users.append(_user_view(p["username"], False))
    return users


def _find_user(st, name: str):
    """('admin', None) for the admin, ('player', row) for an account, else 70."""
    clean = name.strip().lower()
    if clean == subsonic_username().lower():
        return "admin", None
    row = st.db.get_player_by_username(clean)
    if not row:
        raise SubsonicError(E_NOT_FOUND, "User not found.")
    return "player", row


def _require_user_management(st, who) -> None:
    if not who.is_admin:
        raise SubsonicError(E_NOT_AUTHORIZED, "Only the admin can manage users.")
    if not st.config.get("subsonic_user_management"):
        raise SubsonicError(E_NOT_AUTHORIZED,
                            "Managing users over Subsonic is turned off. Turn it on in "
                            "Settings → Subsonic, or manage users in the web UI.")


def _new_password(st, param: str = "password") -> str:
    if not plain_password_allowed(st.config):
        raise SubsonicError(E_AUTH_MECHANISM_UNSUPPORTED,
                            "A new password can only be sent over https or from a "
                            "private network.")
    pw = _decode_plain(_req(param))
    if len(pw) < MIN_PASSWORD:
        raise SubsonicError(E_GENERIC, f"The password must be at least {MIN_PASSWORD} characters.")
    if verify_ui_password(pw):
        raise SubsonicError(E_GENERIC, "The password must differ from the admin password.")
    return pw


# ── Lookups ───────────────────────────────────────────────────────────────────

def get_user(st, who):
    name = request.values.get("username") or who.username
    if name.lower() == who.username.lower():
        return ok(user=_user_view(who.username, who.is_admin))
    if not who.is_admin:
        raise SubsonicError(E_NOT_AUTHORIZED, "You can only look up your own user.")
    kind, row = _find_user(st, name)
    if kind == "admin":
        return ok(user=_user_view(subsonic_username(), True))
    return ok(user=_user_view(row["username"], False))


def get_users(st, who):
    if not who.is_admin:
        raise SubsonicError(E_NOT_AUTHORIZED, "Only the admin can list users.")
    return ok(users={"user": _all_users(st)})


# ── Changes ───────────────────────────────────────────────────────────────────

def change_password(st, who):
    name = _req("username")
    kind, row = _find_user(st, name)
    owner = ADMIN_OWNER if kind == "admin" else player_owner(row["id"])
    if owner != who.owner:
        _require_user_management(st, who)
    st.db.set_subsonic_password(owner, _new_password(st))
    return ok()


def create_user(st, who):
    _require_user_management(st, who)
    username = _req("username").strip()
    if not username:
        raise SubsonicError(E_GENERIC, "A username is required.")
    if _truthy("adminRole"):
        raise SubsonicError(E_NOT_AUTHORIZED, "There is one admin; new users are members.")
    if is_admin_username(username) or username.lower() == subsonic_username().lower():
        raise SubsonicError(E_GENERIC, "That username is already taken.")
    password = _new_password(st)
    from werkzeug.security import generate_password_hash
    try:
        pid = st.db.add_player(username, generate_password_hash(password), role="member")
    except sqlite3.IntegrityError:
        raise SubsonicError(E_GENERIC, "That username is already taken.")
    st.db.set_subsonic_password(player_owner(pid), password)
    return ok()


def update_user(st, who):
    _require_user_management(st, who)
    kind, row = _find_user(st, _req("username"))
    if kind == "admin":
        raise SubsonicError(E_NOT_AUTHORIZED, "The admin account is managed in the web UI.")
    if _truthy("adminRole"):
        raise SubsonicError(E_NOT_AUTHORIZED, "There is one admin; it can't be granted.")
    # The other role flags have no counterpart here and are ignored.
    if request.values.get("password"):
        st.db.set_subsonic_password(player_owner(row["id"]), _new_password(st))
    return ok()


def delete_user(st, who):
    _require_user_management(st, who)
    kind, row = _find_user(st, _req("username"))
    if kind == "admin":
        raise SubsonicError(E_NOT_AUTHORIZED, "The admin account can't be deleted.")
    st.db.delete_player(row["id"])
    st.db.delete_subsonic_account_data(player_owner(row["id"]))
    return ok()


# ── Avatar ────────────────────────────────────────────────────────────────────
# No uploaded avatars: a coloured tile with the initial, stable per username.

_avatar_lock = threading.Lock()
_avatars: dict = {}


def _avatar_png(username: str) -> bytes:
    with _avatar_lock:
        hit = _avatars.get(username)
    if hit:
        return hit
    from PIL import Image, ImageDraw, ImageFont
    import colorsys
    hue = (zlib.crc32(username.encode("utf-8")) % 360) / 360.0
    rgb = tuple(int(c * 255) for c in colorsys.hls_to_rgb(hue, 0.42, 0.55))
    img = Image.new("RGB", (AVATAR_PX, AVATAR_PX), rgb)
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=AVATAR_PX // 2)
    except TypeError:                  # Pillow < 10.1: fixed-size bitmap font
        font = ImageFont.load_default()
    draw.text((AVATAR_PX / 2, AVATAR_PX / 2), (username[:1] or "?").upper(),
              fill=(255, 255, 255), font=font, anchor="mm")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    data = buf.getvalue()
    with _avatar_lock:
        if len(_avatars) > 256:
            _avatars.clear()
        _avatars[username] = data
    return data


def get_avatar(st, who):
    kind, row = _find_user(st, _req("username"))
    name = subsonic_username() if kind == "admin" else row["username"]
    try:
        data = _avatar_png(name)
    except ImportError:
        raise SubsonicError(E_NOT_FOUND, "No avatar.")
    return Response(data, mimetype="image/png",
                    headers={"Cache-Control": "private, max-age=86400"})


METHODS = {
    "getUser": get_user, "getUsers": get_users, "changePassword": change_password,
    "createUser": create_user, "updateUser": update_user, "deleteUser": delete_user,
    "getAvatar": get_avatar,
}
