"""aiogram routers for migrated features. Each feature adds its router here and its
commands / callback prefixes to app.routing in the same change."""

from aiogram import Router

from app.routers import ping


def build_router() -> Router:
    router = Router(name="migrated")
    router.include_router(ping.build_router())
    return router
