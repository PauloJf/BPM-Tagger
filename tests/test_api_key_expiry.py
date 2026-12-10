"""API keys can expire (1 hour to a year); an expired key stops working and
sorts with the revoked ones. Keys made before expiry existed never expire."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from bpm_tagger.db import BPMDatabase

pytestmark = pytest.mark.core


def _age(db_path, key_id, hours):
    """Move a key's expiry by ``hours`` relative to now (negative = in the past)."""
    when = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE api_keys SET expires_at = ? WHERE id = ?", (when, key_id))


def test_expiring_key_works_until_it_expires(tmp_path):
    path = str(tmp_path / "t.db")
    db = BPMDatabase(path)
    row, key = db.create_api_key("short", ["mcp"], expires_in_hours=1)
    assert row["expires_at"] and row["expired"] is False
    left = datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc)
    assert timedelta(minutes=59) < left <= timedelta(hours=1)
    assert db.api_key_for(key, "mcp") is not None
    _age(path, row["id"], -0.01)
    assert db.api_key_for(key, "mcp") is None
    assert db.list_api_keys()[0]["expired"] is True


def test_no_expiry_by_default_and_live_keys_list_first(tmp_path):
    path = str(tmp_path / "t.db")
    db = BPMDatabase(path)
    old, _ = db.create_api_key("old", ["ingest"], expires_in_hours=4)
    forever, key = db.create_api_key("forever", ["ingest"])
    assert forever["expires_at"] is None and db.api_key_for(key, "ingest") is not None
    _age(path, old["id"], -1)
    assert [k["name"] for k in db.list_api_keys()] == ["forever", "old"]


@pytest.mark.parametrize("bad", [0, -1, 24 * 365 + 1, 1.5, "4", True])
def test_expiry_must_be_whole_hours_up_to_a_year(tmp_path, bad):
    db = BPMDatabase(str(tmp_path / "t.db"))
    with pytest.raises(ValueError):
        db.create_api_key("x", ["mcp"], expires_in_hours=bad)


def test_existing_tables_gain_the_column(tmp_path):
    path = str(tmp_path / "t.db")
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE api_keys (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
                     "prefix TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE, scopes TEXT NOT NULL, "
                     "created_at TEXT, last_used_at TEXT, revoked_at TEXT)")
    db = BPMDatabase(path)
    _, key = db.create_api_key("x", ["mcp"])
    assert db.api_key_for(key, "mcp") is not None
