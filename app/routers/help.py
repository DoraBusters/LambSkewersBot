from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, LinkPreviewOptions, Message, ReplyParameters

from modules import log
from resources import strings

logger = log.Logger()
COMMANDS = frozenset({"myid", "start", "help"})
QUERY_STRINGS = {
    "get_nearby_temp": strings.temperature_help_msg,
    "random_picker": strings.picker_help_msg,
    "russian_roulette": strings.roulette_help_msg,
    "coin_toss": strings.coin_toss_help_msg,
    "geolocation": strings.geolocation_help_msg,
    "dday": strings.day_help_msg,
    "calc": strings.calc_help_msg,
    "commute": strings.commute_help_msg,
    "ask": strings.ask_help_msg,
    "search": strings.search_help_msg,
    "namu": strings.namu_help_msg,
    "laftel": strings.laftel_help_msg,
    "bfrss": strings.bfrss_help_msg,
    "codex": strings.codex_help_msg,
}
CALLBACKS = frozenset(QUERY_STRINGS)
MAIN_KEYBOARD = InlineKeyboardMarkup.model_validate(strings.main_keyboard.to_dict())


async def handle_myid(message: Message):
    await message.bot.send_message(
        message.chat.id,
        strings.myid_msg.format(message.from_user.id),
        reply_parameters=ReplyParameters(message_id=message.message_id),
    )


async def handle_help(message: Message):
    await message.bot.send_message(message.chat.id, strings.start_msg, reply_markup=MAIN_KEYBOARD)


async def handle_callback(query: CallbackQuery):
    try:
        await query.bot.answer_callback_query(query.id)
    except Exception:
        return
    try:
        chat_id = query.message.chat.id
        await query.bot.send_chat_action(chat_id, "typing")
        text = QUERY_STRINGS[query.data]
        if query.data == "codex":
            await query.bot.send_message(
                chat_id, text, parse_mode="Markdown", link_preview_options=LinkPreviewOptions(is_disabled=True)
            )
        else:
            await query.bot.send_message(chat_id, text)
    except Exception:
        logger.log_error(f"Callback handler failed for data: {query.data}")


def build_router() -> Router:
    router = Router(name="help")
    router.message.register(handle_myid, Command("myid"), F.text)
    router.message.register(handle_help, Command("start", "help"), F.text)
    router.callback_query.register(handle_callback, F.data.in_(CALLBACKS))
    return router
