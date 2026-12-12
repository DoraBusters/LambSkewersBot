"""Decides whether an update is handled by the new aiogram implementation or the legacy one.

Every update goes to exactly one side. A feature moves to the new side by adding
its commands and callbacks here, in the same change that adds its router.
Rolling back is removing them again (redeploy).
"""

from aiogram.types import Update

from app.routers import ask, calculator, dday, help, ping, random_based

# Commands (without "/" and "@bot") handled by app.routers.
MIGRATED_COMMANDS = (
    ping.COMMANDS | help.COMMANDS | random_based.COMMANDS | calculator.COMMANDS | dday.COMMANDS | ask.COMMANDS
)

MIGRATED_CALLBACKS = help.CALLBACKS
# Only whole callback namespaces belong here. Help buttons match exact data.
MIGRATED_CALLBACK_PREFIXES: frozenset[str] = frozenset()


def command_name(text: str | None) -> str | None:
    """'/ping@some_bot args' -> 'ping'. None when the text is not a command."""
    if not text or not text.startswith("/"):
        return None
    token = text.split(maxsplit=1)[0][1:]
    name = token.partition("@")[0]
    return name or None


def callback_key(data: str | None) -> str:
    return (data or "").partition(":")[0]


def is_migrated(
    update: Update,
    commands: frozenset[str] = MIGRATED_COMMANDS,
    callback_prefixes: frozenset[str] = MIGRATED_CALLBACK_PREFIXES,
    callbacks: frozenset[str] = MIGRATED_CALLBACKS,
) -> bool:
    if update.message is not None:
        message = update.message
        return command_name(message.text or message.caption) in commands
    if update.callback_query is not None:
        data = update.callback_query.data
        return data in callbacks or callback_key(data) in callback_prefixes
    return False
