"""aiogram routers for migrated features. Each feature adds its router here and its
commands and callbacks to app.routing in the same change."""

from aiogram import Router

from app.routers import ask, calculator, dday, help, ping, random_based


def build_router() -> Router:
    router = Router(name="migrated")
    router.include_router(ping.build_router())
    router.include_router(help.build_router())
    router.include_router(random_based.build_router())
    router.include_router(calculator.build_router())
    router.include_router(dday.build_router())
    router.include_router(ask.build_router())
    return router
