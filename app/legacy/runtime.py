"""The legacy pyTelegramBotAPI bot, used only to run not-yet-migrated handlers.

It never polls: updates arrive from aiogram, are converted and processed
synchronously in SyncExecutor worker threads. It still sends its own replies
through pyTelegramBotAPI's HTTP client.
"""

import telebot

from app.legacy.bridge import to_telebot_update
from bin.handlers import register_handlers
from modules import log
from modules.features_hub import BotFeaturesHub

logger = log.Logger()


def configure_api_url(api_url: str):
    """Point pyTelegramBotAPI at a custom Bot API server (stub or local server)."""
    if api_url:
        base = api_url.rstrip("/")
        telebot.apihelper.API_URL = f"{base}/bot{{0}}/{{1}}"
        telebot.apihelper.FILE_URL = f"{base}/file/bot{{0}}/{{1}}"


class LegacyRuntime:
    def __init__(self, token: str):
        # threaded=False: handlers run in the calling (SyncExecutor) thread, not TeleBot's own pool.
        self.bot = telebot.TeleBot(token, parse_mode=None, threaded=False)
        self.hub = BotFeaturesHub(self.bot)
        register_handlers(self.bot, self.hub, logger)
        logger.add_file_handler_to(telebot.logger)

    def process(self, update):
        """Run legacy handlers for one aiogram Update (called from a worker thread)."""
        self.bot.process_new_updates([to_telebot_update(update)])
