"""Unit tests for pantheonmesh.local_hooks (reusable Antigravity SessionStart/PreInvocation hooks & CLI)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pantheonmesh import local_hooks
from pantheonmesh.config import Settings


def _make_settings(*, data_dir: Path, enabled: bool = True, budget_steps: int = 35) -> Settings:
    return Settings(
        BOT_TOKEN="",
        OWNER_USER_ID=100,
        ALLOWED_CHAT_ID=-100500,
        AGY_PATH=Path("C:/fake/agy.exe"),
        DEFAULT_MODEL="gemini-4-hydrogen-medium",
        DEFAULT_MODE="",
        AGY_TIMEOUT="15m",
        MAX_PARALLEL=2,
        DATA_DIR=data_dir,
        ALLOWED_ROOTS=(data_dir,),
        LOCAL_HOOKS_ENABLED=enabled,
        LOCAL_CONTEXT_BUDGET_STEPS=budget_steps,
    )


class TestLocalHooks(unittest.TestCase):
    """Verify SessionStart/PreInvocation hook handlers, hooks.json install/uninstall, and CLI tools."""

    def test_session_start_and_filters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "my_project"
            ws.mkdir()
            (ws / "README.md").write_text("# MyProject", encoding="utf-8")
            settings = _make_settings(data_dir=tmp_path / "data")

            payload = {
                "hookEventName": "SessionStart",
                "conversationId": "conv-local-1",
                "cwd": str(ws),
                "workspacePaths": [str(ws)],
                "modelName": "gemini-4-neon-high",
            }
            out = local_hooks.handle_local_hook_payload(payload, settings=settings, env={})
            self.assertIn("injectSteps", out)
            steps = out["injectSteps"]
            assert isinstance(steps, list)
            msg = steps[0]["systemMessage"]["systemMessage"]
            self.assertIn("README.md", msg)
            self.assertNotIn("Handover rule:", msg)

            # Includes handover rule when .agents/handover.md exists
            (ws / ".agents").mkdir()
            (ws / ".agents" / "handover.md").write_text("# Handover", encoding="utf-8")
            out_handover = local_hooks.handle_local_hook_payload(payload, settings=settings, env={})
            msg_handover = out_handover["injectSteps"][0]["systemMessage"]["systemMessage"]  # type: ignore[index]
            self.assertIn("Handover rule:", msg_handover)

            # Disabled via settings
            self.assertEqual(
                local_hooks.handle_local_hook_payload(
                    payload,
                    settings=_make_settings(data_dir=tmp_path / "data", enabled=False),
                    env={},
                ),
                {},
            )
            # Skipped for Telegram-originated agy -p turns
            self.assertEqual(
                local_hooks.handle_local_hook_payload(
                    payload,
                    settings=settings,
                    env={"PANTHEONMESH_ORIGIN": "telegram"},
                ),
                {},
            )
            # Skipped for child subagents
            self.assertEqual(
                local_hooks.handle_local_hook_payload(
                    payload,
                    settings=settings,
                    env={"ANTIGRAVITY_ROOT_CONVERSATION_ID": "root-conv"},
                ),
                {},
            )

    def test_pre_invocation_debounced_budget_reminder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "repo"
            ws.mkdir()
            artifacts = tmp_path / "artifacts"
            artifacts.mkdir()
            settings = _make_settings(data_dir=tmp_path / "data", budget_steps=30)

            base = {
                "hookEventName": "PreInvocation",
                "conversationId": "conv-99",
                "cwd": str(ws),
                "artifactDirectoryPath": str(artifacts),
                "invocationNum": 0,
                "initialNumSteps": 10,
            }
            # Below threshold -> {}
            self.assertEqual(local_hooks.handle_local_hook_payload(base, settings=settings, env={}), {})

            # Non-zero invocationNum -> {}
            self.assertEqual(
                local_hooks.handle_local_hook_payload(
                    {**base, "invocationNum": 1, "initialNumSteps": 35},
                    settings=settings,
                    env={},
                ),
                {},
            )

            # Threshold crossed at invocationNum == 0 -> emits strict PreInvocation injectSteps once
            over = {**base, "invocationNum": 0, "initialNumSteps": 35}
            out1 = local_hooks.handle_local_hook_payload(over, settings=settings, env={})
            self.assertIn("injectSteps", out1)
            sys_step = out1["injectSteps"][0]["systemMessage"]  # type: ignore[index]
            self.assertIn("35", sys_step["systemMessage"])
            self.assertIn("user_markdown", sys_step["metadata"])
            state_file = artifacts / "scratch" / local_hooks.STATE_FILENAME
            self.assertTrue(state_file.exists())

            # Second invocation in same bucket is debounced
            out2 = local_hooks.handle_local_hook_payload(
                {**base, "invocationNum": 0, "initialNumSteps": 40},
                settings=settings,
                env={},
            )
            self.assertEqual(out2, {})

    def test_install_uninstall_preserves_other_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            hooks_file = tmp_path / ".gemini" / "config" / "hooks.json"
            hooks_file.parent.mkdir(parents=True)
            hooks_file.write_text(
                json.dumps({"pantheonmesh-notify": {"Stop": [{"type": "command", "command": "x"}]}}),
                encoding="utf-8",
            )

            settings = _make_settings(data_dir=tmp_path / "data")
            installed_path = local_hooks.ensure_local_hooks_installed(
                settings,
                target_path=hooks_file,
                python_executable=Path("C:/py/python.exe"),
                project_root=tmp_path,
            )
            self.assertEqual(installed_path, hooks_file)
            data = json.loads(hooks_file.read_text(encoding="utf-8"))
            self.assertIn("pantheonmesh-notify", data)
            self.assertIn(local_hooks.HOOK_NAME, data)
            self.assertIn("SessionStart", data[local_hooks.HOOK_NAME])
            self.assertIn("PreInvocation", data[local_hooks.HOOK_NAME])

            # Idempotent second call
            self.assertEqual(
                local_hooks.ensure_local_hooks_installed(
                    settings,
                    target_path=hooks_file,
                    python_executable=Path("C:/py/python.exe"),
                    project_root=tmp_path,
                ),
                hooks_file,
            )

            # Uninstall preserves sibling hook
            self.assertTrue(local_hooks.uninstall_local_hooks(hooks_file))
            after = json.loads(hooks_file.read_text(encoding="utf-8"))
            self.assertIn("pantheonmesh-notify", after)
            self.assertNotIn(local_hooks.HOOK_NAME, after)

    def test_cli_subcommands_and_empty_stdin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "proj"
            ws.mkdir()
            (ws / "hello.py").write_text("x = 1\n", encoding="utf-8")

            stdout_buf = io.StringIO()
            with patch("sys.stdin", io.StringIO("")), patch("sys.stdout", stdout_buf):
                rc = local_hooks.main(["--hook"])
            self.assertEqual(rc, 0)
            self.assertEqual(stdout_buf.getvalue().strip(), "{}")

            snap_out = io.StringIO()
            with patch("sys.stdout", snap_out):
                rc_snap = local_hooks.main(["snapshot", str(ws)])
            self.assertEqual(rc_snap, 0)
            self.assertIn("hello.py", snap_out.getvalue())

            recent_out = io.StringIO()
            with patch("sys.stdout", recent_out):
                rc_recent = local_hooks.main(["recent", str(ws), "--limit", "5"])
            self.assertEqual(rc_recent, 0)
            self.assertIn("hello.py", recent_out.getvalue())

            list_out = io.StringIO()
            with patch("sys.stdout", list_out):
                rc_list = local_hooks.main(["list", str(ws / "tasks.md"), "add", "Write tests"])
            self.assertEqual(rc_list, 0)
            self.assertIn("- [ ] Write tests", list_out.getvalue())

            san_file = tmp_path / "msg.md"
            san_file.write_text("See [hello.py](file:///s:/repo/hello.py#L1)", encoding="utf-8")
            san_out = io.StringIO()
            with patch("sys.stdout", san_out):
                rc_san = local_hooks.main(["sanitize", "--file", str(san_file)])
            self.assertEqual(rc_san, 0)
            self.assertEqual(san_out.getvalue().strip(), "See hello.py")


if __name__ == "__main__":
    unittest.main()
