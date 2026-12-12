import pytest

from app import routing
from bin.handlers import QUERY_STRINGS
from tests.app.recording_bot import feed
from tests.app.updates import callback_update, edited_message_update, message_update

COMMANDS = frozenset({"ping"})
PREFIXES = frozenset({"ping_menu"})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/ping", "ping"),
        ("/ping@stub_test_bot", "ping"),
        ("/ping@other_bot", "ping"),
        ("/ping some args", "ping"),
        ("/ping@stub_test_bot\nsecond line", "ping"),
        ("/", None),
        ("/@bot", None),
        ("ping", None),
        (" /ping", None),
        ("", None),
        (None, None),
    ],
)
def test_command_name(text, expected):
    assert routing.command_name(text) == expected


@pytest.mark.parametrize(
    ("data", "expected"),
    [("ping_menu", "ping_menu"), ("ping_menu:refresh", "ping_menu"), ("a:b:c", "a"), ("", ""), (None, "")],
)
def test_callback_key(data, expected):
    assert routing.callback_key(data) == expected


def test_migrated_command_goes_to_app():
    assert routing.is_migrated(message_update("/ping"), COMMANDS, PREFIXES)
    assert routing.is_migrated(message_update("/ping@stub_test_bot"), COMMANDS, PREFIXES)


def test_other_messages_stay_legacy():
    assert not routing.is_migrated(message_update("/coin_toss"), COMMANDS, PREFIXES)
    assert not routing.is_migrated(message_update("ping"), COMMANDS, PREFIXES)
    assert not routing.is_migrated(message_update(photo=True), COMMANDS, PREFIXES)


def test_photo_caption_command_is_routed_like_text():
    assert routing.is_migrated(message_update(caption="/ping", photo=True), COMMANDS, PREFIXES)


def test_replies_to_migrated_prompts_are_not_routed_by_command():
    # Reply-based input flows (ForceReply) stay with whichever side owns the prompt; for now all legacy.
    reply_to = {"message_id": 5, "date": 1765000000, "chat": {"id": 42, "type": "private"}, "text": "/ping"}
    assert not routing.is_migrated(message_update("answer", reply_to=reply_to), COMMANDS, PREFIXES)


def test_callbacks_route_by_prefix():
    assert routing.is_migrated(callback_update("ping_menu"), COMMANDS, PREFIXES)
    assert routing.is_migrated(callback_update("ping_menu:refresh"), COMMANDS, PREFIXES)
    assert not routing.is_migrated(callback_update("ping_menus"), COMMANDS, PREFIXES)
    assert not routing.is_migrated(callback_update("laftel_menu:search"), COMMANDS, PREFIXES)


def test_other_update_types_stay_legacy():
    assert not routing.is_migrated(edited_message_update(), COMMANDS, PREFIXES)


def test_currently_migrated_features():
    assert routing.MIGRATED_COMMANDS == {
        "ping",
        "myid",
        "start",
        "help",
        "pick",
        "coin_toss",
        "roulette",
        "shoot",
        "flush_bullet",
        "calc",
        "dday",
        "ask",
    }
    assert routing.MIGRATED_CALLBACK_PREFIXES == frozenset()
    assert routing.MIGRATED_CALLBACKS == QUERY_STRINGS.keys()
    for command in routing.MIGRATED_COMMANDS:
        assert routing.is_migrated(message_update(f"/{command}"))
        assert routing.is_migrated(message_update(f"/{command}@other_bot"))
    assert not routing.is_migrated(message_update("/clear_chat"))
    assert not routing.is_migrated(message_update("/ask_settings"))
    assert routing.is_migrated(message_update(caption="/ask 1", photo=True))
    for key in QUERY_STRINGS:
        assert routing.is_migrated(callback_update(key))
        assert not routing.is_migrated(callback_update(f"{key}:unknown"))
    for data in ("laftel_menu:portal", "ask_settings:menu", "spotify_track:abc123", "unknown_button"):
        assert not routing.is_migrated(callback_update(data))


@pytest.mark.asyncio
@pytest.mark.parametrize("command", sorted(routing.MIGRATED_COMMANDS))
async def test_command_routers_ignore_captions_and_other_bots(command):
    if command != "ask":  # /ask is the one command that also works as a photo caption
        assert await feed(message_update(caption=f"/{command} 1", photo=True)) == []
    assert await feed(message_update(caption=f"/{command}@other_bot 1", photo=True)) == []
    assert await feed(message_update(f"/{command}@other_bot 1")) == []
