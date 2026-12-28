"""TeleBot-specific admission and rejection handling on the shared sync pool."""

import traceback
from collections.abc import Awaitable, Callable
from typing import Any

from app.blocking import SaturatedError
from app.executor import SyncExecutor
from modules import log

logger = log.Logger()


class LegacyExecutor(SyncExecutor):
    def __init__(
        self,
        process: Callable[[Any], None],
        *,
        saturation_wait: float = 5.0,
        on_rejected: Callable[[Any], Awaitable[None]] | None = None,
        **pool_options,
    ):
        super().__init__(**pool_options)
        self._process = process
        self._on_rejected = on_rejected
        self.saturation_wait = saturation_wait

    async def submit(self, update) -> bool:
        """TeleBot handlers send their own replies; only wait for admission here."""
        try:
            return await self.submit_background(self._process, update, timeout=self.saturation_wait)
        except SaturatedError:
            if self._on_rejected is not None:
                try:
                    await self._on_rejected(update)
                except Exception:
                    logger.log_error(f"Failed to notify rejected update:\n{traceback.format_exc()}")
            return False
