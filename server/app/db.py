"""SQLite storage. All timestamps are integer epoch seconds (UTC)."""

import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    disabled INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    -- punching
    enabled INTEGER NOT NULL DEFAULT 1,
    project TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    monthly_cap INTEGER,
    -- Portal credentials: one encrypted JSON blob, never sent back to a client
    cred_mode TEXT,
    cred_blob BLOB,
    cred_error TEXT,
    -- notifications
    lead_minutes INTEGER NOT NULL DEFAULT 10,
    notify_success INTEGER NOT NULL DEFAULT 1,
    webhook_blob BLOB,
    discord_id TEXT UNIQUE,
    discord_name TEXT,
    notify_error TEXT
);
CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
CREATE TABLE invites (
    code TEXT PRIMARY KEY,
    is_admin INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    expires_at INTEGER NOT NULL
);
CREATE TABLE bind_codes (
    code TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
-- A shift repeats weekly (weekday set, 0 = Monday) or happens once (date set).
CREATE TABLE shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    weekday INTEGER,
    date TEXT,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    CHECK ((weekday IS NULL) <> (date IS NULL))
);
CREATE TABLE days_off (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    shift_id INTEGER,           -- NULL for manual jobs
    date TEXT NOT NULL,
    action TEXT NOT NULL,       -- signin | signout | check
    due_at INTEGER NOT NULL,
    status TEXT NOT NULL,       -- pending | running | success | already | skipped | missed | capped | failed
    code TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    reminded INTEGER NOT NULL DEFAULT 0,
    finished_at INTEGER,
    screenshot INTEGER NOT NULL DEFAULT 0,
    UNIQUE (shift_id, date, action)
);
CREATE INDEX jobs_due ON jobs(status, due_at);
CREATE INDEX jobs_user ON jobs(user_id, due_at);
"""
VERSION = 1


def now() -> int:
    return int(time.time())


class Database:
    """Thin wrapper: one connection, used only from the event-loop thread."""

    def __init__(self, path: Path | str):
        self.conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA foreign_keys = ON")
        current = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if current == 0:
            self.conn.executescript(f"BEGIN; {SCHEMA} PRAGMA user_version = {VERSION}; COMMIT;")
        elif current != VERSION:
            raise RuntimeError(f"Database version {current} is not supported by this build")

    def run(self, sql: str, *args) -> sqlite3.Cursor:
        return self.conn.execute(sql, args)

    def one(self, sql: str, *args) -> dict | None:
        row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    def all(self, sql: str, *args) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def update(self, table: str, row_id: int, **values) -> None:
        # Column names always come from our own code, never from a request.
        columns = ", ".join(f"{name} = ?" for name in values)
        self.conn.execute(f"UPDATE {table} SET {columns} WHERE id = ?", (*values.values(), row_id))

    def user(self, user_id: int) -> dict | None:
        return self.one("SELECT * FROM users WHERE id = ?", user_id)
