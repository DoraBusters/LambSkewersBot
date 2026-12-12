"""Golden send records: every scenario on the current (legacy) bot and on the aiogram app.

golden/legacy.json is recorded from the legacy bot (UPDATE_GOLDEN=1). The aiogram
app must produce the same canonical calls for the same scenarios, except where a
scenario is listed in INTENDED_DIFFERENCES.
"""

import os

import pytest

from config import config
from resources import strings
from tests.qualification import golden
from tests.qualification.fakes import RSSF_STUB_URL, FakeHttp, freeze_clock, seed_random
from tests.qualification.scenarios import ADMIN_USER_ID, SCENARIOS, make_context

pytestmark = pytest.mark.qualification

GOLDEN_NAME = "legacy"
UPDATE = os.getenv("UPDATE_GOLDEN") == "1"
_recorded: dict = {}


def _without_start_for_other_bot(expected):
    # /start@other_bot is the final input in this scenario.
    *earlier, start = expected
    assert start["method"] == "sendMessage"
    assert start["params"]["text"] == strings.start_msg
    return earlier


INTENDED_DIFFERENCES = {"unknown_and_plain_text": _without_start_for_other_bot}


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


def _run_scenario(name, driver, stub_server):
    driver.start()
    stub_server.wait_for_method("getUpdates")
    ctx = make_context(stub_server, driver.hub.ai_chat.allow_chat, lambda: driver.hub.ai_chat.provider)
    try:
        SCENARIOS[name](ctx)
    finally:
        if os.getenv("QUAL_DEBUG") == "1":
            for call in golden.canonical_calls(stub_server.sent_calls()):
                print(call)
    return golden.canonical_calls(stub_server.sent_calls())


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_legacy_matches_golden(name, deterministic_world, legacy_bot, stub_server):
    actual = _run_scenario(name, legacy_bot, stub_server)
    if UPDATE:
        _recorded[name] = actual
        return
    expected = golden.load(GOLDEN_NAME).get(name)
    assert expected is not None, f"no golden recording for {name}; run with UPDATE_GOLDEN=1"
    assert actual == expected


@pytest.mark.skipif(UPDATE, reason="recording golden from the legacy bot only")
@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_app_matches_golden(name, deterministic_world, app_bot, stub_server):
    actual = _run_scenario(name, app_bot, stub_server)
    expected = golden.load(GOLDEN_NAME).get(name)
    assert expected is not None, f"no golden recording for {name}"
    if name in INTENDED_DIFFERENCES:
        expected = INTENDED_DIFFERENCES[name](expected)
    assert actual == expected
