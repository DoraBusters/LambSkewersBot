from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from app.errors import safe_handler
from app.executor import SyncExecutor
from modules.random_based import RandomBasedFeatures

COMMANDS = frozenset({"pick", "coin_toss", "roulette", "shoot", "flush_bullet"})
features = RandomBasedFeatures()


async def handle_pick(message: Message):
    await message.bot.send_message(message.chat.id, features.picker(message.text))


async def handle_coin_toss(message: Message):
    await message.bot.send_message(message.chat.id, features.coin_toss())


@safe_handler
async def handle_roulette(message: Message, sync_executor: SyncExecutor):
    result = await sync_executor.run(features.russian_roulette, message.chat.id, message.text)
    await message.bot.send_message(message.chat.id, result)


@safe_handler
async def handle_shoot(message: Message, sync_executor: SyncExecutor):
    result = await sync_executor.run(features.trig_bullet, message.chat.id)
    await message.bot.send_message(message.chat.id, result)


@safe_handler
async def handle_flush_bullet(message: Message, sync_executor: SyncExecutor):
    result = await sync_executor.run(features.russian_roulette, message.chat.id, "roulette 0 0")
    await message.bot.send_message(message.chat.id, result)


def build_router() -> Router:
    router = Router(name="random_based")
    router.message.register(handle_pick, Command("pick"), F.text)
    router.message.register(handle_coin_toss, Command("coin_toss"), F.text)
    router.message.register(handle_roulette, Command("roulette"), F.text)
    router.message.register(handle_shoot, Command("shoot"), F.text)
    router.message.register(handle_flush_bullet, Command("flush_bullet"), F.text)
    return router
