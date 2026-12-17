"""API keys for server-to-server calls (step 10 of
docs/plans/users-and-libraries.md: the ingest API).

A key is shown once when it is created; only its SHA-256 is stored, with a
short prefix so the admin can tell keys apart. Each key carries scopes
(``ingest`` for the ingest API; ``mcp`` / ``mcp:write`` for the MCP server,
read-only or read and write; ``jobs`` to start and watch the bulk jobs).
Revoking keeps the row, so the list shows what existed and when it was last used.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

SCOPES = ("ingest", "mcp", "mcp:write", "jobs")
PREFIX = "bpt_"
# The longest a key may be set to live, in hours (a year). None = no expiry.
MAX_EXPIRY_HOURS = 24 * 365


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def create_api_keys_schema(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS api_keys (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            name         TEXT NOT NULL,
            prefix       TEXT NOT NULL,
            key_hash     TEXT NOT NULL UNIQUE,
            scopes       TEXT NOT NULL,
            created_at   TEXT,
            last_used_at TEXT,
            revoked_at   TEXT,
            expires_at   TEXT
        )""")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(api_keys)")}
    if "expires_at" not in cols:                # additive: keys made before expiry existed never expire
        conn.execute("ALTER TABLE api_keys ADD COLUMN expires_at TEXT")


def _expired(expires_at: Optional[str], now: Optional[str] = None) -> bool:
    return bool(expires_at) and expires_at <= (now or _now())


def _view(r) -> dict:
    return {"id": r["id"], "name": r["name"], "prefix": r["prefix"],
            "scopes": [s for s in (r["scopes"] or "").split(",") if s],
            "created_at": r["created_at"], "last_used_at": r["last_used_at"],
            "revoked": r["revoked_at"] is not None, "revoked_at": r["revoked_at"],
            "expires_at": r["expires_at"], "expired": _expired(r["expires_at"])}


class ApiKeysMixin:

    def create_api_key(self, name: str, scopes: Iterable[str],
                       expires_in_hours: Optional[int] = None) -> tuple[dict, str]:
        """(the stored row's view, the key itself). The key is never stored.
        ``expires_in_hours`` (1 to a year) makes it stop working after that long;
        None means it lives until revoked."""
        scopes = sorted({s for s in scopes if s in SCOPES})
        if not scopes:
            raise ValueError("pick at least one scope")
        expires_at = None
        if expires_in_hours is not None:
            if isinstance(expires_in_hours, bool) or not isinstance(expires_in_hours, int) \
                    or not 1 <= expires_in_hours <= MAX_EXPIRY_HOURS:
                raise ValueError(f"expires_in_hours must be a whole number from 1 to {MAX_EXPIRY_HOURS}")
            expires_at = (datetime.now(timezone.utc) + timedelta(hours=expires_in_hours)).isoformat()
        name = (name or "").strip()[:80] or "API key"
        key = PREFIX + secrets.token_urlsafe(32)
        with self._connect() as conn:
            kid = conn.execute(
                "INSERT INTO api_keys (name, prefix, key_hash, scopes, created_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (name, key[:len(PREFIX) + 6], hash_key(key), ",".join(scopes), _now(), expires_at)).lastrowid
            conn.commit()
            row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (kid,)).fetchone()
        return _view(row), key

    def list_api_keys(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM api_keys ORDER BY revoked_at IS NOT NULL, id DESC").fetchall()
        views = [_view(r) for r in rows]
        # Live keys first; revoked and expired ones after, newest first.
        return sorted(views, key=lambda v: v["revoked"] or v["expired"])

    def revoke_api_key(self, key_id: int) -> bool:
        with self._connect() as conn:
            n = conn.execute("UPDATE api_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                             (_now(), int(key_id))).rowcount
            conn.commit()
        return bool(n)

    def api_key_for(self, key: str, scope) -> Optional[dict]:
        """The live (not revoked, not expired) key matching ``key`` that has
        ``scope`` (or, given several, any of them), marked as used; else None."""
        if not key or not key.startswith(PREFIX):
            return None
        wanted = {scope} if isinstance(scope, str) else set(scope)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM api_keys WHERE key_hash = ? AND revoked_at IS NULL",
                               (hash_key(key),)).fetchone()
            if row is None or _expired(row["expires_at"]) or not wanted & set((row["scopes"] or "").split(",")):
                return None
            conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (_now(), row["id"]))
            conn.commit()
        return _view(row)
