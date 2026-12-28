import pytest
from fastapi.testclient import TestClient

from app.main import create_app

PASSWORD = "correct horse"


@pytest.fixture
def app(config, puncher):
    return create_app(config, puncher, run_loop=False)


@pytest.fixture
def admin(app):
    with TestClient(app, headers={"content-type": "application/json"}) as client:
        code = app.state.db.one("SELECT code FROM invites")["code"]
        assert register(client, code, "boss").status_code == 200
        yield client


def register(client, code, name):
    return client.post("/api/register", json={"invite": code, "username": name, "password": PASSWORD})


@pytest.fixture
def member(app, admin):
    client = TestClient(app, headers={"content-type": "application/json"})
    code = admin.post("/api/admin/invites", json={"note": "x"}).json()["code"]
    assert register(client, code, "member").status_code == 200
    assert register(client, code, "again").status_code == 400  # single use
    return client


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
    from app.api import router

    return [("/api" + route.path, route.methods) for route in router.routes]


def test_members_cannot_use_admin_or_see_others(app, admin, member):
    assert member.get("/api/admin").status_code == 403
    admin.post("/api/shifts", json={"weekday": 0, "start": "09:00", "end": "17:00"})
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


def test_missing_key_refuses_to_start(config):
    config.secret_key = ""
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(config)
