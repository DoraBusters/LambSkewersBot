from aiogram.types import Message, MessageEntity, ReplyParameters
from telegramify_markdown import convert, split_entities

from modules import log

logger = log.Logger()

MAX_UTF16_LENGTH = 4090


async def reply(message: Message, text: str, entities: list[MessageEntity] | None = None) -> Message:
    # Explicit send instead of message.reply(): no topic parameter, same as the legacy replies.
    return await message.bot.send_message(
        message.chat.id,
        text,
        entities=entities or None,
        reply_parameters=ReplyParameters(message_id=message.message_id),
    )


async def reply_plain(message: Message, text: str):
    for part, _ in split_entities(text, [], max_utf16_len=MAX_UTF16_LENGTH):
        await reply(message, part)


async def reply_markdown(message: Message, text: str):
    """Reply with Markdown rendered as entities; whatever cannot be delivered formatted is sent as plain text."""
    try:
        converted, entities = convert(text)
        parts = [
            (part, [MessageEntity.model_validate(entity.to_dict()) for entity in part_entities])
            for part, part_entities in split_entities(converted, entities, max_utf16_len=MAX_UTF16_LENGTH)
        ]
    except Exception:
        logger.log_error("Markdown conversion failed, sending as plain text.")
        await reply_plain(message, text)
        return

    for index, (part, part_entities) in enumerate(parts):
        try:
            await reply(message, part, part_entities)
        except Exception:
            if index == 0:
                if not any(part_entities for _, part_entities in parts):
                    raise
                logger.log_error("Failed to deliver formatted AI response, retrying as plain text.")
                await reply_plain(message, text)
            else:
                logger.log_error("Failed to deliver formatted AI response, retrying remaining parts as plain text.")
                for remaining, _ in parts[index:]:
                    await reply(message, remaining)
            return
