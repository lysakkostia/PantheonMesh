"""Access-control middleware for PantheonMesh."""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from pantheonmesh.config import Settings

logger = logging.getLogger(__name__)


def _is_id_command(message: Message) -> bool:
    text = (message.text or "").strip()
    if not text.startswith("/id"):
        return False
    first_token = text.split(maxsplit=1)[0]
    return first_token == "/id" or first_token.startswith("/id@")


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
