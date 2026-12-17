"""Unit tests for REQ-FR-16 context optimization, lifecycle policies, and Telegram fast paths."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.types import FSInputFile

from pantheonmesh.agy_runner import AgyResult
from pantheonmesh.config import Settings
from pantheonmesh.context_hooks import (
    apply_list_shortcut,
    build_context_policy_markup,
    build_first_turn_enrichment,
    build_ls_markup,
    build_response_markup,
    build_workspace_snapshot,
    collect_recent_files,
    evaluate_context_policy,
    format_recent_files_index,
    format_usage_footer,
    get_git_diff_summary,
    get_git_status_summary,
    is_git_repo,
    sanitize_agent_output,
)
from pantheonmesh.handlers import create_router
from pantheonmesh.storage import TopicState, get_topic, init_db, update_topic


def _make_settings(
    data_dir: Path,
    allowed_root: Path,
    *,
    file_roots: tuple[Path, ...] = (),
    default_context_policy: str = "auto",
    idle_minutes: int = 120,
    max_tokens: int = 120000,
    post_run_git_status: bool = True,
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
        REMOTE_CONTROL_INSTANCE_ID="inst-77",
        REMOTE_CONTROL_NAME="win-cli",
        DEFAULT_CONTEXT_POLICY=default_context_policy,
        CONTEXT_AUTO_IDLE_MINUTES=idle_minutes,
        CONTEXT_AUTO_MAX_TOKENS=max_tokens,
        POST_RUN_GIT_STATUS=post_run_git_status,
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


def _fake_message(text: str, chat_id: int = -100500, thread_id: int | None = 50) -> MagicMock:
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


def _fake_callback(data: str, chat_id: int = -100500, thread_id: int | None = 50) -> MagicMock:
    cb_msg = _fake_message("", chat_id=chat_id, thread_id=thread_id)
    cb_msg.edit_text = AsyncMock()
    cb_msg.edit_reply_markup = AsyncMock()

    cb = MagicMock()
    cb.data = data
    cb.message = cb_msg
    cb.from_user = SimpleNamespace(id=100)
    cb.answer = AsyncMock()
    return cb


class TestContextHooksCore(unittest.TestCase):
    """Verify deterministic file indexing, git inspection, list shortcuts, sanitization, and policies."""

    def test_collect_recent_files_and_format_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "workspace"
            root.mkdir()
            (root / ".git").mkdir()
            (root / ".git" / "HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
            (root / ".venv").mkdir()
            (root / ".venv" / "pyvenv.cfg").write_text("home = x", encoding="utf-8")
            (root / "node_modules").mkdir()
            (root / "node_modules" / "pkg.json").write_text("{}", encoding="utf-8")

            old_file = root / "old.txt"
            old_file.write_text("old", encoding="utf-8")
            os.utime(old_file, (1_000_000, 1_000_000))

            sub = root / "docs"
            sub.mkdir()
            new_file = sub / "latest_report.md"
            new_file.write_text("# Report", encoding="utf-8")
            os.utime(new_file, (2_000_000, 2_000_000))

            deep = root / "a" / "b" / "c" / "d"
            deep.mkdir(parents=True)
            too_deep = deep / "hidden_deep.txt"
            too_deep.write_text("deep", encoding="utf-8")

            entries = collect_recent_files((root,), limit=5, max_depth=3)
            names = [entry.path.name for entry in entries]
            self.assertEqual(names, ["latest_report.md", "old.txt"])
            self.assertNotIn("HEAD", names)
            self.assertNotIn("pyvenv.cfg", names)
            self.assertNotIn("pkg.json", names)
            self.assertNotIn("hidden_deep.txt", names)

            filtered = collect_recent_files((root,), limit=5, max_depth=3, query="report")
            self.assertEqual([e.path.name for e in filtered], ["latest_report.md"])

            rendered = format_recent_files_index(entries, max_chars=500)
            self.assertIn("latest_report.md", rendered)
            self.assertIn("old.txt", rendered)

            markup = build_ls_markup(entries)
            buttons = [btn for row in markup.inline_keyboard for btn in row]
            self.assertEqual([b.callback_data for b in buttons], ["ls:0", "ls:1"])
            for btn in buttons:
                assert btn.callback_data is not None
                self.assertLessEqual(len(btn.callback_data.encode("utf-8")), 64)

    def test_git_inspection_and_workspace_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            non_git = root / "plain"
            non_git.mkdir()
            (non_git / "README.md").write_text("# Plain", encoding="utf-8")
            (non_git / "note.txt").write_text("hello", encoding="utf-8")

            self.assertFalse(is_git_repo(non_git))
            plain_status = get_git_status_summary(non_git)
            self.assertFalse(plain_status.is_repo)
            self.assertIn("Не є git-репозиторієм", plain_status.summary_line)
            self.assertIn("Не є git-репозиторієм", get_git_diff_summary(non_git))

            snapshot_plain = build_workspace_snapshot(non_git, max_files=5)
            self.assertIn("README.md", snapshot_plain)
            self.assertIn("note.txt", snapshot_plain)

            git_dir = root / "repo"
            git_dir.mkdir()
            subprocess.run(["git", "init"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=git_dir, check=True, capture_output=True)
            tracked = git_dir / "app.py"
            tracked.write_text("print('v1')\n", encoding="utf-8")
            subprocess.run(["git", "add", "app.py"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=git_dir, check=True, capture_output=True)

            tracked.write_text("print('v2')\n", encoding="utf-8")
            (git_dir / "spec").mkdir()
            (git_dir / "spec" / "srs.md").write_text("# SRS", encoding="utf-8")

            self.assertTrue(is_git_repo(git_dir))
            status = get_git_status_summary(git_dir)
            self.assertTrue(status.is_repo)
            self.assertGreaterEqual(status.dirty_count, 1)
            self.assertIn("app.py", status.raw_output)

            diff_stat = get_git_diff_summary(git_dir, stat_only=True)
            self.assertIn("app.py", diff_stat)
            diff_full = get_git_diff_summary(git_dir, stat_only=False)
            self.assertIn("v2", diff_full)

            snapshot_git = build_workspace_snapshot(git_dir)
            self.assertIn("spec/srs.md", snapshot_git)
            self.assertIn("git:", snapshot_git.lower())

    def test_apply_list_shortcut_and_sandbox(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "notes"
            project.mkdir()

            ok_add, out_add = apply_list_shortcut(project, filename="shopping.md", action="add", item_text="Milk 2L")
            self.assertTrue(ok_add)
            self.assertIn("- [ ] Milk 2L", out_add)

            ok_add2, _ = apply_list_shortcut(project, filename="shopping.md", action="add", item_text="Coffee beans")
            self.assertTrue(ok_add2)

            ok_done, out_done = apply_list_shortcut(project, filename="shopping.md", action="done", item_text="milk")
            self.assertTrue(ok_done)
            self.assertIn("- [x] Milk 2L", out_done)

            ok_rm, out_rm = apply_list_shortcut(project, filename="shopping.md", action="rm", item_text="coffee")
            self.assertTrue(ok_rm)
            self.assertNotIn("Coffee beans", out_rm)

            ok_show, out_show = apply_list_shortcut(project, filename="shopping.md", action="show")
            self.assertTrue(ok_show)
            self.assertIn("- [x] Milk 2L", out_show)

            ok_bad, err_bad = apply_list_shortcut(project, filename="../escape.md", action="add", item_text="x")
            self.assertFalse(ok_bad)
            self.assertIn("поза межами", err_bad)

    def test_sanitize_agent_output_and_usage_footer(self) -> None:
        raw = (
            "Дивись [notes.md](file:///s:/programiren/PantheonMesh/notes.md#L10-L20), "
            "[file:///C:/Users/demo/pic.png](file:///C:/Users/demo/pic.png) "
            "та пряме file:///C:/Users/demo/report.txt, "
            "але збережи [Docs](https://example.com/docs)."
        )
        cleaned = sanitize_agent_output(raw)
        self.assertNotIn("file:///", cleaned)
        self.assertIn("notes.md", cleaned)
        self.assertIn("pic.png", cleaned)
        self.assertIn("report.txt", cleaned)
        self.assertIn("[Docs](https://example.com/docs)", cleaned)

        cached_res = AgyResult(
            ok=True,
            text="ok",
            conversation_id="c1",
            duration=1.5,
            tokens=1000,
            raw_error="",
            input_tokens=800,
            output_tokens=200,
            cache_read_tokens=700,
        )
        self.assertEqual(format_usage_footer("m1", 1.5, cached_res), "— m1 · 1.5s · 300 new / 700 cached tok")

        plain_res = AgyResult(ok=True, text="ok", conversation_id="c1", duration=1.5, tokens=1000, raw_error="")
        self.assertEqual(format_usage_footer("m1", 1.5, plain_res), "— m1 · 1.5s · 1000 tok")

    def test_evaluate_context_policy_and_markups(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _make_settings(Path(tmp), Path(tmp), idle_minutes=60, max_tokens=10000)
            now = datetime(2026, 12, 17, 14, 0, 0, tzinfo=timezone.utc)

            ephemeral_topic = TopicState(
                chat_id=-100500,
                thread_id=1,
                title="#btw",
                project_path=tmp,
                model="m",
                mode="",
                conversation_id="conv-old",
                updated_at=now.isoformat(timespec="seconds"),
                context_policy="ephemeral",
                last_tokens=100,
            )
            dec_eph = evaluate_context_policy(ephemeral_topic, settings, now=now)
            self.assertIsNone(dec_eph.conversation_id)
            self.assertEqual(dec_eph.reset_reason, "ephemeral")

            fresh_auto = TopicState(
                chat_id=-100500,
                thread_id=2,
                title="Code",
                project_path=tmp,
                model="m",
                mode="",
                conversation_id="conv-keep",
                updated_at=(now - timedelta(minutes=15)).isoformat(timespec="seconds"),
                context_policy="auto",
                last_tokens=4000,
            )
            dec_fresh = evaluate_context_policy(fresh_auto, settings, now=now)
            self.assertEqual(dec_fresh.conversation_id, "conv-keep")
            self.assertEqual(dec_fresh.reset_reason, "")

            idle_auto = TopicState(
                chat_id=-100500,
                thread_id=2,
                title="Code",
                project_path=tmp,
                model="m",
                mode="",
                conversation_id="conv-idle",
                updated_at=(now - timedelta(minutes=90)).isoformat(timespec="seconds"),
                context_policy="auto",
                last_tokens=4000,
            )
            dec_idle = evaluate_context_policy(idle_auto, settings, now=now)
            self.assertIsNone(dec_idle.conversation_id)
            self.assertIn("таймаут", dec_idle.reset_reason)

            heavy_auto = TopicState(
                chat_id=-100500,
                thread_id=2,
                title="Code",
                project_path=tmp,
                model="m",
                mode="",
                conversation_id="conv-heavy",
                updated_at=now.isoformat(timespec="seconds"),
                context_policy="auto",
                last_tokens=12000,
            )
            dec_heavy = evaluate_context_policy(heavy_auto, settings, now=now)
            self.assertIsNone(dec_heavy.conversation_id)
            self.assertIn("токен", dec_heavy.reset_reason)

            sticky_topic = TopicState(
                chat_id=-100500,
                thread_id=3,
                title="Deep",
                project_path=tmp,
                model="m",
                mode="",
                conversation_id="conv-sticky",
                updated_at=(now - timedelta(hours=24)).isoformat(timespec="seconds"),
                context_policy="sticky",
                last_tokens=200000,
            )
            dec_sticky = evaluate_context_policy(sticky_topic, settings, now=now)
            self.assertEqual(dec_sticky.conversation_id, "conv-sticky")

            pol_markup = build_context_policy_markup("sticky")
            pol_texts = [btn.text for btn in pol_markup.inline_keyboard[0]]
            self.assertEqual(pol_texts, ["ephemeral", "auto", "✓ sticky"])

            resp_markup = build_response_markup("conv-1", "inst-77", include_new_session=True)
            assert resp_markup is not None
            self.assertEqual(resp_markup.inline_keyboard[0][0].text, "🌐 Відкрити в Web")
            self.assertEqual(resp_markup.inline_keyboard[0][1].text, "🧹 Нова сесія")
            self.assertEqual(resp_markup.inline_keyboard[0][1].callback_data, "ctx:new")


class TestContextHooksHandlers(unittest.IsolatedAsyncioTestCase):
    """Verify /context, /ls, /git_status, /diff, /list, 1st-turn enrichment, and post-run hooks."""

    async def test_fast_path_commands_and_ls_buttons(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            repo = allowed_root / "App"
            repo.mkdir(parents=True)
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True, capture_output=True)
            main_py = repo / "main.py"
            main_py.write_text("print(1)\n", encoding="utf-8")
            subprocess.run(["git", "add", "main.py"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
            main_py.write_text("print(2)\n", encoding="utf-8")

            settings = _make_settings(tmp_path / "data", allowed_root)
            await init_db(settings)
            await update_topic(settings, -100500, 50, project_path=str(repo))
            router = create_router(settings)

            # /ls and clicking ls:0
            msg_ls = _fake_message("/ls", thread_id=50)
            await _get_message_handler(router, "cmd_ls")(msg_ls)
            ls_text = msg_ls.answer.call_args.args[0]
            ls_markup = msg_ls.answer.call_args.kwargs.get("reply_markup")
            self.assertIn("main.py", ls_text)
            self.assertIsNotNone(ls_markup)

            cb_ls = _fake_callback("ls:0", thread_id=50)
            await _get_callback_handler(router, "cb_ls_send")(cb_ls)
            cb_ls.message.answer_document.assert_awaited_once()
            self.assertIsInstance(cb_ls.message.answer_document.call_args.args[0], FSInputFile)

            # /git_status and /diff
            msg_gs = _fake_message("/git_status", thread_id=50)
            await _get_message_handler(router, "cmd_git_status")(msg_gs)
            self.assertIn("main.py", msg_gs.answer.call_args.args[0])

            msg_diff = _fake_message("/diff stat", thread_id=50)
            await _get_message_handler(router, "cmd_diff")(msg_diff)
            self.assertIn("main.py", msg_diff.answer.call_args.args[0])

            # /list add, done, rm
            msg_add = _fake_message("/list add Bread", thread_id=50)
            await _get_message_handler(router, "cmd_list")(msg_add)
            self.assertIn("- [ ] Bread", msg_add.answer.call_args.args[0])

            msg_done = _fake_message("/list done Bread", thread_id=50)
            await _get_message_handler(router, "cmd_list")(msg_done)
            self.assertIn("- [x] Bread", msg_done.answer.call_args.args[0])

            msg_rm = _fake_message("/list rm Bread", thread_id=50)
            await _get_message_handler(router, "cmd_list")(msg_rm)
            self.assertNotIn("Bread", msg_rm.answer.call_args.args[0])

    async def test_context_policies_enrichment_and_post_run_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            repo = allowed_root / "Proj"
            repo.mkdir(parents=True)
            (repo / "README.md").write_text("# Proj", encoding="utf-8")

            settings = _make_settings(tmp_path / "data", allowed_root)
            await init_db(settings)
            await update_topic(settings, -100500, 60, project_path=str(repo))
            router = create_router(settings)

            # /context shows buttons; switch to sticky
            msg_ctx = _fake_message("/context", thread_id=60)
            await _get_message_handler(router, "cmd_context")(msg_ctx)
            self.assertIsNotNone(msg_ctx.answer.call_args.kwargs.get("reply_markup"))

            cb_sticky = _fake_callback("ctx:pol:sticky", thread_id=60)
            await _get_callback_handler(router, "cb_context_policy")(cb_sticky)
            topic = await get_topic(settings, -100500, 60)
            self.assertEqual(topic.context_policy, "sticky")

            # Turn 1 (fresh session): injects enrichment + file bridge hint, sanitizes output, renders cache footer + [🧹 Нова сесія]
            res1 = AgyResult(
                ok=True,
                text="Оновив [README.md](file:///s:/repo/README.md#L1).",
                conversation_id="conv-1",
                duration=1.2,
                tokens=1000,
                raw_error="",
                input_tokens=800,
                output_tokens=200,
                cache_read_tokens=700,
            )
            msg1 = _fake_message("Привіт", thread_id=60)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=res1)) as mock_run1:
                await _get_message_handler(router, "handle_prompt")(msg1)

            sent_prompt_1 = mock_run1.call_args.kwargs["prompt"]
            self.assertIn("Системна підказка PantheonMesh", sent_prompt_1)
            self.assertIn("README.md", sent_prompt_1)
            edited_1 = msg1.answer.return_value.edit_text.call_args.args[0]
            self.assertNotIn("file:///", edited_1)
            self.assertIn("300 new / 700 cached tok", edited_1)
            markup_1 = msg1.answer.return_value.edit_text.call_args.kwargs["reply_markup"]
            self.assertEqual(markup_1.inline_keyboard[0][0].text, "🌐 Відкрити в Web")
            self.assertEqual(markup_1.inline_keyboard[0][1].text, "🧹 Нова сесія")

            # Turn 2 (existing session): does NOT re-inject first-turn enrichment / file bridge hint
            res2 = AgyResult(ok=True, text="Другий хід.", conversation_id="conv-1", duration=0.8, tokens=200, raw_error="")
            msg2 = _fake_message("Продовжуй", thread_id=60)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=res2)) as mock_run2:
                await _get_message_handler(router, "handle_prompt")(msg2)

            sent_prompt_2 = mock_run2.call_args.kwargs["prompt"]
            self.assertEqual(sent_prompt_2, "Продовжуй")

            # Click [🧹 Нова сесія] resets conversation_id and last_tokens
            cb_new = _fake_callback("ctx:new", thread_id=60)
            await _get_callback_handler(router, "cb_new_session")(cb_new)
            topic_after_new = await get_topic(settings, -100500, 60)
            self.assertEqual(topic_after_new.conversation_id, "")
            self.assertEqual(topic_after_new.last_tokens, 0)

            # Ephemeral policy never stores conversation_id across turns
            await _get_message_handler(router, "cmd_context")(_fake_message("/context ephemeral", thread_id=60))
            res3 = AgyResult(ok=True, text="Одноразова відповідь", conversation_id="conv-eph", duration=0.5, tokens=150, raw_error="")
            msg3 = _fake_message("Швидке питання", thread_id=60)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=res3)) as mock_run3:
                await _get_message_handler(router, "handle_prompt")(msg3)

            self.assertIsNone(mock_run3.call_args.kwargs["conversation_id"])
            topic_eph = await get_topic(settings, -100500, 60)
            self.assertEqual(topic_eph.conversation_id, "")
            self.assertEqual(topic_eph.last_tokens, 150)

            # First-turn enrichment helper sanity
            enrichment = build_first_turn_enrichment(repo, (repo,))
            self.assertIn("README.md", enrichment)


if __name__ == "__main__":
    unittest.main()
