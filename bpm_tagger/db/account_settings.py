"""Per-account preferences (step 11 of docs/plans/users-and-libraries.md, D8).

One row per (owner, key) the account has changed; no row = inherit the
install-wide value. Which keys may be stored, and how values are checked, is
``web/prefs.py``'s job: this layer only keeps JSON.
"""

import json
from datetime import datetime, timezone


def create_account_settings_schema(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS account_settings (
            owner      TEXT NOT NULL,
            key        TEXT NOT NULL,
            value_json TEXT NOT NULL,
            updated_at TEXT,
            PRIMARY KEY (owner, key)
        )""")


class AccountSettingsMixin:

    def account_settings(self, owner: str) -> dict:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM account_settings WHERE owner = ?",
                                (owner,)).fetchall()
        out = {}
        for r in rows:
            try:
                out[r["key"]] = json.loads(r["value_json"])
            except ValueError:
                continue
        return out

    def set_account_settings(self, owner: str, values: dict) -> None:
        """``{key: value}`` stores; ``{key: None}`` goes back to inheriting."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            for key, value in values.items():
                if value is None:
                    conn.execute("DELETE FROM account_settings WHERE owner = ? AND key = ?", (owner, key))
                else:
                    conn.execute(
                        "INSERT INTO account_settings (owner, key, value_json, updated_at) VALUES (?, ?, ?, ?) "
                        "ON CONFLICT(owner, key) DO UPDATE SET value_json = excluded.value_json, "
                        "updated_at = excluded.updated_at", (owner, key, json.dumps(value), now))
            conn.commit()

    def delete_account_settings(self, owner: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM account_settings WHERE owner = ?", (owner,))
            conn.commit()
