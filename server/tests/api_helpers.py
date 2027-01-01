"""Shared sessions for API tests. Never starts the real scheduler loop."""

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
