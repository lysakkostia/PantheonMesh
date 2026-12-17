"""Unit tests for REQ-FR-17 programmatic forum topic provisioning, profiles, context_files, and mute mode."""

from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.types import CallbackQuery, Chat, Message, User

from pantheonmesh import storage, topic_profiles
from pantheonmesh.agy_runner import AgyResult
from pantheonmesh.config import Settings
from pantheonmesh.handlers import create_router
from pantheonmesh.security import TopicMuteMiddleware
from pantheonmesh.topic_profiles import (
    build_context_files_prompt_block,
    parse_topic_create_args,
    resolve_topic_preset,
    validate_context_file_entry,
)


def _make_settings(
    data_dir: Path,
    allowed_root: Path,
    *,
    bot_token: str = "123456:SECRET_TEST_TOKEN",
    allowed_chat_id: int | None = -100500,
    bot_language: str = "uk",
) -> Settings:
    return Settings(
        BOT_TOKEN=bot_token,
        OWNER_USER_ID=100,
        ALLOWED_CHAT_ID=allowed_chat_id,
        AGY_PATH=Path("agy.exe"),
        DEFAULT_MODEL="gemini-4-hydrogen-medium",
        DEFAULT_MODE="",
        AGY_TIMEOUT="15m",
        MAX_PARALLEL=2,
        DATA_DIR=data_dir,
        ALLOWED_ROOTS=(allowed_root.resolve(), (data_dir / "topics").resolve()),
        ALLOWED_FILE_ROOTS=((data_dir / "topics").resolve(),),
        BOT_LANGUAGE=bot_language,
    )


def _get_message_handler(router: object, name: str):
    for handler in router.message.handlers:  # type: ignore[attr-defined]
        if handler.callback.__name__ == name:
            return handler.callback
    raise KeyError(f"Message handler {name} not found")


def _fake_message(
    text: str,
    *,
    chat_id: int = -100500,
    thread_id: int | None = 12,
    bot: MagicMock | None = None,
) -> MagicMock:
    status_msg = MagicMock()
    status_msg.edit_text = AsyncMock()

    fake_bot = bot or MagicMock()
    if bot is None:
        fake_bot.create_forum_topic = AsyncMock(
            return_value=SimpleNamespace(message_thread_id=777, name="Created")
        )
        fake_bot.edit_forum_topic = AsyncMock(return_value=True)
        fake_bot.close_forum_topic = AsyncMock(return_value=True)
        fake_bot.reopen_forum_topic = AsyncMock(return_value=True)

    msg = MagicMock()
    msg.text = text
    msg.from_user = SimpleNamespace(id=100)
    msg.chat = SimpleNamespace(id=chat_id, type="supergroup")
    msg.message_thread_id = thread_id
    msg.reply_to_message = None
    msg.bot = fake_bot
    msg.answer = AsyncMock(return_value=status_msg)
    msg.answer_document = AsyncMock()
    msg.answer_photo = AsyncMock()
    return msg


def _fake_real_message(text: str, chat_id: int = -100500, thread_id: int | None = 55) -> Message:
    user = User.model_construct(id=100, is_bot=False, first_name="Owner")
    chat = Chat.model_construct(id=chat_id, type="supergroup")
    return Message.model_construct(
        message_id=1,
        date=0,
        chat=chat,
        from_user=user,
        text=text,
        message_thread_id=thread_id,
    )


def _fake_real_callback(chat_id: int = -100500, thread_id: int | None = 55) -> CallbackQuery:
    user = User.model_construct(id=100, is_bot=False, first_name="Owner")
    chat = Chat.model_construct(id=chat_id, type="supergroup")
    msg = Message.model_construct(message_id=1, date=0, chat=chat, message_thread_id=thread_id)
    return CallbackQuery.model_construct(id="cb1", from_user=user, chat_instance="ci1", message=msg)


class TestTopicProfileStorage(unittest.IsolatedAsyncioTestCase):
    """Verify SQLite schema migration and persistence for bot_enabled and context_files."""

    async def test_migration_and_readonly_bot_enabled_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            settings = _make_settings(data_dir, Path(tmp))

            # Before DB exists: read-only lookup defaults to True and creates nothing
            self.assertTrue(await storage.get_topic_bot_enabled(settings, -100500, 999))
            self.assertFalse(settings.db_path.exists())

            # Simulate pre-REQ-FR-17 schema without bot_enabled and context_files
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
                        language TEXT NOT NULL DEFAULT '',
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (chat_id, thread_id)
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO topics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (-100500, 9, "Legacy", str(data_dir / "topics" / "t9"), "m1", "", "", "auto", 0, "", "2026-12-17"),
                )

            await storage.init_db(settings)
            migrated = await storage.get_topic(settings, -100500, 9)
            self.assertTrue(migrated.bot_enabled)
            self.assertEqual(migrated.context_files, ())

            # Unknown topic read-only lookup creates no row or directory
            self.assertTrue(await storage.get_topic_bot_enabled(settings, -100500, 404))
            self.assertFalse((data_dir / "topics" / "-100500_404").exists())

            updated = await storage.update_topic(
                settings,
                -100500,
                9,
                bot_enabled=False,
                context_files=("Ration.md", "shopping.md", "Ration.md"),
            )
            self.assertFalse(updated.bot_enabled)
            self.assertEqual(updated.context_files, ("Ration.md", "shopping.md"))
            self.assertFalse(await storage.get_topic_bot_enabled(settings, -100500, 9))


class TestTopicPresetsAndContextFiles(unittest.TestCase):
    """Verify presets, create-arg parsing, path sandboxing, and prompt block building."""

    def test_presets_and_create_arg_parsing(self) -> None:
        self.assertEqual(resolve_topic_preset("code").context_policy, "sticky")  # type: ignore[union-attr]
        self.assertEqual(resolve_topic_preset("btw").name, "quick")  # type: ignore[union-attr]
        self.assertFalse(resolve_topic_preset("silent").bot_enabled)  # type: ignore[union-attr]
        self.assertEqual(
            resolve_topic_preset("ration").context_files,  # type: ignore[union-attr]
            ("Ration.md", "shopping.md"),
        )
        self.assertIsNone(resolve_topic_preset("does-not-exist"))

        parsed = parse_topic_create_args('"Food Log" life --silent --context notes.md --project C:/proj')
        self.assertEqual(parsed.name, "Food Log")
        self.assertEqual(parsed.preset, "life")
        self.assertTrue(parsed.silent)
        self.assertEqual(parsed.project, "C:/proj")
        self.assertEqual(parsed.context_files, ("notes.md",))

        parsed_simple = parse_topic_create_args("QuickIdeas --silent")
        self.assertEqual(parsed_simple.name, "QuickIdeas")
        self.assertEqual(parsed_simple.preset, "")
        self.assertTrue(parsed_simple.silent)

    def test_context_file_validation_and_prompt_injection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "workspace"
            proj = root / "Life"
            proj.mkdir(parents=True)
            outside = Path(tmp) / "outside.md"
            outside.write_text("SECRET", encoding="utf-8")
            subdir = proj / "subdir"
            subdir.mkdir()

            ration = proj / "Ration.md"
            ration.write_text("Daily calories: 2200 kcal\nProtein: 160g\n", encoding="utf-8")
            big = proj / "Big.md"
            big.write_text("A" * 4000, encoding="utf-8")

            allowed_roots = (root.resolve(),)

            # Valid relative file (existing & not-yet-existing)
            norm_ration, err = validate_context_file_entry("Ration.md", proj, allowed_roots)
            self.assertIsNone(err)
            self.assertEqual(norm_ration, "Ration.md")

            norm_future, err = validate_context_file_entry("shopping.md", proj, allowed_roots)
            self.assertIsNone(err)
            self.assertEqual(norm_future, "shopping.md")

            # Traversal & outside & directory rejected
            bad_trav, err_trav = validate_context_file_entry("../../outside.md", proj, allowed_roots)
            self.assertIsNone(bad_trav)
            self.assertIsNotNone(err_trav)

            bad_out, err_out = validate_context_file_entry(str(outside), proj, allowed_roots)
            self.assertIsNone(bad_out)
            self.assertIsNotNone(err_out)

            bad_dir, err_dir = validate_context_file_entry("subdir", proj, allowed_roots)
            self.assertIsNone(bad_dir)
            self.assertIsNotNone(err_dir)

            # Prompt block skips missing & unsafe files fail-open and bounds output size
            block = build_context_files_prompt_block(
                ("Ration.md", "missing.md", "../../outside.md", "Big.md"),
                proj,
                allowed_roots,
                max_file_chars=200,
                max_total_chars=600,
                lang="en",
            )
            self.assertIn("Ration.md", block)
            self.assertIn("2200 kcal", block)
            self.assertNotIn("SECRET", block)
            self.assertNotIn("missing.md", block)
            self.assertIn("Big.md", block)
            self.assertLessEqual(len(block), 750)

            empty_block = build_context_files_prompt_block(("missing.md",), proj, allowed_roots)
            self.assertEqual(empty_block, "")


class TestTopicMuteMiddleware(unittest.IsolatedAsyncioTestCase):
    """Verify TopicMuteMiddleware silently drops all updates in muted threads except /unmute."""

    async def test_muted_topic_drops_everything_except_unmute(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _make_settings(Path(tmp) / "data", Path(tmp))
            await storage.init_db(settings)
            await storage.update_topic(settings, -100500, 55, bot_enabled=False)

            mw = TopicMuteMiddleware(settings)
            called: list[str] = []

            async def handler(event: object, data: dict) -> str:
                called.append(getattr(event, "text", "cb"))
                return "ok"

            # Muted thread 55: text, commands, callbacks dropped
            self.assertIsNone(await mw(handler, _fake_real_message("personal note", thread_id=55), {}))
            self.assertIsNone(await mw(handler, _fake_real_message("/status", thread_id=55), {}))
            self.assertIsNone(await mw(handler, _fake_real_message("/mute", thread_id=55), {}))
            self.assertIsNone(await mw(handler, _fake_real_callback(thread_id=55), {}))

            # Muted thread 55: /unmute and /unmute@bot allowed
            self.assertEqual(await mw(handler, _fake_real_message("/unmute", thread_id=55), {}), "ok")
            self.assertEqual(await mw(handler, _fake_real_message("/unmute@HermesMesh1bot", thread_id=55), {}), "ok")

            # Active thread 77: normal messages and callbacks pass through
            self.assertEqual(await mw(handler, _fake_real_message("hello", thread_id=77), {}), "ok")
            self.assertEqual(await mw(handler, _fake_real_callback(thread_id=77), {}), "ok")
            self.assertEqual(called, ["/unmute", "/unmute@HermesMesh1bot", "hello", "cb"])


class TestTopicHandlers(unittest.IsolatedAsyncioTestCase):
    """Verify /topic, /mute, /unmute, /status, and automatic context_files prompt injection."""

    async def test_topic_provisioning_rename_close_files_and_mute_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            life_dir = allowed_root / "Life"
            life_dir.mkdir(parents=True)
            (life_dir / "Ration.md").write_text("Goal: 2100 kcal\n", encoding="utf-8")
            outside_dir = tmp_path / "forbidden"
            outside_dir.mkdir()

            settings = _make_settings(tmp_path / "data", allowed_root)
            await storage.init_db(settings)
            router = create_router(settings)

            # 1. Invalid preset / outside project rejected BEFORE calling create_forum_topic
            msg_bad_preset = _fake_message("/topic create Bad badpreset")
            await _get_message_handler(router, "cmd_topic")(msg_bad_preset)
            msg_bad_preset.bot.create_forum_topic.assert_not_awaited()

            msg_bad_proj = _fake_message(f"/topic create Bad code --project {outside_dir}")
            await _get_message_handler(router, "cmd_topic")(msg_bad_proj)
            msg_bad_proj.bot.create_forum_topic.assert_not_awaited()

            # 2. /topic create with life preset + --project initializes TopicState
            msg_create = _fake_message(f'/topic create "Food Log" life --project "{life_dir}"')
            await _get_message_handler(router, "cmd_topic")(msg_create)
            msg_create.bot.create_forum_topic.assert_awaited_once_with(chat_id=-100500, name="Food Log")
            created = await storage.get_topic(settings, -100500, 777)
            self.assertEqual(created.title, "Food Log")
            self.assertEqual(Path(created.project_path).resolve(), life_dir.resolve())
            self.assertEqual(created.context_policy, "auto")
            self.assertTrue(created.bot_enabled)
            self.assertEqual(created.context_files, ("Ration.md", "shopping.md"))

            # 3. /topic create --silent creates a bot-free notes topic
            silent_bot = MagicMock()
            silent_bot.create_forum_topic = AsyncMock(
                return_value=SimpleNamespace(message_thread_id=888, name="My Notes")
            )
            msg_silent = _fake_message('/topic create "My Notes" --silent', bot=silent_bot)
            await _get_message_handler(router, "cmd_topic")(msg_silent)
            silent_topic = await storage.get_topic(settings, -100500, 888)
            self.assertFalse(silent_topic.bot_enabled)

            # 4. Prompt execution in thread 777 injects Ration.md on turn 1 AND follow-up turn 2
            res1 = AgyResult(ok=True, text="Logged", conversation_id="conv-life", duration=0.4, tokens=30, raw_error="")
            msg_p1 = _fake_message("Ate oatmeal", thread_id=777)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=res1)) as mock_p1:
                await _get_message_handler(router, "handle_prompt")(msg_p1)
            self.assertIn("Goal: 2100 kcal", mock_p1.call_args.kwargs["prompt"])

            msg_p2 = _fake_message("Ate chicken", thread_id=777)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=res1)) as mock_p2:
                await _get_message_handler(router, "handle_prompt")(msg_p2)
            self.assertIn("Goal: 2100 kcal", mock_p2.call_args.kwargs["prompt"])

            # 5. /topic attach, files, detach, rename, close, reopen
            msg_attach = _fake_message("/topic attach notes.md", thread_id=777)
            await _get_message_handler(router, "cmd_topic")(msg_attach)
            self.assertIn("notes.md", (await storage.get_topic(settings, -100500, 777)).context_files)

            msg_files = _fake_message("/topic files", thread_id=777)
            await _get_message_handler(router, "cmd_topic")(msg_files)
            self.assertIn("Ration.md", msg_files.answer.call_args.args[0])

            msg_detach = _fake_message("/topic detach notes.md", thread_id=777)
            await _get_message_handler(router, "cmd_topic")(msg_detach)
            self.assertNotIn("notes.md", (await storage.get_topic(settings, -100500, 777)).context_files)

            msg_rename = _fake_message("/topic rename Nutrition", thread_id=777)
            await _get_message_handler(router, "cmd_topic")(msg_rename)
            msg_rename.bot.edit_forum_topic.assert_awaited_once_with(
                chat_id=-100500, message_thread_id=777, name="Nutrition"
            )
            self.assertEqual((await storage.get_topic(settings, -100500, 777)).title, "Nutrition")

            # General topic cannot be renamed or closed
            msg_gen_close = _fake_message("/topic close", thread_id=None)
            await _get_message_handler(router, "cmd_topic")(msg_gen_close)
            msg_gen_close.bot.close_forum_topic.assert_not_awaited()

            msg_close = _fake_message("/topic close", thread_id=777)
            await _get_message_handler(router, "cmd_topic")(msg_close)
            msg_close.bot.close_forum_topic.assert_awaited_once_with(chat_id=-100500, message_thread_id=777)

            msg_reopen = _fake_message("/topic reopen", thread_id=777)
            await _get_message_handler(router, "cmd_topic")(msg_reopen)
            msg_reopen.bot.reopen_forum_topic.assert_awaited_once_with(chat_id=-100500, message_thread_id=777)

            # 6. /mute disables bot, handle_prompt stays silent, /status shows files & muted, /unmute re-enables
            msg_mute = _fake_message("/mute", thread_id=777)
            await _get_message_handler(router, "cmd_mute")(msg_mute)
            self.assertFalse((await storage.get_topic(settings, -100500, 777)).bot_enabled)

            msg_status = _fake_message("/status", thread_id=777)
            await _get_message_handler(router, "cmd_status")(msg_status)
            status_text = msg_status.answer.call_args.args[0]
            self.assertIn("Ration.md", status_text)
            self.assertIn("вимкнено", status_text.lower())

            msg_ignored = _fake_message("Note to self", thread_id=777)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock()) as mock_ignored:
                await _get_message_handler(router, "handle_prompt")(msg_ignored)
            mock_ignored.assert_not_awaited()
            msg_ignored.answer.assert_not_awaited()

            msg_unmute = _fake_message("/unmute", thread_id=777)
            await _get_message_handler(router, "cmd_unmute")(msg_unmute)
            self.assertTrue((await storage.get_topic(settings, -100500, 777)).bot_enabled)

            # 7. /plan injects context_files, bare /topic shows overview, preset & clear-files work
            msg_plan = _fake_message("/plan Plan tomorrow's meals", thread_id=777)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=res1)) as mock_plan:
                await _get_message_handler(router, "cmd_plan")(msg_plan)
            self.assertIn("Goal: 2100 kcal", mock_plan.call_args.kwargs["prompt"])

            msg_overview = _fake_message("/topic", thread_id=777)
            await _get_message_handler(router, "cmd_topic")(msg_overview)
            self.assertIn("Ration.md", msg_overview.answer.call_args.args[0])

            msg_preset = _fake_message("/topic preset code", thread_id=777)
            await _get_message_handler(router, "cmd_topic")(msg_preset)
            code_topic = await storage.get_topic(settings, -100500, 777)
            self.assertEqual(code_topic.context_policy, "sticky")
            self.assertEqual(code_topic.mode, "accept-edits")
            self.assertEqual(code_topic.context_files, ())

            await storage.update_topic(settings, -100500, 777, context_files=("Ration.md",))
            msg_clear = _fake_message("/topic clear-files", thread_id=777)
            await _get_message_handler(router, "cmd_topic")(msg_clear)
            self.assertEqual((await storage.get_topic(settings, -100500, 777)).context_files, ())

            # English UI check for /topic, /mute, /unmute
            await storage.update_topic(settings, -100500, 777, language="en")
            msg_mute_en = _fake_message("/mute", thread_id=777)
            await _get_message_handler(router, "cmd_mute")(msg_mute_en)
            self.assertIn("Bot muted", msg_mute_en.answer.call_args.args[0])
            msg_unmute_en = _fake_message("/unmute", thread_id=777)
            await _get_message_handler(router, "cmd_unmute")(msg_unmute_en)
            self.assertIn("Bot re-enabled", msg_unmute_en.answer.call_args.args[0])


class TestTopicProfilesCli(unittest.TestCase):
    """Verify standalone local CLI helper for creating and managing forum topics."""

    def test_cli_create_rename_close_and_mute(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            repo = allowed_root / "Sprint"
            repo.mkdir(parents=True)
            settings = _make_settings(tmp_path / "data", allowed_root, bot_language="en")

            create_resp = MagicMock()
            create_resp.read.return_value = json.dumps(
                {"ok": True, "result": {"message_thread_id": 912, "name": "Sprint 1"}}
            ).encode("utf-8")
            create_cm = MagicMock()
            create_cm.__enter__.return_value = create_resp
            create_cm.__exit__.return_value = False

            out = io.StringIO()
            err = io.StringIO()
            with (
                patch("pantheonmesh.topic_profiles.load_settings", return_value=settings),
                patch("urllib.request.urlopen", return_value=create_cm) as mock_open,
                redirect_stdout(out),
                redirect_stderr(err),
            ):
                code = topic_profiles.main(["create", "Sprint 1", "--preset", "code", "--project", str(repo)])

            self.assertEqual(code, 0, err.getvalue())
            self.assertIn("912", out.getvalue())
            self.assertNotIn("SECRET_TEST_TOKEN", out.getvalue())
            self.assertNotIn("SECRET_TEST_TOKEN", err.getvalue())
            req = mock_open.call_args.args[0]
            self.assertIn("/createForumTopic", req.full_url)
            self.assertEqual(json.loads(req.data.decode("utf-8"))["name"], "Sprint 1")

            topic = storage._get_topic_sync(settings, -100500, 912, None)
            self.assertEqual(topic.title, "Sprint 1")
            self.assertEqual(topic.context_policy, "sticky")
            self.assertEqual(topic.mode, "accept-edits")
            self.assertEqual(Path(topic.project_path).resolve(), repo.resolve())

            # CLI mute and unmute update SQLite locally without HTTP calls
            out_mute = io.StringIO()
            with (
                patch("pantheonmesh.topic_profiles.load_settings", return_value=settings),
                patch("urllib.request.urlopen") as mock_no_http,
                redirect_stdout(out_mute),
            ):
                self.assertEqual(topic_profiles.main(["mute", "912"]), 0)
                self.assertFalse(storage._get_topic_bot_enabled_sync(settings, -100500, 912))
                self.assertEqual(topic_profiles.main(["unmute", "912"]), 0)
                self.assertTrue(storage._get_topic_bot_enabled_sync(settings, -100500, 912))
                self.assertEqual(topic_profiles.main(["presets"]), 0)
            mock_no_http.assert_not_called()

            # CLI rename, close, reopen call Telegram Bot API and update SQLite
            ok_resp = MagicMock()
            ok_resp.read.return_value = b'{"ok": true, "result": true}'
            ok_cm = MagicMock()
            ok_cm.__enter__.return_value = ok_resp
            ok_cm.__exit__.return_value = False
            with (
                patch("pantheonmesh.topic_profiles.load_settings", return_value=settings),
                patch("urllib.request.urlopen", return_value=ok_cm) as mock_ops,
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(topic_profiles.main(["rename", "912", "Sprint 2"]), 0)
                self.assertEqual(storage._get_topic_sync(settings, -100500, 912, None).title, "Sprint 2")
                self.assertEqual(topic_profiles.main(["close", "912"]), 0)
                self.assertEqual(topic_profiles.main(["reopen", "912"]), 0)
            urls = [c.args[0].full_url for c in mock_ops.call_args_list]
            self.assertTrue(any("/editForumTopic" in u for u in urls))
            self.assertTrue(any("/closeForumTopic" in u for u in urls))
            self.assertTrue(any("/reopenForumTopic" in u for u in urls))

            # Missing BOT_TOKEN returns non-zero cleanly
            no_token_settings = _make_settings(tmp_path / "data_notok", allowed_root, bot_token="")
            err_buf = io.StringIO()
            with (
                patch("pantheonmesh.topic_profiles.load_settings", return_value=no_token_settings),
                redirect_stderr(err_buf),
            ):
                self.assertEqual(topic_profiles.main(["create", "Fail"]), 1)
            self.assertIn("BOT_TOKEN", err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
