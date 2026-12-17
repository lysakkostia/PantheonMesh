**English** | [Українська](architecture.uk.md)

# Architecture Overview — PantheonMesh

**Document Identifier:** `ARCH-PANTHEONMESH-2026-V1`  
**Associated SRS:** [`spec/srs.md`](../spec/srs.md)  
**Date:** 2026-12-17

---

## 1. Component Architecture

PantheonMesh is structured as a thin, resilient Python orchestration layer between the Telegram Bot API and Antigravity CLI (`agy`):

| Module | Responsibility |
|---|---|
| [`pantheonmesh/__main__.py`](../pantheonmesh/__main__.py) | Entry point: logging setup, `BOT_TOKEN` validation, DB initialization, Remote Control auto-start, lifecycle/context hook sync (`ensure_notify_hook_installed`, `ensure_local_hooks_installed`), middleware/router wiring, `set_my_commands`, and polling loop. |
| [`pantheonmesh/config.py`](../pantheonmesh/config.py) | Loads `.env` into immutable `Settings`, resolves `AGY_PATH`, `DATA_DIR`, `ALLOWED_ROOTS`, `ALLOWED_FILE_ROOTS`, `BOT_LANGUAGE`, `PROMPT_LANGUAGE_HINT`, and parses Go-style durations (`parse_duration_seconds`). |
| [`pantheonmesh/i18n.py`](../pantheonmesh/i18n.py) | Internal `LocaleCatalog` (`uk` / `en`) providing `t()`, localized Telegram `BotCommand` lists (`get_bot_commands`), `/lang` inline keyboard (`build_language_markup`), and turn-1 language hints. |
| [`pantheonmesh/security.py`](../pantheonmesh/security.py) | `AccessControlMiddleware` (`SetupMode` `/id`-only or strict `OWNER_USER_ID` + `ALLOWED_CHAT_ID` whitelist) and `TopicMuteMiddleware` (drops updates in `bot_enabled=False` threads except `/unmute`). |
| [`pantheonmesh/storage.py`](../pantheonmesh/storage.py) | Async-wrapped SQLite persistence (`data/pantheon.db`, auto-migrated from `hermes.db`) storing per-topic `TopicState` (including `bot_enabled` and `context_files`) and `PendingPlan` keyed by `(chat_id, thread_id)`. |
| [`pantheonmesh/agy_runner.py`](../pantheonmesh/agy_runner.py) | Subprocess wrapper for `agy models` (600s cache) and `agy -p --output-format json --conversation`, enforcing per-topic locks, `MAX_PARALLEL` semaphore, `--add-dir`, `--settings`, and kill-on-timeout. |
| [`pantheonmesh/file_bridge.py`](../pantheonmesh/file_bridge.py) | Whitelisted outbound media/file bridge: parses `[SEND_PHOTO]`/`[SEND_FILE]` directives, searches `ALLOWED_FILE_ROOTS`, and enforces path + Telegram size limits. |
| [`pantheonmesh/formatting.py`](../pantheonmesh/formatting.py) | Safe Markdown-to-Telegram HTML converter (`markdown_to_telegram_html`) and delivery helpers (`safe_edit_text`, `safe_answer_text`) with `html.escape`, 4096-char HTML overflow protection, and automatic plain-text fallback on `TelegramBadRequest`. |
| [`pantheonmesh/plan_flow.py`](../pantheonmesh/plan_flow.py) | Two-phase interactive plan approval markup (`[✅ Виконати]`, `[✏️ Правки]`, `[❌ Скасувати]`), prompt builders, and typed `PlanHookRegistry` lifecycle hooks. |
| [`pantheonmesh/remote_control.py`](../pantheonmesh/remote_control.py) | Checks `agy remote-control status` / live `serve` process, auto-starts `--session` daemon for `agy` backend, and builds `https://antigravity.google.com` handoff links (`🌐 Відкрити в Web`). |
| [`pantheonmesh/context_hooks.py`](../pantheonmesh/context_hooks.py) | Shared zero-LLM helpers: recent-file indexing, `git status`/`diff` summaries, Markdown checklist shortcuts, `file:///` sanitization, token-cache footers, and `ephemeral`/`auto`/`sticky` context policies. |
| [`pantheonmesh/local_hooks.py`](../pantheonmesh/local_hooks.py) | Reusable Antigravity `SessionStart`/`PreInvocation` lifecycle hooks (`hooks.json`) and standalone multi-repo CLI (`snapshot`, `recent`, `git-status`, `diff`, `list`, `sanitize`). |
| [`pantheonmesh/notify_hook.py`](../pantheonmesh/notify_hook.py) | Standalone fail-open Antigravity `hooks.json` (`Stop`, `PreToolUse:ask_question`) notifier pushing turn-completion alerts with Remote Control links to Telegram across App, IDE, and CLI. |
| [`pantheonmesh/topic_profiles.py`](../pantheonmesh/topic_profiles.py) | Programmatic Telegram forum topic provisioning (`createForumTopic`/`editForumTopic`/`closeForumTopic`/`reopenForumTopic` + local CLI), `TopicPreset` templates, and sandboxed `context_files` prompt injection (`REQ-FR-17`). |
| [`pantheonmesh/handlers.py`](../pantheonmesh/handlers.py) | `aiogram` router handling `/id`, `/start`, `/help`, `/status`, `/model`, `/mode`, `/project`, `/topic`, `/mute`, `/unmute`, `/send`, `/ls`, `/git_status`, `/diff`, `/list`, `/context`, `/lang`, `/plan`, `/cancel`, `/web`, `/new`, plan/context/lang callbacks, and prompt execution with `answer.md` export. |

---

## 2. Persistence Schema (`data/pantheon.db`)

Table `topics`:
```sql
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
);
```
Table `pending_plans`:
```sql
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
);
```
* General topic or private chat (`message_thread_id is None`) is normalized to `thread_id = 0`.
* Default working directories are auto-created under `DATA_DIR/topics/<chat_id>_<thread_id>`.

---

## 3. Security & Isolation Model

1. **Setup Mode**: When `OWNER_USER_ID` is unset, every update except `/id` is dropped so the owner can safely bootstrap IDs in their private supergroup without exposing `agy`.
2. **Locked-Down Mode**: Once `OWNER_USER_ID` (and optionally `ALLOWED_CHAT_ID`) are configured, updates from any other user or unapproved group are dropped silently before reaching handlers.
3. **Filesystem Sandbox**: `/project` resolves paths via `Path.resolve()` and enforces `is_relative_to` against `ALLOWED_ROOTS` before updating `project_path` and resetting `conversation_id`.
4. **Secret Hygiene**: `.env` is excluded via `.gitignore` and `BOT_TOKEN` is never printed or forwarded to `agy`.

---

## 4. Concurrency & Process Model

* **Per-Topic Mutex**: Each `(chat_id, thread_id)` holds an `asyncio.Lock`. Concurrent prompts in the same topic fail fast with `"⏳ У цій темі вже виконується задача"` so turns cannot corrupt a shared `conversation_id` or working tree.
* **Global Bounded Parallelism**: Different topics run concurrently up to `MAX_PARALLEL` via `asyncio.Semaphore`.
* **Timeout Safety**: `asyncio.wait_for` adds a 60-second safety margin on top of `AGY_TIMEOUT` and calls `proc.kill()` if `agy` stalls.

---

## 5. Active Integrations & Planned Extensions (`REQ-FR-11`, `REQ-FR-13` .. `REQ-FR-20`)

* **Hybrid Telegram + Remote Control (`REQ-FR-09`, active)**: Running `agy remote-control start --name "<hostname>-cli" --session` alongside PantheonMesh exposes the exact same CLI `conversation_id` on `https://antigravity.google.com`, allowing seamless handoff from Telegram topics to full Web UI diff/plan review and back.
* **Multi-Host Workers (`REQ-FR-13`)**: Future worker split assigns always-on background routines to `@mac` and heavy local builds to `@win`, coordinated by host leases and dual-repo Git + Google Drive sync (`REQ-FR-14`).
* **Pantheon Multi-Avatar Personas (`REQ-FR-18`)**: Optional per-god Telegram bot tokens allow Zeus, Athena, Demeter, and Hermes personas to appear with distinct avatars and names in the same supergroup while sharing one backend process and database.
* **Cross-Surface Turn-Completion Alerts (`REQ-FR-20`, active)**: Native Antigravity lifecycle hooks (`~/.gemini/config/hooks.json` or `.agents/hooks.json`) fire a lightweight fail-open notifier (`pantheonmesh.notify_hook`) on `Stop` and `ask_question` across Antigravity App, IDE, and CLI, posting a one-way Telegram alert with a surface-aware Remote Control deep-link while suppressing duplicates from Telegram-originated `agy -p` turns.
* **Token Optimization & Reusable Context Hooks (`REQ-FR-16`, active)**: Shared deterministic toolkit (`context_hooks.py` + `local_hooks.py`) reduces token overhead via zero-token `/ls`, `/git_status`, `/diff`, `/list` handlers, 1st-turn workspace enrichment, `ephemeral`/`auto`/`sticky` session lifecycle, `file:///` link sanitization, and reusable `SessionStart`/`PreInvocation` hooks across PantheonMesh and external repositories.
* **Selectable Bot Interface Language (`REQ-FR-22`, active)**: `pantheonmesh/i18n.py` centralizes `uk`/`en` UI strings, button labels, `notify_hook` alerts, localized `set_my_commands` (`language_code`), global `BOT_LANGUAGE`, per-topic `/lang` overrides persisted in `topics.language`, and optional turn-1 language hints (`PROMPT_LANGUAGE_HINT`).
* **Safe Markdown-to-Telegram HTML Formatting (`REQ-FR-19`, active)**: `pantheonmesh/formatting.py` converts agent Markdown (headings, bold/italic/strikethrough, inline/fenced code, bullets, blockquotes, HTTP links) to safely escaped Telegram HTML (`parse_mode="HTML"`), strips raw `file:///` links, exports `answer.md` when plain text > 3500 chars or HTML > 4096 chars, and automatically falls back to plain text on `TelegramBadRequest`.
* **Programmatic Forum Topics & Per-Topic Rule Profiles (`REQ-FR-17`, active)**: `pantheonmesh/topic_profiles.py`, `TopicMuteMiddleware`, and `/topic` / `/mute` / `/unmute` allow creating, renaming, closing, and reopening forum topics (via Telegram or CLI), applying presets (`default`, `code`, `plan`, `quick`, `notes`, `life`), auto-injecting sandboxed `context_files` into prompts, and silencing notes-only threads (`bot_enabled=False`).
