"""Unit tests for pantheonmesh.remote_control."""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from pantheonmesh.config import Settings
from pantheonmesh.remote_control import (
    REMOTE_BASE_URL,
    build_remote_url,
    build_web_button_markup,
    ensure_remote_control_started,
    get_remote_control_status,
)


def _make_settings(
    *,
    agy_path: Path = Path("C:/fake/agy.exe"),
    backend: str = "agy",
    auto_start_rc: bool = True,
    rc_name: str = "win-cli",
) -> Settings:
    return Settings(
        BOT_TOKEN="",
        OWNER_USER_ID=1,
        ALLOWED_CHAT_ID=-1001,
        AGY_PATH=agy_path,
        DEFAULT_MODEL="gemini-4-hydrogen-medium",
        DEFAULT_MODE="",
        AGY_TIMEOUT="15m",
        MAX_PARALLEL=2,
        DATA_DIR=Path("data"),
        ALLOWED_ROOTS=(Path("data"),),
        AGENT_BACKEND=backend,
        AUTO_START_REMOTE_CONTROL=auto_start_rc,
        REMOTE_CONTROL_NAME=rc_name,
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
            b"Daemon status: running\nInstance name: win-cli (find it at https://antigravity.google.com)\n",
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
        with (
            patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=not_reg_proc)),
            patch("pantheonmesh.remote_control._is_remote_control_serve_running", new=AsyncMock(return_value=False)),
        ):
            status_unreg = await get_remote_control_status(settings)
        self.assertFalse(status_unreg.registered)
        self.assertFalse(status_unreg.running)
        self.assertEqual(status_unreg.instance_name, "")

        session_proc = _FakeProcess(
            0,
            b"Daemon status: not registered\nInstance name: win-cli (find it at https://antigravity.google.com)\n",
        )
        with (
            patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=session_proc)),
            patch("pantheonmesh.remote_control._is_remote_control_serve_running", new=AsyncMock(return_value=True)),
        ):
            status_session = await get_remote_control_status(settings)
        self.assertTrue(status_session.registered)
        self.assertTrue(status_session.running)
        self.assertEqual(status_session.instance_name, "win-cli")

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

    async def test_ensure_remote_control_started(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            fake_agy = Path(tmp) / "agy.exe"
            fake_agy.write_text("", encoding="utf-8")

            # Skipped for non-agy backends (e.g. claude)
            claude_settings = _make_settings(agy_path=fake_agy, backend="claude")
            with patch("asyncio.create_subprocess_exec", new=AsyncMock()) as mock_exec:
                self.assertIsNone(await ensure_remote_control_started(claude_settings))
            mock_exec.assert_not_awaited()

            # Skipped when AUTO_START_REMOTE_CONTROL=False
            disabled_settings = _make_settings(agy_path=fake_agy, auto_start_rc=False)
            with patch("asyncio.create_subprocess_exec", new=AsyncMock()) as mock_exec:
                self.assertIsNone(await ensure_remote_control_started(disabled_settings))
            mock_exec.assert_not_awaited()

            # Does not invoke `start` when already running
            agy_settings = _make_settings(agy_path=fake_agy, rc_name="win-cli")
            already_running = _FakeProcess(0, b"Daemon status: running\nInstance name: win-cli\n")
            with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=already_running)) as mock_exec:
                res = await ensure_remote_control_started(agy_settings)
            self.assertIsNotNone(res)
            self.assertTrue(res.running)
            self.assertEqual(mock_exec.await_count, 1)

            # Invokes `agy remote-control start --name win-cli --session` when not running
            not_reg = _FakeProcess(0, b"Daemon status: not registered\nInstance name: not assigned yet\n")
            start_ok = _FakeProcess(0, b"Started\n")
            now_running = _FakeProcess(0, b"Daemon status: running\nInstance name: win-cli\n")
            with (
                patch(
                    "asyncio.create_subprocess_exec",
                    new=AsyncMock(side_effect=[not_reg, start_ok, now_running]),
                ) as mock_exec,
                patch("pantheonmesh.remote_control._is_remote_control_serve_running", new=AsyncMock(return_value=False)),
            ):
                res_started = await ensure_remote_control_started(agy_settings)
            self.assertIsNotNone(res_started)
            self.assertTrue(res_started.running)
            self.assertEqual(mock_exec.await_count, 3)
            start_args = mock_exec.call_args_list[1].args
            self.assertEqual(
                start_args[1:],
                ("remote-control", "start", "--name", "win-cli", "--session"),
            )


if __name__ == "__main__":
    unittest.main()
