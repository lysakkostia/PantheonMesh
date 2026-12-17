"""Entry point for `python -m pantheonmesh`."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.types import BotCommandScopeAllGroupChats, BotCommandScopeChat

from pantheonmesh.config import Settings, load_settings
from pantheonmesh.handlers import create_router
from pantheonmesh.i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES, get_bot_commands, t
from pantheonmesh.local_hooks import ensure_local_hooks_installed
from pantheonmesh.notify_hook import ensure_notify_hook_installed
from pantheonmesh.remote_control import ensure_remote_control_started
from pantheonmesh.security import AccessControlMiddleware
from pantheonmesh.storage import init_db

BOT_COMMANDS = get_bot_commands(DEFAULT_LANGUAGE)


async def register_bot_commands(bot: Bot, settings: Settings, logger: logging.Logger) -> None:
    """Register default and localized (`uk` / `en`) Telegram command menus across scopes."""
    default_commands = get_bot_commands(settings.BOT_LANGUAGE)
    await bot.set_my_commands(default_commands)
    await bot.set_my_commands(default_commands, scope=BotCommandScopeAllGroupChats())
    for lang_code in SUPPORTED_LANGUAGES:
        localized = get_bot_commands(lang_code)
        await bot.set_my_commands(localized, language_code=lang_code)
        await bot.set_my_commands(
            localized,
            scope=BotCommandScopeAllGroupChats(),
            language_code=lang_code,
        )

    if settings.ALLOWED_CHAT_ID is not None:
        chat_scope = BotCommandScopeChat(chat_id=settings.ALLOWED_CHAT_ID)
        try:
            await bot.set_my_commands(default_commands, scope=chat_scope)
            for lang_code in SUPPORTED_LANGUAGES:
                await bot.set_my_commands(
                    get_bot_commands(lang_code),
                    scope=chat_scope,
                    language_code=lang_code,
                )
        except Exception as exc:
            logger.warning("Не вдалося зареєструвати команди для ALLOWED_CHAT_ID: %s", exc)


async def _run() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("pantheonmesh")

    settings = load_settings()
    if not settings.BOT_TOKEN:
        print(
            t("cli.missing_bot_token", settings.BOT_LANGUAGE),
            file=sys.stderr,
        )
        return 1

    if not settings.AGY_PATH.exists():
        logger.warning("Виконуваний файл agy не знайдено за шляхом: %s", settings.AGY_PATH)

    if settings.OWNER_USER_ID is None:
        logger.warning(
            "OWNER_USER_ID не задано! Бот запущено у setup-режимі: дозволено лише команду /id."
        )

    await init_db(settings)

    if settings.AGENT_BACKEND == "agy" and settings.AUTO_START_REMOTE_CONTROL:
        try:
            rc_status = await ensure_remote_control_started(settings)
            if rc_status is not None:
                rc_state = "активний" if rc_status.running else "не активний"
                logger.info(
                    "Remote Control (%s): %s",
                    rc_status.instance_name or settings.REMOTE_CONTROL_NAME or "cli",
                    rc_state,
                )
        except Exception as exc:
            logger.warning("Помилка автозапуску agy remote-control: %s", exc)

    if settings.AGENT_BACKEND == "agy" and settings.NOTIFY_ENABLED:
        try:
            hook_path = await asyncio.to_thread(ensure_notify_hook_installed, settings)
            if hook_path is not None:
                logger.info(
                    "Lifecycle notify hook активний: %s (thread_id=%s)",
                    hook_path,
                    settings.NOTIFY_THREAD_ID if settings.NOTIFY_THREAD_ID else "General",
                )
        except Exception as exc:
            logger.warning("Помилка автоінсталяції lifecycle notify hook: %s", exc)

    if settings.AGENT_BACKEND == "agy" and settings.LOCAL_HOOKS_ENABLED:
        try:
            local_hook_path = await asyncio.to_thread(ensure_local_hooks_installed, settings)
            if local_hook_path is not None:
                logger.info("Local context hook активний: %s", local_hook_path)
        except Exception as exc:
            logger.warning("Помилка автоінсталяції local context hook: %s", exc)

    bot = Bot(token=settings.BOT_TOKEN)
    dp = Dispatcher()

    access_mw = AccessControlMiddleware(settings)
    dp.message.outer_middleware(access_mw)
    dp.callback_query.outer_middleware(access_mw)
    dp.include_router(create_router(settings))

    await register_bot_commands(bot, settings, logger)
    logger.info("PantheonMesh запущено. Модель за замовчуванням: %s", settings.DEFAULT_MODEL)

    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()
    return 0


def main() -> None:
    """Run the PantheonMesh Telegram bot CLI entry point."""
    try:
        exit_code = asyncio.run(_run())
    except KeyboardInterrupt:
        exit_code = 0
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
