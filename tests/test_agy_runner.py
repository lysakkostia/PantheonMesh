"""Unit tests for pantheonmesh.agy_runner."""

from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from pantheonmesh import agy_runner
from pantheonmesh.config import Settings


def _make_settings() -> Settings:
    return Settings(
        BOT_TOKEN="",
        OWNER_USER_ID=1,
        ALLOWED_CHAT_ID=-1001,
        AGY_PATH=Path("C:/fake/agy.exe"),
        DEFAULT_MODEL="gemini-4-hydrogen-medium",
        DEFAULT_MODE="",
        AGY_TIMEOUT="1s",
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


class TestAgyRunner(unittest.IsolatedAsyncioTestCase):
    """Verify JSON parsing, caching, argument passing, and timeout kills."""

    def setUp(self) -> None:
        agy_runner._models_cache = None

    def test_helpers(self) -> None:
        raw = "Starting...\nnot json\n{\"status\":\"SUCCESS\",\"response\":\"hi\"}\n"
        parsed = agy_runner._extract_last_json_line(raw)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["response"], "hi")
        self.assertIsNone(agy_runner._extract_last_json_line("plain text"))

        self.assertEqual(agy_runner._tail("abc", limit=10), "abc")
        self.assertEqual(agy_runner._tail("0123456789", limit=5), "…6789")

        lock1 = agy_runner.get_topic_lock(1, 2)
        lock2 = agy_runner.get_topic_lock(1, 2)
        self.assertIs(lock1, lock2)

    async def test_list_models_parses_and_caches(self) -> None:
        stdout = (
            "Fetching available models...\n"
            "gemini-4-neon-high\tGemini 4 Neon (High)\n"
            "claude-opus-5-5-medium\tClaude Opus 5.5 (Medium)\n"
        ).encode("utf-8")
        proc = _FakeProcess(0, stdout)
        settings = _make_settings()

        with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=proc)) as mock_exec:
            models_first = await agy_runner.list_models(settings)
            models_second = await agy_runner.list_models(settings)

        self.assertEqual(mock_exec.await_count, 1)
        self.assertEqual(
            models_first,
            [
                ("gemini-4-neon-high", "Gemini 4 Neon (High)"),
                ("claude-opus-5-5-medium", "Claude Opus 5.5 (Medium)"),
            ],
        )
        self.assertEqual(models_first, models_second)

    async def test_run_prompt_success_and_args(self) -> None:
        payload = json.dumps(
            {
                "conversation_id": "conv-abc",
                "status": "SUCCESS",
                "response": "Готово",
                "duration_seconds": 1.25,
                "usage": {
                    "total_tokens": 512,
                    "input_tokens": 412,
                    "output_tokens": 100,
                    "cache_read_tokens": 300,
                },
            }
        ).encode("utf-8")
        proc = _FakeProcess(0, b"log line\n" + payload + b"\n")
        settings = _make_settings()

        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            cwd_dir = Path(tmp) / "cwd"
            cwd_dir.mkdir()
            extra_dir = Path(tmp) / "desktop"
            extra_dir.mkdir()
            missing_dir = Path(tmp) / "does_not_exist"

            with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=proc)) as mock_exec:
                res = await agy_runner.run_prompt(
                    settings=settings,
                    prompt="Привіт",
                    cwd=cwd_dir,
                    model="gemini-4-hydrogen-low",
                    mode="plan",
                    conversation_id="prev-1",
                    add_dirs=(cwd_dir, extra_dir, missing_dir),
                    settings_override='{"effort":"high"}',
                )

        self.assertTrue(res.ok)
        self.assertEqual(res.text, "Готово")
        self.assertEqual(res.conversation_id, "conv-abc")
        self.assertEqual(res.tokens, 512)
        self.assertEqual(res.input_tokens, 412)
        self.assertEqual(res.output_tokens, 100)
        self.assertEqual(res.cache_read_tokens, 300)
        called_args = mock_exec.call_args.args
        self.assertIn("--mode", called_args)
        self.assertIn("plan", called_args)
        self.assertIn("--conversation", called_args)
        self.assertIn("prev-1", called_args)
        self.assertIn("--add-dir", called_args)
        self.assertIn(str(extra_dir.resolve()), called_args)
        self.assertNotIn(str(missing_dir), called_args)
        self.assertEqual(called_args.count("--add-dir"), 1)
        self.assertIn("--settings", called_args)
        self.assertIn('{"effort":"high"}', called_args)
        self.assertEqual(mock_exec.call_args.kwargs["env"]["PANTHEONMESH_ORIGIN"], "telegram")

    async def test_run_prompt_error_and_timeout_kill(self) -> None:
        settings = _make_settings()
        fail_proc = _FakeProcess(1, b"", b"boom error")
        with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=fail_proc)):
            res_fail = await agy_runner.run_prompt(settings, "hi", ".", "m1")
        self.assertFalse(res_fail.ok)
        self.assertIn("boom error", res_fail.raw_error)

        hanging_proc = _FakeProcess(0, b"")
        hanging_proc.returncode = None

        async def _hang() -> tuple[bytes, bytes]:
            await asyncio.sleep(10)
            return b"", b""

        hanging_proc.communicate = _hang  # type: ignore[method-assign]

        def _timeout_and_close(coro: object, timeout: float | None = None) -> None:
            close = getattr(coro, "close", None)
            if callable(close):
                close()
            raise asyncio.TimeoutError

        with (
            patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=hanging_proc)),
            patch("asyncio.wait_for", side_effect=_timeout_and_close),
        ):
            res_timeout = await agy_runner.run_prompt(settings, "hi", ".", "m1")

        self.assertFalse(res_timeout.ok)
        self.assertTrue(hanging_proc.killed)
        self.assertIn("Перевищено час очікування", res_timeout.raw_error)


if __name__ == "__main__":
    unittest.main()
