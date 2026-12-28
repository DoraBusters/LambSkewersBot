from aiogram import Bot, Dispatcher
from aiogram.methods import GetMe
from aiogram.types import BotFullInfo

from app.executor import SyncExecutor
from app.routers import build_router

# getMe result: every required capability flag False, then the identity fields.
_BOT_INFO = {
    **dict.fromkeys(
        (name for name, field in BotFullInfo.model_fields.items() if field.is_required() and field.annotation is bool),
        False,
    ),
    "id": 42,
    "is_bot": True,
    "first_name": "Stub",
    "username": "stub_test_bot",
}


class RecordingBot(Bot):
    """Bot that records API methods instead of sending them."""

    def __init__(self):
        super().__init__("42:TEST")
        self.requests = []

    async def __call__(self, method, request_timeout=None):
        if isinstance(method, GetMe):
            return BotFullInfo.model_validate(_BOT_INFO)
        self.requests.append(method)
        return None


async def feed(update, bot=None, **dependencies):
    if bot is None:
        bot = RecordingBot()
    executor = SyncExecutor(workers=1)
    executor.start()
    dispatcher = Dispatcher(sync_executor=executor, **dependencies)
    dispatcher.include_router(build_router())
    try:
        await dispatcher.feed_update(bot, update)
    finally:
        await executor.shutdown()
    return bot.requests
