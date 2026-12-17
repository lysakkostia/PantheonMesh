"""Unit tests for pantheonmesh.config."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pantheonmesh.config import load_settings, parse_duration_seconds


class TestConfig(unittest.TestCase):
    """Verify duration parsing and Settings loading without requiring .env."""

    def test_parse_duration_seconds(self) -> None:
        self.assertEqual(parse_duration_seconds("15m"), 900.0)
        self.assertEqual(parse_duration_seconds("60s"), 60.0)
        self.assertEqual(parse_duration_seconds("1h30m"), 5400.0)
        self.assertEqual(parse_duration_seconds("500ms"), 0.5)
        self.assertEqual(parse_duration_seconds("45"), 45.0)
        self.assertEqual(parse_duration_seconds("invalid"), 900.0)
        self.assertEqual(parse_duration_seconds(""), 900.0)

    def test_load_settings_defaults_and_allowed_roots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env_file = tmp_path / "nonexistent.env"
            with patch.dict(
                os.environ,
                {"USERPROFILE": str(tmp_path), "DATA_DIR": str(tmp_path / "state")},
                clear=True,
            ):
                settings = load_settings(env_path=env_file)

            self.assertEqual(settings.BOT_TOKEN, "")
            self.assertIsNone(settings.OWNER_USER_ID)
            self.assertIsNone(settings.ALLOWED_CHAT_ID)
            self.assertEqual(settings.DEFAULT_MODEL, "gemini-4-hydrogen-medium")
            self.assertEqual(settings.MAX_PARALLEL, 2)
            expected_topics = (tmp_path / "state" / "topics").resolve()
            self.assertIn(expected_topics, settings.ALLOWED_ROOTS)
            self.assertIn((tmp_path / "Desktop").resolve(), settings.ALLOWED_FILE_ROOTS)
            self.assertIn((tmp_path / "Downloads").resolve(), settings.ALLOWED_FILE_ROOTS)
            self.assertIn(expected_topics, settings.ALLOWED_FILE_ROOTS)
            self.assertEqual(settings.REMOTE_CONTROL_INSTANCE_ID, "")
            self.assertEqual(settings.REMOTE_CONTROL_NAME, "")
            self.assertEqual(settings.REMOTE_CONTROL_APP_INSTANCE_ID, "")
            self.assertTrue(settings.NOTIFY_ENABLED)
            self.assertIsNone(settings.NOTIFY_THREAD_ID)
            self.assertFalse(settings.NOTIFY_ROUTE_BY_PROJECT)
            self.assertEqual(settings.AGENT_BACKEND, "agy")
            self.assertTrue(settings.AUTO_START_REMOTE_CONTROL)
            self.assertEqual(settings.PLAN_EXECUTE_MODE, "accept-edits")
            self.assertEqual(settings.AGY_SETTINGS, "")

            custom_dir = (tmp_path / "custom_files").resolve()
            with patch.dict(
                os.environ,
                {
                    "USERPROFILE": str(tmp_path),
                    "DATA_DIR": str(tmp_path / "state"),
                    "ALLOWED_FILE_ROOTS": str(custom_dir),
                    "AGENT_BACKEND": "claude",
                    "AUTO_START_REMOTE_CONTROL": "false",
                    "REMOTE_CONTROL_INSTANCE_ID": "inst-99",
                    "REMOTE_CONTROL_NAME": "win-cli",
                    "REMOTE_CONTROL_APP_INSTANCE_ID": "app-77",
                    "NOTIFY_ENABLED": "false",
                    "NOTIFY_THREAD_ID": "456",
                    "NOTIFY_ROUTE_BY_PROJECT": "true",
                    "PLAN_EXECUTE_MODE": "auto",
                    "AGY_SETTINGS": '{"effort":"high"}',
                },
                clear=True,
            ):
                custom_settings = load_settings(env_path=env_file)
            self.assertEqual(custom_settings.ALLOWED_FILE_ROOTS, (custom_dir, expected_topics))
            self.assertEqual(custom_settings.AGENT_BACKEND, "claude")
            self.assertFalse(custom_settings.AUTO_START_REMOTE_CONTROL)
            self.assertEqual(custom_settings.REMOTE_CONTROL_INSTANCE_ID, "inst-99")
            self.assertEqual(custom_settings.REMOTE_CONTROL_NAME, "win-cli")
            self.assertEqual(custom_settings.REMOTE_CONTROL_APP_INSTANCE_ID, "app-77")
            self.assertFalse(custom_settings.NOTIFY_ENABLED)
            self.assertEqual(custom_settings.NOTIFY_THREAD_ID, 456)
            self.assertTrue(custom_settings.NOTIFY_ROUTE_BY_PROJECT)
            self.assertEqual(custom_settings.PLAN_EXECUTE_MODE, "auto")
            self.assertEqual(custom_settings.AGY_SETTINGS, '{"effort":"high"}')

    def test_load_settings_invalid_plan_execute_mode_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / "missing.env"
            with patch.dict(
                os.environ,
                {"USERPROFILE": tmp, "PLAN_EXECUTE_MODE": "plan"},
                clear=True,
            ):
                with self.assertRaises(ValueError):
                    load_settings(env_path=env_file)

    def test_load_settings_invalid_int_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / "missing.env"
            with patch.dict(os.environ, {"OWNER_USER_ID": "not_an_int"}, clear=True):
                with self.assertRaises(ValueError):
                    load_settings(env_path=env_file)
            with patch.dict(os.environ, {"USERPROFILE": tmp, "NOTIFY_THREAD_ID": "not_an_int"}, clear=True):
                with self.assertRaises(ValueError):
                    load_settings(env_path=env_file)


if __name__ == "__main__":
    unittest.main()
