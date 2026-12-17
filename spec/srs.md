# Software Requirements Specification (SRS)
## PantheonMesh — Telegram-First Multi-Topic Orchestrator over Antigravity CLI

**Document Identifier:** `SRS-PANTHEONMESH-2026-V1`  
**Document Version:** `1.7.0`  
**Document Status:** Approved MVP Baseline + Tracked Roadmap (`SPEC-GATE-01`)  
**Standard Compliance:** IEEE Std 830-1998 / ISO/IEC/IEEE 29148:2018  
**Repository Path:** `PantheonMesh/spec/srs.md`  
**Date:** 2026-12-17

---

## 1. Introduction

### 1.1 Purpose
This Software Requirements Specification (SRS) defines the normative requirements for **PantheonMesh** (formerly `HermesMesh`): an asynchronous Telegram bot written in Python (`aiogram 3`) that maps Telegram supergroup forum topics to isolated working directories, selectable AI models, specialized agent personas, and persistent Antigravity CLI (`agy`) conversations. This document serves as the **Single Source of Truth (SSOT)** for implementation, automated verification, and SDD gate auditing.

### 1.2 Scope & Roadmap Boundaries

#### In-Scope (MVP Baseline — Implemented & Verified):
1. Setup-mode discovery (`/id`) and strict single-owner / single-supergroup whitelist access control.
2. Per-topic SQLite persistence (`TopicState`) isolating working directory, model, execution mode, and `ConversationId`.
3. Dynamic model discovery from `agy models` (with 10-minute in-memory TTL cache) and interactive inline-keyboard selection (`/model`).
4. Execution mode switching (`/mode`) and path-sandboxed project binding (`/project`) inside `AllowedRoots`.
5. Non-blocking per-topic concurrency lock, bounded parallel subprocess semaphore, and session continuity via `agy -p --output-format json --conversation`.
6. Telegram-safe plain-text formatting and automatic `.md` document attachment (`answer.md`) for responses exceeding 3500 characters.
7. Outbound whitelisted file and photo delivery bridge (`/send` + `[SEND_PHOTO]`/`[SEND_FILE]` directives + `--add-dir`).
8. Hybrid Telegram + Antigravity Remote Control web handoff (`/web` + `🌐 Відкрити в Web` button sharing `ConversationId`).
9. Two-phase interactive plan approval with inline buttons (`/plan`, `/cancel`, `[✅ Виконати]`, `[✏️ Правки]`, `[❌ Скасувати]`) and typed execution hooks (`REQ-FR-10`).
10. Cross-surface Antigravity turn-completion and input-wait Telegram notifications via native `hooks.json` with 1-tap Remote Control handoff (`REQ-FR-20`).
11. Token optimization, automatic per-topic context lifecycle (`ephemeral` / `auto` / `sticky`), zero-token local/Telegram fast-path commands (`/ls`, `/git_status`, `/diff`, `/list`), and reusable Antigravity `SessionStart`/`PreInvocation` hooks + multi-project CLI (`REQ-FR-16`).
12. Bilingual user-facing documentation: English primary (`README.md`, `docs/*.md`) with synchronized Ukrainian mirrors (`README.uk.md`, `docs/*.uk.md`), language switcher headers, and automated pair/link auditing (`REQ-FR-21`).
13. Selectable bot interface language (`uk` / `en`) globally (`BOT_LANGUAGE`) and per-topic (`/lang`) via an internal `LocaleCatalog`, localized `set_my_commands`, localized `notify_hook` alerts, and optional turn-1 language hint (`REQ-FR-22`).
14. Safe Markdown-to-Telegram HTML formatting (`parse_mode="HTML"`) with `html.escape`, `file:///` link stripping, 4096-char HTML overflow protection (`answer.md`), and automatic plain-text fallback on `TelegramBadRequest` (`REQ-FR-19`).
15. Programmatic Telegram forum topic provisioning (`/topic create|rename|close|reopen|preset|attach|detach|files` + local CLI), per-topic rule profiles & `context_files` auto-injection, and silent notes-only mode (`bot_enabled = False`, `/mute`, `/unmute`) (`REQ-FR-17`).

#### Planned Roadmap (Controlled Future Increments):
1. Voice message and video note (`video_note`) transcription via `ffmpeg` + `faster-whisper` (`REQ-FR-11`).
2. Multi-host worker routing (`@mac` / `@win`) with task leases (`REQ-FR-13`).
3. Multi-device sync cluster: private Git vault for `.md` + Google Drive as media buffer/backup, device storage profiles, path index, and scheduled/end-of-turn sync (`REQ-FR-14`).
4. Life assistant media workflows: Turkish receipt parsing, product photo catalog, and personal `.md` trackers (`REQ-FR-15`).
5. Pantheon specialized god personas (`AgentProfile`) and optional multi-avatar Telegram `PersonaBot` delivery (`REQ-FR-18`).

### 1.3 Definitions, Acronyms, and Ubiquitous Language
All domain concepts (`TopicState`, `TopicPreset`, `ThreadId`, `OwnerUser`, `AllowedChat`, `AllowedRoots`, `SetupMode`, `AgyResult`, `ConversationId`, `ExecutionMode`, `RemoteControlInstance`, `PendingPlan`, `PlanHookRegistry`, `ContextPolicy`, `ContextHookToolkit`, `WorkspaceSnapshot`, `AgentProfile`, `PersonaBot`, `WorkerNode`, `LifecycleNotifyHook`, `PantheonVault`, `DeviceProfile`, `MediaIndex`, `SyncCluster`, `LocaleCatalog`, `TelegramHtmlFormatter`, `SDDGate`) are normatively defined in [`spec/glossary.md`](glossary.md).

### 1.4 Specification-Driven Development (SDD) Protocol
Development follows the four-phase SDD loop documented in [`docs/CODING_CONVENTION.md`](../docs/CODING_CONVENTION.md) and enforced by [`scripts/gate_verify.py`](../scripts/gate_verify.py):

```text
[ Phase 1: SPEC ] ──▶ [ Phase 2: TEST ] ──▶ [ Phase 3: CODE ] ──▶ [ Phase 4: GATE ]
   (spec/*.md)         (tests/test_*.py)     (hermesmesh/*.py)     (scripts/gate_verify.py)
```

---

## 2. Overall Description

### 2.1 Product Perspective
PantheonMesh runs as a local long-polling Telegram bot daemon on the host workstation, delegating prompts to `agy.exe` via `asyncio.create_subprocess_exec`.

```text
[ Telegram iOS / Desktop (Supergroup Topics) ]
                     │  Bot API (Long Polling)
                     ▼
┌──────────────────────────────────────────────────────────┐
│ PantheonMesh Bot (Python 3.14 + aiogram 3)               │
│                                                          │
│  ┌───────────────────────┐   ┌────────────────────────┐  │
│  │ AccessControl         │──▶│ Command & Prompt       │  │
│  │ Middleware (Whitelist)│   │ Router (handlers.py)   │  │
│  └───────────────────────┘   └──────────┬─────────────┘  │
│                                         │                │
│  ┌───────────────────────┐   ┌──────────▼─────────────┐  │
│  │ TopicState Store      │◀──│ Agy Subprocess Runner  │  │
│  │ (SQLite pantheon.db)  │   │ (Locks + Semaphore)    │  │
│  └───────────────────────┘   └──────────┬─────────────┘  │
└─────────────────────────────────────────┼────────────────┘
                                          ▼  create_subprocess_exec
                       [ Antigravity CLI (agy -p --conversation) ]
                                          │
                                          ▼  (Shared CLI History)
                       [ Optional: agy remote-control Web UI ]
```

### 2.2 User Classes
1. **Owner Developer (`OwnerUser`)**: Manages multiple coding projects and personal topics from mobile Telegram using isolated forum threads.
2. **SDD Verification Runner**: Executes automated `unittest` suites and SDD gate scripts without requiring a live `BOT_TOKEN`.

### 2.3 Design Constraints
1. **Windows PowerShell `AllSigned` Policy**: `.ps1` scripts are blocked; `.venv\Scripts\python.exe` and `agy.exe` must be invoked directly.
2. **Telegram Bot API Limits**: Message edits/replies are capped at 4096 characters; inline `callback_data` is capped at 64 bytes; agent replies use safely escaped Telegram HTML (`parse_mode="HTML"`, `REQ-FR-19`) with automatic plain-text fallback (`parse_mode=None`) on `TelegramBadRequest`, while error messages stay plain text.

---

## 3. Specific System Requirements

### 3.1 Functional Requirements — MVP Implemented

#### REQ-FR-01: Setup Mode & Whitelist Access Control
* **Description**: The system shall restrict bot access strictly to the configured `OwnerUser` and, when set, the configured `AllowedChat` supergroup or owner private chat.
* **Acceptance Criteria**:
  1. When `OWNER_USER_ID` is unset (`SetupMode`), `AccessControlMiddleware` shall allow only `/id` (including `/id@botname`) and silently drop all other messages and callbacks.
  2. When `OWNER_USER_ID` is set, any `Message` or `CallbackQuery` with missing `from_user` or `from_user.id != OWNER_USER_ID` shall be dropped silently.
  3. When `ALLOWED_CHAT_ID` is set, updates outside `ALLOWED_CHAT_ID` and outside the owner's private chat (`chat.type == "private" and chat.id == OWNER_USER_ID`) shall be dropped silently.
  4. `/id` shall reply in the originating topic with `user_id`, `chat_id`, normalized `thread_id`, and `topic_title` (if present).

#### REQ-FR-02: Per-Topic Isolated State Persistence
* **Description**: The system shall persist independent configuration and conversation state for each `(chat_id, thread_id)` pair in SQLite (`data/pantheon.db`, auto-migrated from legacy `data/hermes.db` if present).
* **Acceptance Criteria**:
  1. `None` thread IDs (General topic or private chat) shall be normalized to `0`.
  2. First access to an unknown `(chat_id, thread_id)` shall create a default row with `project_path = DATA_DIR/topics/<chat_id>_<thread_id>`, create that directory on disk, and apply `DEFAULT_MODEL` and `DEFAULT_MODE`.
  3. `update_topic` shall allow updates only to whitelisted columns (`title`, `project_path`, `model`, `mode`, `conversation_id`) and reject unknown fields with `ValueError`.
  4. Blocking SQLite operations shall run off the event loop via `asyncio.to_thread`.

#### REQ-FR-03: Dynamic Model Discovery & Selection
* **Description**: The system shall query available models from `agy models` and allow per-topic selection via inline keyboard or direct command argument.
* **Acceptance Criteria**:
  1. `list_models` shall parse `id<TAB>Display Name` lines from `agy models` and cache results in memory for 600 seconds per `AGY_PATH`.
  2. `/model` without arguments shall present a 2-column inline keyboard with `m:<model_id>` callback payloads (< 64 bytes).
  3. Selecting a callback button `m:<id>` or calling `/model <id>` shall validate `<id>` against `list_models`, persist the selection to `TopicState`, and confirm in the same topic.
  4. Inline button labels shall strip redundant vendor prefixes (`Gemini 4`, `Gemini`, `Claude`) and compact `Orchestrator`/`Medium` so all labels fit cleanly on mobile 2-column keyboards (<= 19 chars including `"✓ "`).

#### REQ-FR-04: Execution Mode Configuration
* **Description**: The system shall allow configuring the `agy --mode` execution preset per topic.
* **Acceptance Criteria**:
  1. `/mode <plan|accept-edits|auto|default>` shall accept only the four valid modes (case-insensitive) and reply with usage instructions otherwise.
  2. Selecting `default` shall store an empty string (`""`), omitting `--mode` from `agy` invocations.

#### REQ-FR-05: Sandboxed Project Binding
* **Description**: The system shall allow binding a topic's working directory to an existing directory inside `AllowedRoots`.
* **Acceptance Criteria**:
  1. `/project <abs_path>` shall resolve symlinks and `..` segments using `Path.resolve()`.
  2. Paths outside all configured `ALLOWED_ROOTS` (checked via `is_relative_to`) or non-existent / non-directory paths shall be rejected with an error message.
  3. A valid `/project` update shall save `project_path` and reset `conversation_id` to `""` so the new workspace starts a fresh session.

#### REQ-FR-06: Headless Prompt Execution & Session Continuity
* **Description**: The system shall execute non-command text messages in `agy -p` inside the topic's `project_path` while preserving multi-turn sessions and preventing concurrent collisions.
* **Acceptance Criteria**:
  1. Each `(chat_id, thread_id)` shall have a dedicated `asyncio.Lock`; if already locked, incoming prompts shall immediately reply `"⏳ У цій темі вже виконується задача"` without queueing.
  2. Global concurrency across topics shall be bounded by `asyncio.Semaphore(MAX_PARALLEL)`.
  3. `run_prompt` shall pass `["-p", prompt, "--output-format", "json", "--print-timeout", AGY_TIMEOUT, "--disable-slash-commands", "--model", model]`, plus `--mode` and `--conversation` when set, parse the last JSON line from `stdout`, and save the returned `conversation_id`.
  4. `/new` shall clear `conversation_id` (`""`), and `/status` shall display the topic's folder, model, mode, `conversation_id` (or `"нова"`), and lock status.

#### REQ-FR-07: Safe Response Formatting & Long-Output Export
* **Description**: The system shall deliver `agy` responses safely within Telegram message limits without formatting crashes.
* **Acceptance Criteria**:
  1. Agent replies render via safe Telegram HTML (`REQ-FR-19`, `parse_mode="HTML"`) with automatic plain-text fallback (`parse_mode=None`) on `TelegramBadRequest`, while raw errors are sent/edited as plain text without `parse_mode`.
  2. Successful responses shall include a footer `— <model> · <duration>s · <tokens> tok`.
  3. Responses whose formatted text exceeds 3500 characters shall edit the status message to a <=500-character preview and attach the full response as `answer.md` via `answer_document` in the same topic.

#### REQ-FR-08: Fail-Fast Configuration & Startup Lifecycle
* **Description**: The system shall load `.env` settings without requiring `BOT_TOKEN` at import time, validate `BOT_TOKEN` on CLI startup, and register bot commands in Telegram.
* **Acceptance Criteria**:
  1. Importing `pantheonmesh.config`, `pantheonmesh.agy_runner`, `pantheonmesh.storage`, or `pantheonmesh.handlers` without `.env` shall succeed cleanly.
  2. Executing `python -m pantheonmesh` with an empty `BOT_TOKEN` shall print a clear Ukrainian error to `stderr` and exit with code `1`.
  3. `parse_duration_seconds` shall convert Go-style durations (`15m`, `60s`, `1h30m`, `500ms`) into seconds and fall back to `900.0` on invalid input.

#### REQ-FR-09: Hybrid Telegram + Antigravity Remote Control Web Handoff
* **Description**: The system shall interoperate with a parallel `agy remote-control start` daemon so the owner can seamlessly continue any Telegram topic's `ConversationId` in the Antigravity Web/Mobile Remote Control UI (`https://antigravity.google.com`).
* **Acceptance Criteria**:
  1. Optional `REMOTE_CONTROL_INSTANCE_ID` and `REMOTE_CONTROL_NAME` settings in `.env`.
  2. `build_remote_url(conversation_id, instance_id)` shall build `https://antigravity.google.com/r/<instance_id>?p=c%2F<conversation_id>` when both are set, falling back to `https://antigravity.google.com`.
  3. `/web` shall report the topic's `conversation_id`, live `agy remote-control status` (daemon registration/running state & instance name), single-writer sequential turn guidance, and an inline URL button `🌐 Відкрити в Web`.
  4. Successful `handle_prompt` replies (and `/status` when `conversation_id` is non-empty) shall attach the `🌐 Відкрити в Web` inline URL button for 1-tap handoff to Antigravity Remote Control.
  5. At bot startup, when `AGENT_BACKEND == "agy"` and `AUTO_START_REMOTE_CONTROL` is true, PantheonMesh shall check `agy remote-control status` and, if not running, invoke `agy remote-control start --name <REMOTE_CONTROL_NAME> --session` (idempotently, without blocking startup on errors, and skipped for non-Antigravity backends).

#### REQ-FR-10: Two-Phase Interactive Plan Approval & Execution Hooks
* **Description**: The system shall support a two-phase planning and execution workflow (`plan` -> interactive approval -> `execute`) with persisted `PendingPlan` state, inline action buttons, and typed execution hooks (`PlanHookRegistry`).
* **Acceptance Criteria**:
  1. **Phase 1 Plan Generation**: Triggered automatically on non-command text messages when `topic.mode == "plan"`, or one-shot via `/plan <prompt>` (without overwriting `topic.mode`). Runs `agy -p --mode plan`, persists a `PendingPlan` in SQLite (`pending_plans` table keyed by `(chat_id, thread_id)`) with a unique `plan_id`, `status="awaiting_approval"`, `original_prompt`, `plan_text`, `conversation_id`, and `execute_mode`, and attaches inline buttons `[✅ Виконати]` (`p:exec:<plan_id>`), `[✏️ Правки]` (`p:rev:<plan_id>`), `[❌ Скасувати]` (`p:cancel:<plan_id>`), plus optional `[🌐 Відкрити в Web]` URL button when `conversation_id` is present.
  2. **Interactive Approval, Revision & Cancellation**:
     - `[✅ Виконати]` acquires the per-topic lock, re-validates `plan_id` inside the lock (preventing double execution and rejecting stale clicks), removes approval buttons, clears `PendingPlan`, runs `before_execute` hooks, and executes Phase 2 via `agy -p --mode <execute_mode> --conversation <conv_id>`.
     - `[✏️ Правки]` transitions `PendingPlan.status` to `"awaiting_revision"`; the next non-command text message in that topic re-runs Phase 1 (`--mode plan`) with revision feedback and issues a new `plan_id` + approval buttons.
     - `[❌ Скасувати]` or `/cancel` clears `PendingPlan`, invokes `on_cancel` hooks, and confirms cancellation. `/new` and `/project` also clear any pending plan for that topic.
  3. **Execution Hooks & Session CLI Settings**:
     - Typed async `PlanHookRegistry` (`before_plan`, `before_execute`, `after_execute`, `on_cancel`) with a default workspace safety `before_execute` hook verifying `project_path` exists and stays within `ALLOWED_ROOTS`. Returning `HookDecision(allow=False, reason=...)` aborts execution cleanly with the reason shown to the user.
     - Optional `PLAN_EXECUTE_MODE` (`accept-edits` | `auto`, default `accept-edits`) and `AGY_SETTINGS` (passed via `agy --settings` when set) in `Settings`.
  4. **Status & Long-Plan Export**: `/status` and bare `/plan` show pending plan state; plans whose formatted text exceeds 3500 characters export `answer.md` (preserving `REQ-FR-07`) with approval buttons on the summary message.

#### REQ-FR-12: Outbound Whitelisted File & Photo Delivery Bridge
* **Description**: The system shall allow locating and sending photos and documents from whitelisted user/workspace directories to Telegram via direct `/send` commands or structured directives in `agy` responses.
* **Acceptance Criteria**:
  1. `ALLOWED_FILE_ROOTS` configuration (semicolon-separated dirs, defaulting to `Desktop` + `Downloads` + `DATA_DIR/topics`), with existing roots passed to `agy` via repeatable `--add-dir` (excluding `cwd`) so `agy` can locate requested files without disabling sandbox protections.
  2. Direct zero-LLM `/send <path_or_query>` command: resolves exact path or performs bounded case-insensitive filename search (max depth 3, skipping `.git`, `.venv`, `node_modules`) across `[topic.project_path] + ALLOWED_FILE_ROOTS`, validates against the whitelist and Telegram size limits (50 MB document / 10 MB photo), and sends via `answer_photo` (for `.jpg`/`.jpeg`/`.png`/`.webp` <= 10 MB) or `answer_document`.
  3. Agent outbound directive bridge: parses `[SEND_PHOTO: <abs_path>]` and `[SEND_FILE: <abs_path>]` lines from `agy` output (up to 5 per reply), strips directive lines from the visible message, validates each path against `[topic.project_path] + ALLOWED_FILE_ROOTS`, and delivers matching files/photos in the same topic (reporting per-file validation warnings if rejected).

#### REQ-FR-20: Antigravity Turn-Completion & Input-Wait Telegram Notifications
* **Description**: The system shall deliver lightweight, one-way Telegram notifications to the owner's supergroup whenever an interactive Antigravity chat (across Antigravity App GUI, Antigravity IDE, Antigravity CLI, or Antigravity Remote Control) finishes a turn or pauses waiting for user input, enabling immediate PC review or 1-tap Remote Control web continuation without polling.
* **Acceptance Criteria**:
  1. **Cross-Surface Native `hooks.json` Integration**: Uses Antigravity's native lifecycle hooks (`Stop` for turn completion and `PreToolUse` with matcher `ask_question` for mid-turn user questions), discovered uniformly across Antigravity App (`antigravity/`), Antigravity IDE (`antigravity-ide/`), and Antigravity CLI (`antigravity-cli/`) via global `~/.gemini/config/hooks.json` or workspace `.agents/hooks.json`.
  2. **Standalone Fail-Open Notifier (`pantheonmesh/notify_hook.py`)**: Invoked via `"<python>" "<project_root>/pantheonmesh/notify_hook.py" --hook` (or `-m pantheonmesh.notify_hook`, PowerShell `AllSigned`-safe, no `.ps1`), reads camelCase JSON from `stdin` (`conversationId`, `workspacePaths`, `cwd`, `transcriptPath`, `modelName`, `lastUserInput`, `terminationReason`, `fullyIdle`), short-circuits immediately with `{}` when `stdin` is empty/invalid or `hookEventName` is missing, sends a Telegram Bot API `sendMessage` request directly using `.env` credentials (working even when the main polling bot daemon is stopped), enforces a short HTTP timeout (<= 5s), never logs `BOT_TOKEN`, and always emits valid fail-open JSON to `stdout` (`{}` for `Stop`, `{"decision": "allow"}` for `PreToolUse`) with exit code `0`.
  3. **Duplicate, Subagent & Noise Filtering**:
     - Suppresses notifications when `PANTHEONMESH_ORIGIN=telegram` is set in the child environment (injected by `agy_runner.py` for Telegram-originated prompts) to prevent duplicate alerts.
     - Skips premature notifications when `fullyIdle` is `false` (background tasks/subagents still running), skips `terminationReason == "USER_CANCELED"` by default, and ignores child subagent stops when `ANTIGRAVITY_ROOT_CONVERSATION_ID` differs from `conversationId`.
  4. **Surface-Aware Notification & Remote Control Deep-Link**: Detects the originating surface from `transcriptPath` (`App` / `CLI` / `IDE`), formats a compact notification containing machine hostname (`socket.gethostname()`), surface badge, project name (`cwd` / `workspacePaths`), termination/wait reason, chat title/task summary (`ConversationService` title/summary when `ANTIGRAVITY_LS_ADDRESS` & `ANTIGRAVITY_CSRF_TOKEN` are present, plus `lastUserInput`), and optional remaining account quota summary parsed fail-open from `agy usage --json` (`NOTIFY_INCLUDE_USAGE`, default `true`), and attaches a `🌐 Відкрити в Web` inline URL button using `REMOTE_CONTROL_APP_INSTANCE_ID` (for App chats) or `REMOTE_CONTROL_INSTANCE_ID` (for CLI chats), falling back to `https://antigravity.google.com`.
  5. **Topic Routing, Queue Provisioning & Safe Hook Installer**: Routes alerts into `ALLOWED_CHAT_ID` at `NOTIFY_THREAD_ID` (default `0`, General topic), with optional `NOTIFY_ROUTE_BY_PROJECT=true` lookup matching `cwd` against `topics.project_path` in `pantheon.db` before falling back to `NOTIFY_THREAD_ID`. Provides non-destructive JSON merge CLI commands (`--install-global`, `--install-workspace`, `--uninstall`, `--create-topic`, `--test-notify`), idempotent startup hook sync (`ensure_notify_hook_installed` in `pantheonmesh/__main__.py`), and a `NOTIFY_ENABLED` kill switch.

#### REQ-FR-16: Token Optimization, Context Lifecycle & Reusable Local/Telegram Hooks
* **Description**: The system shall minimize token consumption and response latency across both the Telegram bot and local Antigravity sessions (App GUI, IDE, CLI) by automating per-topic session lifecycle, injecting deterministic workspace context once on fresh sessions, and offloading file discovery, git inspection, and list edits to reusable local Python utilities and native Antigravity `hooks.json` hooks.
* **Acceptance Criteria**:
  1. **Shared Deterministic Fast-Path Core (`pantheonmesh/context_hooks.py`)**: Zero-token local discovery, git inspection, and Markdown checklist helpers shared across Telegram handlers and local CLI/hooks — `/ls [root|query]` (recent files list with 2-column inline buttons `ls:<idx>` to send files directly), `/git_status`, `/diff [stat]`, and `/list [file] [add|done|rm <text>]` (sandboxed Markdown checklist editor defaulting to `shopping.md`; Telegram commands use underscores because Telegram Bot API rejects hyphens).
  2. **First-Turn Pre-Prompt Context Enrichment**: Append `build_file_bridge_hint(allowed_roots)` and a compact local workspace/recent-files snapshot (`build_first_turn_enrichment`) **only** when starting a fresh session (`effective_conversation_id == ""`), avoiding redundant token overhead on follow-up turns.
  3. **Automatic Context Lifecycle (`/context [ephemeral|auto|sticky]`)**: Persist `context_policy` (`ephemeral` | `auto` | `sticky`, defaulting to `DEFAULT_CONTEXT_POLICY="auto"`) and `last_tokens` in SQLite `topics` (with automatic `ALTER TABLE` schema migration):
     - `ephemeral`: never carries `conversation_id` across turns.
     - `auto`: automatically resets `conversation_id` when idle time exceeds `CONTEXT_AUTO_IDLE_MINUTES` (default `120`) or `last_tokens` reaches `CONTEXT_AUTO_MAX_TOKENS` (default `120000`), notifying the user concisely.
     - `sticky`: preserves `conversation_id` until `/new` or a 1-tap `[🧹 Нова сесія]` (`ctx:new`) inline button attached alongside `[🌐 Відкрити в Web]`.
  4. **Post-Run Sanitization, Token Breakdown & Git Summary**: Strip raw `file:///` Markdown links (rewriting `file:///` link targets to their label or basename) while preserving HTTP/HTTPS links; parse `input_tokens`, `output_tokens`, and `cache_read_tokens` in `AgyResult` and render `new / cached tok` in the footer when cache metrics are present; optionally append a compact 1-line `git status` note in bound git repositories when `POST_RUN_GIT_STATUS=true`.
  5. **Reusable Local Antigravity Hook & Multi-Project CLI (`pantheonmesh/local_hooks.py`)**: Native fail-open `hooks.json` (`pantheonmesh-context`) supporting `SessionStart` (injects a compact zero-tool-call `WorkspaceSnapshot` via strict protojson `injectSteps`) and debounced `PreInvocation` (gated on `invocationNum == 0`, persisting threshold state in `<artifactDirectoryPath>/scratch/.pantheon_context_hook.json`, emitting a one-time `/compact` / `.agents/handover.md` budget notice once `initialNumSteps >= LOCAL_CONTEXT_BUDGET_STEPS`). Skips child subagents and `PANTHEONMESH_ORIGIN=telegram`. Provides non-destructive `--install-global`, `--install-workspace [PATH]`, `--uninstall-global`, `--uninstall-workspace [PATH]`, idempotent startup sync, plus standalone zero-token CLI subcommands (`snapshot`, `recent`, `git-status`, `diff`, `list`, `sanitize`) reusable in any project.

#### REQ-FR-21: Bilingual Documentation — English Primary + Ukrainian Mirror
* **Description**: The system shall provide user-facing documentation in English as the primary version alongside synchronized Ukrainian (`*.uk.md`) mirror files.
* **Acceptance Criteria**:
  1. `README.md` is English (primary) and the synchronized Ukrainian version lives at `README.uk.md`; both document all registered bot commands.
  2. Every user-facing guide in `docs/` (`docs/USER_GUIDE.md`, `docs/architecture.md`, `docs/CODING_CONVENTION.md`, and any future `docs/*.md`) has a matching `*.uk.md` sibling; `spec/` remains English-only as the Single Source of Truth (SSOT).
  3. Each bilingual pair starts within its top lines with a relative-link language switcher (`English | Українська`, linking to `<stem>.uk.md` on English files and to `<stem>.md` on Ukrainian files).
  4. `scripts/audit_docs.py` verifies that every user-facing doc has a matching `*.uk.md` sibling (with no orphaned `*.uk.md` files and no `*.uk.md` files under `spec/`), validates the switcher links, audits relative links across all Markdown files including `README.uk.md` and `docs/*.uk.md`, and checks bot command coverage in both `README.md` and `README.uk.md`.

#### REQ-FR-22: Selectable Bot Interface Language (`uk` / `en`)
* **Description**: The system shall support configurable bot UI languages (`uk` and `en`) globally and per Telegram topic via an internal i18n catalog (`pantheonmesh/i18n.py`).
* **Acceptance Criteria**:
  1. Internal i18n catalog (`pantheonmesh/i18n.py`) storing `uk` and `en` dictionaries with identical key and placeholder sets, falling back to `uk`, covering all user-facing bot strings (replies, errors, inline button labels, `/help`, command descriptions, prompt hints, and `notify_hook` alerts).
  2. Global `.env` defaults `BOT_LANGUAGE` (`uk` | `en`, default `uk`) and `PROMPT_LANGUAGE_HINT` (default `true`); `/lang [uk|en|default]` command and inline buttons (`lang:uk`, `lang:en`) persisting per-topic overrides in `topics.language` (`""` inherits `BOT_LANGUAGE`) with automatic `ALTER TABLE` SQLite schema migration.
  3. Startup command registration (`register_bot_commands` in `pantheonmesh/__main__.py`) calling `set_my_commands` with localized command descriptions for both `uk` and `en` via Telegram `language_code` (plus fallback using `BOT_LANGUAGE`) across default, group, and `ALLOWED_CHAT_ID` scopes.
  4. Optional compact first-turn language hint (`build_language_hint`) appended only on fresh sessions (`effective_conversation_id == ""`) when `PROMPT_LANGUAGE_HINT=true`; automated unit tests verify `uk`/`en` catalog key & placeholder parity.

#### REQ-FR-19: Safe Markdown-to-Telegram HTML Formatting
* **Description**: The system shall convert standard LLM Markdown output (`#`..`######` headings, `**bold**`, `*italic*`, `` `code` ``, fenced code blocks, bullet lists, blockquotes, strikethrough, and HTTP/HTTPS links) into safely escaped Telegram HTML (`parse_mode="HTML"`), while stripping raw `file:///` Markdown links and guaranteeing delivery via automatic plain-text fallback.
* **Acceptance Criteria**:
  1. `pantheonmesh/formatting.py` (`markdown_to_telegram_html`) converts Markdown headings (`#`..`######` → `<b>...</b>`), `**bold**` / `__bold__` (`<b>`), `*italic*` / `_italic_` (`<i>`), `***bold italic***` (`<b><i>`), `~~strike~~` (`<s>`), `` `code` `` (`<code>`), fenced `` ```lang ... ``` `` (`<pre><code class="language-...">` or `<pre><code>`), bullet lists (`-`/`*`/`+` → `•`), blockquotes (`>` → `<blockquote>`), horizontal rules, and HTTP/HTTPS links (`<a href="...">`), while escaping raw HTML (`html.escape`), preserving `snake_case` identifiers and code-block contents, and stripping raw `file:///` Markdown links via `sanitize_agent_output`.
  2. `safe_edit_text` and `safe_answer_text` send/edit with `parse_mode="HTML"` and automatically fall back to plain text (`parse_mode=None`) if Telegram raises `TelegramBadRequest` (ignoring benign `"message is not modified"`), ensuring no response is ever lost.
  3. Length checks enforce both the 3500-char readable threshold and Telegram's 4096-char HTML limit (`TELEGRAM_MAX_HTML_CHARS = 4096`): responses whose plain text exceeds 3500 chars or whose rendered HTML exceeds 4096 chars export full Markdown as `answer.md` and never truncate inside an HTML tag (falling back to plain summary if HTML summary exceeds 4096 chars).

#### REQ-FR-17: Programmatic Forum Topic Provisioning & Per-Topic Rule Profiles
* **Description**: The system shall allow creating, renaming, closing, and reopening Telegram supergroup forum topics programmatically (via Bot API `create_forum_topic` / `edit_forum_topic` / `close_forum_topic` / `reopen_forum_topic` from `/topic` or local CLI), binding per-topic rule profiles (`TopicPreset`, `context_files`) automatically, and toggling silent bot-free notes mode (`/mute` / `/unmute`).
* **Acceptance Criteria**:
  1. **Programmatic Forum Topic Lifecycle (`/topic` & CLI `pantheonmesh.topic_profiles`)**:
     - `/topic create <name> [preset] [--silent] [--project <path>] [--context <file>]` (and standalone local CLI `python -m pantheonmesh.topic_profiles create ...`) validates preset name, optional `--project` (inside `ALLOWED_ROOTS`), and optional `--context` files before calling Telegram Bot API `create_forum_topic` in `ALLOWED_CHAT_ID` (or current chat), then immediately initializes the SQLite `TopicState` row for `(chat_id, message_thread_id)`.
     - `/topic rename <new_name>`, `/topic close`, and `/topic reopen` invoke Bot API `edit_forum_topic`, `close_forum_topic`, and `reopen_forum_topic` on non-General forum threads (rejecting `thread_id == 0`) and keep `topics.title` synchronized; matching CLI subcommands (`create`, `rename`, `close`, `reopen`, `mute`, `unmute`, `presets`) use bounded HTTP timeouts and never log `BOT_TOKEN`.
  2. **Per-Topic Rule Profiles, Presets & Auto-Injected `context_files`**:
     - SQLite `topics` persists `bot_enabled` (`INTEGER NOT NULL DEFAULT 1`, exposed as `bool`) and `context_files` (`TEXT NOT NULL DEFAULT '[]'`, exposed as `tuple[str, ...]`) with automatic `ALTER TABLE` schema migration and whitelisted `update_topic` fields.
     - Built-in `TopicPreset` definitions (`default`, `code`, `plan`, `quick`/`btw`, `notes`/`silent`, `life`/`ration`) bundle `context_policy`, `mode`, `bot_enabled`, and `context_files` (e.g., `life` attaches `Ration.md`, `shopping.md`); `/topic`, `/topic preset <name>`, `/topic files`, `/topic attach <file>`, `/topic detach <file>`, and `/topic clear-files` inspect and manage per-topic rules.
     - Attached `context_files` are validated against `[topic.project_path] + ALLOWED_ROOTS + ALLOWED_FILE_ROOTS` (blocking path traversal and directories) and automatically injected as a bounded prompt context block (`max_file_chars=2500`, `max_total_chars=6000`, skipping missing files fail-open) whenever prompts or plans run in that topic.
  3. **Silent / Notes-Only Topic Mode (`bot_enabled = False`)**:
     - A topic may be provisioned silent (`--silent` or `notes`/`silent` preset) or toggled via `/mute` / `/unmute`, persisting `bot_enabled` in SQLite (with read-only lookup `get_topic_bot_enabled` creating no rows or directories).
     - `TopicMuteMiddleware` (registered on the router for messages and callback queries, plus an explicit guard in `handle_prompt`) silently ignores all messages and callbacks in threads where `bot_enabled == False`, allowing only `/unmute` (including `/unmute@botname`) until explicitly re-enabled.
     - `/status` displays muted status and attached `context_files` when configured; all `/topic`, `/mute`, and `/unmute` responses and command descriptions are localized in `uk` and `en`.

---

### 3.2 Functional Requirements — Planned Roadmap

#### REQ-FR-14: Multi-Device Sync Cluster — Private Git Vault + Google Drive Media Buffer (Planned)
* **Description**: The system shall keep `.md` knowledge files and personal media (photos, receipts, product catalog) fresh across multiple owner devices (e.g., Windows PC `@win` with ample storage and MacBook `@mac` with limited disk space). Git serves as the source of truth for text, while Google Drive serves as a shared two-way media buffer and backup.
* **Planned Acceptance Criteria**:
  1. **Private Git Vault (`PantheonVault`)**: A separate private repository (outside the public code repo) holds `.md` trackers, notes, parsed receipts, and the media path index. Before a prompt runs in a vault-bound topic, the system runs `git pull --rebase --autostash`. At the end of a turn, or via a local Antigravity `Stop` hook / routine rule, it commits changed files with an automated message and pushes; on merge/rebase conflict it never force-pushes and notifies the owner in Telegram.
  2. **Google Drive as Two-Way Buffer & Backup**: Media syncs bidirectionally between each device's local media root and a Drive folder (e.g., `PantheonMedia/`) on a configurable schedule (`SYNC_INTERVAL`, e.g., daily or weekly) or on demand via `/sync`. Transport is swappable across Google Drive for Desktop mirror folders, `rclone bisync`, or the Antigravity Google Drive plugin for LLM-driven ad-hoc upload/search.
  3. **Device Storage Profiles (`DeviceProfile`)**: Each host declares `full` (retains a complete local media copy, e.g., `@win` PC) or `index-only` / `offload` (uploads new media to Drive and optionally prunes local copies older than N days or on a weekly schedule, retaining only the index, e.g., `@mac`). Offloaded files can be fetched on demand when `/send` or an agent requests them.
  4. **Media Path Index (`MediaIndex`)**: A lightweight index file inside `PantheonVault` (e.g., `media_index.md` or `.jsonl`) maps each media item to its logical folder, Drive path, local path(s), date, tags, and short description so LLMs and zero-token `/ls` / `/send` locate files quickly without scanning disks or losing folder context.
  5. **SQLite Safety**: Live `data/pantheon.db` is never placed inside a cloud-synced folder. Backups use `sqlite3` `Connection.backup()` snapshots uploaded to `PantheonMedia/backups/`.
  6. **Safety & Configuration**: Sync is opt-in (`SYNC_ENABLED`), vault/media roots must remain within `ALLOWED_ROOTS` / `ALLOWED_FILE_ROOTS`, sync failures are fail-open (never blocking replies), and credentials are never logged.

#### REQ-FR-18: Pantheon Agent Profiles & Multi-Avatar Persona Bots (Planned)
* **Description**: The system shall support named specialized agent personas ("god" profiles such as `zeus`, `athena`, `demeter`, `hermes`) that run inside a single unified PantheonMesh process and optionally post through dedicated Telegram bot tokens for distinct avatars and display names.
* **Planned Acceptance Criteria**:
  1. `AgentProfile` definitions bundle `name`, `display_badge`, `model`, `mode`, `context_policy`, `system_prompt`, and `context_files`.
  2. Topics can bind a default persona via `/agent <name>` or invoke one ad-hoc via `@<name> <prompt>` prefix.
  3. **Single-Bot Default & Optional Send-Only Multi-Avatar `PersonaBot`**:
     - **Single-Bot Default (Recommended)**: All `AgentProfile` personas work out of the box via the single primary bot (differentiated by topic icon/title and a compact profile badge) so self-hosted users only ever need one `@BotFather` username.
     - **Optional Multi-Avatar Delivery (Send-Only)**: When an optional persona token (e.g., `BOT_TOKEN_ZEUS`, `BOT_TOKEN_ATHENA`, `BOT_TOKEN_DEMETER`) is configured in `.env` and added to the supergroup, PantheonMesh uses that `Bot` instance strictly in **send-only** mode — no polling is started on secondary bots and `set_my_commands([])` clears their command menu so they never pollute the supergroup `/` autocomplete with `/model@random_bot`. Their `@username` can be arbitrary because Telegram displays only their non-unique Display Name and avatar in the chat feed.

---

### 3.3 Non-Functional Requirements

#### REQ-NFR-01: Security & Zero Shell Injection
* **Acceptance Criteria**:
  1. All subprocess invocations in `pantheonmesh/` shall use `asyncio.create_subprocess_exec` with argument lists; `shell=True` and `create_subprocess_shell` are prohibited.
  2. `--dangerously-skip-permissions` shall never be passed by default.
  3. `.env`, `.venv/`, and `data/` shall remain gitignored, and `BOT_TOKEN` shall never be logged or echoed.

#### REQ-NFR-02: Process Safety & Bounded Timeouts
* **Acceptance Criteria**:
  1. Every `agy` subprocess shall be guarded by `asyncio.wait_for` (`AGY_TIMEOUT + 60s` for prompts, `30s` for `models`) and forcefully killed via `proc.kill()` on timeout.
  2. All subprocess `stdout` and `stderr` streams shall be decoded as UTF-8 with `errors="replace"`.

#### REQ-NFR-03: Windows PowerShell `AllSigned` Compatibility
* **Acceptance Criteria**:
  1. Runtime, tests, and SDD verification scripts shall run directly via `.venv\Scripts\python.exe` without invoking `.ps1` scripts.

#### REQ-NFR-04: Testability, Coding Convention & SDD Traceability
* **Acceptance Criteria**:
  1. Every MVP requirement (`REQ-FR-01..08`, `REQ-NFR-01..04`) shall be covered by automated `unittest` cases and verified by `scripts/gate_verify.py` (tests, convention linter, doc audit, and bidirectional RTM audit).
