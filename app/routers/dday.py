import datetime

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message, ReplyParameters

from app.errors import safe_handler
from resources import strings

COMMANDS = frozenset({"dday"})


@safe_handler
async def handle_dday(message: Message):
    today = datetime.datetime.now().date()
    reply = ReplyParameters(message_id=message.message_id)
    try:
        parts = [int(item) for item in message.text.split() if "/dday" not in item]
        days = (datetime.date(parts[0], parts[1], parts[2]) - today).days
        if days == 0:
            text = strings.day_dest_msg
        elif days > 0:
            text = f"{days}{strings.day_left_msg}"
        else:
            text = f"{-days}{strings.day_passed_msg}"
        await message.bot.send_message(message.chat.id, text, reply_parameters=reply)
    except (ValueError, IndexError):
        await message.bot.send_message(message.chat.id, strings.day_out_of_range_msg, reply_parameters=reply)


def build_router() -> Router:
    router = Router(name="dday")
    router.message.register(handle_dday, Command(*COMMANDS), F.text)
    return router
