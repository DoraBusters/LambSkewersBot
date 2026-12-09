"""aiogram entry point. Receives every update (single polling loop) and routes it to
the new implementation or, through LegacyExecutor, to the legacy one (#119).

Run: python -m app.main
"""

import asyncio
import traceback

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.types import BotCommand, ReplyParameters, Update

from app import routing
from app.legacy.executor import LegacyExecutor
from app.legacy.runtime import LegacyRuntime, configure_api_url
from app.routers import build_router
from config import config
from modules import log
from modules.database import init_db
from modules.migration import migrate_json_to_db
from resources import strings

logger = log.Logger()

LEGACY_WORKERS = 2
LEGACY_QUEUE_SIZE = 16
LEGACY_SATURATION_WAIT = 5.0
SHUTDOWN_TIMEOUT = 8.0
POLLING_TIMEOUT = 20


class RoutingGate(BaseMiddleware):
    """Outer middleware on Update: migrated updates continue into aiogram routers,
    everything else is handed to the legacy executor and stops here."""

    def __init__(self, executor: LegacyExecutor):
        self.executor = executor

    async def __call__(self, handler, event: Update, data):
        if routing.is_migrated(event):
            return await handler(event, data)
        await self.executor.submit(event)
        return None


class BotApp:
    def __init__(self, token: str, api_url: str = ""):
        self.token = token
        self.api_url = api_url
        self.bot: Bot | None = None
        self.dispatcher: Dispatcher | None = None
        self.executor: LegacyExecutor | None = None
        self.legacy: LegacyRuntime | None = None
        self.unfinished_on_shutdown: int | None = None

    def build(self):
        configure_api_url(self.api_url)
        self.legacy = LegacyRuntime(self.token)

        session = AiohttpSession(api=TelegramAPIServer.from_base(self.api_url)) if self.api_url else None
        self.bot = Bot(self.token, session=session)

        self.executor = LegacyExecutor(
            self.legacy.process,
            workers=LEGACY_WORKERS,
            queue_size=LEGACY_QUEUE_SIZE,
            saturation_wait=LEGACY_SATURATION_WAIT,
            on_rejected=self._notify_busy,
        )

        self.dispatcher = Dispatcher()
        self.dispatcher.update.outer_middleware(RoutingGate(self.executor))
        self.dispatcher.include_router(build_router())
        self.dispatcher.startup.register(self._on_startup)
        self.dispatcher.shutdown.register(self._on_shutdown)
        return self

    async def run(self, handle_signals: bool = True):
        if self.dispatcher is None:
            self.build()
        await self.dispatcher.start_polling(
            self.bot,
            polling_timeout=POLLING_TIMEOUT,
            handle_signals=handle_signals,
            close_bot_session=True,
        )

    async def stop(self):
        await self.dispatcher.stop_polling()

    # --- hooks ---

    async def _on_startup(self, bot: Bot):
        # Updates that arrived while the bot was down are dropped (D-10).
        await bot.delete_webhook(drop_pending_updates=True)
        try:
            await bot.set_my_commands(
                [
                    BotCommand(command=command, description=description)
                    for command, description in strings.bot_command_descriptions.items()
                ]
            )
        except Exception:
            logger.log_error(f"set_my_commands failed at startup:\n{traceback.format_exc()}")
        self.executor.start()
        self.legacy.start_background_tasks()
        logger.log_info("Bot instance is running (aiogram)")

    async def _on_shutdown(self):
        logger.log_info("Shutting down: waiting for in-flight legacy updates...")
        self.unfinished_on_shutdown = await self.executor.shutdown(SHUTDOWN_TIMEOUT)

    async def _notify_busy(self, update: Update):
        if update.message is not None:
            await self.bot.send_message(
                update.message.chat.id,
                strings.busy_msg,
                reply_parameters=ReplyParameters(message_id=update.message.message_id),
            )
        elif update.callback_query is not None:
            await self.bot.answer_callback_query(update.callback_query.id, text=strings.busy_msg, show_alert=True)


def main():
    config.validate()
    init_db()
    migrate_json_to_db()
    asyncio.run(BotApp(config.BOT_TOKEN, config.TELEGRAM_API_URL).run())


if __name__ == "__main__":
    main()
