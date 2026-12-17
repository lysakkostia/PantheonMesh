"""Unit tests for pantheonmesh.handlers."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.types import BufferedInputFile, Chat, FSInputFile, Message

from pantheonmesh.agy_runner import AgyResult
from pantheonmesh.config import Settings
from pantheonmesh.handlers import VALID_MODES, _is_within_allowed_roots, create_router, format_model_button_label
from pantheonmesh.remote_control import RemoteControlStatus
from pantheonmesh.storage import get_topic, init_db


def _make_settings(
    data_dir: Path,
    allowed_root: Path,
    file_roots: tuple[Path, ...] = (),
    remote_instance_id: str = "",
) -> Settings:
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
        ALLOWED_FILE_ROOTS=file_roots + ((data_dir / "topics").resolve(),),
        REMOTE_CONTROL_INSTANCE_ID=remote_instance_id,
        REMOTE_CONTROL_NAME="win-cli",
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
    msg.answer_photo = AsyncMock()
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
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=fake_result)):
                await _get_handler(router, "handle_prompt")(msg_prompt)

            status_msg = msg_prompt.answer.return_value
            status_msg.edit_text.assert_awaited_once()
            self.assertIn("answer.md", status_msg.edit_text.call_args.args[0])
            msg_prompt.answer_document.assert_awaited_once()
            self.assertNotIn("message_thread_id", msg_prompt.answer_document.call_args.kwargs)
            doc_arg = msg_prompt.answer_document.call_args.args[0]
            self.assertIsInstance(doc_arg, BufferedInputFile)
            self.assertEqual(doc_arg.filename, "answer.md")

    async def test_send_command_and_agent_photo_directive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            allowed_root.mkdir()
            desktop_dir = tmp_path / "Desktop"
            desktop_dir.mkdir()
            outside_dir = tmp_path / "secret"
            outside_dir.mkdir()

            penguin_png = desktop_dir / "penguin_cartoon.png"
            penguin_png.write_bytes(b"\x89PNG\r\n\x1a\n")
            notes_txt = desktop_dir / "notes.txt"
            notes_txt.write_text("hello", encoding="utf-8")
            secret_file = outside_dir / "pass.txt"
            secret_file.write_text("secret", encoding="utf-8")

            settings = _make_settings(tmp_path / "data", allowed_root, file_roots=(desktop_dir.resolve(),))
            await init_db(settings)
            router = create_router(settings)

            # /send exact photo
            msg_photo = _fake_message(f"/send {penguin_png}")
            await _get_handler(router, "cmd_send")(msg_photo)
            msg_photo.answer_photo.assert_awaited_once()
            self.assertNotIn("message_thread_id", msg_photo.answer_photo.call_args.kwargs)
            self.assertIsInstance(msg_photo.answer_photo.call_args.args[0], FSInputFile)

            # /send exact document
            msg_doc = _fake_message(f"/send {notes_txt}")
            await _get_handler(router, "cmd_send")(msg_doc)
            msg_doc.answer_document.assert_awaited_once()
            self.assertNotIn("message_thread_id", msg_doc.answer_document.call_args.kwargs)

            # /send by query substring
            msg_query = _fake_message("/send penguin")
            await _get_handler(router, "cmd_send")(msg_query)
            msg_query.answer_photo.assert_awaited_once()

            # /send outside whitelist rejected
            msg_denied = _fake_message(f"/send {secret_file}")
            await _get_handler(router, "cmd_send")(msg_denied)
            self.assertIn("заборонено", msg_denied.answer.call_args.args[0])

            # Agent prompt returning [SEND_PHOTO: ...] directive
            fake_result = AgyResult(
                ok=True,
                text=f"Ось твій пінгвін!\n[SEND_PHOTO: {penguin_png}]",
                conversation_id="conv-photo",
                duration=1.2,
                tokens=100,
                raw_error="",
            )
            msg_prompt = _fake_message("скинь фото пінгвіна")
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=fake_result)) as mock_run:
                await _get_handler(router, "handle_prompt")(msg_prompt)

            self.assertIn("add_dirs", mock_run.call_args.kwargs)
            status_msg = msg_prompt.answer.return_value
            edited_text = status_msg.edit_text.call_args.args[0]
            self.assertIn("Ось твій пінгвін!", edited_text)
            self.assertNotIn("[SEND_PHOTO:", edited_text)
            msg_prompt.answer_photo.assert_awaited_once()
            self.assertNotIn("message_thread_id", msg_prompt.answer_photo.call_args.kwargs)
            reply_markup = status_msg.edit_text.call_args.kwargs.get("reply_markup")
            self.assertIsNotNone(reply_markup)
            self.assertEqual(reply_markup.inline_keyboard[0][0].text, "🌐 Відкрити в Web")

    async def test_web_command_returns_status_and_button(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            allowed_root.mkdir()
            settings = _make_settings(tmp_path / "data", allowed_root, remote_instance_id="inst-77")
            await init_db(settings)
            router = create_router(settings)

            msg_web = _fake_message("/web")
            fake_rc = RemoteControlStatus(registered=True, running=True, instance_name="win-cli", raw_output="")
            with patch("pantheonmesh.handlers.get_remote_control_status", new=AsyncMock(return_value=fake_rc)):
                await _get_handler(router, "cmd_web")(msg_web)

            text = msg_web.answer.call_args.args[0]
            self.assertIn("win-cli", text)
            markup = msg_web.answer.call_args.kwargs.get("reply_markup")
            self.assertIsNotNone(markup)
            self.assertEqual(markup.inline_keyboard[0][0].text, "🌐 Відкрити в Web")


if __name__ == "__main__":
    unittest.main()
