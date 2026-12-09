"""Per-account links to outside services (docs/plans/users-and-libraries.md, D7).

One row per (owner, service). ``owner`` follows the session convention
('admin' | 'player:<id>'); the shared guest login has no account and never has
a link. ``secret`` is the service credential (a ListenBrainz user token, later a
Navidrome password). It is stored readable because the services need the raw
value, and it never leaves the server: callers only ever expose ``has_secret``.
"""

from datetime import datetime, timezone
from typing import Optional

SERVICES = ("listenbrainz", "navidrome")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class LinksMixin:

    def get_link(self, owner: str, service: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM account_links WHERE owner = ? AND service = ?",
                (owner, service)).fetchone()
        return dict(row) if row else None

    def link_secret(self, owner: str, service: str) -> str:
        """The usable credential, or '' when the link is missing, off or empty."""
        row = self.get_link(owner, service)
        if not row or not row.get("enabled"):
            return ""
        return str(row.get("secret") or "").strip()

    def set_link(self, owner: str, service: str, *, enabled: Optional[bool] = None,
                 secret: Optional[str] = None, username: Optional[str] = None) -> dict:
        """Create or update a link. ``None`` leaves a field as it is; a secret of
        '' clears it."""
        if service not in SERVICES:
            raise ValueError(f"unknown service {service!r}")
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO account_links (owner, service, enabled, created_at) "
                "VALUES (?, ?, 0, ?)", (owner, service, _now()))
            sets, params = [], []
            for col, val in (("enabled", None if enabled is None else int(bool(enabled))),
                             ("secret", secret), ("username", username)):
                if val is not None:
                    sets.append(f"{col} = ?")
                    params.append(val)
            if sets:
                conn.execute(f"UPDATE account_links SET {', '.join(sets)} "
                             "WHERE owner = ? AND service = ?", (*params, owner, service))
            conn.commit()
        return self.get_link(owner, service)

    def note_link_result(self, owner: str, service: str, error: Optional[str]) -> None:
        """Record the outcome of the last call made with this link."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE account_links SET last_sync_at = ?, last_error = ? "
                "WHERE owner = ? AND service = ?", (_now(), error, owner, service))
            conn.commit()

    def delete_links(self, owner: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM account_links WHERE owner = ?", (owner,))
            conn.commit()

    def list_links(self, service: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM account_links WHERE service = ?",
                                (service,)).fetchall()
        return [dict(r) for r in rows]

    # One-shot migration markers (app_counters holds them already).
    def marker_set(self, key: str) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM app_counters WHERE key = ?", (key,)).fetchone()
        return bool(row and row[0])

    def set_marker(self, key: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO app_counters (key, value) VALUES (?, 1) "
                         "ON CONFLICT(key) DO UPDATE SET value = 1", (key,))
            conn.commit()
