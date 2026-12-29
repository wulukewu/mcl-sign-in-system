import socket
import threading
import time
from contextlib import contextmanager
from dataclasses import replace

import pytest
import uvicorn
from cryptography.fernet import Fernet

from app.config import Config
from app.punch import Result

from .mock_site import State, create_mock


@pytest.fixture
def config(tmp_path):
    return Config(
        secret_key=Fernet.generate_key().decode(),
        data_dir=tmp_path,
        public_url="http://localhost:8080",
        browser_proxy="",
        discord_bot_token="",
        step_timeout=3,
        retry_seconds=0,
    )


@contextmanager
def _serve(app):
    """Serve on loopback and keep the port reserved through server startup."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        try:
            while not server.started:
                assert thread.is_alive(), "Test server failed to start"
                time.sleep(0.02)
            yield url
        finally:
            server.should_exit = True
            thread.join()


@pytest.fixture
def site(config):
    """The mock Portal + HumanSys on a real port, in its own thread."""
    state = State()
    with _serve(create_mock(state)) as url:
        config.portal_base = url
        config.humansys_base = f"{url}/HumanSys"
        yield state


@pytest.fixture
def panel(config, site):
    from app.main import create_app

    app = create_app(config, run_loop=False)
    with _serve(app) as url:
        yield url, app.state.db.one("SELECT code FROM invites")["code"]


class FakePuncher:
    def __init__(self):
        self.calls, self.requests, self.results = [], [], []

    async def run(self, action, creds, project, content, screenshot=None, *, project_mode="keyword"):
        self.calls.append(action)
        self.requests.append(dict(action=action, project_mode=project_mode, project=project, content=content))
        result = self.results.pop(0) if self.results else Result("success", "ok", "完成")
        if not result.resolved_project and (result.status in ("success", "already") or result.code == "not_signed_in"):
            result = replace(result, resolved_project=project or "測試計畫")
        return result


@pytest.fixture
def puncher():
    return FakePuncher()
