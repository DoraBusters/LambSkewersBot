"""Decides whether an update is handled by the new aiogram implementation or the legacy one.

Every update goes to exactly one side. A feature moves to the new side by adding
its commands / callback prefixes here, in the same change that adds its router.
Rolling back is removing them again (redeploy).
"""

from aiogram.types import Update

from app.routers import ping

# Commands (without "/" and "@bot") handled by app.routers.
MIGRATED_COMMANDS: frozenset[str] = ping.COMMANDS

# callback_data values, or prefixes before ":", handled by app.routers.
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
) -> bool:
    if update.message is not None:
        message = update.message
        return command_name(message.text or message.caption) in commands
    if update.callback_query is not None:
        return callback_key(update.callback_query.data) in callback_prefixes
    return False
