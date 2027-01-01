import json
from datetime import date
from unittest.mock import Mock

import pytest

from .api_helpers import admin, app, member

MONDAY = date(2026, 3, 2)
MORNING = {"weekday": 0, "start": "09:00", "end": "12:00"}
AFTERNOON = {"weekday": 0, "start": "12:00", "end": "17:00"}


@pytest.fixture(autouse=True)
def clock(app, monkeypatch):
    scheduler = app.state.scheduler
    monkeypatch.setattr(scheduler, "today", lambda: MONDAY)

    def at(time):
        stamp = scheduler.epoch(MONDAY, time)
        monkeypatch.setattr("app.api.now", lambda: stamp)
        monkeypatch.setattr("app.scheduler.now", lambda: stamp)
        monkeypatch.setattr("app.shifts.now", lambda: stamp)

    at("08:00")
    return at


def shifts(client):
    return client.get("/api/schedule").json()["shifts"]


def batch(client, *items):
    return client.post("/api/shifts/batch", json={"shifts": items})


def cache_projects(app, client, *names):
    uid = client.get("/api/me").json()["id"]
    app.state.db.update("users", uid, projects_json=json.dumps(names), projects_at=1)


def snapshot(app):
    db = app.state.db
    return db.all("SELECT * FROM shifts ORDER BY id"), db.all("SELECT * FROM jobs ORDER BY id")


def test_legacy_routes_preserve_overrides_and_allow_independent_inheritance(app, admin):
    name = "研" * 500
    cache_projects(app, admin, name)
    body = {**MORNING, "project": name, "content": "  網管  "}
    assert admin.post("/api/shifts", json=body).status_code == 200
    (row,) = shifts(admin)
    assert row["project"] == name and row["content"] == "網管"
    path = f"/api/shifts/{row['id']}"
    cache_projects(app, admin)  # A disappearing choice must not prevent an end-time correction.
    assert admin.put(path, json={**MORNING, "end": "13:00"}).status_code == 200
    assert shifts(admin) == [{**row, "end": "13:00"}]
    assert admin.put(path, json={"project": None}).status_code == 200
    assert shifts(admin) == [{**row, "end": "13:00", "project": None}]
    assert admin.delete(path).status_code == 200
    assert shifts(admin) == [] and admin.get("/api/jobs").json()["upcoming"] == []


def test_project_must_match_one_full_name_and_overrides_cannot_be_blank(app, admin):
    cache_projects(app, admin, "計畫 A", "計畫A", "實驗室管理")
    for field, value in (
        ("project", "計畫 A"), ("project", "實驗室"), ("project", "  "), ("project", "甲" * 501),
        ("content", "　"), ("content", "乙" * 201),
    ):
        assert batch(admin, AFTERNOON, {**MORNING, field: value}).status_code == 422
    assert shifts(admin) == []
    assert batch(admin, {**MORNING, "project": "實驗室管理", "content": "乙" * 200}).status_code == 200
    cache_projects(app, admin)
    assert batch(admin, {**AFTERNOON, "project": "實驗室管理"}).status_code == 422


def test_stale_shift_does_not_overwrite_another_tab_or_apply_the_rest_of_a_batch(app, admin):
    cache_projects(app, admin, "圖書館")
    assert batch(admin, MORNING, AFTERNOON).is_success
    first, second = shifts(admin)
    sid = second["id"]
    assert batch(admin, {"id": sid, "expected": second, "project": "圖書館", "content": "整理書架"}).is_success
    before = snapshot(app)
    stale = {"id": sid, "expected": second, "project": None, "content": None, "end": "18:00"}
    assert batch(admin, stale).status_code == 409
    assert batch(admin, {"id": first["id"], "expected": first, "start": "08:00"}, stale).status_code == 409
    assert admin.request("DELETE", f"/api/shifts/{sid}", json={"expected": second}).status_code == 409
    assert snapshot(app) == before
    assert batch(admin, {"id": sid, "expected": shifts(admin)[1], "end": "18:00"}).is_success
    assert shifts(admin)[1]["content"] == "整理書架"


def test_batch_can_swap_times_add_dates_and_edit_only_project(app, admin, monkeypatch):
    cache_projects(app, admin, "網路維運", "數學研究")
    scheduler = app.state.scheduler
    rebuild = Mock(wraps=scheduler.rebuild)
    monkeypatch.setattr(scheduler, "rebuild", rebuild)
    assert batch(admin, {**MORNING, "content": "巡檢"}, {**AFTERNOON, "project": "網路維運"}).status_code == 200
    early, late = shifts(admin)
    rebuild.assert_called_once_with(early["user_id"])
    rebuild.reset_mock()
    assert batch(
        admin,
        {"id": early["id"], **AFTERNOON},
        {"id": late["id"], **MORNING},
        {"date": "2026-03-03", "start": "09:00", "end": "12:00"},
        {"date": "2026-03-10", "start": "09:00", "end": "12:00"},
    ).status_code == 200
    rebuild.assert_called_once_with(early["user_id"])
    first, second, *singles = shifts(admin)
    assert first == {**late, **MORNING} and second == {**early, **AFTERNOON}
    assert [s["date"] for s in singles] == ["2026-03-03", "2026-03-10"]
    before = shifts(admin)
    assert batch(admin, *({"id": s["id"], "project": "數學研究"} for s in before)).status_code == 200
    assert shifts(admin) == [{**s, "project": "數學研究"} for s in before]
    assert batch(admin, {"id": second["id"], "content": None}).status_code == 200
    assert shifts(admin)[1] == {**second, "project": "數學研究", "content": None}


def test_foreign_or_missing_id_rejects_entire_batch(app, admin, member, monkeypatch):
    assert batch(admin, MORNING).status_code == batch(member, MORNING).status_code == 200
    (mine,) = shifts(member)
    (theirs,) = shifts(admin)
    before = snapshot(app)
    rebuild = Mock()
    monkeypatch.setattr(app.state.scheduler, "rebuild", rebuild)
    for bad_id in (theirs["id"], 9999):
        response = batch(
            member, AFTERNOON, {"id": mine["id"], "content": "更新"}, {"id": bad_id, "end": "11:00"}
        )
        assert response.status_code == 404
    assert member.put(f"/api/shifts/{theirs['id']}", json=MORNING).status_code == 404
    assert snapshot(app) == before
    rebuild.assert_not_called()


def test_bounds_duplicate_ids_and_final_schedule_validation(app, admin):
    assert batch(admin, MORNING).status_code == 200
    (row,) = shifts(admin)
    before = snapshot(app)
    edit = {"id": row["id"], "end": "13:00"}
    assert batch(admin).status_code == 422
    assert batch(admin, *([MORNING] * 101)).status_code == 422
    assert batch(admin, edit, edit).status_code == 422
    assert batch(admin, edit, {**AFTERNOON, "id": 2**63}).status_code == 422
    assert batch(admin, edit, {"date": "2026-03-01", "start": "08:00", "end": "12:00"}).status_code == 422
    assert batch(admin, edit, AFTERNOON).status_code == 409
    assert batch(admin, AFTERNOON, {**AFTERNOON, "start": "14:00"}).status_code == 409
    response = batch(admin, AFTERNOON, {"date": "2026-03-09", "start": "10:00", "end": "11:00"})
    assert response.status_code == 409
    assert "2026-03-09" in response.json()["detail"] and "每週一" in response.json()["detail"]
    assert snapshot(app) == before


def test_expired_single_shift_does_not_block_weekly_shift(app, admin):
    app.state.db.run(
        "INSERT INTO shifts (user_id, date, start, end) VALUES (?, '2026-02-23', '09:00', '12:00')",
        admin.get("/api/me").json()["id"],
    )
    assert admin.post("/api/shifts", json=MORNING).status_code == 200
    assert len(shifts(admin)) == 1


def test_rebuild_failure_rolls_back_shift_and_job_writes(app, admin, monkeypatch):
    assert batch(admin, MORNING).status_code == 200
    before = snapshot(app)
    rebuild = app.state.scheduler.rebuild

    def fail_after_rebuilding(user_id):
        rebuild(user_id)
        rows, jobs = snapshot(app)
        assert len(rows) == 2 and len(jobs) == 4
        raise RuntimeError("rebuild failed")

    monkeypatch.setattr(app.state.scheduler, "rebuild", fail_after_rebuilding)
    with pytest.raises(RuntimeError, match="rebuild failed"):
        batch(admin, {"id": shifts(admin)[0]["id"], "end": "11:00"}, AFTERNOON)
    assert snapshot(app) == before and not app.state.db.conn.in_transaction


def mark_signin(app, sid, status):
    db = app.state.db
    signin = db.one("SELECT id, due_at FROM jobs WHERE action = 'signin' AND shift_id = ?", sid)
    db.update(
        "jobs", signin["id"], status=status, attempts=1, project_mode="exact", project="計畫甲",
        content="巡檢", resolved_project="計畫甲" if status != "running" else None,
        finished_at=signin["due_at"] if status != "running" else None,
    )


@pytest.mark.parametrize("status", ["success", "already", "running"])
def test_active_shift_keeps_signout_and_can_adjust_end(app, admin, clock, status):
    assert batch(admin, MORNING, {**AFTERNOON, "weekday": 1}).status_code == 200
    active, other = shifts(admin)
    sid = active["id"]
    db = app.state.db
    mark_signin(app, sid, status)
    clock("10:00")
    before = snapshot(app)
    assert admin.delete(f"/api/shifts/{sid}").status_code == 409
    assert admin.put(f"/api/shifts/{sid}", json={**MORNING, "weekday": 2}).status_code == 409
    for change in ({"date": "2026-03-05"}, {"end": "09:30"}, {"end": "10:00"}):
        assert batch(admin, {"id": other["id"], "content": "更新"}, {"id": sid, **change}).status_code == 409
    assert snapshot(app) == before
    assert admin.put(f"/api/shifts/{sid}", json={**MORNING, "end": "13:30"}).status_code == 200
    signout = db.one("SELECT * FROM jobs WHERE action = 'signout' AND shift_id = ?", sid)
    assert signout["status"] == "pending"
    assert signout["due_at"] == app.state.scheduler.epoch(MONDAY, "13:30")
    mark_signin(app, sid, "success")
    db.update("jobs", signout["id"], status="running")
    assert admin.delete(f"/api/shifts/{sid}").status_code == 409
    db.update("jobs", signout["id"], status="success", finished_at=signout["due_at"], resolved_project="計畫甲")
    assert admin.delete(f"/api/shifts/{sid}").status_code == 200


def test_manual_signout_only_unlocks_the_matching_project(app, admin, clock):
    assert batch(admin, MORNING).status_code == 200
    (shift,) = shifts(admin)
    mark_signin(app, shift["id"], "success")
    clock("11:00")
    for project, expected in (("計畫乙", 409), ("計畫甲", 200)):
        app.state.db.run(
            "INSERT INTO jobs (user_id, date, action, status, due_at, finished_at, resolved_project)"
            " VALUES (?, ?, 'signout', 'success', ?, ?, ?)",
            shift["user_id"], MONDAY.isoformat(), app.state.scheduler.epoch(MONDAY, "10:00"),
            app.state.scheduler.epoch(MONDAY, "10:01"), project,
        )
        app.state.scheduler.rebuild(shift["user_id"])
        assert admin.delete(f"/api/shifts/{shift['id']}").status_code == expected


def test_replanning_cannot_discard_an_unrelated_active_signout(app, admin, clock, monkeypatch):
    assert batch(admin, MORNING).status_code == 200
    (shift,) = shifts(admin)
    mark_signin(app, shift["id"], "success")
    clock("10:00")
    before = snapshot(app)

    def lose_signout(user_id):
        app.state.db.run("DELETE FROM jobs WHERE user_id = ? AND action = 'signout'", user_id)

    monkeypatch.setattr(app.state.scheduler, "rebuild", lose_signout)
    assert batch(admin, AFTERNOON).status_code == 409
    assert snapshot(app) == before


def test_one_off_requires_future_start_and_cannot_reuse_completed_jobs(app, admin, clock):
    clock("09:02")
    today = {"date": MONDAY.isoformat(), "start": "09:00", "end": "12:00"}
    assert batch(admin, today).status_code == 422
    assert batch(admin, {**today, "start": "09:02"}).status_code == 422
    assert not shifts(admin)
    assert batch(admin, {**today, "start": "09:20"}).is_success
    sid = shifts(admin)[0]["id"]
    mark_signin(app, sid, "success")
    clock("12:20")
    db = app.state.db
    end = db.one("SELECT * FROM jobs WHERE shift_id = ? AND action = 'signout'", sid)
    db.update("jobs", end["id"], status="missed", finished_at=end["due_at"] + 960)
    assert batch(admin, {"id": sid, "end": "13:00"}).status_code == 409
    db.update("jobs", end["id"], status="success", finished_at=end["due_at"], resolved_project="計畫甲")
    assert batch(admin, {"id": sid, "start": "13:00", "end": "14:00"}).status_code == 409
    assert batch(admin, {**today, "start": "13:00", "end": "14:00"}).is_success
    assert [j["action"] for j in admin.get("/api/jobs").json()["upcoming"]] == ["signin", "signout"]


def test_stale_cancellation_cannot_reactivate_another_day(admin):
    path = "/api/days-off"
    assert admin.post(path, json={"start": "2026-03-03", "end": "2026-03-03"}).is_success
    original = admin.get("/api/schedule").json()["days_off"][0]
    cancel = f"{path}/{original['id']}"
    assert admin.request("DELETE", cancel, json={"expected": original}).is_success
    assert admin.post(path, json={"start": "2026-03-04", "end": "2026-03-04"}).is_success
    assert admin.request("DELETE", cancel, json={"expected": original}).status_code in (404, 409)
    assert admin.get("/api/schedule").json()["days_off"][0]["start"] == "2026-03-04"


def test_same_time_reassignment_retires_only_affected_reminders(app, admin):
    cache_projects(app, admin, "甲", "乙")
    assert batch(admin, MORNING, {**AFTERNOON, "project": "甲"}).is_success

    def reminders():
        app.state.db.run("UPDATE jobs SET reminded = 1")
        return [j["id"] for j in admin.get("/api/jobs").json()["upcoming"] if j["action"] == "signin"]

    first, second = reminders()
    assert admin.put("/api/settings", json={"project_mode": "exact", "project": "乙"}).is_success
    assert admin.post(f"/api/jobs/{first}/skip").status_code == 409
    third, same = reminders()
    assert same == second
    assert batch(admin, {"id": shifts(admin)[1]["id"], "project": "乙"}).is_success
    assert admin.post(f"/api/jobs/{second}/skip").status_code == 409
    assert admin.post(f"/api/jobs/{third}/skip").is_success


def test_skip_and_restore_recheck_the_pair_before_a_reminder_is_sent(app, admin):
    cache_projects(app, admin, "圖書館", "系辦")
    assert batch(admin, {**MORNING, "project": "圖書館"}).is_success
    sid = shifts(admin)[0]["id"]

    def upcoming():
        return admin.get("/api/jobs").json()["upcoming"]

    original = upcoming()
    base = f"/api/jobs/{original[0]['id']}"
    assert batch(admin, {"id": sid, "project": "系辦"}).is_success
    assert admin.post(base + "/skip", json={"expected": original}).status_code == 409
    latest = upcoming()
    assert all(j["status"] == "pending" for j in latest)
    assert admin.post(base + "/skip", json={"expected": latest}).is_success
    skipped = upcoming()
    assert batch(admin, {"id": sid, "end": "11:30"}).is_success
    assert admin.post(base + "/unskip", json={"expected": skipped}).status_code == 409
    updated = upcoming()
    assert all(j["status"] == "skipped" for j in updated)
    assert admin.post(base + "/unskip", json={"expected": updated}).is_success
    assert all(j["status"] == "pending" and j["project"] == "系辦" for j in upcoming())
