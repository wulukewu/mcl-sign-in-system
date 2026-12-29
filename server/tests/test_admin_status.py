import json
from datetime import timedelta

import pytest

from app.db import now

from .api_helpers import admin, app, member


def account(admin, uid):
    response = admin.get("/api/admin")
    assert response.status_code == 200
    return next(u for u in response.json()["users"] if u["id"] == uid)


def record(db, uid, action, status, code, at, *, due=None):
    db.run(
        "INSERT INTO jobs (user_id, date, action, status, code, message, due_at, finished_at)"
        " VALUES (?, '2026-01-01', ?, ?, ?, 'private-message', ?, ?)",
        uid, action, status, code, due or at, None if status in ("pending", "running") else at,
    )


def test_admin_summary_is_an_allowlist(app, admin, member):
    uid = member.get("/api/me").json()["id"]
    db = app.state.db
    db.update(
        "users", uid, project_mode="exact", project="private-rule", content="private-work",
        cred_mode="cookies", cred_blob=b"private-cookie", cred_error="private-login",
        discord_name="private-name", discord_id="private-id", notify_error="private-notify",
        projects_json='["private-project"]', projects_at=now(),
    )
    db.run(
        "INSERT INTO shifts (user_id, weekday, start, end, project, content)"
        " VALUES (?, 3, '06:43', '11:19', 'private-shift', 'private-task')", uid,
    )
    record(db, uid, "signin", "failed", "private-code", now())
    result = account(admin, uid)
    assert set(result) == {
        "id", "username", "is_admin", "disabled", "enabled", "created_at", "cred_mode",
        "cred_broken", "notify_broken", "last_success", "status",
    }
    assert result["cred_broken"] and result["notify_broken"]
    assert result["status"] == {
        "schedule": "scheduled", "pending": None, "running": False, "last_issue": "failed",
        "issues": ["login", "rule", "shift", "notify", "failed"],
    }
    assert "private-" not in json.dumps(result)
    assert account(admin, admin.get("/api/me").json()["id"])["status"]["issues"] == []


def test_setup_and_pause_are_not_failures(app, admin):
    uid = admin.get("/api/me").json()["id"]
    db = app.state.db
    new = account(admin, uid)["status"]
    assert new["pending"] == "setup" and new["schedule"] == "unscheduled" and not new["issues"]
    db.run("INSERT INTO shifts (user_id, weekday, start, end) VALUES (?, 0, '09:00', '17:00')", uid)
    assert account(admin, uid)["status"]["issues"] == ["missing_login"]
    db.update("users", uid, enabled=False)
    paused = account(admin, uid)["status"]
    assert paused["schedule"] == "paused" and not paused["issues"]


def test_disabled_members_are_not_in_the_help_queue(app, admin, member):
    uid = member.get("/api/me").json()["id"]
    record(app.state.db, uid, "signin", "missed", "late", now())
    app.state.db.update("users", uid, disabled=True, notify_error="private")
    status = account(admin, uid)["status"]
    assert status["schedule"] == "disabled" and not status["issues"] and not status["pending"]


def test_unknown_or_damaged_list_is_not_an_empty_list(app, admin):
    uid = admin.get("/api/me").json()["id"]
    db = app.state.db
    db.update("users", uid, cred_mode="password", project_mode="auto")
    for timestamp, payload in [(None, "[]"), (now(), "invalid"), (now(), "[null]")]:
        db.update("users", uid, projects_at=timestamp, projects_json=payload)
        status = account(admin, uid)["status"]
        assert status["pending"] == "unread" and not status["issues"]
    db.update("users", uid, projects_at=now(), projects_json="[]")
    assert account(admin, uid)["status"]["issues"] == ["rule"]


def test_rules_and_shift_overrides_use_current_settings(app, admin, monkeypatch):
    uid = admin.get("/api/me").json()["id"]
    db, scheduler = app.state.db, app.state.scheduler
    today = scheduler.today()
    current = scheduler.epoch(today, "12:00")
    monkeypatch.setattr("app.admin_status.now", lambda: current)
    db.update(
        "users", uid, cred_mode="password", projects_at=current, projects_json='["Team A","Team B"]',
        project_mode="keyword", project="Team",
    )
    db.run(
        "INSERT INTO shifts (user_id, date, start, end, project) VALUES (?, ?, '09:00', '12:00', 'old')",
        uid, today.isoformat(),
    )
    record(db, uid, "signin", "failed", "project_ambiguous", current)
    status = account(admin, uid)["status"]
    assert status["schedule"] == "unscheduled" and status["issues"] == ["rule", "failed"]
    db.update("users", uid, project_mode="first", project="")
    db.run("INSERT INTO shifts (user_id, weekday, start, end) VALUES (?, 2, '13:00', '15:00')", uid)
    fixed = account(admin, uid)["status"]
    assert not fixed["issues"] and fixed["last_issue"] == "failed"
    shift = db.run(
        "INSERT INTO shifts (user_id, date, start, end, project) VALUES (?, ?, '09:00', '12:00', 'Team')",
        uid, (today + timedelta(days=15)).isoformat(),
    ).lastrowid
    assert "shift" in account(admin, uid)["status"]["issues"]
    db.update("shifts", shift, project="TeamB")
    assert not account(admin, uid)["status"]["issues"]
    db.update("users", uid, projects_json='["Team A"]')
    assert "shift" in account(admin, uid)["status"]["issues"]
    db.update("shifts", shift, project=None)
    assert not account(admin, uid)["status"]["issues"]


@pytest.mark.parametrize("status,code,issue", [
    ("failed", "network", "failed"), ("failed", "unverified", "unverified"), ("missed", "late", "missed"),
])
def test_only_latest_completed_punch_counts(app, admin, status, code, issue):
    uid = admin.get("/api/me").json()["id"]
    db, at = app.state.db, now() - 60
    record(db, uid, "signout", status, code, at, due=at - 600)
    record(db, uid, "signin", "success", "ok", at - 1)
    record(db, uid, "check", "success", "ok", at + 1)
    record(db, uid, "inspect", "success", "ok", at + 2)
    record(db, uid, "check", "failed", "bad_credentials", at + 3)
    record(db, uid, "signin", "skipped", "", at + 4)
    record(db, uid, "signout", "pending", "", at + 5)
    record(db, uid, "inspect", "running", "", at + 6)
    row = account(admin, uid)
    assert row["last_success"] == at - 1
    assert row["status"]["issues"] == [issue] and row["status"]["running"]
    record(db, uid, "signin", "already", "already", at)
    record(db, uid, "inspect", "failed", "unverified", at + 7)
    row = account(admin, uid)
    assert row["last_success"] == at
    assert row["status"]["last_issue"] is None and not row["status"]["issues"]


@pytest.mark.parametrize("code", ["cookie_expired", "project_not_found"])
def test_only_fresh_evidence_clears_recent_setup_failures(app, admin, code):
    uid = admin.get("/api/me").json()["id"]
    db, at = app.state.db, now() - 60
    record(db, uid, "signout", "missed", "late", at - 8 * 86400)
    history = account(admin, uid)["status"]
    assert history["last_issue"] == "missed" and not history["issues"]
    record(db, uid, "signin", "failed", code, at)
    db.update("users", uid, cred_mode="cookies", project_mode="auto", projects_json='["A"]', projects_at=at - 1)
    assert account(admin, uid)["status"]["issues"] == ["failed"]
    db.update("users", uid, projects_at=at + 1)
    assert not account(admin, uid)["status"]["issues"]
