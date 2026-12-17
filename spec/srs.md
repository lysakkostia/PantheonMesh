# Software Requirements Specification (SRS)
## HermesMesh — Telegram-First Multi-Topic Orchestrator over Antigravity CLI

**Document Identifier:** `SRS-HERMESMESH-2026-V1`  
**Document Version:** `1.0.0`  
**Document Status:** Approved MVP Baseline + Tracked Roadmap (`SPEC-GATE-01`)  
**Standard Compliance:** IEEE Std 830-1998 / ISO/IEC/IEEE 29148:2018  
**Repository Path:** `HermesMesh/spec/srs.md`  
**Date:** 2026-12-17

---

## 1. Introduction

### 1.1 Purpose
This Software Requirements Specification (SRS) defines the normative requirements for **HermesMesh**: an asynchronous Telegram bot written in Python (`aiogram 3`) that maps Telegram supergroup forum topics to isolated working directories, selectable AI models, and persistent Antigravity CLI (`agy`) conversations. This document serves as the **Single Source of Truth (SSOT)** for implementation, automated verification, and SDD gate auditing.

### 1.2 Scope & Roadmap Boundaries

#### In-Scope (MVP Baseline — Implemented & Verified):
1. Setup-mode discovery (`/id`) and strict single-owner / single-supergroup whitelist access control.
2. Per-topic SQLite persistence (`TopicState`) isolating working directory, model, execution mode, and `ConversationId`.
3. Dynamic model discovery from `agy models` (with 10-minute in-memory TTL cache) and interactive inline-keyboard selection (`/model`).
4. Execution mode switching (`/mode`) and path-sandboxed project binding (`/project`) inside `AllowedRoots`.
5. Non-blocking per-topic concurrency lock, bounded parallel subprocess semaphore, and session continuity via `agy -p --output-format json --conversation`.
6. Telegram-safe plain-text formatting and automatic `.md` document attachment (`answer.md`) for responses exceeding 3500 characters.
7. Outbound whitelisted file and photo delivery bridge (`/send` + `[SEND_PHOTO]`/`[SEND_FILE]` directives + `--add-dir`).

#### Planned Roadmap (Controlled Future Increments):
1. Hybrid Telegram + Antigravity Remote Control web handoff (`agy remote-control start`) sharing the same `ConversationId` (`REQ-FR-09`).
2. Two-phase interactive plan approval with inline buttons and SDK tool hooks (`REQ-FR-10`).
3. Voice message and video note (`video_note`) transcription via `ffmpeg` + `faster-whisper` (`REQ-FR-11`).
4. Multi-host worker routing (`@mac` / `@win`) with task leases (`REQ-FR-13`).
5. Dual-repo Git + Google Drive synchronization (`REQ-FR-14`).
6. Life assistant media workflows: Turkish receipt parsing, product photo catalog, and personal `.md` trackers (`REQ-FR-15`).
7. Token optimization, per-topic context policies (`ephemeral` / `auto` / `sticky`), and deterministic PC-side hooks (`REQ-FR-16`).

### 1.3 Definitions, Acronyms, and Ubiquitous Language
All domain concepts (`TopicState`, `ThreadId`, `OwnerUser`, `AllowedChat`, `AllowedRoots`, `SetupMode`, `AgyResult`, `ConversationId`, `ExecutionMode`, `RemoteControlInstance`, `WorkerNode`, `SDDGate`) are normatively defined in [`spec/glossary.md`](glossary.md).

### 1.4 Specification-Driven Development (SDD) Protocol
Development follows the four-phase SDD loop documented in [`docs/CODING_CONVENTION.md`](../docs/CODING_CONVENTION.md) and enforced by [`scripts/gate_verify.py`](../scripts/gate_verify.py):

```text
[ Phase 1: SPEC ] ──▶ [ Phase 2: TEST ] ──▶ [ Phase 3: CODE ] ──▶ [ Phase 4: GATE ]
   (spec/*.md)         (tests/test_*.py)     (hermesmesh/*.py)     (scripts/gate_verify.py)
```

---

## 2. Overall Description

### 2.1 Product Perspective
HermesMesh runs as a local long-polling Telegram bot daemon on the host workstation, delegating prompts to `agy.exe` via `asyncio.create_subprocess_exec`.

```text
[ Telegram iOS / Desktop (Supergroup Topics) ]
                     │  Bot API (Long Polling)
                     ▼
┌──────────────────────────────────────────────────────────┐
│ HermesMesh Bot (Python 3.14 + aiogram 3)                 │
│                                                          │
│  ┌───────────────────────┐   ┌────────────────────────┐  │
│  │ AccessControl         │──▶│ Command & Prompt       │  │
│  │ Middleware (Whitelist)│   │ Router (handlers.py)   │  │
│  └───────────────────────┘   └──────────┬─────────────┘  │
│                                         │                │
│  ┌───────────────────────┐   ┌──────────▼─────────────┐  │
│  │ TopicState Store      │◀──│ Agy Subprocess Runner  │  │
│  │ (SQLite hermes.db)    │   │ (Locks + Semaphore)    │  │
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
2. **Telegram Bot API Limits**: Message edits/replies are capped at 4096 characters; inline `callback_data` is capped at 64 bytes; agent replies are sent as plain text (no `parse_mode`) to prevent Markdown parse failures.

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
* **Description**: The system shall persist independent configuration and conversation state for each `(chat_id, thread_id)` pair in SQLite (`data/hermes.db`).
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
  1. Agent output and errors shall be sent/edited as plain text without `parse_mode`.
  2. Successful responses shall include a footer `— <model> · <duration>s · <tokens> tok`.
  3. Responses whose formatted text exceeds 3500 characters shall edit the status message to a <=500-character preview and attach the full response as `answer.md` via `answer_document` in the same topic.

#### REQ-FR-08: Fail-Fast Configuration & Startup Lifecycle
* **Description**: The system shall load `.env` settings without requiring `BOT_TOKEN` at import time, validate `BOT_TOKEN` on CLI startup, and register bot commands in Telegram.
* **Acceptance Criteria**:
  1. Importing `hermesmesh.config`, `hermesmesh.agy_runner`, `hermesmesh.storage`, or `hermesmesh.handlers` without `.env` shall succeed cleanly.
  2. Executing `python -m hermesmesh` with an empty `BOT_TOKEN` shall print a clear Ukrainian error to `stderr` and exit with code `1`.
  3. `parse_duration_seconds` shall convert Go-style durations (`15m`, `60s`, `1h30m`, `500ms`) into seconds and fall back to `900.0` on invalid input.

#### REQ-FR-12: Outbound Whitelisted File & Photo Delivery Bridge
* **Description**: The system shall allow locating and sending photos and documents from whitelisted user/workspace directories to Telegram via direct `/send` commands or structured directives in `agy` responses.
* **Acceptance Criteria**:
  1. `ALLOWED_FILE_ROOTS` configuration (semicolon-separated dirs, defaulting to `Desktop` + `Downloads` + `DATA_DIR/topics`), with existing roots passed to `agy` via repeatable `--add-dir` (excluding `cwd`) so `agy` can locate requested files without disabling sandbox protections.
  2. Direct zero-LLM `/send <path_or_query>` command: resolves exact path or performs bounded case-insensitive filename search (max depth 3, skipping `.git`, `.venv`, `node_modules`) across `[topic.project_path] + ALLOWED_FILE_ROOTS`, validates against the whitelist and Telegram size limits (50 MB document / 10 MB photo), and sends via `answer_photo` (for `.jpg`/`.jpeg`/`.png`/`.webp` <= 10 MB) or `answer_document`.
  3. Agent outbound directive bridge: parses `[SEND_PHOTO: <abs_path>]` and `[SEND_FILE: <abs_path>]` lines from `agy` output (up to 5 per reply), strips directive lines from the visible message, validates each path against `[topic.project_path] + ALLOWED_FILE_ROOTS`, and delivers matching files/photos in the same topic (reporting per-file validation warnings if rejected).

---

### 3.2 Functional Requirements — Planned Roadmap

#### REQ-FR-09: Hybrid Telegram + Antigravity Remote Control Web Handoff (Planned)
* **Description**: The system shall interoperate with a parallel `agy remote-control start` daemon so the owner can seamlessly continue any Telegram topic's `ConversationId` in the Antigravity Web/Mobile Remote Control UI (`https://antigravity.google.com`).
* **Planned Acceptance Criteria**:
  1. Bot responses or `/status` optionally include an inline URL button `🌐 Відкрити в Web` pointing to `https://antigravity.google.com/r/<REMOTE_INSTANCE_ID>?p=c%2F<conversation_id>` when `REMOTE_INSTANCE_ID` is configured.
  2. Telegram turns and Remote Control turns operate sequentially on the same `conversation_id` under single-writer lock discipline.

#### REQ-FR-10: Interactive Two-Phase Plan & Approval Flow (Planned)
* **Description**: The system shall support generating a plan first (`--mode plan`) and presenting inline buttons (`[✅ Виконати]`, `[✏️ Правки]`, `[❌ Скасувати]`) before applying code edits, with an optional future upgrade to Antigravity Python SDK tool-approval hooks.

#### REQ-FR-11: Voice Messages & Video Notes Ingestion (Planned)
* **Description**: The system shall download Telegram `voice` (`.ogg`) and `video_note` (`.mp4`) messages, extract audio via `ffmpeg`, transcribe speech with `faster-whisper`, echo the recognized text, and dispatch it as a topic prompt.

#### REQ-FR-13: Multi-Host Worker Routing (Planned)
* **Description**: The system shall route tasks between an always-on low-power node (`@mac`) and a workstation node (`@win`) via explicit topic defaults or `@host` tags, with lease locking and offline queueing.

#### REQ-FR-14: Dual-Repo Git & Google Drive Sync (Planned)
* **Description**: The system shall keep engine code in a public repository and personal state/configs in a private repository with scheduled/on-demand `/sync`, offloading heavy media to Google Drive.

#### REQ-FR-15: Life Assistant Media & Receipt Workflows (Planned)
* **Description**: The system shall support Turkish receipt image parsing, product packaging catalog photos (Pillow preprocessing + originals), and personal `.md` trackers (`nutrition.md`, `inventory.md`, `shopping.md`).

#### REQ-FR-16: Token Optimization, Automatic Context Lifecycle & Deterministic Local Hooks (Planned)
* **Description**: The system shall minimize token consumption and response latency by automating session lifecycle per topic and offloading deterministic discovery/formatting steps to local PC-side hooks before invoking `agy`.
* **Planned Acceptance Criteria**:
  1. Per-topic context policy (`/context <ephemeral|auto|sticky>`): `ephemeral` (e.g. `#btw` topics) never carries `conversation_id` across turns; `auto` automatically resets stale or bloated sessions (by idle timeout or token threshold) without manual user action from mobile; `sticky` preserves the session until `/new`.
  2. Transparent token breakdown in the response footer (distinguishing total vs `cache_read_tokens`) plus optional one-tap `[🧹 Нова сесія]` button when context grows large.
  3. First-turn-only runtime hint injection (append the file-bridge system hint only when starting a fresh session without `conversation_id`) and post-response text sanitization stripping raw `file:///` Markdown links from plain-text Telegram output.
  4. Deterministic PC-side hooks & zero-LLM fast paths: `/ls [root]` with inline buttons to send recent files in 0 tokens, plus extensible pre-prompt / post-prompt local hooks (e.g. injecting recent Desktop/Downloads filenames or deterministic list/git shortcuts) to keep deterministic work on the PC instead of spending LLM turns.

---

### 3.3 Non-Functional Requirements

#### REQ-NFR-01: Security & Zero Shell Injection
* **Acceptance Criteria**:
  1. All subprocess invocations in `hermesmesh/` shall use `asyncio.create_subprocess_exec` with argument lists; `shell=True` and `create_subprocess_shell` are prohibited.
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
