import json

import pytest
from fastapi.testclient import TestClient

from app.bot import today_summary
from app.main import create_app
from app.punch import Result

from .api_helpers import admin, app, member, register


def test_everything_needs_a_session(app, admin):
    stranger = TestClient(app, headers={"content-type": "application/json"})
    open_paths = {"/api/login", "/api/register", "/api/logout", "/api/health"}
    checked = 0
    for path, methods in api_routes(app):
        if path in open_paths:
            continue
        for method in methods:
            url = path.replace("{shift_id}", "1").replace("{row_id}", "1").replace("{job_id}", "1")
            url = url.replace("{user_id}", "1").replace("{code}", "x")
            assert stranger.request(method, url, content="{}").status_code == 401, (method, path)
            checked += 1
    assert checked > 25


def api_routes(app):
    # Includes child routers even when FastAPI defers expanding their routes.
    return [(path, [verb.upper() for verb in methods]) for path, methods in app.openapi()["paths"].items()]


def test_members_cannot_use_admin_or_see_others(app, admin, member):
    assert member.get("/api/admin").status_code == 403
    weekday = (app.state.scheduler.today().weekday() + 1) % 7
    admin.post("/api/shifts", json={"weekday": weekday, "start": "09:00", "end": "17:00"})
    shift = admin.get("/api/schedule").json()["shifts"][0]["id"]
    job = admin.get("/api/jobs").json()["upcoming"][0]["id"]
    assert member.get("/api/schedule").json()["shifts"] == []
    assert member.delete(f"/api/shifts/{shift}").status_code == 404
    assert member.get(f"/api/jobs/{job}").status_code == 404
    assert member.get(f"/api/jobs/{job}/screenshot").status_code == 404
    assert member.post(f"/api/jobs/{job}/skip").status_code == 409


def test_secrets_are_encrypted_and_never_returned(app, admin, config):
    secret = "portal-secret-123"
    body = {"mode": "password", "account": "110201000", "password": secret, "otp": "JBSWY3DPEHPK3PXP"}
    hook = "https://discord.com/api/webhooks/1/hook-secret"
    assert admin.put("/api/credentials", json=body).status_code == 200
    assert admin.put("/api/webhook", json={"url": hook}).status_code == 200
    for path in ("/api/me", "/api/admin", "/api/jobs", "/api/schedule"):
        assert secret not in admin.get(path).text and "hook-secret" not in admin.get(path).text
    raw = b"".join(p.read_bytes() for p in config.data_dir.glob("app.db*"))
    assert secret.encode() not in raw and b"hook-secret" not in raw and b"JBSWY3" not in raw
    assert app.state.vault.open(app.state.db.user(1)["cred_blob"])["password"] == secret


def test_validation_does_not_echo_input(admin):
    response = admin.put("/api/password", json={"current": "x", "new": "short"})
    assert response.status_code == 422 and "short" not in response.text
    assert "webhook" in admin.put("/api/webhook", json={"url": "http://10.0.0.1/"}).json()["detail"]


def test_shift_rules(admin):
    def add(**shift):
        return admin.post("/api/shifts", json=shift).status_code

    assert add(weekday=0, start="09:00", end="12:00") == 200
    assert add(weekday=0, start="12:00", end="13:00") == 200
    assert add(weekday=0, start="11:00", end="14:00") == 409
    assert add(weekday=1, start="14:00", end="13:00") == 422
    assert add(start="09:00", end="13:00") == 422
    assert add(date="2020-01-01", start="09:00", end="13:00") == 422


def test_login_throttle_and_csrf(app, admin):
    client = TestClient(app, headers={"content-type": "application/json"})
    form = client.post("/api/login", content="a=b", headers={"content-type": "text/plain"})
    assert form.status_code == 415
    body = {"username": "boss", "password": "wrong"}
    codes = [client.post("/api/login", json=body).status_code for _ in range(9)]
    assert codes == [401] * 8 + [429]


def test_disable_and_reset(app, admin, member):
    member_id = member.get("/api/me").json()["id"]
    password = admin.post(f"/api/admin/users/{member_id}/reset-password").json()["password"]
    assert member.get("/api/me").status_code == 401
    assert member.post("/api/login", json={"username": "MEMBER", "password": password}).status_code == 200
    admin.put(f"/api/admin/users/{member_id}/disabled", json={"disabled": True})
    assert member.get("/api/me").status_code == 401
    admin.put(f"/api/admin/users/{member_id}/disabled", json={"disabled": False})
    assert member.get("/api/me").status_code == 401  # re-enabling cannot resurrect an old session
    assert admin.delete("/api/admin/users/1").status_code == 409
    assert admin.delete(f"/api/admin/users/{member_id}").status_code == 200


def test_manual_punch(app, admin, puncher):
    assert admin.post("/api/punch", json={"action": "signin"}).status_code == 409
    admin.put("/api/credentials", json={"mode": "cookies", "cookies": "a=1"})
    job = admin.post("/api/punch", json={"action": "signin"}).json()["id"]
    for _ in range(100):
        if admin.get(f"/api/jobs/{job}").json()["status"] != "running":
            break
    assert admin.get(f"/api/jobs/{job}").json()["status"] == "success"
    assert puncher.calls == ["signin"]


def test_panel_uses_last_observed_state_not_last_scheduled_job(app, admin, member):
    db = app.state.db
    me = admin.get("/api/me").json()
    assert me["worked_seconds"] == me["worked_hours"] == 0
    assert me["server_time"] > me["last_tick"] == 0
    assert admin.get("/api/jobs").json()["attendance"] is None

    def record(action, status, code, at):
        db.run(
            "INSERT INTO jobs (user_id, date, action, status, code, due_at, finished_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            me["id"], me["today"], action, status, code, me["server_time"], me["server_time"] + at,
        )

    record("signin", "already", "already", 1)
    record("signout", "failed", "network", 2)
    record("check", "success", "ok", 3)
    record("signout", "skipped", "", 4)
    jobs = admin.get("/api/jobs").json()
    assert jobs["attendance"]["action"] == "signin"
    assert jobs["last_punch"]["code"] == "network"
    record("signout", "failed", "unverified", 5)
    record("check", "failed", "internal", 6)
    record("signin", "success", "ok", 0)
    assert admin.get("/api/jobs").json()["attendance"]["code"] == "unverified"
    record("signout", "failed", "not_signed_in", 7)
    assert admin.get("/api/jobs").json()["attendance"]["code"] == "not_signed_in"
    assert member.get("/api/jobs").json()["attendance"] is None
    assert member.get("/api/jobs").json()["last_punch"] is None


def test_admin_sees_notification_issue_without_details(app, admin, member):
    uid = member.get("/api/me").json()["id"]
    app.state.db.update("users", uid, notify_error="private error")
    overview = admin.get("/api/admin")
    assert "private error" not in overview.text
    assert {u["id"] for u in overview.json()["users"] if u["notify_broken"]} == {uid}


def test_project_settings_are_independent_and_validate_rules(admin):
    me = admin.get("/api/me").json()
    assert me["project_mode"] == "auto" and me["project_preview"] is None and me["project_error"] is None
    legacy = {"project": " 數學系 ", "content": " 網管 ", "monthly_cap": 42, "lead_minutes": 5, "notify_success": True}
    assert admin.put("/api/settings", json={**legacy, "project_mode": "keyword"}).status_code == 200
    assert admin.get("/api/me").json()["project_mode"] == "keyword"
    assert admin.put("/api/settings", json={"project_mode": "first"}).status_code == 200
    assert admin.put("/api/settings", json=legacy).status_code == 409
    assert admin.put("/api/settings", json={"notify_success": False, "lead_minutes": 0}).status_code == 200
    me = admin.get("/api/me").json()
    assert (me["project"], me["project_mode"], me["content"], me["monthly_cap"]) == ("", "first", "網管", 42)
    assert not me["notify_success"] and not me["lead_minutes"]
    for invalid in (
        {"project_mode": "anything"}, {"project_mode": "keyword", "project": " "},
        {"project_mode": "exact"}, {"content": " "}, {"notify_success": None},
        {"lead_minutes": -1}, {"projects": ["加進清單"]}, {"project": "x" * 501},
    ):
        assert admin.put("/api/settings", json=invalid).status_code == 422
    assert admin.put("/api/settings", json={"monthly_cap": None}).status_code == 200
    assert admin.get("/api/me").json()["monthly_cap"] is None


def test_screenshot_must_match_job_even_if_old_files_remain(app, admin, config, puncher):
    weekday = (app.state.scheduler.today().weekday() + 1) % 7
    admin.post("/api/shifts", json={"weekday": weekday, "start": "09:00", "end": "12:00"})
    row = admin.get("/api/jobs").json()["upcoming"][0]
    path = config.shots_dir / f"{row['id']}.png"
    path.write_bytes(b"orphan")
    assert admin.get(f"/api/jobs/{row['id']}/screenshot").status_code == 404
    # A failed capture after restoring an older backup must not adopt an orphan file.
    admin.put("/api/credentials", json={"mode": "cookies", "cookies": "a=1"})
    next_id = app.state.db.one("SELECT seq FROM sqlite_sequence WHERE name = 'jobs'")["seq"] + 1
    (config.shots_dir / f"{next_id}.png").write_bytes(b"private")
    puncher.results = [Result("failed", "timeout")]
    job = run_punch(admin, app, "check")
    assert job["id"] == next_id and not job["screenshot"]
    assert admin.get(f"/api/jobs/{next_id}/screenshot").status_code == 404


def run_punch(client, app, action, **options):
    response = client.post("/api/punch", json={"action": action, **options})
    assert response.status_code == 200, response.text
    client.portal.call(app.state.scheduler.drain)
    return client.get(f"/api/jobs/{response.json()['id']}").json()


def test_failed_match_still_populates_private_list_until_credentials_change(app, admin, member, puncher):
    names = ["甲計畫", "乙計畫", "乙 計畫"]
    puncher.results = [Result("failed", "project_ambiguous", "請選擇", projects=names, projects_loaded=True)]
    admin.put("/api/credentials", json={"mode": "cookies", "cookies": "a=1"})
    check = run_punch(admin, app, "check")
    assert check["code"] == "project_ambiguous"
    me = admin.get("/api/me").json()
    assert me["projects"] == names and me["projects_at"] and me["project_error"] and not me["cred_error"]
    assert not member.get("/api/me").json()["projects"]
    assert member.get(f"/api/jobs/{check['id']}").status_code == 404
    assert "甲計畫" not in admin.get("/api/admin").text
    for name in ("乙計畫", "丙計畫"):
        assert admin.put("/api/settings", json={"project_mode": "exact", "project": name}).status_code == 409
    assert admin.put("/api/settings", json={"project_mode": "exact", "project": "甲 計畫"}).status_code == 200
    me = admin.get("/api/me").json()
    assert me["project_preview"] == names[0] and not me["project_error"]
    admin.put("/api/credentials", json={"mode": "cookies", "cookies": "b=2"})
    me = admin.get("/api/me").json()
    assert me["projects"] == [] and me["projects_at"] is None and me["project_preview"] is None
    puncher.results = [Result("failed", "project_not_found", projects=[], projects_loaded=True)]
    run_punch(admin, app, "check")
    me = admin.get("/api/me").json()
    assert me["projects"] == [] and me["projects_at"] and me["project_error"]
    admin.delete("/api/credentials")
    assert admin.get("/api/me").json()["projects_at"] is None


def test_upcoming_previews_inherit_settings_but_signin_wins(app, admin):
    db = app.state.db
    db.update("users", 1, projects_json=json.dumps(["A", "B"]), projects_at=1)
    assert admin.put("/api/settings", json={"project_mode": "first"}).status_code == 200
    # Tomorrow is always in the planning window and has no completed punches.
    weekday = (app.state.scheduler.today().weekday() + 1) % 7
    assert admin.post("/api/shifts", json={"weekday": weekday, "start": "09:00", "end": "17:00"}).status_code == 200
    def upcoming():
        return admin.get("/api/jobs").json()["upcoming"]
    assert [j["project_preview"] for j in upcoming()] == ["A", "A"]
    assert admin.put("/api/settings", json={"project_mode": "exact", "project": "B"}).status_code == 200
    assert [j["project_preview"] for j in upcoming()] == ["B", "B"]
    db.update("jobs", upcoming()[0]["id"], status="success", resolved_project="B", content="原工作")
    assert admin.put("/api/settings", json={"project_mode": "first", "content": "新工作"}).status_code == 200
    signout, = upcoming()
    assert (signout["project_preview"], signout["project_mode"], signout["content"]) == ("B", "exact", "原工作")


def test_project_switch_and_read_only_inspect_end_to_end(config, site):
    """Real API, database and Chromium; only the school websites are simulated."""
    config.default_project = ""
    panel = create_app(config, run_loop=False)
    a, b = site.projects
    with TestClient(panel, headers={"content-type": "application/json"}) as client:
        code = panel.state.db.one("SELECT code FROM invites")["code"]
        assert register(client, code, "boss").status_code == 200
        client.put("/api/credentials", json={"mode": "cookies", "cookies": "remember=1"})
        assert run_punch(client, panel, "check")["code"] == "project_ambiguous"
        assert client.get("/api/me").json()["projects"] == [a, b]
        client.put("/api/settings", json={"project_mode": "first", "content": "原工作"})
        assert run_punch(client, panel, "signin", content="這一次")["resolved_project"] == a
        site.projects.reverse()
        assert client.put("/api/settings", json={"project_mode": "exact", "project": b}).status_code == 200
        inspect = run_punch(client, panel, "inspect", project=a)
        assert (inspect["status"], inspect["resolved_project"], inspect["observed_state"]) == ("success", a, "in")
        assert client.get("/api/me").json()["projects"] == [b, a]
        jobs = client.get("/api/jobs").json()
        assert jobs["attendance"]["resolved_project"] == a and jobs["last_punch"]["action"] == "signin"
        assert client.get("/api/me").json()["open_projects"] == [a]
        assert site.submissions == [("signin", a, "這一次")]
        assert run_punch(client, panel, "signout")["status"] == "success"
        assert [(r[0], r[1]) for r in site.submissions] == [("signin", a), ("signout", a)]
        me = client.get("/api/me").json()
        assert not me["open_projects"] and me["project_preview"] == b and me["content"] == "原工作"
        assert me["worked_by_project"][a] == me["worked_seconds"] > 0
        panel.state.db.update("users", me["id"], discord_id="123")
        text = today_summary(panel.state.scheduler, 123)
        assert len(text.splitlines()) == 2 and a in text and b not in text


def test_scheduled_signout_stays_on_original_project_after_midshift_edit(config, site, monkeypatch):
    panel = create_app(config, run_loop=False)
    scheduler = panel.state.scheduler
    today = scheduler.today()
    timestamp = scheduler.epoch(today, "08:00")
    monkeypatch.setattr("app.scheduler.now", lambda: timestamp)
    monkeypatch.setattr("app.api.now", lambda: timestamp)
    other, fixed = site.projects
    with TestClient(panel, headers={"content-type": "application/json"}) as client:
        code = panel.state.db.one("SELECT code FROM invites")["code"]
        assert register(client, code, "member").status_code == 200
        client.put("/api/credentials", json={"mode": "cookies", "cookies": "remember=1"})
        client.put("/api/settings", json={"project_mode": "first"})
        assert run_punch(client, panel, "check")["status"] == "success"
        shift = {"weekday": today.weekday(), "start": "09:00", "end": "17:00", "project": fixed, "content": "值班"}
        assert client.post("/api/shifts", json=shift).is_success
        shift_id = client.get("/api/schedule").json()["shifts"][0]["id"]
        timestamp = scheduler.epoch(today, "09:00")
        client.portal.call(scheduler.tick)
        client.portal.call(scheduler.drain)
        assert site.submissions == [("signin", fixed, "值班")]
        assert client.delete(f"/api/shifts/{shift_id}").status_code == 409
        changed = {**shift, "project": other, "content": "改班後", "end": "14:00"}
        assert client.put(f"/api/shifts/{shift_id}", json=changed).is_success
        assert client.put("/api/settings", json={"project_mode": "exact", "project": other}).is_success
        signout, = client.get("/api/jobs").json()["upcoming"]
        assert signout["project_preview"] == fixed and signout["content"] == "值班"
        site.projects.reverse()
        timestamp = scheduler.epoch(today, "14:00")
        client.portal.call(scheduler.tick)
        client.portal.call(scheduler.drain)
        assert site.submissions == [("signin", fixed, "值班"), ("signout", fixed, "")]
        me = client.get("/api/me").json()
        assert me["worked_by_project"] == {fixed: 5 * 3600}
        assert me["project_preview"] == other and me["open_projects"] == []


def test_missing_key_refuses_to_start(config):
    config.secret_key = ""
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(config)
