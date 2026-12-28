import socket
import threading
import time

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


@pytest.fixture
def site(config):
    """The mock Portal + HumanSys on a real port, in its own thread."""
    state = State()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_mock(state), port=port, log_level="error"))
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    config.portal_base = f"http://127.0.0.1:{port}"
    config.humansys_base = f"http://127.0.0.1:{port}/HumanSys"
    yield state
    server.should_exit = True
    thread.join()


class FakePuncher:
    def __init__(self):
        self.calls, self.results = [], []

    async def run(self, action, creds, project, content, screenshot=None):
        self.calls.append(action)
        return self.results.pop(0) if self.results else Result("success", "ok", "完成")


@pytest.fixture
def puncher():
    return FakePuncher()
