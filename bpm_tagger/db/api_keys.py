"""API keys for server-to-server calls (step 10 of
docs/plans/users-and-libraries.md: the ingest API).

A key is shown once when it is created; only its SHA-256 is stored, with a
short prefix so the admin can tell keys apart. Each key carries scopes
(``ingest`` for the ingest API; ``mcp`` / ``mcp:write`` for the MCP server,
read-only or read and write). Revoking keeps the row, so the list shows what
existed and when it was last used.
"""

import hashlib
import secrets
from datetime import datetime, timezone
from typing import Iterable, Optional

SCOPES = ("ingest", "mcp", "mcp:write")
PREFIX = "bpt_"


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
            revoked_at   TEXT
        )""")


def _view(r) -> dict:
    return {"id": r["id"], "name": r["name"], "prefix": r["prefix"],
            "scopes": [s for s in (r["scopes"] or "").split(",") if s],
            "created_at": r["created_at"], "last_used_at": r["last_used_at"],
            "revoked": r["revoked_at"] is not None, "revoked_at": r["revoked_at"]}


class ApiKeysMixin:

    def create_api_key(self, name: str, scopes: Iterable[str]) -> tuple[dict, str]:
        """(the stored row's view, the key itself). The key is never stored."""
        scopes = sorted({s for s in scopes if s in SCOPES})
        if not scopes:
            raise ValueError("pick at least one scope")
        name = (name or "").strip()[:80] or "API key"
        key = PREFIX + secrets.token_urlsafe(32)
        with self._connect() as conn:
            kid = conn.execute(
                "INSERT INTO api_keys (name, prefix, key_hash, scopes, created_at) VALUES (?, ?, ?, ?, ?)",
                (name, key[:len(PREFIX) + 6], hash_key(key), ",".join(scopes), _now())).lastrowid
            conn.commit()
            row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (kid,)).fetchone()
        return _view(row), key

    def list_api_keys(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM api_keys ORDER BY revoked_at IS NOT NULL, id DESC").fetchall()
        return [_view(r) for r in rows]

    def revoke_api_key(self, key_id: int) -> bool:
        with self._connect() as conn:
            n = conn.execute("UPDATE api_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                             (_now(), int(key_id))).rowcount
            conn.commit()
        return bool(n)

    def api_key_for(self, key: str, scope) -> Optional[dict]:
        """The live key matching ``key`` that has ``scope`` (or, given several,
        any of them), marked as used; else None."""
        if not key or not key.startswith(PREFIX):
            return None
        wanted = {scope} if isinstance(scope, str) else set(scope)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM api_keys WHERE key_hash = ? AND revoked_at IS NULL",
                               (hash_key(key),)).fetchone()
            if row is None or not wanted & set((row["scopes"] or "").split(",")):
                return None
            conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (_now(), row["id"]))
            conn.commit()
        return _view(row)
