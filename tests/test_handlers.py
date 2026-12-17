"""Unit tests for hermesmesh.handlers."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.types import BufferedInputFile, Chat, Message

from hermesmesh.agy_runner import AgyResult
from hermesmesh.config import Settings
from hermesmesh.handlers import VALID_MODES, _is_within_allowed_roots, create_router, format_model_button_label
from hermesmesh.storage import get_topic, init_db


def _make_settings(data_dir: Path, allowed_root: Path) -> Settings:
    return Settings(
        BOT_TOKEN="",
        OWNER_USER_ID=100,
        ALLOWED_CHAT_ID=-100500,
        AGY_PATH=Path("agy.exe"),
        DEFAULT_MODEL="gemini-4-hydrogen-medium",
        DEFAULT_MODE="",
        AGY_TIMEOUT="15m",
        MAX_PARALLEL=2,
        DATA_DIR=data_dir,
        ALLOWED_ROOTS=(allowed_root.resolve(), (data_dir / "topics").resolve()),
    )


def _get_handler(router: object, name: str):
    for h in router.message.handlers:  # type: ignore[attr-defined]
        if h.callback.__name__ == name:
            return h.callback
    raise KeyError(f"Handler {name} not found")


def _fake_message(text: str, chat_id: int = -100500, thread_id: int | None = 12) -> MagicMock:
    status_msg = MagicMock()
    status_msg.edit_text = AsyncMock()

    msg = MagicMock()
    msg.text = text
    msg.from_user = SimpleNamespace(id=100)
    msg.chat = SimpleNamespace(id=chat_id, type="supergroup")
    msg.message_thread_id = thread_id
    msg.reply_to_message = None
    msg.answer = AsyncMock(return_value=status_msg)
    msg.answer_document = AsyncMock()
    return msg


class TestHandlers(unittest.IsolatedAsyncioTestCase):
    """Verify command validation, path sandboxing, and long output export."""

    def test_allowed_roots_blocks_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "workspace"
            root.mkdir()
            inside = root / "proj"
            inside.mkdir()
            outside = Path(tmp) / "outside"
            outside.mkdir()

            roots = (root.resolve(),)
            self.assertTrue(_is_within_allowed_roots(inside.resolve(), roots))
            self.assertFalse(_is_within_allowed_roots((root / ".." / "outside").resolve(), roots))
            self.assertEqual(VALID_MODES, frozenset({"plan", "accept-edits", "auto", "default"}))

    def test_real_message_answer_sets_thread_id(self) -> None:
        msg = Message.model_construct(
            message_id=1,
            date=0,
            chat=Chat.model_construct(id=-100500, type="supergroup"),
            message_thread_id=12,
            is_topic_message=True,
        )
        method = msg.answer("ok")
        self.assertEqual(method.message_thread_id, 12)

    def test_format_model_button_label(self) -> None:
        self.assertEqual(format_model_button_label("Gemini 4 Neon (High)"), "Neon (High)")
        self.assertEqual(format_model_button_label("Gemini 4 Hydrogen (Medium)", is_selected=True), "✓ Hydrogen (Med)")
        self.assertEqual(format_model_button_label("Claude Opus 5.5 (Medium)"), "Opus 5.5 (Med)")
        self.assertEqual(format_model_button_label("Claude Sonnet 5.5 (High)", is_selected=True), "✓ Sonnet 5.5 (High)")
        self.assertEqual(format_model_button_label("Orchestrator (Carbon)"), "Orch (Carbon)")

        samples = [
            "Gemini 4 Neon (High)",
            "Gemini 4 Neon (XHigh)",
            "Gemini 4 Hydrogen (XHigh)",
            "Gemini 4 Hydrogen (Medium)",
            "Orchestrator (Neon)",
            "Orchestrator (Carbon)",
            "Claude Opus 5.5 (Medium)",
            "Claude Sonnet 5.5 (High)",
        ]
        for sample in samples:
            self.assertLessEqual(len(format_model_button_label(sample, is_selected=True)), 19)

    async def test_commands_and_long_answer_document(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            repo_dir = allowed_root / "MyRepo"
            repo_dir.mkdir(parents=True)
            outside_dir = tmp_path / "secret"
            outside_dir.mkdir()

            settings = _make_settings(tmp_path / "data", allowed_root)
            await init_db(settings)
            router = create_router(settings)

            # /id
            msg_id = _fake_message("/id")
            await _get_handler(router, "cmd_id")(msg_id)
            self.assertIn("user_id: 100", msg_id.answer.call_args.args[0])
            self.assertNotIn("message_thread_id", msg_id.answer.call_args.kwargs)

            # /mode valid & invalid
            msg_mode_bad = _fake_message("/mode invalid")
            await _get_handler(router, "cmd_mode")(msg_mode_bad)
            self.assertIn("Неприпустимий режим", msg_mode_bad.answer.call_args.args[0])

            msg_mode_ok = _fake_message("/mode plan")
            await _get_handler(router, "cmd_mode")(msg_mode_ok)
            topic = await get_topic(settings, -100500, 12)
            self.assertEqual(topic.mode, "plan")

            # /project outside root rejected; inside root accepted
            msg_proj_bad = _fake_message(f"/project {outside_dir}")
            await _get_handler(router, "cmd_project")(msg_proj_bad)
            self.assertIn("всередині дозволених", msg_proj_bad.answer.call_args.args[0])

            msg_proj_ok = _fake_message(f"/project {repo_dir}")
            await _get_handler(router, "cmd_project")(msg_proj_ok)
            topic = await get_topic(settings, -100500, 12)
            self.assertEqual(Path(topic.project_path), repo_dir.resolve())

            # /status & /new
            msg_status = _fake_message("/status")
            await _get_handler(router, "cmd_status")(msg_status)
            self.assertIn("нова", msg_status.answer.call_args.args[0])

            msg_new = _fake_message("/new")
            await _get_handler(router, "cmd_new")(msg_new)
            self.assertIn("скинуто", msg_new.answer.call_args.args[0])

            # Long prompt response (> 3500 chars) exports answer.md
            long_body = "A" * 3600
            fake_result = AgyResult(
                ok=True,
                text=long_body,
                conversation_id="conv-long",
                duration=2.5,
                tokens=900,
                raw_error="",
            )
            msg_prompt = _fake_message("Зроби аналіз")
            with patch("hermesmesh.handlers.run_prompt", new=AsyncMock(return_value=fake_result)):
                await _get_handler(router, "handle_prompt")(msg_prompt)

            status_msg = msg_prompt.answer.return_value
            status_msg.edit_text.assert_awaited_once()
            self.assertIn("answer.md", status_msg.edit_text.call_args.args[0])
            msg_prompt.answer_document.assert_awaited_once()
            self.assertNotIn("message_thread_id", msg_prompt.answer_document.call_args.kwargs)
            doc_arg = msg_prompt.answer_document.call_args.args[0]
            self.assertIsInstance(doc_arg, BufferedInputFile)
            self.assertEqual(doc_arg.filename, "answer.md")


if __name__ == "__main__":
    unittest.main()
