"""Unit tests for REQ-FR-10 interactive plan approval and typed hooks."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.types import BufferedInputFile

from pantheonmesh.agy_runner import AgyResult
from pantheonmesh.config import Settings
from pantheonmesh.handlers import create_router
from pantheonmesh.plan_flow import (
    PLAN_STATUS_APPROVAL,
    PLAN_STATUS_REVISION,
    HookContext,
    HookDecision,
    PlanHookRegistry,
    build_default_hook_registry,
    build_plan_approval_markup,
)
from pantheonmesh.storage import (
    clear_pending_plan,
    get_pending_plan,
    get_topic,
    init_db,
    save_pending_plan,
    update_topic,
)


def _make_settings(
    data_dir: Path,
    allowed_root: Path,
    *,
    plan_execute_mode: str = "accept-edits",
    agy_settings: str = "",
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
        ALLOWED_FILE_ROOTS=((data_dir / "topics").resolve(),),
        REMOTE_CONTROL_INSTANCE_ID="inst-77",
        REMOTE_CONTROL_NAME="win-cli",
        PLAN_EXECUTE_MODE=plan_execute_mode,
        AGY_SETTINGS=agy_settings,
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


def _fake_message(text: str, chat_id: int = -100500, thread_id: int | None = 25) -> MagicMock:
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


def _fake_callback(data: str, chat_id: int = -100500, thread_id: int | None = 25) -> MagicMock:
    cb_msg = _fake_message("", chat_id=chat_id, thread_id=thread_id)
    cb_msg.edit_reply_markup = AsyncMock()

    cb = MagicMock()
    cb.data = data
    cb.message = cb_msg
    cb.from_user = SimpleNamespace(id=100)
    cb.answer = AsyncMock()
    return cb


class TestPlanFlowStorageAndHooks(unittest.IsolatedAsyncioTestCase):
    """Verify SQLite pending plan CRUD, markup limits, and PlanHookRegistry."""

    async def test_pending_plan_crud_and_thread_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            allowed_root.mkdir()
            settings = _make_settings(tmp_path / "data", allowed_root)
            await init_db(settings)

            self.assertIsNone(await get_pending_plan(settings, -100500, None))

            saved = await save_pending_plan(
                settings,
                -100500,
                None,
                plan_id="abcd1234",
                status=PLAN_STATUS_APPROVAL,
                original_prompt="Зробити рефакторинг",
                plan_text="1. Оновити модуль",
                conversation_id="conv-1",
                execute_mode="accept-edits",
            )
            self.assertEqual(saved.thread_id, 0)
            self.assertEqual(saved.plan_id, "abcd1234")
            self.assertEqual(saved.status, PLAN_STATUS_APPROVAL)

            updated = await save_pending_plan(
                settings,
                -100500,
                0,
                plan_id="efgh5678",
                status=PLAN_STATUS_REVISION,
                original_prompt="Зробити рефакторинг",
                plan_text="1. Оновити модуль v2",
                conversation_id="conv-1",
                execute_mode="auto",
            )
            self.assertEqual(updated.plan_id, "efgh5678")
            self.assertEqual(updated.status, PLAN_STATUS_REVISION)
            self.assertEqual(updated.created_at, saved.created_at)

            self.assertTrue(await clear_pending_plan(settings, -100500, None))
            self.assertFalse(await clear_pending_plan(settings, -100500, None))
            self.assertIsNone(await get_pending_plan(settings, -100500, 0))

    def test_build_plan_approval_markup(self) -> None:
        markup = build_plan_approval_markup("1a2b3c4d", conversation_id="conv-9", instance_id="inst-77")
        buttons = [btn for row in markup.inline_keyboard for btn in row]
        texts = [btn.text for btn in buttons]
        self.assertEqual(texts, ["✅ Виконати", "✏️ Правки", "❌ Скасувати", "🌐 Відкрити в Web"])
        for btn in buttons:
            if btn.callback_data is not None:
                self.assertLessEqual(len(btn.callback_data.encode("utf-8")), 64)

        no_web = build_plan_approval_markup("1a2b3c4d", conversation_id=None, instance_id="inst-77")
        no_web_texts = [btn.text for row in no_web.inline_keyboard for btn in row]
        self.assertEqual(no_web_texts, ["✅ Виконати", "✏️ Правки", "❌ Скасувати"])

    async def test_hook_registry_and_default_workspace_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            repo = allowed_root / "App"
            repo.mkdir(parents=True)
            outside = tmp_path / "outside"
            outside.mkdir()
            settings = _make_settings(tmp_path / "data", allowed_root)

            registry = build_default_hook_registry(settings)
            valid_ctx = HookContext(
                chat_id=-100500,
                thread_id=1,
                project_path=str(repo),
                model="m",
                mode="accept-edits",
                prompt="do",
                phase="execute",
            )
            self.assertTrue((await registry.run_before_execute(valid_ctx)).allow)

            outside_ctx = HookContext(
                chat_id=-100500,
                thread_id=1,
                project_path=str(outside),
                model="m",
                mode="accept-edits",
                prompt="do",
                phase="execute",
            )
            veto = await registry.run_before_execute(outside_ctx)
            self.assertFalse(veto.allow)
            self.assertIn("ALLOWED_ROOTS", veto.reason)

            custom = PlanHookRegistry()
            cancelled: list[str] = []
            custom.add_before_plan(lambda ctx: HookDecision(allow=True, extra_prompt="Дотримуйся PEP 8"))
            custom.add_before_execute(lambda ctx: HookDecision(allow=False, reason="Заблоковано тестом"))
            custom.add_after_execute(lambda ctx, res: f"HookOK:{res.conversation_id}")
            custom.add_on_cancel(lambda ctx: cancelled.append(ctx.plan_id))

            plan_decision = await custom.run_before_plan(valid_ctx)
            self.assertTrue(plan_decision.allow)
            self.assertEqual(plan_decision.extra_prompt, "Дотримуйся PEP 8")

            exec_decision = await custom.run_before_execute(valid_ctx)
            self.assertFalse(exec_decision.allow)
            self.assertEqual(exec_decision.reason, "Заблоковано тестом")

            notes = await custom.run_after_execute(
                valid_ctx,
                AgyResult(ok=True, text="done", conversation_id="conv-x", duration=1.0, tokens=10, raw_error=""),
            )
            self.assertEqual(notes, ["HookOK:conv-x"])

            await custom.run_on_cancel(
                HookContext(
                    chat_id=-100500,
                    thread_id=1,
                    project_path=str(repo),
                    model="m",
                    mode="plan",
                    prompt="p",
                    phase="cancel",
                    plan_id="plan-99",
                )
            )
            self.assertEqual(cancelled, ["plan-99"])


class TestPlanFlowHandlers(unittest.IsolatedAsyncioTestCase):
    """Verify end-to-end /plan, revision, approval, cancellation, and /cancel handlers."""

    async def test_plan_revise_stale_and_execute_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            repo = allowed_root / "MyRepo"
            repo.mkdir(parents=True)
            settings = _make_settings(
                tmp_path / "data",
                allowed_root,
                plan_execute_mode="accept-edits",
                agy_settings='{"effort":"high"}',
            )
            await init_db(settings)

            after_hook = AsyncMock(return_value="✅ Після-перевірка пройдена")
            hooks = build_default_hook_registry(settings)
            hooks.add_after_execute(after_hook)
            router = create_router(settings, hook_registry=hooks)

            await update_topic(settings, -100500, 25, project_path=str(repo))

            plan_res_1 = AgyResult(
                ok=True,
                text="1. Створити файл\n2. Написати тести",
                conversation_id="conv-p1",
                duration=1.1,
                tokens=120,
                raw_error="",
            )
            msg_plan = _fake_message("/plan Додати кеш", thread_id=25)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=plan_res_1)) as mock_run:
                await _get_message_handler(router, "cmd_plan")(msg_plan)

            self.assertEqual(mock_run.call_args.kwargs["mode"], "plan")
            self.assertEqual(mock_run.call_args.kwargs["settings_override"], '{"effort":"high"}')

            topic = await get_topic(settings, -100500, 25)
            self.assertEqual(topic.mode, "")  # /plan does not overwrite topic.mode

            pending = await get_pending_plan(settings, -100500, 25)
            self.assertIsNotNone(pending)
            assert pending is not None
            self.assertEqual(pending.status, PLAN_STATUS_APPROVAL)
            first_plan_id = pending.plan_id

            status_msg = msg_plan.answer.return_value
            markup = status_msg.edit_text.call_args.kwargs["reply_markup"]
            self.assertEqual(markup.inline_keyboard[0][0].callback_data, f"p:exec:{first_plan_id}")

            # Click [✏️ Правки]
            cb_rev = _fake_callback(f"p:rev:{first_plan_id}", thread_id=25)
            await _get_callback_handler(router, "cb_plan_action")(cb_rev)
            pending_rev = await get_pending_plan(settings, -100500, 25)
            self.assertIsNotNone(pending_rev)
            assert pending_rev is not None
            self.assertEqual(pending_rev.status, PLAN_STATUS_REVISION)
            self.assertIn("правки", cb_rev.message.answer.call_args.args[0])

            # Send revision feedback as next text message
            plan_res_2 = AgyResult(
                ok=True,
                text="1. Створити LRU-кеш\n2. Написати тести",
                conversation_id="conv-p2",
                duration=1.3,
                tokens=140,
                raw_error="",
            )
            msg_feedback = _fake_message("Використай LRU-кеш із TTL", thread_id=25)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=plan_res_2)) as mock_rev_run:
                await _get_message_handler(router, "handle_prompt")(msg_feedback)

            self.assertEqual(mock_rev_run.call_args.kwargs["mode"], "plan")
            self.assertIn("Використай LRU-кеш із TTL", mock_rev_run.call_args.kwargs["prompt"])
            pending_v2 = await get_pending_plan(settings, -100500, 25)
            self.assertIsNotNone(pending_v2)
            assert pending_v2 is not None
            self.assertNotEqual(pending_v2.plan_id, first_plan_id)

            # Stale button click with first_plan_id is rejected
            cb_stale = _fake_callback(f"p:exec:{first_plan_id}", thread_id=25)
            await _get_callback_handler(router, "cb_plan_action")(cb_stale)
            cb_stale.answer.assert_awaited_once()
            self.assertTrue(cb_stale.answer.call_args.kwargs.get("show_alert"))

            # Click [✅ Виконати] with current plan_id
            exec_res = AgyResult(
                ok=True,
                text="Кеш реалізовано та протестовано.",
                conversation_id="conv-exec",
                duration=3.0,
                tokens=420,
                raw_error="",
            )
            cb_exec = _fake_callback(f"p:exec:{pending_v2.plan_id}", thread_id=25)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=exec_res)) as mock_exec_run:
                await _get_callback_handler(router, "cb_plan_action")(cb_exec)

            self.assertEqual(mock_exec_run.call_args.kwargs["mode"], "accept-edits")
            self.assertEqual(mock_exec_run.call_args.kwargs["conversation_id"], "conv-p2")
            self.assertIsNone(await get_pending_plan(settings, -100500, 25))
            after_hook.assert_awaited_once()
            exec_status_msg = cb_exec.message.answer.return_value
            self.assertIn("Після-перевірка пройдена", exec_status_msg.edit_text.call_args.args[0])

    async def test_before_execute_hook_veto_and_cancellations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            repo = allowed_root / "Repo"
            repo.mkdir(parents=True)
            settings = _make_settings(tmp_path / "data", allowed_root)
            await init_db(settings)

            cancelled_plans: list[str] = []
            hooks = build_default_hook_registry(settings)
            hooks.add_before_execute(lambda ctx: HookDecision(allow=False, reason="Робоча гілка брудна"))
            hooks.add_on_cancel(lambda ctx: cancelled_plans.append(ctx.plan_id))
            router = create_router(settings, hook_registry=hooks)

            await update_topic(settings, -100500, 30, project_path=str(repo))
            await save_pending_plan(
                settings,
                -100500,
                30,
                plan_id="veto1234",
                status=PLAN_STATUS_APPROVAL,
                original_prompt="Зроби міграцію",
                plan_text="Крок 1",
                conversation_id="conv-v",
                execute_mode="accept-edits",
            )

            cb_exec = _fake_callback("p:exec:veto1234", thread_id=30)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock()) as mock_run:
                await _get_callback_handler(router, "cb_plan_action")(cb_exec)
            mock_run.assert_not_awaited()
            self.assertIn("Робоча гілка брудна", cb_exec.message.answer.call_args.args[0])
            self.assertIsNotNone(await get_pending_plan(settings, -100500, 30))

            # Cancel via button
            cb_cancel = _fake_callback("p:cancel:veto1234", thread_id=30)
            await _get_callback_handler(router, "cb_plan_action")(cb_cancel)
            self.assertIsNone(await get_pending_plan(settings, -100500, 30))
            self.assertEqual(cancelled_plans, ["veto1234"])

            # Cancel via /cancel and /new and /project
            await save_pending_plan(
                settings,
                -100500,
                30,
                plan_id="cmdc1111",
                status=PLAN_STATUS_APPROVAL,
                original_prompt="p",
                plan_text="t",
                conversation_id="",
                execute_mode="accept-edits",
            )
            msg_cancel = _fake_message("/cancel", thread_id=30)
            await _get_message_handler(router, "cmd_cancel")(msg_cancel)
            self.assertIsNone(await get_pending_plan(settings, -100500, 30))
            self.assertEqual(cancelled_plans, ["veto1234", "cmdc1111"])

            await save_pending_plan(
                settings,
                -100500,
                30,
                plan_id="newc2222",
                status=PLAN_STATUS_APPROVAL,
                original_prompt="p",
                plan_text="t",
                conversation_id="",
                execute_mode="accept-edits",
            )
            await _get_message_handler(router, "cmd_new")(_fake_message("/new", thread_id=30))
            self.assertIsNone(await get_pending_plan(settings, -100500, 30))

            await save_pending_plan(
                settings,
                -100500,
                30,
                plan_id="proj3333",
                status=PLAN_STATUS_APPROVAL,
                original_prompt="p",
                plan_text="t",
                conversation_id="",
                execute_mode="accept-edits",
            )
            await _get_message_handler(router, "cmd_project")(_fake_message(f"/project {repo}", thread_id=30))
            self.assertIsNone(await get_pending_plan(settings, -100500, 30))

    async def test_mode_plan_long_output_exports_answer_md_with_buttons(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            repo = allowed_root / "Repo"
            repo.mkdir(parents=True)
            settings = _make_settings(tmp_path / "data", allowed_root)
            await init_db(settings)
            router = create_router(settings)

            await update_topic(settings, -100500, 40, project_path=str(repo), mode="plan")
            long_plan = AgyResult(
                ok=True,
                text="П" * 3600,
                conversation_id="conv-long-plan",
                duration=2.0,
                tokens=800,
                raw_error="",
            )
            msg = _fake_message("Склади детальну архітектуру", thread_id=40)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=long_plan)):
                await _get_message_handler(router, "handle_prompt")(msg)

            status_msg = msg.answer.return_value
            summary_text = status_msg.edit_text.call_args.args[0]
            markup = status_msg.edit_text.call_args.kwargs["reply_markup"]
            self.assertIn("answer.md", summary_text)
            self.assertIsNotNone(markup)
            self.assertEqual(markup.inline_keyboard[0][0].text, "✅ Виконати")
            doc_arg = msg.answer_document.call_args.args[0]
            self.assertIsInstance(doc_arg, BufferedInputFile)
            self.assertEqual(doc_arg.filename, "answer.md")


if __name__ == "__main__":
    unittest.main()
