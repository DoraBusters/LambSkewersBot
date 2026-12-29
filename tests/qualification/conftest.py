import socket

import pytest

from config import config
from modules import polling
from modules.ai import chat as ai_chat_module
from tests.qualification.client import MockClient
from tests.qualification.driver import AppDriver, LegacyBotDriver
from tests.qualification.stub_telegram import TOKEN, StubTelegramServer

_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


class FakeAIProvider:
    """Deterministic AI provider: echoes the question so outputs are comparable."""

    def __init__(self, model: str = "fake-model", search_enabled: bool = False):
        self.model = model
        self.search_enabled = search_enabled
        self.delay = 0.0
        self.sessions: dict = {}

    def ask(self, session_key, system_prompt, text, image=None):
        if self.delay:
            import time

            time.sleep(self.delay)
        self.sessions.setdefault(session_key, []).append(text)
        suffix = " (image)" if image else ""
        return f"**stub answer** to: {text}{suffix}"

    def clear_session(self, session_key):
        self.sessions.pop(session_key, None)

    def close(self):
        pass

    def reset_sessions(self):
        self.sessions.clear()

    def list_models(self):
        return ["fake-model"]

    def set_model(self, model_name):
        self.model = model_name

    def set_search(self, enabled):
        self.search_enabled = enabled

    def supports_search(self):
        return True

    def cleanup_expired(self, timeout):
        pass


@pytest.fixture(autouse=True)
def _block_external_network(monkeypatch):
    """Fail fast if anything tries to reach a real host; only loopback is allowed."""
    original_connect = socket.socket.connect
    original_getaddrinfo = socket.getaddrinfo

    def guarded_getaddrinfo(host, *args, **kwargs):
        if host not in _LOCAL_HOSTS:
            raise socket.gaierror(f"DNS lookup blocked in qualification tests: {host}")
        return original_getaddrinfo(host, *args, **kwargs)

    def guarded_connect(sock, address):
        host = address[0] if isinstance(address, tuple) else address
        if sock.family == socket.AF_UNIX or host in _LOCAL_HOSTS:
            return original_connect(sock, address)
        # Behave like an unreachable host so the bot's own error handling runs.
        raise ConnectionRefusedError(f"external network access blocked in qualification tests: {address}")

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)


@pytest.fixture(autouse=True)
def _isolated_runtime(monkeypatch, tmp_path):
    # Relative paths (data/bot.db, data/*.json migration sources) resolve inside tmp_path.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "BOT_TOKEN", TOKEN)
    monkeypatch.setattr(config, "ADMIN_USER_ID", 0)
    for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "KAKAO_TOKEN", "WEATHER_TOKEN", "RSSF_TOKEN", "RSSF_URL"):
        monkeypatch.setattr(config, key, "")
    monkeypatch.setattr(ai_chat_module, "GeminiProvider", FakeAIProvider)
    monkeypatch.setattr(ai_chat_module, "OpenAIProvider", FakeAIProvider)
    # Production polls every 3s; shorten so scenarios run quickly (latency only, not behavior).
    monkeypatch.setattr(polling, "BOT_POLLING_INTERVAL", 0.05)


@pytest.fixture
def stub_server():
    server = StubTelegramServer().start()
    yield server
    server.stop()


@pytest.fixture
def client(stub_server):
    return MockClient(stub_server)


@pytest.fixture
def legacy_bot(stub_server):
    driver = LegacyBotDriver(stub_server)
    yield driver
    driver.stop()


@pytest.fixture
def app_bot(stub_server):
    driver = AppDriver(stub_server)
    yield driver
    driver.stop()
