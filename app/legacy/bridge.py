import telebot
from aiogram.types import Update


def to_telebot_update(update: Update) -> telebot.types.Update:
    """Convert an aiogram Update back to the Bot API JSON shape and parse it with pyTelegramBotAPI."""
    payload = update.model_dump(mode="json", exclude_none=True, by_alias=True)
    return telebot.types.Update.de_json(payload)
