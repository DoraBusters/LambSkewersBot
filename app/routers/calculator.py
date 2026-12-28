from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message, ReplyParameters

from app.errors import safe_handler
from app.executor import SyncExecutor
from modules.calculator import Calculator
from resources import strings

COMMANDS = frozenset({"calc"})
calculator = Calculator()
ERROR_MESSAGES = {
    Calculator.SYNTAX_ERROR: strings.calc_syntax_error_msg,
    Calculator.DIVISION_BY_ZERO_ERROR: strings.calc_division_by_zero_error_msg,
    Calculator.CALC_LIMIT_ERROR: strings.calc_limit_error_msg,
}


@safe_handler
async def handle_calc(message: Message, sync_executor: SyncExecutor):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return
    expression = message.text[len(parts[0]) :]
    result = await sync_executor.run(calculator.operation, expression)
    await message.bot.send_message(
        message.chat.id,
        ERROR_MESSAGES.get(result, str(result)),
        reply_parameters=ReplyParameters(message_id=message.message_id),
    )


def build_router() -> Router:
    router = Router(name="calculator")
    router.message.register(handle_calc, Command(*COMMANDS), F.text)
    return router
