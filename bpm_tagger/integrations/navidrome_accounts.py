"""Whose Navidrome login a sync or scrobble uses (docs/plans/users-and-libraries.md,
step 8, D4).

The Navidrome *server* is install-wide (``navidrome_url``). Each account can link
its own Navidrome *user*:

* the admin's is the Navidrome login in Settings (``navidrome_user`` /
  ``navidrome_pass``), as before, which also drives rescans and playlist syncs;
* any other account links its own username and password in ``account_links``
  (service ``navidrome``). The password is stored readable, because Subsonic
  token auth needs it, and it is never sent to a browser.

An account without a usable login syncs nothing and scrobbles nothing to
Navidrome. Its plays are still counted here.
"""

import re
from typing import Optional

from ..config import navidrome_active

ADMIN = "admin"


def server_url(config: dict) -> str:
    return str(config.get("navidrome_url", "")).rstrip("/")


def creds(db, config: dict, owner: Optional[str]) -> Optional[tuple[str, str, str]]:
    """(url, user, password) for this account, or None."""
    url = server_url(config)
    if not url or not owner or owner == "guest":
        return None
    if owner == ADMIN:
        user = str(config.get("navidrome_user", ""))
        pwd = str(config.get("navidrome_pass", ""))
    else:
        link = db.get_link(owner, "navidrome")
        if not link or not link.get("enabled"):
            return None
        user = str(link.get("username") or "")
        pwd = str(link.get("secret") or "")
    return (url, user, pwd) if user and pwd else None


def linked_owners(db, config: dict) -> list[str]:
    """Every account with a usable Navidrome login, the admin first."""
    if not navidrome_active(config) or not server_url(config):
        return []
    out = [ADMIN] if creds(db, config, ADMIN) else []
    for link in db.list_links("navidrome"):
        if link["owner"] != ADMIN and creds(db, config, link["owner"]):
            out.append(link["owner"])
    return out


_QUERY = re.compile(r"\?[^\s'\"()]*")


def scrub(message: Optional[str]) -> Optional[str]:
    """An error safe to store or show: request URLs lose their query string,
    which carries the Subsonic auth token and salt (enough to replay a login)."""
    if not message:
        return message
    return _QUERY.sub("", str(message))[:500]


def check_login(url: str, user: str, pwd: str) -> Optional[str]:
    """None when Navidrome accepts the login, else a short reason."""
    from .navidrome import ping_navidrome
    ok, msg = ping_navidrome(url, user, pwd)
    if ok:
        return None
    if msg and ("://" in msg or "Connection" in msg):
        return f"Could not reach Navidrome at {url}."
    return scrub(msg) or "Navidrome refused the login."
