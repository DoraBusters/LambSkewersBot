"""User-facing scenarios covering every input path of the bot.

Each scenario drives the bot through a ScenarioContext and returns nothing; the
recorded API calls are the result. Scenarios must not depend on the bot
implementation so the same list runs against pyTelegramBotAPI and aiogram.
"""

from collections.abc import Callable
from dataclasses import dataclass

from resources import strings
from tests.qualification.client import FakeChat, FakeUser, MockClient
from tests.qualification.fakes import SPOTIFY_TRACK_ID
from tests.qualification.stub_telegram import StubTelegramServer

ADMIN_USER_ID = 777
GROUP_CHAT_ID = -100500


@dataclass
class ScenarioContext:
    server: StubTelegramServer
    user: MockClient
    admin: MockClient
    group: MockClient
    allow_chat: Callable[[int], None]
    ai_provider: Callable[[], object]

    def settle(self):
        self.server.wait_idle()

    def last_sent(self, method: str | None = None):
        calls = [call for call in self.server.sent_calls() if call.result is not None]
        if method:
            calls = [call for call in calls if call.method == method]
        return calls[-1]

    def press(self, client: MockClient, data_prefix: str):
        """Press the most recently shown button whose callback_data starts with data_prefix."""
        for call in reversed(self.server.sent_calls()):
            markup = call.params.get("reply_markup")
            if not isinstance(markup, dict):
                continue
            for row in markup.get("inline_keyboard", []):
                for button in row:
                    data = button.get("callback_data", "")
                    if data.startswith(data_prefix):
                        message_id = int(call.params.get("message_id") or call.result["message_id"])
                        origin = client.bot_message(call.params.get("text", ""), message_id=message_id)
                        client.press_button(data, origin)
                        self.settle()
                        return data
        raise AssertionError(f"no button with callback_data starting with {data_prefix!r} was shown")


def make_context(server, allow_chat, ai_provider) -> ScenarioContext:
    user = MockClient(server, FakeUser(id=4242), FakeChat(id=4242))
    admin = MockClient(server, FakeUser(id=ADMIN_USER_ID, first_name="Admin"), FakeChat(id=ADMIN_USER_ID))
    group = MockClient(server, FakeUser(id=4242), FakeChat(id=GROUP_CHAT_ID, type="supergroup", title="테스트방"))
    return ScenarioContext(server, user, admin, group, allow_chat, ai_provider)


SCENARIOS: dict[str, Callable[[ScenarioContext], None]] = {}


def scenario(func):
    SCENARIOS[func.__name__] = func
    return func


def _texts(ctx: ScenarioContext, client: MockClient, *texts: str):
    for text in texts:
        client.send_text(text)
        ctx.settle()


# --- basic commands ---


@scenario
def basic_commands(ctx):
    _texts(ctx, ctx.user, "/start", "/help", "/ping", "/myid", "/ping@stub_test_bot")


@scenario
def random_commands(ctx):
    _texts(ctx, ctx.user, "/pick 짜장 짬뽕 볶음밥", "/pick", "/coin_toss")


@scenario
def roulette_game(ctx):
    _texts(ctx, ctx.group, "/shoot", "/roulette 3 1", "/shoot", "/shoot", "/shoot", "/roulette 1 2", "/roulette")
    _texts(ctx, ctx.group, "/roulette 2 1", "/flush_bullet", "/shoot")


@scenario
def calculator(ctx):
    _texts(ctx, ctx.user, "/calc 1 + 2 * 3", "/calc 1/0", "/calc 1 +", "/calc")


@scenario
def dday(ctx):
    _texts(ctx, ctx.user, "/dday 2026 12 25", "/dday 2026 12 7", "/dday 2026 1 1", "/dday 2026 13 1", "/dday")


@scenario
def unknown_and_plain_text(ctx):
    _texts(ctx, ctx.user, "/unknown_command", "그냥 하는 말", "/start@other_bot")


# --- web / external API ---


@scenario
def web_search(ctx):
    _texts(ctx, ctx.user, "/search 성심당", "/namu 성심당", "/namu 없는문서")


@scenario
def location_weather(ctx):
    ctx.user.send_location(36.3276, 127.4273)
    ctx.settle()


@scenario
def ordinary_message_keywords(ctx):
    _texts(
        ctx, ctx.user, "오늘 한강 수온 어때", "마법의 소라고둥님 점심 뭐 먹죠", "출근 시간 언제야", "퇴근 시간 언제야"
    )


@scenario
def bfrss(ctx):
    _texts(ctx, ctx.user, "/bfrss", "/bfrss -lob 261207", "/bfrss -nope", "/bfrss -hn 12")


@scenario
def codex(ctx):
    _texts(ctx, ctx.user, "/codex")


# --- help buttons (main keyboard) ---


@scenario
def help_buttons(ctx):
    for data in (
        "get_nearby_temp",
        "random_picker",
        "russian_roulette",
        "coin_toss",
        "geolocation",
        "dday",
        "calc",
        "ask",
        "search",
        "namu",
        "bfrss",
        "commute",
        "codex",
        "unknown_button",
    ):
        ctx.user.press_button(data, ctx.user.bot_message(strings.start_msg))
        ctx.settle()


# --- commute ---


@scenario
def commute_schedule(ctx):
    _texts(
        ctx,
        ctx.user,
        "/commute",
        "/commute 등록 월화수목금 09:00 18:00",
        "/commute",
        "출근 시간",
        "퇴근 시간",
        "/commute 등록 월 10:00 19:00",
        "/commute 등록 일 25:00 18:00",
        "/commute 삭제 금",
        "/commute 전체삭제",
        "/commute 아무거나",
    )


# --- laftel ---


@scenario
def laftel_menus(ctx):
    _texts(ctx, ctx.user, "/laftel")
    ctx.press(ctx.user, "laftel_menu:schedule")
    ctx.press(ctx.user, "laftel_schedule:mon")
    ctx.press(ctx.user, "laftel_schedule:fri")
    ctx.press(ctx.user, "laftel_schedule:sun")
    _texts(ctx, ctx.user, "/laftel")
    ctx.press(ctx.user, "laftel_menu:ranking")
    ctx.press(ctx.user, "laftel_ranking:quarter")
    # Portal button reached directly (e.g. from the main keyboard).
    ctx.user.press_button("laftel_menu:portal", ctx.user.bot_message(strings.start_msg))
    ctx.settle()


@scenario
def laftel_search(ctx):
    _texts(ctx, ctx.user, "/laftel")
    ctx.press(ctx.user, "laftel_menu:search")
    prompt = ctx.user.from_sent(ctx.last_sent("sendMessage"))
    ctx.user.send_text("테스트", reply_to=prompt)
    ctx.settle()
    # Reply to the prompt text from another message (no pending search state).
    ctx.user.send_text("다시", reply_to=ctx.user.bot_message(strings.laftel_search_input_msg))
    ctx.settle()


# --- spotify ---


@scenario
def spotify(ctx):
    _texts(ctx, ctx.user, "/spotify", "/spotify stub song")
    ctx.press(ctx.user, f"spotify_track:{SPOTIFY_TRACK_ID}")
    ctx.user.press_button("spotify_track:invalid", ctx.user.bot_message("menu"))
    ctx.settle()


# --- AI ---


@scenario
def ask_not_allowed(ctx):
    _texts(ctx, ctx.group, "/ask 안녕", "/clear_chat")


@scenario
def ask_allowed(ctx):
    ctx.allow_chat(GROUP_CHAT_ID)
    _texts(ctx, ctx.group, "/ask", "/ask 안녕하세요", "/ask@stub_test_bot 두 번째 질문")
    ctx.group.send_text("/ask 이 글 요약해줘", reply_to=ctx.group.bot_message("요약할 원문입니다."))
    ctx.settle()
    ctx.group.send_photo("photo-1", b"\x89PNG-stub", caption="/ask 이 사진 뭐야")
    ctx.settle()
    photo = ctx.group.photo_message("photo-2")
    ctx.server.add_file("photo-2", b"\x89PNG-stub-2")
    ctx.group.send_text("/ask 이건?", reply_to=photo)
    ctx.settle()
    ctx.group.send_photo("photo-missing", b"", caption="/ask 다운로드 실패")
    ctx.server.files.pop("photo-missing", None)
    ctx.settle()
    _texts(ctx, ctx.group, "/clear_chat")


# --- admin ---


@scenario
def admin_requires_admin(ctx):
    _texts(ctx, ctx.user, "/allow_chat", "/deny_chat", "/ask_settings")


@scenario
def admin_allow_and_deny(ctx):
    _texts(ctx, ctx.admin, f"/allow_chat {GROUP_CHAT_ID}")
    ctx.press(ctx.admin, "allow_confirm:")
    _texts(ctx, ctx.admin, f"/deny_chat {GROUP_CHAT_ID}")
    ctx.press(ctx.admin, "deny_cancel:")
    _texts(ctx, ctx.admin, f"/deny_chat {GROUP_CHAT_ID}")
    ctx.press(ctx.admin, "deny_confirm:")
    _texts(ctx, ctx.admin, "/allow_chat abc")
    # Same command inside the group itself (chat id taken from the message).
    admin_in_group = MockClient(ctx.server, ctx.admin.user, ctx.group.chat)
    _texts(ctx, admin_in_group, "/allow_chat")
    ctx.press(admin_in_group, "allow_cancel:")
    # Non-admin pressing an admin button is ignored.
    ctx.user.press_button("allow_confirm:1", ctx.user.bot_message("menu"))
    ctx.settle()


@scenario
def admin_ask_settings(ctx):
    _texts(ctx, ctx.admin, "/ask_settings")
    ctx.press(ctx.admin, "ask_settings:provider")
    ctx.press(ctx.admin, "set_provider")  # no API keys in the stub world -> "unavailable" button
    _texts(ctx, ctx.admin, "/ask_settings")
    ctx.press(ctx.admin, "ask_settings:model")
    ctx.press(ctx.admin, "set_model:")
    _texts(ctx, ctx.admin, "/ask_settings")
    ctx.press(ctx.admin, "ask_settings:search")
    ctx.press(ctx.admin, "set_search:true")
    _texts(ctx, ctx.admin, "/ask_settings")
    ctx.press(ctx.admin, "ask_settings:allowlist")
    _texts(ctx, ctx.admin, "/ask_settings")
    ctx.press(ctx.admin, "ask_settings:prompt")
    ctx.press(ctx.admin, "set_prompt:edit")
    prompt = ctx.admin.from_sent(ctx.last_sent("sendMessage"))
    ctx.admin.send_text("항상 존댓말로 답해", reply_to=prompt)
    ctx.settle()
    _texts(ctx, ctx.admin, "/ask_settings")
    ctx.press(ctx.admin, "ask_settings:prompt")
    ctx.press(ctx.admin, "set_prompt:clear")
    _texts(ctx, ctx.admin, "/ask_settings")
    ctx.press(ctx.admin, "ask_settings_cancel:")
