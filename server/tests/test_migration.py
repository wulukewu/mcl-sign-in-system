"""Upgrade a populated single-project database, including a shift in progress."""

import sqlite3

import pytest

from app.db import PROJECTS_V2, SCHEMA_V1, VERSION, Database
from app.job_rules import upcoming_jobs


def test_v1_upgrade_preserves_account_without_guessing_in_progress_project(tmp_path):
    path = tmp_path / "app.db"
    old = sqlite3.connect(path)
    old.executescript(SCHEMA_V1 + "PRAGMA user_version = 1;")
    with old:
        old.execute(
            "INSERT INTO users (id, username, password_hash, created_at, cred_mode, cred_blob, project, content)"
            " VALUES (1, 'member', 'hash', 0, 'password', ?, '原關鍵字', '舊工作')", (b"sealed",),
        )
        old.execute("INSERT INTO sessions VALUES ('old-session', 1, 2147483647)")
        old.execute("INSERT INTO shifts (user_id, weekday, start, end) VALUES (1, 1, '09:00', '14:00')")
        old.executemany(
            "INSERT INTO jobs (user_id, shift_id, date, action, status, due_at) VALUES (1, 1, ?, ?, ?, ?)",
            [
                ("2026-12-22", "signin", "success", 1),
                ("2026-12-22", "signout", "success", 2),
                ("2026-12-29", "signin", "already", 3),
                ("2026-12-29", "signout", "pending", 4),
            ],
        )
    old.close()
    upgraded = Database(path)
    assert upgraded.one("PRAGMA user_version")["user_version"] == VERSION
    user = upgraded.user(1)
    assert user["project_mode"] == "keyword" and user["project"] == "原關鍵字"
    assert user["cred_blob"] == b"sealed" and user["projects_at"] is None
    assert upgraded.one("SELECT user_id FROM sessions WHERE token_hash='old-session'")["user_id"] == 1
    assert upgraded.one("SELECT project, content FROM shifts") == {"project": None, "content": None}
    upgraded.update("users", 1, project_mode="first", project="")
    upgraded.conn.close()
    db = Database(path)
    rows = db.all("SELECT project_mode, project, content, resolved_project FROM jobs ORDER BY id")
    assert len(rows) == 4 and all(r["resolved_project"] is None for r in rows)
    assert rows[0]["project"] is None and rows[1]["project"] is None
    assert rows[2]["project_mode"] is None and rows[2]["project"] is None
    signout, = upcoming_jobs(db, db.user(1), "2026-12-29", 3)
    assert signout["project_preview"] is None and signout["project_error"]
    assert db.one("PRAGMA integrity_check")["integrity_check"] == "ok"
    assert db.all("PRAGMA foreign_key_check") == []


def test_upgrade_does_not_treat_existing_password_as_a_temporary_password(tmp_path):
    path = tmp_path / "v2.db"
    old = sqlite3.connect(path)
    old.executescript(SCHEMA_V1 + PROJECTS_V2 + "PRAGMA user_version = 2;")
    with old:
        old.execute(
            "INSERT INTO users (username, password_hash, created_at, project_mode, project, content)"
            " VALUES ('worker', 'existing', 0, 'exact', '圖書館', '還書')"
        )
        old.execute("INSERT INTO sessions VALUES ('existing-session', 1, 2147483647)")
    old.close()
    db = Database(path)
    user = db.user(1)
    assert user["password_hash"] == "existing" and user["reset_expires_at"] is None
    assert (user["project_mode"], user["project"], user["content"]) == ("exact", "圖書館", "還書")
    assert db.one("SELECT user_id FROM sessions WHERE token_hash = 'existing-session'")["user_id"] == 1
    db.conn.close()


def test_bad_upgrade_cannot_leave_half_applied_columns(tmp_path):
    path = tmp_path / "bad.db"
    old = sqlite3.connect(path)
    old.executescript(SCHEMA_V1 + "ALTER TABLE shifts ADD COLUMN content TEXT; PRAGMA user_version = 1;")
    with pytest.raises(sqlite3.OperationalError, match="duplicate column"):
        Database(path)
    assert old.execute("PRAGMA user_version").fetchone()[0] == 1
    assert "project_mode" not in {c[1] for c in old.execute("PRAGMA table_info(users)")}
    assert "project" not in {c[1] for c in old.execute("PRAGMA table_info(shifts)")}
