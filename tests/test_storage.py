"""Unit tests for pantheonmesh.storage."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pantheonmesh.config import Settings
from pantheonmesh.storage import get_topic, init_db, list_topics, normalize_thread_id, update_topic


def _make_settings(data_dir: Path) -> Settings:
    return Settings(
        BOT_TOKEN="",
        OWNER_USER_ID=123,
        ALLOWED_CHAT_ID=-100999,
        AGY_PATH=Path("agy.exe"),
        DEFAULT_MODEL="gemini-4-hydrogen-medium",
        DEFAULT_MODE="",
        AGY_TIMEOUT="15m",
        MAX_PARALLEL=2,
        DATA_DIR=data_dir,
        ALLOWED_ROOTS=((data_dir / "topics").resolve(),),
    )


class TestStorage(unittest.IsolatedAsyncioTestCase):
    """Verify SQLite topic persistence and directory provisioning."""

    async def test_get_update_and_list_topics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _make_settings(Path(tmp))
            await init_db(settings)

            self.assertEqual(normalize_thread_id(None), 0)
            self.assertEqual(normalize_thread_id(42), 42)

            topic = await get_topic(settings, -100999, None, title="General")
            self.assertEqual(topic.thread_id, 0)
            self.assertEqual(topic.model, "gemini-4-hydrogen-medium")
            self.assertEqual(topic.context_policy, "auto")
            self.assertEqual(topic.last_tokens, 0)
            self.assertTrue(Path(topic.project_path).is_dir())

            updated = await update_topic(
                settings,
                -100999,
                None,
                model="claude-opus-5-5-medium",
                conversation_id="conv-123",
                context_policy="sticky",
                last_tokens=4200,
            )
            self.assertEqual(updated.model, "claude-opus-5-5-medium")
            self.assertEqual(updated.conversation_id, "conv-123")
            self.assertEqual(updated.context_policy, "sticky")
            self.assertEqual(updated.last_tokens, 4200)

            await get_topic(settings, -100999, 77, title="Code")
            topics = await list_topics(settings, -100999)
            self.assertEqual(len(topics), 2)

            with self.assertRaises(ValueError):
                await update_topic(settings, -100999, None, unknown_col="bad")

    async def test_legacy_hermes_db_migration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            legacy_settings = _make_settings(data_dir)
            # Simulate pre-rebrand DB at hermes.db
            import sqlite3
            from contextlib import closing

            with closing(sqlite3.connect(data_dir / "hermes.db")) as conn, conn:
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
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (chat_id, thread_id)
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO topics VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (-100999, 7, "botsetup", str(data_dir / "topics" / "t7"), "gemini-4-hydrogen-medium", "", "c1", "2026-12-17"),
                )

            await init_db(legacy_settings)
            self.assertTrue((data_dir / "pantheon.db").exists())
            migrated = await get_topic(legacy_settings, -100999, 7)
            self.assertEqual(migrated.conversation_id, "c1")
            self.assertEqual(migrated.context_policy, "auto")
            self.assertEqual(migrated.last_tokens, 0)


if __name__ == "__main__":
    unittest.main()
