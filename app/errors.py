from functools import wraps

import tenacity
from aiogram.types import Message, ReplyParameters

from app.blocking import SaturatedError
from modules import log
from resources import strings

logger = log.Logger()


def safe_handler(func):
    @wraps(func)
    async def wrapper(message: Message, **kwargs):
        try:
            return await func(message, **kwargs)
        except Exception as exc:
            busy = isinstance(exc, SaturatedError)
            if not busy:
                logger.log_error(f"Handler {func.__name__} failed for message: {message.text}")
            try:
                async for attempt in tenacity.AsyncRetrying(
                    stop=tenacity.stop_after_attempt(3),
                    wait=tenacity.wait_exponential(multiplier=1, min=1, max=8),
                ):
                    with attempt:
                        await message.bot.send_message(
                            message.chat.id,
                            strings.busy_msg if busy else strings.generic_error_msg,
                            reply_parameters=ReplyParameters(message_id=message.message_id),
                        )
            except tenacity.RetryError:
                logger.log_error(f"Failed to send error message for {func.__name__} after retries")

    return wrapper
