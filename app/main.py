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
from app.ai_service import AIService
from app.blocking import SaturatedError, WorkLimiter
from app.legacy.executor import LegacyExecutor
from app.legacy.runtime import LegacyRuntime, configure_api_url
from app.routers import build_router
from bin.main import CLEANUP_INTERVAL
from config import config
from modules import log
from modules.database import init_db
from modules.migration import migrate_json_to_db
from resources import strings

logger = log.Logger()

SYNC_WORKERS = 2
SYNC_QUEUE_SIZE = 16
LEGACY_SATURATION_WAIT = 5.0
ASYNC_RUNNING = 3
ASK_RUNNING = 2
ASK_WAITING = 16
SHUTDOWN_TIMEOUT = 8.0
# After SHUTDOWN_TIMEOUT, time for cancelled handlers to clean up. Total stays under docker stop's 10 s.
SHUTDOWN_CLEANUP_TIMEOUT = 1.0
POLLING_TIMEOUT = 20
# Must be explicit: aiogram would otherwise request only types that have an aiogram handler,
# and Telegram would stop delivering the rest (e.g. buttons still handled by the legacy side).
ALLOWED_UPDATES = ["message", "callback_query"]


class RoutingGate(BaseMiddleware):
    """Outer middleware on Update: migrated updates continue into aiogram routers,
    everything else is handed to the legacy executor and stops here."""

    def __init__(self, executor: LegacyExecutor):
        self.executor = executor
        self._closed = False
        self._running: set[asyncio.Task] = set()

    async def __call__(self, handler, event: Update, data):
        if self._closed:
            return None
        if not routing.is_migrated(event):
            await self.executor.submit(event)
            return None
        task = asyncio.current_task()
        self._running.add(task)
        try:
            return await handler(event, data)
        finally:
            self._running.discard(task)

    def close(self):
        self._closed = True

    async def wait_running(self, timeout: float) -> int:
        """Wait for migrated handlers still running, then cancel them; return how many did not finish."""
        if not self._running:
            return 0
        _, not_done = await asyncio.wait(set(self._running), timeout=timeout)
        if not_done:
            for task in not_done:
                task.cancel()
            await asyncio.wait(not_done, timeout=SHUTDOWN_CLEANUP_TIMEOUT)
        return len(not_done)


class BotApp:
    def __init__(self, token: str, api_url: str = ""):
        self.token = token
        self.api_url = api_url
        self.bot: Bot | None = None
        self.dispatcher: Dispatcher | None = None
        self.executor: LegacyExecutor | None = None
        self.limiter = WorkLimiter(running=ASYNC_RUNNING, waiting=ASK_WAITING, ai_limit=ASK_RUNNING)
        self.gate: RoutingGate | None = None
        self.legacy: LegacyRuntime | None = None
        self.unfinished_on_shutdown: int | None = None

    def build(self):
        configure_api_url(self.api_url)
        self.legacy = LegacyRuntime(self.token)

        session = AiohttpSession(api=TelegramAPIServer.from_base(self.api_url)) if self.api_url else None
        self.bot = Bot(self.token, session=session)

        self.executor = LegacyExecutor(
            self.legacy.process,
            workers=SYNC_WORKERS,
            queue_size=SYNC_QUEUE_SIZE,
            saturation_wait=LEGACY_SATURATION_WAIT,
            on_rejected=self._notify_busy,
        )

        # One manager: legacy admin actions and /clear_chat still own the same state.
        self.ai_service = AIService(self.legacy.hub.ai_chat, self.executor)
        self.dispatcher = Dispatcher(
            ai_service=self.ai_service,
            work_limiter=self.limiter,
            sync_executor=self.executor,
        )
        self.gate = RoutingGate(self.executor)
        self.dispatcher.update.outer_middleware(self.gate)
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
            allowed_updates=ALLOWED_UPDATES,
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
        self._cleanup = asyncio.create_task(self._periodic_cleanup())
        logger.log_info("Bot instance is running (aiogram)")

    async def _periodic_cleanup(self):
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL)
            try:
                await self.executor.run(self.legacy.hub.ai_chat.cleanup_expired)
            except SaturatedError:
                logger.log_info("Skipping session cleanup: sync workers busy.")
            except Exception:
                logger.log_error(f"Session cleanup failed:\n{traceback.format_exc()}")

    async def _on_shutdown(self):
        logger.log_info("Shutting down: waiting for in-flight updates...")
        # Both sides share one time budget; bot sessions are closed only after this hook.
        self.gate.close()
        self.limiter.close()
        self.executor.close()
        self._cleanup.cancel()
        await asyncio.gather(self._cleanup, return_exceptions=True)
        unfinished_sync, unfinished_migrated = await asyncio.gather(
            self.executor.shutdown(SHUTDOWN_TIMEOUT), self.gate.wait_running(SHUTDOWN_TIMEOUT)
        )
        if unfinished_migrated:
            logger.log_error(f"Shut down with {unfinished_migrated} unfinished migrated update(s).")
        self.unfinished_on_shutdown = unfinished_sync + unfinished_migrated
        # A cancelled handler can still have a live synchronous SDK call. Do not
        # close its client underneath it or extend the existing cleanup budget.
        if not self.unfinished_on_shutdown:
            try:
                async with asyncio.timeout(SHUTDOWN_CLEANUP_TIMEOUT):
                    await self.ai_service.aclose()
            except Exception:
                logger.log_error("Failed to close AI provider during shutdown.")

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
