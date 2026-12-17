"""Entry point for `python -m pantheonmesh`."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand, BotCommandScopeAllGroupChats, BotCommandScopeChat

from pantheonmesh.config import load_settings
from pantheonmesh.handlers import create_router
from pantheonmesh.local_hooks import ensure_local_hooks_installed
from pantheonmesh.notify_hook import ensure_notify_hook_installed
from pantheonmesh.remote_control import ensure_remote_control_started
from pantheonmesh.security import AccessControlMiddleware
from pantheonmesh.storage import init_db

BOT_COMMANDS = [
    BotCommand(command="id", description="Показати user_id, chat_id і thread_id"),
    BotCommand(command="status", description="Стан поточної теми"),
    BotCommand(command="model", description="Обрати модель для теми"),
    BotCommand(command="mode", description="Режим agy (plan|accept-edits|auto|default)"),
    BotCommand(command="project", description="Прив'язати папку проєкту"),
    BotCommand(command="send", description="Надіслати файл або фото з ПК"),
    BotCommand(command="ls", description="Останні файли з кнопками відправки"),
    BotCommand(command="git_status", description="Стан git у папці проєкту"),
    BotCommand(command="diff", description="Переглянути git diff у проєкті"),
    BotCommand(command="list", description="Керування Markdown-списком у темі"),
    BotCommand(command="context", description="Політика сесії (ephemeral|auto|sticky)"),
    BotCommand(command="plan", description="Створити план із кнопками підтвердження"),
    BotCommand(command="cancel", description="Скасувати активний план у темі"),
    BotCommand(command="web", description="Відкрити сесію у Web Remote Control"),
    BotCommand(command="new", description="Почати нову сесію в темі"),
    BotCommand(command="help", description="Довідка по командах"),
]


async def _run() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("pantheonmesh")

    settings = load_settings()
    if not settings.BOT_TOKEN:
        print(
            "Помилка: не задано BOT_TOKEN. Скопіюйте .env.example у .env і вкажіть токен бота з @BotFather.",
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

    await bot.set_my_commands(BOT_COMMANDS)
    await bot.set_my_commands(BOT_COMMANDS, scope=BotCommandScopeAllGroupChats())
    if settings.ALLOWED_CHAT_ID is not None:
        try:
            await bot.set_my_commands(BOT_COMMANDS, scope=BotCommandScopeChat(chat_id=settings.ALLOWED_CHAT_ID))
        except Exception as exc:
            logger.warning("Не вдалося зареєструвати команди для ALLOWED_CHAT_ID: %s", exc)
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
