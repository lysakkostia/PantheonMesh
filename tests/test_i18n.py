"""Unit tests for REQ-FR-22 i18n catalog, /lang command, localized command registration, and notify_hook."""

from __future__ import annotations

import json
import logging
import sqlite3
import string
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.types import BotCommandScopeAllGroupChats, BotCommandScopeChat

from pantheonmesh import notify_hook, storage
from pantheonmesh.__main__ import register_bot_commands
from pantheonmesh.agy_runner import AgyResult
from pantheonmesh.config import Settings
from pantheonmesh.handlers import create_router
from pantheonmesh.i18n import (
    CATALOG,
    COMMAND_ORDER,
    DEFAULT_LANGUAGE,
    SUPPORTED_LANGUAGES,
    build_language_hint,
    build_language_markup,
    get_bot_commands,
    normalize_language,
    resolve_topic_language,
    t,
)
from pantheonmesh.remote_control import RemoteControlStatus


def _placeholders(template: str) -> set[str]:
    formatter = string.Formatter()
    return {
        field_name
        for _, field_name, _, _ in formatter.parse(template)
        if field_name is not None
    }


def _make_settings(
    data_dir: Path,
    allowed_root: Path,
    *,
    bot_language: str = "uk",
    prompt_language_hint: bool = True,
    file_roots: tuple[Path, ...] = (),
    remote_instance_id: str = "inst-77",
) -> Settings:
    return Settings(
        BOT_TOKEN="123456:FAKE_TOKEN",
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
        BOT_LANGUAGE=bot_language,
        PROMPT_LANGUAGE_HINT=prompt_language_hint,
    )


def _get_message_handler(router: object, name: str):
    for handler in router.message.handlers:  # type: ignore[attr-defined]
        if handler.callback.__name__ == name:
            return handler.callback
    raise KeyError(f"Message handler {name} not found")


def _get_callback_handler(router: object, name: str):
    for handler in router.callback_query.handlers:  # type: ignore[attr-defined]
        if handler.callback.__name__ == name:
            return handler.callback
    raise KeyError(f"Callback handler {name} not found")


def _fake_message(text: str, chat_id: int = -100500, thread_id: int | None = 88) -> MagicMock:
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


def _fake_callback(data: str, chat_id: int = -100500, thread_id: int | None = 88) -> MagicMock:
    cb_msg = _fake_message("", chat_id=chat_id, thread_id=thread_id)
    cb_msg.edit_text = AsyncMock()
    cb_msg.edit_reply_markup = AsyncMock()

    cb = MagicMock()
    cb.data = data
    cb.message = cb_msg
    cb.from_user = SimpleNamespace(id=100)
    cb.answer = AsyncMock()
    return cb


class TestI18nCatalog(unittest.TestCase):
    """Verify uk/en catalog parity, placeholder consistency, markup constraints, and command menus."""

    def test_uk_and_en_catalogs_have_identical_keys_and_placeholders(self) -> None:
        self.assertEqual(set(CATALOG.keys()), set(SUPPORTED_LANGUAGES))
        uk_keys = set(CATALOG["uk"].keys())
        en_keys = set(CATALOG["en"].keys())
        self.assertEqual(uk_keys, en_keys)

        for key in sorted(uk_keys):
            uk_val = CATALOG["uk"][key]
            en_val = CATALOG["en"][key]
            self.assertTrue(uk_val, f"Empty uk string for key {key}")
            self.assertTrue(en_val, f"Empty en string for key {key}")
            self.assertEqual(
                _placeholders(uk_val),
                _placeholders(en_val),
                f"Placeholder mismatch for key {key}",
            )

    def test_helpers_commands_and_markup(self) -> None:
        self.assertEqual(normalize_language("EN"), "en")
        self.assertEqual(normalize_language("uk"), "uk")
        self.assertEqual(normalize_language("de", fallback="en"), "en")
        self.assertEqual(normalize_language(None), DEFAULT_LANGUAGE)

        self.assertEqual(resolve_topic_language("", "en"), "en")
        self.assertEqual(resolve_topic_language("uk", "en"), "uk")
        self.assertEqual(resolve_topic_language("invalid", "en"), "en")

        self.assertEqual(t("missing.key", "en"), "missing.key")
        self.assertIn("Model:", t("model.selected", "en", name="Neon", model_id="m1"))

        uk_cmds = get_bot_commands("uk")
        en_cmds = get_bot_commands("en")
        self.assertEqual([c.command for c in uk_cmds], list(COMMAND_ORDER))
        self.assertEqual([c.command for c in en_cmds], list(COMMAND_ORDER))
        self.assertEqual(len(uk_cmds), len(COMMAND_ORDER))
        for uk_c, en_c in zip(uk_cmds, en_cmds, strict=True):
            self.assertNotEqual(uk_c.description, en_c.description)

        markup = build_language_markup("en")
        buttons = markup.inline_keyboard[0]
        self.assertEqual(len(buttons), 2)
        self.assertEqual(buttons[0].text, "🇺🇦 Українська")
        self.assertEqual(buttons[1].text, "✓ 🇬🇧 English")
        for btn in buttons:
            self.assertLessEqual(len(btn.text), 19)
            assert btn.callback_data is not None
            self.assertLessEqual(len(btn.callback_data.encode("utf-8")), 64)

        self.assertIn("English", build_language_hint("en"))
        self.assertIn("українська", build_language_hint("uk"))


class TestI18nBotIntegration(unittest.IsolatedAsyncioTestCase):
    """Verify command registration, storage migration, /lang handlers, and localized notify_hook."""

    async def test_register_bot_commands_registers_uk_and_en(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _make_settings(Path(tmp) / "data", Path(tmp), bot_language="en")
            fake_bot = MagicMock()
            fake_bot.set_my_commands = AsyncMock()
            logger = logging.getLogger("test_i18n")

            await register_bot_commands(fake_bot, settings, logger)

            calls = fake_bot.set_my_commands.call_args_list
            self.assertEqual(len(calls), 9)

            default_call = calls[0]
            self.assertEqual(default_call.args[0][0].description, "Show user_id, chat_id, and thread_id")
            self.assertNotIn("language_code", default_call.kwargs)

            lang_codes_seen = [c.kwargs.get("language_code") for c in calls]
            self.assertEqual(lang_codes_seen.count("uk"), 3)
            self.assertEqual(lang_codes_seen.count("en"), 3)
            self.assertTrue(any(isinstance(c.kwargs.get("scope"), BotCommandScopeAllGroupChats) for c in calls))
            self.assertTrue(any(isinstance(c.kwargs.get("scope"), BotCommandScopeChat) for c in calls))

    async def test_storage_language_migration_and_readonly_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            settings = _make_settings(data_dir, Path(tmp))

            # Before DB exists: read-only lookup returns "" and creates nothing
            self.assertEqual(await storage.get_topic_language(settings, -100500, 999), "")
            self.assertFalse(settings.db_path.exists())

            # Simulate pre-REQ-FR-22 topics table without `language` column
            data_dir.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(settings.db_path)) as conn, conn:
                conn.execute(
                    """
                    CREATE TABLE topics (
                        chat_id INTEGER NOT NULL,
                        thread_id INTEGER NOT NULL,
                        title TEXT NOT NULL DEFAULT '',
                        project_path TEXT NOT NULL,
                        model TEXT NOT NULL,
                        mode TEXT NOT NULL DEFAULT '',
                        conversation_id TEXT NOT NULL DEFAULT '',
                        context_policy TEXT NOT NULL DEFAULT 'auto',
                        last_tokens INTEGER NOT NULL DEFAULT 0,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (chat_id, thread_id)
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO topics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (-100500, 5, "Legacy", str(data_dir / "topics" / "t5"), "m1", "", "", "auto", 0, "2026-12-17"),
                )

            await storage.init_db(settings)
            migrated = await storage.get_topic(settings, -100500, 5)
            self.assertEqual(migrated.language, "")

            # Unknown topic lookup does not create a row or directory
            self.assertEqual(await storage.get_topic_language(settings, -100500, 404), "")
            self.assertFalse((data_dir / "topics" / "-100500_404").exists())

            updated = await storage.update_topic(settings, -100500, 5, language="en")
            self.assertEqual(updated.language, "en")
            self.assertEqual(await storage.get_topic_language(settings, -100500, 5), "en")

    async def test_lang_command_callbacks_and_english_handlers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            repo = allowed_root / "Repo"
            repo.mkdir(parents=True)
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True, capture_output=True)
            note = repo / "note.txt"
            note.write_text("hello", encoding="utf-8")
            subprocess.run(["git", "add", "note.txt"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
            note.write_text("changed", encoding="utf-8")

            settings = _make_settings(tmp_path / "data", allowed_root, bot_language="uk", prompt_language_hint=True)
            await storage.init_db(settings)
            router = create_router(settings)

            # Bare /lang shows inherited default and inline keyboard
            msg_lang = _fake_message("/lang", thread_id=88)
            await _get_message_handler(router, "cmd_lang")(msg_lang)
            self.assertIn("за замовчуванням", msg_lang.answer.call_args.args[0])
            self.assertIsNotNone(msg_lang.answer.call_args.kwargs.get("reply_markup"))

            # /lang invalid
            msg_bad = _fake_message("/lang es", thread_id=88)
            await _get_message_handler(router, "cmd_lang")(msg_bad)
            self.assertIn("Неприпустима мова", msg_bad.answer.call_args.args[0])

            # /lang en switches topic to English
            msg_en = _fake_message("/lang en", thread_id=88)
            await _get_message_handler(router, "cmd_lang")(msg_en)
            self.assertIn("Topic language changed to: English (en)", msg_en.answer.call_args.args[0])

            # /help, /status, /mode, /project, /context, /web, /ls, /git_status, /diff, /list, /send in English
            msg_help = _fake_message("/help", thread_id=88)
            await _get_message_handler(router, "cmd_help")(msg_help)
            self.assertIn("Commands:", msg_help.answer.call_args.args[0])
            self.assertIn("/lang [uk|en|default]", msg_help.answer.call_args.args[0])

            msg_proj = _fake_message(f"/project {repo}", thread_id=88)
            await _get_message_handler(router, "cmd_project")(msg_proj)
            self.assertIn("Topic folder changed to", msg_proj.answer.call_args.args[0])

            msg_mode_bad = _fake_message("/mode bad", thread_id=88)
            await _get_message_handler(router, "cmd_mode")(msg_mode_bad)
            self.assertIn("Invalid mode.", msg_mode_bad.answer.call_args.args[0])

            msg_status = _fake_message("/status", thread_id=88)
            await _get_message_handler(router, "cmd_status")(msg_status)
            status_text = msg_status.answer.call_args.args[0]
            self.assertIn("Language: English", status_text)
            self.assertIn("State: idle", status_text)

            msg_ctx = _fake_message("/context", thread_id=88)
            await _get_message_handler(router, "cmd_context")(msg_ctx)
            self.assertIn("Topic context policy:", msg_ctx.answer.call_args.args[0])

            msg_ls = _fake_message("/ls", thread_id=88)
            await _get_message_handler(router, "cmd_ls")(msg_ls)
            self.assertIn("Recent files:", msg_ls.answer.call_args.args[0])

            msg_diff = _fake_message("/diff", thread_id=88)
            await _get_message_handler(router, "cmd_diff")(msg_diff)
            self.assertIn("changed", msg_diff.answer.call_args.args[0])

            msg_list = _fake_message("/list add Milk", thread_id=88)
            await _get_message_handler(router, "cmd_list")(msg_list)
            self.assertIn("Added to shopping.md", msg_list.answer.call_args.args[0])

            msg_send_miss = _fake_message("/send nonexistent_xyz", thread_id=88)
            await _get_message_handler(router, "cmd_send")(msg_send_miss)
            self.assertIn("No file matching", msg_send_miss.answer.call_args.args[0])

            fake_rc = RemoteControlStatus(registered=True, running=True, instance_name="win-cli", raw_output="")
            msg_web = _fake_message("/web", thread_id=88)
            with patch("pantheonmesh.handlers.get_remote_control_status", new=AsyncMock(return_value=fake_rc)):
                await _get_message_handler(router, "cmd_web")(msg_web)
            self.assertIn("Remote Control daemon: running", msg_web.answer.call_args.args[0])
            self.assertEqual(msg_web.answer.call_args.kwargs["reply_markup"].inline_keyboard[0][0].text, "🌐 Open in Web")

            # /plan and /cancel in English
            plan_res = AgyResult(ok=True, text="1. Step one", conversation_id="conv-en", duration=1.0, tokens=50, raw_error="")
            msg_plan = _fake_message("/plan Build feature", thread_id=88)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=plan_res)) as mock_plan_run:
                await _get_message_handler(router, "cmd_plan")(msg_plan)
            self.assertIn("Default response language: English", mock_plan_run.call_args.kwargs["prompt"])
            plan_markup = msg_plan.answer.return_value.edit_text.call_args.kwargs["reply_markup"]
            btn_texts = [b.text for row in plan_markup.inline_keyboard for b in row]
            self.assertEqual(btn_texts, ["✅ Execute", "✏️ Revise", "❌ Cancel", "🌐 Open in Web"])

            msg_cancel = _fake_message("/cancel", thread_id=88)
            await _get_message_handler(router, "cmd_cancel")(msg_cancel)
            self.assertEqual(msg_cancel.answer.call_args.args[0], "❌ Plan cancelled.")

            # Turn 1 injects English hint; Turn 2 (resuming conv-en) does NOT
            msg_new = _fake_message("/new", thread_id=88)
            await _get_message_handler(router, "cmd_new")(msg_new)
            self.assertIn("Conversation session reset", msg_new.answer.call_args.args[0])

            res_t1 = AgyResult(ok=True, text="Done", conversation_id="conv-1", duration=0.5, tokens=40, raw_error="")
            msg_t1 = _fake_message("Hello", thread_id=88)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=res_t1)) as mock_t1:
                await _get_message_handler(router, "handle_prompt")(msg_t1)
            self.assertIn("Default response language: English", mock_t1.call_args.kwargs["prompt"])
            self.assertIn("PantheonMesh system hint", mock_t1.call_args.kwargs["prompt"])

            res_t2 = AgyResult(ok=True, text="Next", conversation_id="conv-1", duration=0.5, tokens=40, raw_error="")
            msg_t2 = _fake_message("Follow up", thread_id=88)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=res_t2)) as mock_t2:
                await _get_message_handler(router, "handle_prompt")(msg_t2)
            self.assertEqual(mock_t2.call_args.kwargs["prompt"], "Follow up")

            # Callback lang:uk switches back to Ukrainian, /lang default resets override
            cb_uk = _fake_callback("lang:uk", thread_id=88)
            await _get_callback_handler(router, "cb_lang")(cb_uk)
            self.assertEqual((await storage.get_topic(settings, -100500, 88)).language, "uk")
            self.assertIn("Мову теми змінено", cb_uk.message.edit_text.call_args.args[0])

            msg_def = _fake_message("/lang default", thread_id=88)
            await _get_message_handler(router, "cmd_lang")(msg_def)
            self.assertEqual((await storage.get_topic(settings, -100500, 88)).language, "")
            self.assertIn("скинуто до глобальної", msg_def.answer.call_args.args[0])

            # PROMPT_LANGUAGE_HINT=False suppresses turn-1 language hint
            no_hint_settings = _make_settings(
                tmp_path / "data_no_hint",
                allowed_root,
                bot_language="en",
                prompt_language_hint=False,
            )
            await storage.init_db(no_hint_settings)
            no_hint_router = create_router(no_hint_settings)
            msg_nh = _fake_message("Hi", thread_id=99)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=res_t1)) as mock_nh:
                await _get_message_handler(no_hint_router, "handle_prompt")(msg_nh)
            self.assertNotIn("Default response language", mock_nh.call_args.kwargs["prompt"])

    def test_notify_hook_english_localization_and_topic_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            data_dir = tmp_path / "data"
            en_settings = _make_settings(data_dir, tmp_path, bot_language="en")
            storage._init_db_sync(en_settings)
            storage._update_topic_sync(en_settings, -100500, 33, language="en")

            en_stop = notify_hook.format_notification_text(
                {
                    "hookEventName": "Stop",
                    "cwd": r"S:\programiren\PantheonMesh",
                    "terminationReason": "NO_TOOL_CALL",
                    "lastUserInput": "Check CI",
                },
                surface="cli",
                machine_name="KOSTIAKOMP",
                lang="en",
            )
            self.assertIn("Done · waiting for input", en_stop)

            uk_settings_en_topic = _make_settings(data_dir, tmp_path, bot_language="uk")
            payload = {
                "hookEventName": "Stop",
                "conversationId": "conv-en-topic",
                "transcriptPath": r"C:\Users\u\.gemini\antigravity\brain\1\transcript.jsonl",
                "cwd": r"S:\programiren\PantheonMesh",
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
            }
            fake_resp = MagicMock()
            fake_resp.read.return_value = b'{"ok": true}'
            fake_cm = MagicMock()
            fake_cm.__enter__.return_value = fake_resp
            fake_cm.__exit__.return_value = False

            with (
                patch("urllib.request.urlopen", return_value=fake_cm) as mock_open,
                patch("pantheonmesh.notify_hook.fetch_quota_summary", return_value=""),
            ):
                # Route to thread 33 (which has language="en") via NOTIFY_THREAD_ID=33
                routed_settings = Settings(
                    **{**uk_settings_en_topic.__dict__, "NOTIFY_THREAD_ID": 33}
                )
                _, sent = notify_hook.handle_hook_payload(payload, settings=routed_settings, env={})

            self.assertTrue(sent)
            body = json.loads(mock_open.call_args.args[0].data.decode("utf-8"))
            self.assertIn("Done · waiting for input", body["text"])
            self.assertEqual(body["reply_markup"]["inline_keyboard"][0][0]["text"], "🌐 Open in Web")

            # create_notify_topic defaults to "🔔 Queue" when BOT_LANGUAGE="en"
            topic_resp = MagicMock()
            topic_resp.read.return_value = json.dumps(
                {"ok": True, "result": {"message_thread_id": 888, "name": "🔔 Queue"}}
            ).encode("utf-8")
            topic_cm = MagicMock()
            topic_cm.__enter__.return_value = topic_resp
            topic_cm.__exit__.return_value = False
            with patch("urllib.request.urlopen", return_value=topic_cm) as mock_topic:
                tid = notify_hook.create_notify_topic(en_settings)
            self.assertEqual(tid, 888)
            self.assertEqual(json.loads(mock_topic.call_args.args[0].data.decode("utf-8"))["name"], "🔔 Queue")


if __name__ == "__main__":
    unittest.main()
