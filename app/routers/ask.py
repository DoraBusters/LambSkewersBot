from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message, PhotoSize

from app.blocking import WorkLimiter, run_in_daemon_thread
from app.errors import safe_handler
from app.executor import SyncExecutor
from app.messaging import reply, reply_markdown
from modules import log
from modules.ai.chat import AIChatManager
from resources import strings

logger = log.Logger()
COMMANDS = frozenset({"ask"})


class PhotoDownloadError(Exception):
    pass


async def _download_photo(message: Message, photo: list[PhotoSize]) -> bytes:
    try:
        file = await message.bot.get_file(photo[-1].file_id)
        return (await message.bot.download_file(file.file_path)).read()
    except Exception as e:
        logger.log_error("Failed to download photo.")
        raise PhotoDownloadError from e


async def _image_and_context(message: Message) -> tuple[bytes | None, str | None]:
    """A photo on the question itself wins; otherwise use the replied-to message."""
    if message.photo:
        return await _download_photo(message, message.photo), None
    source = message.reply_to_message
    if source is None:
        return None, None
    image = await _download_photo(message, source.photo) if source.photo else None
    return image, source.text or source.caption


async def _answer(message: Message, question: str, ai_chat: AIChatManager, sync_executor: SyncExecutor):
    try:
        image, context = await _image_and_context(message)
    except PhotoDownloadError:
        await reply(message, strings.ask_photo_download_error_msg)
        return

    waiting_message = await reply(message, strings.ask_waiting_msg)
    try:
        rejection = await sync_executor.run(ai_chat.check_access, message.chat.id, message.from_user.id)
        if rejection is not None:
            chunks = [rejection]
        else:
            chunks = await run_in_daemon_thread(
                ai_chat.ask_authorized,
                message.chat.id,
                message.from_user.id,
                question,
                message.from_user.language_code,
                context,
                image,
            )
    finally:
        try:
            await message.bot.delete_message(waiting_message.chat.id, waiting_message.message_id)
        except Exception:
            logger.log_error("Failed to delete AI waiting message.")

    for chunk in chunks:
        await reply_markdown(message, chunk)


@safe_handler
async def handle_ask(message: Message, ai_chat: AIChatManager, work_limiter: WorkLimiter, sync_executor: SyncExecutor):
    _, *rest = (message.text or message.caption).split(maxsplit=1)
    question = rest[0].strip() if rest else ""
    if not question:
        await reply(message, strings.ask_empty_msg)
        return
    # Queue before downloading photos or occupying a worker.
    async with work_limiter.ask((message.chat.id, message.from_user.id)):
        await _answer(message, question, ai_chat, sync_executor)


def build_router() -> Router:
    router = Router(name="ask")
    # Unlike other commands, /ask also works as a photo caption.
    router.message.register(handle_ask, Command(*COMMANDS), F.text | F.photo)
    return router
