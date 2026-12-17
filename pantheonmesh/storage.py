"""SQLite topic state storage for PantheonMesh."""

from __future__ import annotations

import asyncio
from contextlib import closing
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from pantheonmesh.config import Settings

ALLOWED_UPDATE_FIELDS = frozenset({"title", "project_path", "model", "mode", "conversation_id"})


@dataclass(frozen=True)
class TopicState:
    """Persisted state for a single Telegram chat/topic."""

    chat_id: int
    thread_id: int
    title: str
    project_path: str
    model: str
    mode: str
    conversation_id: str
    updated_at: str


def normalize_thread_id(thread_id: int | None) -> int:
    """Map None (General topic or private chat) to 0."""
    return 0 if thread_id is None else int(thread_id)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    return conn


def _row_to_topic(row: sqlite3.Row) -> TopicState:
    return TopicState(
        chat_id=row["chat_id"],
        thread_id=row["thread_id"],
        title=row["title"] or "",
        project_path=row["project_path"],
        model=row["model"],
        mode=row["mode"] or "",
        conversation_id=row["conversation_id"] or "",
        updated_at=row["updated_at"],
    )


def _init_db_sync(settings: Settings) -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    settings.topics_dir.mkdir(parents=True, exist_ok=True)
    legacy_db = settings.DATA_DIR / "hermes.db"
    if legacy_db.exists() and not settings.db_path.exists():
        shutil.copy2(legacy_db, settings.db_path)
    with closing(_connect(settings.db_path)) as conn, conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS topics (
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
        conn.commit()


def _get_topic_sync(settings: Settings, chat_id: int, thread_id: int, title: str | None) -> TopicState:
    with closing(_connect(settings.db_path)) as conn, conn:
        row = conn.execute(
            "SELECT * FROM topics WHERE chat_id = ? AND thread_id = ?",
            (chat_id, thread_id),
        ).fetchone()
        if row is not None:
            topic = _row_to_topic(row)
            if title and title != topic.title:
                now = _now_iso()
                conn.execute(
                    "UPDATE topics SET title = ?, updated_at = ? WHERE chat_id = ? AND thread_id = ?",
                    (title, now, chat_id, thread_id),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM topics WHERE chat_id = ? AND thread_id = ?",
                    (chat_id, thread_id),
                ).fetchone()
                topic = _row_to_topic(row)
            Path(topic.project_path).mkdir(parents=True, exist_ok=True)
            return topic

        default_dir = (settings.topics_dir / f"{chat_id}_{thread_id}").resolve()
        default_dir.mkdir(parents=True, exist_ok=True)
        now = _now_iso()
        conn.execute(
            """
            INSERT INTO topics (chat_id, thread_id, title, project_path, model, mode, conversation_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chat_id,
                thread_id,
                title or "",
                str(default_dir),
                settings.DEFAULT_MODEL,
                settings.DEFAULT_MODE,
                "",
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM topics WHERE chat_id = ? AND thread_id = ?",
            (chat_id, thread_id),
        ).fetchone()
        return _row_to_topic(row)


def _update_topic_sync(settings: Settings, chat_id: int, thread_id: int, **fields: object) -> TopicState:
    invalid = set(fields) - ALLOWED_UPDATE_FIELDS
    if invalid:
        raise ValueError(f"Неприпустимі поля для оновлення теми: {sorted(invalid)}")

    _get_topic_sync(settings, chat_id, thread_id, None)
    if not fields:
        return _get_topic_sync(settings, chat_id, thread_id, None)

    assignments = [f"{key} = ?" for key in fields]
    values: list[object] = [fields[key] for key in fields]
    assignments.append("updated_at = ?")
    values.append(_now_iso())
    values.extend([chat_id, thread_id])

    query = f"UPDATE topics SET {', '.join(assignments)} WHERE chat_id = ? AND thread_id = ?"
    with closing(_connect(settings.db_path)) as conn, conn:
        conn.execute(query, values)
        conn.commit()
        row = conn.execute(
            "SELECT * FROM topics WHERE chat_id = ? AND thread_id = ?",
            (chat_id, thread_id),
        ).fetchone()
        return _row_to_topic(row)


def _list_topics_sync(settings: Settings, chat_id: int) -> list[TopicState]:
    with closing(_connect(settings.db_path)) as conn:
        rows = conn.execute(
            "SELECT * FROM topics WHERE chat_id = ? ORDER BY updated_at DESC",
            (chat_id,),
        ).fetchall()
        return [_row_to_topic(r) for r in rows]


async def init_db(settings: Settings) -> None:
    """Ensure SQLite database and topics directory exist."""
    await asyncio.to_thread(_init_db_sync, settings)


async def get_topic(
    settings: Settings,
    chat_id: int,
    thread_id: int | None,
    title: str | None = None,
) -> TopicState:
    """Get or create state for a chat/topic."""
    return await asyncio.to_thread(_get_topic_sync, settings, chat_id, normalize_thread_id(thread_id), title)


async def update_topic(
    settings: Settings,
    chat_id: int,
    thread_id: int | None,
    **fields: object,
) -> TopicState:
    """Update fields of a chat/topic state row."""
    return await asyncio.to_thread(_update_topic_sync, settings, chat_id, normalize_thread_id(thread_id), **fields)


async def list_topics(settings: Settings, chat_id: int) -> list[TopicState]:
    """List all persisted topics for a chat."""
    return await asyncio.to_thread(_list_topics_sync, settings, chat_id)
