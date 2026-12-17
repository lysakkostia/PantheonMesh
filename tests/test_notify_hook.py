"""Unit tests for pantheonmesh.notify_hook (REQ-FR-20)."""

from __future__ import annotations

from datetime import datetime, timezone
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from pantheonmesh import notify_hook, storage
from pantheonmesh.config import Settings


def _make_settings(
    *,
    bot_token: str = "123456:FAKE_TOKEN",
    owner_user_id: int | None = 111,
    allowed_chat_id: int | None = -1001,
    data_dir: Path | None = None,
    rc_cli_id: str = "cli-inst",
    rc_app_id: str = "app-inst",
    notify_enabled: bool = True,
    notify_thread_id: int | None = None,
    notify_route_by_project: bool = False,
    notify_include_usage: bool = True,
    agy_path: Path | None = None,
) -> Settings:
    root = data_dir or Path("data")
    return Settings(
        BOT_TOKEN=bot_token,
        OWNER_USER_ID=owner_user_id,
        ALLOWED_CHAT_ID=allowed_chat_id,
        AGY_PATH=agy_path or Path("C:/fake/agy.exe"),
        DEFAULT_MODEL="gemini-4-hydrogen-medium",
        DEFAULT_MODE="",
        AGY_TIMEOUT="15m",
        MAX_PARALLEL=2,
        DATA_DIR=root,
        ALLOWED_ROOTS=(root,),
        REMOTE_CONTROL_INSTANCE_ID=rc_cli_id,
        REMOTE_CONTROL_APP_INSTANCE_ID=rc_app_id,
        NOTIFY_ENABLED=notify_enabled,
        NOTIFY_THREAD_ID=notify_thread_id,
        NOTIFY_ROUTE_BY_PROJECT=notify_route_by_project,
        NOTIFY_INCLUDE_USAGE=notify_include_usage,
    )


class TestNotifyHook(unittest.TestCase):
    """Verify Antigravity lifecycle notification filtering, routing, sending, and hooks.json installer."""

    def test_detect_surface(self) -> None:
        self.assertEqual(
            notify_hook.detect_surface(r"C:\Users\u\.gemini\antigravity\brain\1\transcript.jsonl"),
            "app",
        )
        self.assertEqual(
            notify_hook.detect_surface("/home/u/.gemini/antigravity-cli/brain/1/transcript.jsonl"),
            "cli",
        )
        self.assertEqual(
            notify_hook.detect_surface(r"C:\Users\u\.gemini\antigravity-ide\brain\1\transcript.jsonl"),
            "ide",
        )
        self.assertEqual(notify_hook.detect_surface(""), "unknown")
        self.assertEqual(notify_hook.detect_surface(None), "unknown")
        self.assertEqual(notify_hook.detect_surface("/tmp/other/transcript.jsonl"), "unknown")

    def test_should_notify_filters(self) -> None:
        settings = _make_settings()
        stop_ok = {
            "hookEventName": "Stop",
            "conversationId": "conv-1",
            "fullyIdle": True,
            "terminationReason": "NO_TOOL_CALL",
        }
        self.assertEqual(notify_hook.should_notify(stop_ok, {}, settings), (True, "stop"))

        stop_err = {**stop_ok, "terminationReason": "ERROR", "error": "boom"}
        self.assertEqual(notify_hook.should_notify(stop_err, {}, settings), (True, "stop"))

        ask_q = {
            "hookEventName": "PreToolUse",
            "conversationId": "conv-1",
            "toolCall": {"name": "ask_question", "args": {"questions": [{"question": "Continue?"}]}},
        }
        self.assertEqual(notify_hook.should_notify(ask_q, {}, settings), (True, "ask_question"))

        self.assertEqual(
            notify_hook.should_notify(stop_ok, {}, _make_settings(notify_enabled=False)),
            (False, "disabled"),
        )
        self.assertEqual(
            notify_hook.should_notify(stop_ok, {"PANTHEONMESH_ORIGIN": "telegram"}, settings),
            (False, "telegram_origin"),
        )
        self.assertEqual(
            notify_hook.should_notify(stop_ok, {}, _make_settings(bot_token="")),
            (False, "missing_telegram_target"),
        )
        self.assertEqual(
            notify_hook.should_notify(stop_ok, {}, _make_settings(owner_user_id=None, allowed_chat_id=None)),
            (False, "missing_telegram_target"),
        )
        self.assertEqual(
            notify_hook.should_notify({**stop_ok, "fullyIdle": False}, {}, settings),
            (False, "not_fully_idle"),
        )
        self.assertEqual(
            notify_hook.should_notify({**stop_ok, "terminationReason": "USER_CANCELED"}, {}, settings),
            (False, "user_canceled"),
        )
        self.assertEqual(
            notify_hook.should_notify(
                {**stop_ok, "conversationId": "child-2"},
                {"ANTIGRAVITY_ROOT_CONVERSATION_ID": "root-1"},
                settings,
            ),
            (False, "subagent"),
        )
        self.assertEqual(
            notify_hook.should_notify(
                stop_ok,
                {"ANTIGRAVITY_ROOT_CONVERSATION_ID": "conv-1"},
                settings,
            ),
            (True, "stop"),
        )
        other_tool = {
            "hookEventName": "PreToolUse",
            "conversationId": "conv-1",
            "toolCall": {"name": "run_command", "args": {}},
        }
        self.assertEqual(notify_hook.should_notify(other_tool, {}, settings), (False, "ignored_tool"))
        self.assertEqual(notify_hook.should_notify({}, {}, settings), (False, "missing_event"))

    def test_build_notification_url_per_surface(self) -> None:
        settings = _make_settings(rc_cli_id="cli-1", rc_app_id="app-1")
        self.assertEqual(
            notify_hook.build_notification_url("app", "c-1", settings),
            "https://antigravity.google.com/r/app-1?p=c%2Fc-1",
        )
        self.assertEqual(
            notify_hook.build_notification_url("app", "c-1", _make_settings(rc_app_id="")),
            "https://antigravity.google.com",
        )
        self.assertEqual(
            notify_hook.build_notification_url("cli", "c-2", settings),
            "https://antigravity.google.com/r/cli-1?p=c%2Fc-2",
        )
        self.assertEqual(
            notify_hook.build_notification_url("ide", "c-3", settings),
            "https://antigravity.google.com",
        )

    def test_resolve_target_chat_and_thread_project_routing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            data_dir = tmp_path / "data"
            repo_a = tmp_path / "repo_a"
            sub_dir = repo_a / "sub"
            sub_dir.mkdir(parents=True)
            other_dir = tmp_path / "other"
            other_dir.mkdir()

            base_settings = _make_settings(data_dir=data_dir)
            storage._init_db_sync(base_settings)
            storage._update_topic_sync(base_settings, -1001, 42, project_path=str(repo_a))

            no_route = _make_settings(
                data_dir=data_dir,
                notify_thread_id=99,
                notify_route_by_project=False,
            )
            self.assertEqual(
                notify_hook.resolve_target_chat_and_thread(no_route, {"cwd": str(sub_dir)}),
                (-1001, 99),
            )

            with_route = _make_settings(
                data_dir=data_dir,
                notify_thread_id=99,
                notify_route_by_project=True,
            )
            self.assertEqual(
                notify_hook.resolve_target_chat_and_thread(with_route, {"cwd": str(sub_dir)}),
                (-1001, 42),
            )
            self.assertEqual(
                notify_hook.resolve_target_chat_and_thread(with_route, {"cwd": str(other_dir)}),
                (-1001, 99),
            )

            private_only = _make_settings(
                data_dir=data_dir,
                allowed_chat_id=None,
                owner_user_id=555,
                notify_thread_id=None,
            )
            self.assertEqual(
                notify_hook.resolve_target_chat_and_thread(private_only, {"cwd": str(other_dir)}),
                (555, None),
            )

    def test_format_notification_text_and_title_enrichment(self) -> None:
        stop_text = notify_hook.format_notification_text(
            {
                "hookEventName": "Stop",
                "cwd": r"S:\programiren\PantheonMesh",
                "modelName": "gemini-4-neon-high",
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "Implement REQ-FR-20 notification hook",
            },
            surface="app",
            title="REQ-FR-20 Hook",
            machine_name="KOSTIAKOMP",
        )
        self.assertIn("✅", stop_text)
        self.assertIn("KOSTIAKOMP", stop_text)
        self.assertIn("App", stop_text)
        self.assertIn("PantheonMesh", stop_text)
        self.assertNotIn("gemini-4-neon-high", stop_text)
        self.assertNotIn("🤖", stop_text)
        self.assertIn("REQ-FR-20 Hook", stop_text)
        self.assertIn("Implement REQ-FR-20", stop_text)

        err_text = notify_hook.format_notification_text(
            {
                "hookEventName": "Stop",
                "cwd": r"S:\programiren\PantheonMesh",
                "modelName": "gemini-4-neon-high",
                "terminationReason": "ERROR",
                "error": "rate limit exceeded",
            },
            surface="cli",
            machine_name="KOSTIAKOMP",
        )
        self.assertIn("❌", err_text)
        self.assertIn("rate limit exceeded", err_text)

        ask_text = notify_hook.format_notification_text(
            {
                "hookEventName": "PreToolUse",
                "cwd": r"S:\programiren\PantheonMesh",
                "modelName": "gemini-4-neon-high",
                "toolCall": {
                    "name": "ask_question",
                    "args": {"questions": [{"question": "Deploy to prod now?"}]},
                },
            },
            surface="ide",
            machine_name="KOSTIAKOMP",
        )
        self.assertIn("❓", ask_text)
        self.assertIn("Deploy to prod now?", ask_text)

        fake_resp = MagicMock()
        fake_resp.read.return_value = json.dumps(
            {
                "annotations": {"title": "Auth refactor"},
                "state": {"summary": "Fallback summary"},
            }
        ).encode("utf-8")
        fake_cm = MagicMock()
        fake_cm.__enter__.return_value = fake_resp
        fake_cm.__exit__.return_value = False

        with patch("urllib.request.urlopen", return_value=fake_cm) as mock_open:
            title = notify_hook.fetch_conversation_title(
                "conv-1",
                {"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:4321", "ANTIGRAVITY_CSRF_TOKEN": "csrf-xyz"},
            )
        self.assertEqual(title, "Auth refactor")
        req = mock_open.call_args.args[0]
        self.assertEqual(
            req.full_url,
            "http://127.0.0.1:4321/product.v1.ConversationService/GetConversation",
        )
        self.assertEqual(req.get_header("X-antigravity-csrf-token"), "csrf-xyz")

        with patch("urllib.request.urlopen", side_effect=URLError("down")):
            self.assertEqual(
                notify_hook.fetch_conversation_title(
                    "conv-1",
                    {"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:4321", "ANTIGRAVITY_CSRF_TOKEN": "csrf-xyz"},
                ),
                "",
            )

    def test_handle_hook_payload_sends_and_fails_open(self) -> None:
        settings = _make_settings(rc_app_id="app-1", notify_thread_id=77)
        stop_payload = {
            "hookEventName": "Stop",
            "conversationId": "conv-9",
            "transcriptPath": r"C:\Users\u\.gemini\antigravity\brain\1\transcript.jsonl",
            "cwd": r"S:\programiren\PantheonMesh",
            "modelName": "gemini-4-neon-high",
            "lastUserInput": "Finish task",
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
            patch("pantheonmesh.notify_hook.fetch_quota_summary", return_value="📊 Gemini: 5h 25% · 7d 67%"),
        ):
            stdout_obj, sent = notify_hook.handle_hook_payload(stop_payload, settings=settings, env={})

        self.assertEqual(stdout_obj, {})
        self.assertTrue(sent)
        req = mock_open.call_args.args[0]
        self.assertTrue(req.full_url.endswith("/sendMessage"))
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["chat_id"], -1001)
        self.assertEqual(body["message_thread_id"], 77)
        self.assertIn("📊 Gemini: 5h 25% · 7d 67%", body["text"])
        self.assertTrue(body["disable_web_page_preview"])
        self.assertEqual(
            body["reply_markup"]["inline_keyboard"][0][0]["url"],
            "https://antigravity.google.com/r/app-1?p=c%2Fconv-9",
        )

        ask_payload = {
            "hookEventName": "PreToolUse",
            "conversationId": "conv-9",
            "transcriptPath": r"C:\Users\u\.gemini\antigravity\brain\1\transcript.jsonl",
            "cwd": r"S:\programiren\PantheonMesh",
            "modelName": "gemini-4-neon-high",
            "toolCall": {"name": "ask_question", "args": {"questions": [{"question": "Pick option?"}]}},
        }
        with patch("urllib.request.urlopen", return_value=fake_cm):
            ask_out, ask_sent = notify_hook.handle_hook_payload(ask_payload, settings=settings, env={})
        self.assertEqual(ask_out, {"decision": "allow"})
        self.assertTrue(ask_sent)

        with patch("urllib.request.urlopen", side_effect=URLError("network down")):
            fail_out, fail_sent = notify_hook.handle_hook_payload(stop_payload, settings=settings, env={})
        self.assertEqual(fail_out, {})
        self.assertFalse(fail_sent)

    def test_install_and_uninstall_hooks_preserves_existing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            hooks_file = tmp_path / "hooks.json"
            hooks_file.write_text(
                json.dumps({"other-hook": {"Stop": [{"type": "command", "command": "echo ok"}]}}),
                encoding="utf-8",
            )
            fake_py = tmp_path / ".venv" / "Scripts" / "python.exe"
            fake_py.parent.mkdir(parents=True)
            fake_py.write_text("", encoding="utf-8")

            notify_hook.install_hooks(hooks_file, python_executable=fake_py, project_root=tmp_path)
            data = json.loads(hooks_file.read_text(encoding="utf-8"))
            self.assertIn("other-hook", data)
            self.assertIn(notify_hook.HOOK_NAME, data)

            entry = data[notify_hook.HOOK_NAME]
            self.assertEqual(len(entry["Stop"]), 1)
            cmd = entry["Stop"][0]["command"]
            self.assertIn("notify_hook.py", cmd)
            self.assertTrue(cmd.endswith("--hook"))
            self.assertNotIn(".ps1", cmd.lower())
            self.assertEqual(entry["PreToolUse"][0]["matcher"], "ask_question")
            self.assertEqual(entry["PreToolUse"][0]["hooks"][0]["command"], cmd)

            removed_first = notify_hook.uninstall_hooks(hooks_file)
            self.assertTrue(removed_first)
            after_uninstall = json.loads(hooks_file.read_text(encoding="utf-8"))
            self.assertIn("other-hook", after_uninstall)
            self.assertNotIn(notify_hook.HOOK_NAME, after_uninstall)

            removed_second = notify_hook.uninstall_hooks(hooks_file)
            self.assertFalse(removed_second)

    def test_cli_main_fail_open_on_invalid_stdin(self) -> None:
        for raw_stdin in ("not valid json", "{}", "   "):
            fake_stdin = io.StringIO(raw_stdin)
            fake_stdout = io.StringIO()
            with (
                patch("sys.stdin", fake_stdin),
                patch("sys.stdout", fake_stdout),
                patch("urllib.request.urlopen") as mock_open,
            ):
                exit_code = notify_hook.main(["--hook"])
            self.assertEqual(exit_code, 0)
            self.assertEqual(json.loads(fake_stdout.getvalue()), {})
            mock_open.assert_not_called()

    def test_create_notify_topic_and_ensure_hook_installed(self) -> None:
        settings = _make_settings()
        fake_resp = MagicMock()
        fake_resp.read.return_value = json.dumps(
            {"ok": True, "result": {"message_thread_id": 777, "name": "🔔 Черга"}}
        ).encode("utf-8")
        fake_cm = MagicMock()
        fake_cm.__enter__.return_value = fake_resp
        fake_cm.__exit__.return_value = False

        with patch("urllib.request.urlopen", return_value=fake_cm) as mock_open:
            thread_id = notify_hook.create_notify_topic(settings, "🔔 Черга")
        self.assertEqual(thread_id, 777)
        req = mock_open.call_args.args[0]
        self.assertTrue(req.full_url.endswith("/createForumTopic"))
        self.assertEqual(json.loads(req.data.decode("utf-8"))["name"], "🔔 Черга")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            hooks_file = tmp_path / "hooks.json"
            fake_py = tmp_path / ".venv" / "Scripts" / "python.exe"
            fake_py.parent.mkdir(parents=True)
            fake_py.write_text("", encoding="utf-8")

            disabled = Settings(
                BOT_TOKEN="x",
                OWNER_USER_ID=1,
                ALLOWED_CHAT_ID=-1001,
                AGY_PATH=Path("C:/fake/agy.exe"),
                DEFAULT_MODEL="m",
                DEFAULT_MODE="",
                AGY_TIMEOUT="15m",
                MAX_PARALLEL=2,
                DATA_DIR=tmp_path,
                ALLOWED_ROOTS=(tmp_path,),
                NOTIFY_ENABLED=False,
            )
            self.assertIsNone(
                notify_hook.ensure_notify_hook_installed(
                    disabled,
                    target_path=hooks_file,
                    python_executable=fake_py,
                    project_root=tmp_path,
                )
            )
            self.assertFalse(hooks_file.exists())

            installed = notify_hook.ensure_notify_hook_installed(
                settings,
                target_path=hooks_file,
                python_executable=fake_py,
                project_root=tmp_path,
            )
            self.assertEqual(installed, hooks_file)
            self.assertTrue(hooks_file.exists())

            with patch("pantheonmesh.notify_hook.install_hooks") as mock_install:
                second = notify_hook.ensure_notify_hook_installed(
                    settings,
                    target_path=hooks_file,
                    python_executable=fake_py,
                    project_root=tmp_path,
                )
            self.assertEqual(second, hooks_file)
            mock_install.assert_not_called()

    def test_format_and_fetch_quota_summary(self) -> None:
        now = datetime(2026, 12, 17, 11, 42, 0, tzinfo=timezone.utc)
        usage_json = {
            "status": "SUCCESS",
            "command": {
                "name": "usage",
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {
                                    "window": "weekly",
                                    "remaining_fraction": 0.6664,
                                    "reset_time": "2026-12-21T17:48:35Z",
                                },
                                {
                                    "window": "5h",
                                    "remaining_fraction": 0.2418,
                                    "reset_time": "2026-12-17T14:06:41Z",
                                },
                            ],
                        },
                        {
                            "name": "Claude and GPT models",
                            "buckets": [
                                {
                                    "window": "weekly",
                                    "remaining_fraction": 0.7961,
                                    "reset_time": "2026-12-24T09:09:59Z",
                                },
                                {
                                    "window": "5h",
                                    "remaining_fraction": 0.5922,
                                    "reset_time": "2026-12-17T14:09:59Z",
                                },
                            ],
                        },
                    ]
                },
            },
        }
        summary = notify_hook.format_quota_summary(usage_json, now=now)
        self.assertIn("📊 Gemini: 5h 24% (2h 24m) · 7d 67% (4d 6h)", summary)
        self.assertIn("📊 Claude/GPT: 5h 59% (2h 27m) · 7d 80% (6d 21h)", summary)

        low_summary = notify_hook.format_quota_summary(
            {
                "command": {
                    "data": {
                        "groups": [
                            {
                                "name": "Gemini Models",
                                "buckets": [{"window": "5h", "remaining_fraction": 0.12, "reset_time": ""}],
                            }
                        ]
                    }
                }
            },
            now=now,
        )
        self.assertEqual(low_summary, "🪫 Gemini: 5h 12%")

        with tempfile.TemporaryDirectory() as tmp:
            fake_agy = Path(tmp) / "agy.exe"
            fake_agy.write_text("", encoding="utf-8")
            settings = _make_settings(agy_path=fake_agy)

            fake_proc = MagicMock()
            fake_proc.returncode = 0
            fake_proc.stdout = (b"Fetching...\n" + json.dumps(usage_json).encode("utf-8") + b"\n")
            with patch("subprocess.run", return_value=fake_proc) as mock_run:
                fetched = notify_hook.fetch_quota_summary(settings, now=now)
            self.assertIn("📊 Gemini: 5h 24% (2h 24m) · 7d 67% (4d 6h)", fetched)
            self.assertEqual(mock_run.call_args.args[0], [str(fake_agy), "usage", "--json"])

            with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="agy", timeout=6)):
                self.assertEqual(notify_hook.fetch_quota_summary(settings, now=now), "")

            disabled = _make_settings(agy_path=fake_agy, notify_include_usage=False)
            with patch("subprocess.run") as mock_run_disabled:
                self.assertEqual(notify_hook.fetch_quota_summary(disabled, now=now), "")
            mock_run_disabled.assert_not_called()


if __name__ == "__main__":
    unittest.main()
