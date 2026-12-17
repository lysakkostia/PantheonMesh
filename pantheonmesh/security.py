"""Access-control middleware for PantheonMesh."""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from pantheonmesh.config import Settings
from pantheonmesh.storage import get_topic_bot_enabled

logger = logging.getLogger(__name__)


def _is_command(message: Message, command: str) -> bool:
    text = (message.text or "").strip()
    prefix = f"/{command}"
    if not text.startswith(prefix):
        return False
    first_token = text.split(maxsplit=1)[0]
    return first_token == prefix or first_token.startswith(f"{prefix}@")


def _is_id_command(message: Message) -> bool:
    return _is_command(message, "id")


def _is_unmute_command(message: Message) -> bool:
    return _is_command(message, "unmute")


class AccessControlMiddleware(BaseMiddleware):
    """Restrict bot access to OWNER_USER_ID and optionally ALLOWED_CHAT_ID."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user is None:
            return None

        # Setup mode when OWNER_USER_ID is not configured yet: allow only /id.
        if self.settings.OWNER_USER_ID is None:
            if isinstance(event, Message) and _is_id_command(event):
                return await handler(event, data)
            logger.debug("Setup mode: ignoring non-/id update from user_id=%s", user.id)
            return None

        if user.id != self.settings.OWNER_USER_ID:
            logger.warning("Dropped update from unauthorized user_id=%s", user.id)
            return None

        if self.settings.ALLOWED_CHAT_ID is not None:
            chat = None
            if isinstance(event, Message):
                chat = event.chat
            elif isinstance(event, CallbackQuery) and event.message is not None:
                chat = event.message.chat

            if chat is None:
                return None

            is_allowed_group = chat.id == self.settings.ALLOWED_CHAT_ID
            is_owner_private = chat.type == "private" and chat.id == self.settings.OWNER_USER_ID
            if not (is_allowed_group or is_owner_private):
                logger.warning("Dropped update from disallowed chat_id=%s", chat.id)
                return None

        return await handler(event, data)


class TopicMuteMiddleware(BaseMiddleware):
    """Silently drop all messages and callbacks in muted (`bot_enabled=False`) topics except `/unmute`."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message):
            if _is_unmute_command(event):
                return await handler(event, data)
            chat_id = event.chat.id
            thread_id = event.message_thread_id
        elif isinstance(event, CallbackQuery) and event.message is not None:
            chat_id = event.message.chat.id
            thread_id = event.message.message_thread_id
        else:
            return await handler(event, data)

        if not await get_topic_bot_enabled(self.settings, chat_id, thread_id):
            logger.debug("Muted topic: ignoring update in chat_id=%s thread_id=%s", chat_id, thread_id)
            return None

        return await handler(event, data)
