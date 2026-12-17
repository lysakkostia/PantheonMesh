"""SQLite topic state storage for PantheonMesh."""

from __future__ import annotations

import asyncio
from contextlib import closing
import json
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from pantheonmesh.config import Settings

ALLOWED_UPDATE_FIELDS = frozenset(
    {
        "title",
        "project_path",
        "model",
        "mode",
        "conversation_id",
        "context_policy",
        "last_tokens",
        "language",
        "bot_enabled",
        "context_files",
    }
)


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
    context_policy: str = "auto"
    last_tokens: int = 0
    language: str = ""
    bot_enabled: bool = True
    context_files: tuple[str, ...] = ()


@dataclass(frozen=True)
class PendingPlan:
    """Persisted interactive plan awaiting approval or revision in a topic."""

    chat_id: int
    thread_id: int
    plan_id: str
    status: str
    original_prompt: str
    plan_text: str
    conversation_id: str
    execute_mode: str
    created_at: str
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


def _parse_context_files(raw: object) -> tuple[str, ...]:
    if isinstance(raw, (list, tuple)):
        items = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return ()
        try:
            loaded = json.loads(text)
            items = loaded if isinstance(loaded, list) else [text]
        except json.JSONDecodeError:
            items = [part.strip() for part in text.split(";") if part.strip()]
    else:
        return ()

    seen: list[str] = []
    for item in items:
        cleaned = str(item).strip()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return tuple(seen)


def _serialize_context_files(value: object) -> str:
    return json.dumps(list(_parse_context_files(value)), ensure_ascii=False)


def _row_to_topic(row: sqlite3.Row) -> TopicState:
    keys = row.keys()
    return TopicState(
        chat_id=row["chat_id"],
        thread_id=row["thread_id"],
        title=row["title"] or "",
        project_path=row["project_path"],
        model=row["model"],
        mode=row["mode"] or "",
        conversation_id=row["conversation_id"] or "",
        updated_at=row["updated_at"],
        context_policy=(row["context_policy"] or "auto") if "context_policy" in keys else "auto",
        last_tokens=int(row["last_tokens"] or 0) if "last_tokens" in keys else 0,
        language=(row["language"] or "") if "language" in keys else "",
        bot_enabled=bool(row["bot_enabled"]) if "bot_enabled" in keys else True,
        context_files=_parse_context_files(row["context_files"]) if "context_files" in keys else (),
    )


def _row_to_pending_plan(row: sqlite3.Row) -> PendingPlan:
    return PendingPlan(
        chat_id=row["chat_id"],
        thread_id=row["thread_id"],
        plan_id=row["plan_id"],
        status=row["status"],
        original_prompt=row["original_prompt"],
        plan_text=row["plan_text"],
        conversation_id=row["conversation_id"] or "",
        execute_mode=row["execute_mode"] or "accept-edits",
        created_at=row["created_at"],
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
                context_policy TEXT NOT NULL DEFAULT 'auto',
                last_tokens INTEGER NOT NULL DEFAULT 0,
                language TEXT NOT NULL DEFAULT '',
                bot_enabled INTEGER NOT NULL DEFAULT 1,
                context_files TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (chat_id, thread_id)
            )
            """
        )
        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(topics)").fetchall()
        }
        if "context_policy" not in existing_cols:
            conn.execute("ALTER TABLE topics ADD COLUMN context_policy TEXT NOT NULL DEFAULT 'auto'")
        if "last_tokens" not in existing_cols:
            conn.execute("ALTER TABLE topics ADD COLUMN last_tokens INTEGER NOT NULL DEFAULT 0")
        if "language" not in existing_cols:
            conn.execute("ALTER TABLE topics ADD COLUMN language TEXT NOT NULL DEFAULT ''")
        if "bot_enabled" not in existing_cols:
            conn.execute("ALTER TABLE topics ADD COLUMN bot_enabled INTEGER NOT NULL DEFAULT 1")
        if "context_files" not in existing_cols:
            conn.execute("ALTER TABLE topics ADD COLUMN context_files TEXT NOT NULL DEFAULT '[]'")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pending_plans (
                chat_id INTEGER NOT NULL,
                thread_id INTEGER NOT NULL,
                plan_id TEXT NOT NULL,
                status TEXT NOT NULL,
                original_prompt TEXT NOT NULL,
                plan_text TEXT NOT NULL,
                conversation_id TEXT NOT NULL DEFAULT '',
                execute_mode TEXT NOT NULL DEFAULT 'accept-edits',
                created_at TEXT NOT NULL,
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
            INSERT INTO topics (
                chat_id, thread_id, title, project_path, model, mode, conversation_id,
                context_policy, last_tokens, language, bot_enabled, context_files, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chat_id,
                thread_id,
                title or "",
                str(default_dir),
                settings.DEFAULT_MODEL,
                settings.DEFAULT_MODE,
                "",
                settings.DEFAULT_CONTEXT_POLICY,
                0,
                "",
                1,
                "[]",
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
    values: list[object] = []
    for key in fields:
        val = fields[key]
        if key == "bot_enabled":
            values.append(1 if bool(val) else 0)
        elif key == "context_files":
            values.append(_serialize_context_files(val))
        else:
            values.append(val)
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


def _get_topic_language_sync(settings: Settings, chat_id: int, thread_id: int) -> str:
    if not settings.db_path.exists():
        return ""
    try:
        with closing(_connect(settings.db_path)) as conn:
            row = conn.execute(
                "SELECT language FROM topics WHERE chat_id = ? AND thread_id = ?",
                (chat_id, thread_id),
            ).fetchone()
            return str(row["language"] or "") if row is not None else ""
    except sqlite3.Error:
        return ""


async def get_topic_language(settings: Settings, chat_id: int, thread_id: int | None) -> str:
    """Read persisted per-topic language override without creating topic rows or directories."""
    return await asyncio.to_thread(_get_topic_language_sync, settings, chat_id, normalize_thread_id(thread_id))


def _get_topic_bot_enabled_sync(settings: Settings, chat_id: int, thread_id: int) -> bool:
    if not settings.db_path.exists():
        return True
    try:
        with closing(_connect(settings.db_path)) as conn:
            row = conn.execute(
                "SELECT bot_enabled FROM topics WHERE chat_id = ? AND thread_id = ?",
                (chat_id, thread_id),
            ).fetchone()
            return bool(row["bot_enabled"]) if row is not None else True
    except sqlite3.Error:
        return True


async def get_topic_bot_enabled(settings: Settings, chat_id: int, thread_id: int | None) -> bool:
    """Read persisted per-topic bot_enabled flag without creating topic rows or directories."""
    return await asyncio.to_thread(_get_topic_bot_enabled_sync, settings, chat_id, normalize_thread_id(thread_id))


def _get_pending_plan_sync(settings: Settings, chat_id: int, thread_id: int) -> PendingPlan | None:
    with closing(_connect(settings.db_path)) as conn:
        row = conn.execute(
            "SELECT * FROM pending_plans WHERE chat_id = ? AND thread_id = ?",
            (chat_id, thread_id),
        ).fetchone()
        return _row_to_pending_plan(row) if row is not None else None


def _save_pending_plan_sync(
    settings: Settings,
    chat_id: int,
    thread_id: int,
    *,
    plan_id: str,
    status: str,
    original_prompt: str,
    plan_text: str,
    conversation_id: str,
    execute_mode: str,
) -> PendingPlan:
    now = _now_iso()
    with closing(_connect(settings.db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO pending_plans (
                chat_id, thread_id, plan_id, status, original_prompt, plan_text,
                conversation_id, execute_mode, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(chat_id, thread_id) DO UPDATE SET
                plan_id = excluded.plan_id,
                status = excluded.status,
                original_prompt = excluded.original_prompt,
                plan_text = excluded.plan_text,
                conversation_id = excluded.conversation_id,
                execute_mode = excluded.execute_mode,
                updated_at = excluded.updated_at
            """,
            (
                chat_id,
                thread_id,
                plan_id,
                status,
                original_prompt,
                plan_text,
                conversation_id,
                execute_mode,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM pending_plans WHERE chat_id = ? AND thread_id = ?",
            (chat_id, thread_id),
        ).fetchone()
        return _row_to_pending_plan(row)


def _clear_pending_plan_sync(settings: Settings, chat_id: int, thread_id: int) -> bool:
    with closing(_connect(settings.db_path)) as conn, conn:
        cursor = conn.execute(
            "DELETE FROM pending_plans WHERE chat_id = ? AND thread_id = ?",
            (chat_id, thread_id),
        )
        conn.commit()
        return cursor.rowcount > 0


async def get_pending_plan(settings: Settings, chat_id: int, thread_id: int | None) -> PendingPlan | None:
    """Get the active pending plan for a chat/topic, if any."""
    return await asyncio.to_thread(_get_pending_plan_sync, settings, chat_id, normalize_thread_id(thread_id))


async def save_pending_plan(
    settings: Settings,
    chat_id: int,
    thread_id: int | None,
    *,
    plan_id: str,
    status: str,
    original_prompt: str,
    plan_text: str,
    conversation_id: str,
    execute_mode: str,
) -> PendingPlan:
    """Create or replace the pending plan record for a chat/topic."""
    return await asyncio.to_thread(
        _save_pending_plan_sync,
        settings,
        chat_id,
        normalize_thread_id(thread_id),
        plan_id=plan_id,
        status=status,
        original_prompt=original_prompt,
        plan_text=plan_text,
        conversation_id=conversation_id,
        execute_mode=execute_mode,
    )


async def clear_pending_plan(settings: Settings, chat_id: int, thread_id: int | None) -> bool:
    """Delete any pending plan for a chat/topic and return True if one existed."""
    return await asyncio.to_thread(_clear_pending_plan_sync, settings, chat_id, normalize_thread_id(thread_id))
