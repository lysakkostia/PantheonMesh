"""Unit tests for pantheonmesh.security."""

from __future__ import annotations

import unittest
from pathlib import Path
from aiogram.types import CallbackQuery, Chat, Message, User

from pantheonmesh.config import Settings
from pantheonmesh.security import AccessControlMiddleware


def _make_settings(owner_id: int | None, allowed_chat_id: int | None) -> Settings:
    return Settings(
        BOT_TOKEN="",
        OWNER_USER_ID=owner_id,
        ALLOWED_CHAT_ID=allowed_chat_id,
        AGY_PATH=Path("agy.exe"),
        DEFAULT_MODEL="gemini-4-hydrogen-medium",
        DEFAULT_MODE="",
        AGY_TIMEOUT="15m",
        MAX_PARALLEL=2,
        DATA_DIR=Path("data"),
        ALLOWED_ROOTS=(Path("data"),),
    )


def _fake_message(user_id: int | None, chat_id: int, chat_type: str, text: str) -> Message:
    user = User.model_construct(id=user_id, is_bot=False, first_name="Test") if user_id is not None else None
    chat = Chat.model_construct(id=chat_id, type=chat_type)
    return Message.model_construct(message_id=1, date=0, chat=chat, from_user=user, text=text)


def _fake_callback(user_id: int, chat_id: int, chat_type: str) -> CallbackQuery:
    user = User.model_construct(id=user_id, is_bot=False, first_name="Test")
    chat = Chat.model_construct(id=chat_id, type=chat_type)
    msg = Message.model_construct(message_id=1, date=0, chat=chat)
    return CallbackQuery.model_construct(id="cb1", from_user=user, chat_instance="ci1", message=msg)


class TestAccessControlMiddleware(unittest.IsolatedAsyncioTestCase):
    """Verify setup mode and owner/chat whitelist enforcement."""

    async def test_setup_mode_allows_only_id_commands(self) -> None:
        mw = AccessControlMiddleware(_make_settings(owner_id=None, allowed_chat_id=None))
        called: list[str] = []

        async def handler(event: object, data: dict) -> str:
            called.append(getattr(event, "text", "cb"))
            return "ok"

        self.assertEqual(await mw(handler, _fake_message(111, -1001, "supergroup", "/id"), {}), "ok")
        self.assertEqual(await mw(handler, _fake_message(111, -1001, "supergroup", "/id@mybot"), {}), "ok")
        self.assertIsNone(await mw(handler, _fake_message(111, -1001, "supergroup", "/status"), {}))
        self.assertIsNone(await mw(handler, _fake_message(111, -1001, "supergroup", "hello"), {}))
        self.assertEqual(called, ["/id", "/id@mybot"])

    async def test_whitelist_filters_user_and_chat(self) -> None:
        mw = AccessControlMiddleware(_make_settings(owner_id=500, allowed_chat_id=-100777))

        async def handler(event: object, data: dict) -> str:
            return "ok"

        # Unauthorized user in allowed group
        self.assertIsNone(await mw(handler, _fake_message(999, -100777, "supergroup", "hi"), {}))
        # Owner in allowed group
        self.assertEqual(await mw(handler, _fake_message(500, -100777, "supergroup", "hi"), {}), "ok")
        # Owner in private chat
        self.assertEqual(await mw(handler, _fake_message(500, 500, "private", "/status"), {}), "ok")
        # Owner in unauthorized group
        self.assertIsNone(await mw(handler, _fake_message(500, -100888, "supergroup", "hi"), {}))
        # CallbackQuery in allowed group vs disallowed group
        self.assertEqual(await mw(handler, _fake_callback(500, -100777, "supergroup"), {}), "ok")
        self.assertIsNone(await mw(handler, _fake_callback(500, -100888, "supergroup"), {}))


if __name__ == "__main__":
    unittest.main()
