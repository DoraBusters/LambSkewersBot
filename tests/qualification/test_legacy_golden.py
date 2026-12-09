"""Golden send records of the current (pyTelegramBotAPI) bot.

Run with UPDATE_GOLDEN=1 to (re)record golden/legacy.json from the current code.
Without it, the current code is compared with the recording; the aiogram
implementation will later be compared with the same file.
"""

import os

import pytest

from config import config
from tests.qualification import golden
from tests.qualification.fakes import RSSF_STUB_URL, FakeHttp, freeze_clock, seed_random
from tests.qualification.scenarios import ADMIN_USER_ID, SCENARIOS, make_context

pytestmark = pytest.mark.qualification

GOLDEN_NAME = "legacy"
UPDATE = os.getenv("UPDATE_GOLDEN") == "1"
_recorded: dict = {}


@pytest.fixture
def deterministic_world(monkeypatch):
    freeze_clock(monkeypatch)
    seed_random(monkeypatch)
    monkeypatch.setattr(config, "ADMIN_USER_ID", ADMIN_USER_ID)
    monkeypatch.setattr(config, "SPOTIFY_CLIENT_ID", "stub-client")
    monkeypatch.setattr(config, "SPOTIFY_CLIENT_SECRET", "stub-secret")
    monkeypatch.setattr(config, "RSSF_URL", RSSF_STUB_URL)
    monkeypatch.setattr(config, "RSSF_TOKEN", "stub-rssf-token")
    return FakeHttp().install(monkeypatch)


@pytest.fixture(scope="module", autouse=True)
def _write_golden_on_update():
    yield
    if UPDATE and _recorded:
        data = golden.load(GOLDEN_NAME)
        data.update(_recorded)
        golden.save(GOLDEN_NAME, data)


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_scenario_matches_golden(name, deterministic_world, legacy_bot, stub_server):
    legacy_bot.start()
    stub_server.wait_for_method("getUpdates")
    ctx = make_context(stub_server, legacy_bot.hub.ai_chat.allow_chat, lambda: legacy_bot.hub.ai_chat.provider)

    try:
        SCENARIOS[name](ctx)
    finally:
        if os.getenv("QUAL_DEBUG") == "1":
            for call in golden.canonical_calls(stub_server.sent_calls()):
                print(call)

    actual = golden.canonical_calls(stub_server.sent_calls())
    if UPDATE:
        _recorded[name] = actual
        return
    expected = golden.load(GOLDEN_NAME).get(name)
    assert expected is not None, f"no golden recording for {name}; run with UPDATE_GOLDEN=1"
    assert actual == expected
