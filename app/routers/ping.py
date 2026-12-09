"""/ping: bot status check. First feature migrated to aiogram (#119)."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from resources import strings

COMMANDS = frozenset({"ping"})


async def handle_ping(message: Message):
    # Plain send (no reply, no topic) to match the legacy reply exactly.
    await message.bot.send_message(message.chat.id, strings.working_msg)


def build_router() -> Router:
    # A new Router per call: aiogram routers can only be attached to one parent.
    router = Router(name="ping")
    # F.text: like the legacy handler, a photo caption "/ping" is not a command.
    router.message.register(handle_ping, Command(*COMMANDS), F.text)
    return router
