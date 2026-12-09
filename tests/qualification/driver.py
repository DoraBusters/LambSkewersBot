"""Mock driver: runs the bot in-process against the stub Telegram server.

LegacyBotDriver reproduces bin/main.main() for the current pyTelegramBotAPI
implementation, minus the signal handlers (pytest owns the main thread).
AppDriver runs the aiogram entry point (app.main.BotApp) the same way.
"""

import asyncio
import threading
import time
import traceback

import telebot

from app.main import BotApp
from bin.handlers import register_commands, register_handlers
from modules import log
from modules.database import init_db
from modules.features_hub import BotFeaturesHub
from modules.migration import migrate_json_to_db
from modules.polling import create_bot, run_polling
from tests.qualification.stub_telegram import TOKEN, StubTelegramServer


class LegacyBotDriver:
    def __init__(self, server: StubTelegramServer):
        self.server = server
        self.bot = None
        self.hub = None
        self._polling_thread: threading.Thread | None = None
        self._saved_urls = (telebot.apihelper.API_URL, telebot.apihelper.FILE_URL)

    def start(self):
        telebot.apihelper.API_URL = f"{self.server.base_url}/bot{{0}}/{{1}}"
        telebot.apihelper.FILE_URL = f"{self.server.base_url}/file/bot{{0}}/{{1}}"

        init_db()
        migrate_json_to_db()

        self.bot = create_bot(TOKEN)
        self.hub = BotFeaturesHub(self.bot)
        logger = log.Logger()

        telebot.apihelper.RETRY_ON_ERROR = False
        try:
            register_commands(self.bot)
        except Exception as e:
            print(f"register_commands failed at startup: {e}", flush=True)
        finally:
            telebot.apihelper.RETRY_ON_ERROR = True
        register_handlers(self.bot, self.hub, logger)

        self._polling_thread = threading.Thread(target=run_polling, args=(self.bot, logger), daemon=True)
        self._polling_thread.start()
        return self

    def stop(self, timeout: float = 10.0):
        if self.bot is not None:
            self.bot.stop_polling()
        if self._polling_thread is not None:
            self._polling_thread.join(timeout)
        telebot.apihelper.API_URL, telebot.apihelper.FILE_URL = self._saved_urls


class AppDriver:
    def __init__(self, server: StubTelegramServer):
        self.server = server
        self.app: BotApp | None = None
        self.hub = None
        self.error: BaseException | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._saved_urls = (telebot.apihelper.API_URL, telebot.apihelper.FILE_URL)

    def start(self):
        init_db()
        migrate_json_to_db()
        self.app = BotApp(TOKEN, self.server.base_url).build()
        self.hub = self.app.legacy.hub
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="aiogram-app", daemon=True)
        self._thread.start()
        return self

    def _run(self):
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self.app.run(handle_signals=False))
        except BaseException as e:  # surfaced to the test through self.error
            traceback.print_exc()
            self.error = e
        finally:
            self._loop.close()

    def stop(self, timeout: float = 15.0) -> float:
        """Stop polling and wait for shutdown; return how long it took."""
        started = time.monotonic()
        if self._thread is not None and self._thread.is_alive():
            # Don't wait on stop()'s own future: the loop exits as soon as polling finishes,
            # before that coroutine resumes. The thread ending is the completion signal.
            asyncio.run_coroutine_threadsafe(self.app.stop(), self._loop)
            self._thread.join(timeout)
            if self._thread.is_alive():
                raise TimeoutError(f"aiogram app did not stop within {timeout}s")
        telebot.apihelper.API_URL, telebot.apihelper.FILE_URL = self._saved_urls
        return time.monotonic() - started
