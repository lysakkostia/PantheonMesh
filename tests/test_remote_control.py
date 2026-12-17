"""Unit tests for hermesmesh.remote_control."""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from hermesmesh.config import Settings
from hermesmesh.remote_control import (
    REMOTE_BASE_URL,
    build_remote_url,
    build_web_button_markup,
    get_remote_control_status,
)


def _make_settings() -> Settings:
    return Settings(
        BOT_TOKEN="",
        OWNER_USER_ID=1,
        ALLOWED_CHAT_ID=-1001,
        AGY_PATH=Path("C:/fake/agy.exe"),
        DEFAULT_MODEL="gemini-4-hydrogen-medium",
        DEFAULT_MODE="",
        AGY_TIMEOUT="15m",
        MAX_PARALLEL=2,
        DATA_DIR=Path("data"),
        ALLOWED_ROOTS=(Path("data"),),
    )


class _FakeProcess:
    def __init__(self, returncode: int, stdout: bytes, stderr: bytes = b"") -> None:
        self.returncode: int | None = returncode
        self._stdout = stdout
        self._stderr = stderr
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._stdout, self._stderr

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9

    async def wait(self) -> int:
        return self.returncode or -9


class TestRemoteControl(unittest.IsolatedAsyncioTestCase):
    """Verify Web URL building, inline button markup, and `agy remote-control status` parsing."""

    def test_build_remote_url_and_markup(self) -> None:
        self.assertEqual(
            build_remote_url("conv-42", "inst-1"),
            "https://antigravity.google.com/r/inst-1?p=c%2Fconv-42",
        )
        self.assertEqual(build_remote_url("conv-42", ""), REMOTE_BASE_URL)
        self.assertEqual(build_remote_url("", "inst-1"), REMOTE_BASE_URL)
        self.assertEqual(build_remote_url(None, "inst-1"), REMOTE_BASE_URL)

        markup = build_web_button_markup("conv-42", "inst-1")
        button = markup.inline_keyboard[0][0]
        self.assertEqual(button.text, "🌐 Відкрити в Web")
        self.assertEqual(button.url, "https://antigravity.google.com/r/inst-1?p=c%2Fconv-42")

    async def test_get_remote_control_status(self) -> None:
        settings = _make_settings()

        running_proc = _FakeProcess(
            0,
            b"Daemon status: running\nInstance name: win-cli\n",
        )
        with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=running_proc)):
            status_ok = await get_remote_control_status(settings)
        self.assertTrue(status_ok.registered)
        self.assertTrue(status_ok.running)
        self.assertEqual(status_ok.instance_name, "win-cli")

        not_reg_proc = _FakeProcess(
            0,
            b"Daemon status: not registered\nInstance name: not assigned yet; the daemon generates one on its first start.\n",
        )
        with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=not_reg_proc)):
            status_unreg = await get_remote_control_status(settings)
        self.assertFalse(status_unreg.registered)
        self.assertFalse(status_unreg.running)
        self.assertEqual(status_unreg.instance_name, "")

        hanging_proc = _FakeProcess(0, b"")
        hanging_proc.returncode = None

        def _timeout_and_close(coro: object, timeout: float | None = None) -> None:
            close = getattr(coro, "close", None)
            if callable(close):
                close()
            raise asyncio.TimeoutError

        with (
            patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=hanging_proc)),
            patch("asyncio.wait_for", side_effect=_timeout_and_close),
        ):
            status_timeout = await get_remote_control_status(settings)
        self.assertFalse(status_timeout.running)
        self.assertTrue(hanging_proc.killed)


if __name__ == "__main__":
    unittest.main()
