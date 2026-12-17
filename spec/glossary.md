# Domain Glossary & Ubiquitous Language

**Document Identifier:** `GLOSS-PANTHEONMESH-2026-V1`  
**Associated SRS:** [`spec/srs.md`](srs.md)  
**Date:** 2026-12-17

---

To eliminate ambiguity between Telegram Bot API concepts, Antigravity CLI (`agy`) internals, and Python implementation modules, all specifications, code, and tests adhere to the following **Ubiquitous Language**:

| Term | Category | Definition |
|---|---|---|
| **`TopicState`** | Entity (`storage.py`) | Persisted SQLite record in `topics` storing `(chat_id, thread_id)`, `title`, `project_path`, `model`, `mode`, `conversation_id`, `context_policy`, `last_tokens`, `language`, `bot_enabled`, `context_files`, and `updated_at`. |
| **`TopicPreset`** | Profile (`topic_profiles.py`) | Named per-topic rule template (`default`, `code`, `plan`, `quick`/`btw`, `notes`/`silent`, `life`/`ration`) bundling `context_policy`, `mode`, `bot_enabled`, and default `context_files` applied during `/topic create` or `/topic preset`. |
| **`ThreadId`** | Identifier | Telegram `message_thread_id` identifying a forum topic in a supergroup. `None` (General topic or private chat) is normalized to `0`. |
| **`OwnerUser`** | Security Principal | The single Telegram numeric `user_id` (`OWNER_USER_ID`) authorized to control the bot once setup mode completes. |
| **`AllowedChat`** | Security Boundary | Optional Telegram supergroup `chat_id` (`ALLOWED_CHAT_ID`, e.g., `-100...`). When set, only this supergroup and the `OwnerUser` private chat are accepted. |
| **`AllowedRoots`** | Security Boundary | Tuple of resolved absolute directories (`ALLOWED_ROOTS` + `DATA_DIR/topics`) inside which `/project` bindings must reside. |
| **`SetupMode`** | Lifecycle State | Initial restricted state when `OWNER_USER_ID` is unset: only `/id` is processed so the owner can discover `user_id` and `chat_id`. |
| **`AgyResult`** | Value Object (`agy_runner.py`) | Immutable result of a single `agy -p` execution containing `ok`, `text`, `conversation_id`, `duration`, `tokens`, `raw_error`, and optional `input_tokens`, `output_tokens`, `cache_read_tokens`. |
| **`ConversationId`** | Session Token | UUID returned by `agy -p --output-format json` and passed back via `--conversation` to preserve multi-turn agent context. |
| **`ExecutionMode`** | CLI Flag | Optional `agy --mode` preset (`plan`, `accept-edits`, `auto`, or empty string for CLI default). |
| **`RemoteControlInstance`** | Active Integration | An Antigravity CLI Remote Control session (`agy remote-control start --session`) visible on `antigravity.google.com`, sharing the local CLI conversation history with PantheonMesh. |
| **`PendingPlan`** | Entity (`storage.py`) | Persisted SQLite record in `pending_plans` keyed by `(chat_id, thread_id)` holding `plan_id`, `status` (`awaiting_approval` or `awaiting_revision`), `original_prompt`, `plan_text`, `conversation_id`, and `execute_mode`. |
| **`PlanHookRegistry`** | Hook System (`plan_flow.py`) | Typed async hook registry (`before_plan`, `before_execute`, `after_execute`, `on_cancel`) enforcing workspace guardrails and extensible lifecycle checks around two-phase plan execution. |
| **`AgentProfile`** | Planned Entity | A named specialized persona ("god" agent such as `zeus`, `athena`, `demeter`, `hermes`) bundling `model`, `mode`, `context_policy`, `system_prompt`, and `context_files`. |
| **`PersonaBot`** | Planned Integration | An optional secondary Telegram `Bot` token bound to an `AgentProfile` inside the single PantheonMesh process so that god persona posts with its own avatar and display name. |
| **`WorkerNode`** | Planned Integration | A distinct host machine (`win`, `mac`) running a local agent/worker with OS-specific directory mappings and task locking. |
| **`LifecycleNotifyHook`** | Active Integration (`notify_hook.py`) | Native Antigravity `hooks.json` (`Stop` / `PreToolUse:ask_question`) command hook invoking `pantheonmesh.notify_hook` to push one-way turn-completion and input-wait alerts with Remote Control links to Telegram across App, IDE, and CLI. |
| **`ContextPolicy`** | Policy (`context_hooks.py`) | Per-topic session retention mode (`ephemeral`, `auto`, or `sticky`) governing whether `ConversationId` resets every turn, auto-resets on idle/token thresholds, or persists until `/new` / `[🧹 Нова сесія]`. |
| **`ContextHookToolkit`** | Shared Core (`context_hooks.py`, `local_hooks.py`) | Zero-token PC-side helpers for recent file indexing, git status/diff inspection, Markdown checklist shortcuts, `file:///` sanitization, and reusable Antigravity `SessionStart`/`PreInvocation` hooks across repositories. |
| **`WorkspaceSnapshot`** | Value Text (`context_hooks.py`) | Compact deterministic summary of a workspace (git branch/dirty state, key project markers, and recent files) injected on fresh Telegram turns and Antigravity `SessionStart`. |
| **`PantheonVault`** | Planned Repository | Private Git repository storing personal `.md` trackers, parsed receipts, notes, and `MediaIndex` separately from the public PantheonMesh code repository. |
| **`DeviceProfile`** | Planned Policy | Per-host storage retention mode (`full` vs `index-only` / `offload`) controlling whether local media copies are retained permanently or pruned after upload to Google Drive. |
| **`MediaIndex`** | Planned Artifact | Lightweight index inside `PantheonVault` mapping media files across logical folders, Drive paths, local paths, dates, and tags for fast zero-scan lookup. |
| **`SyncCluster`** | Planned Architecture | Multi-device synchronization topology combining `PantheonVault` Git pull/push with a two-way Google Drive media buffer and `Connection.backup()` SQLite snapshots. |
| **`LocaleCatalog`** | Module (`i18n.py`) | Internal i18n dictionary mapping (`uk` / `en`) controlled by global `BOT_LANGUAGE` and per-topic `/lang` overrides (`topics.language`). |
| **`TelegramHtmlFormatter`** | Module (`formatting.py`) | Safe Markdown-to-Telegram HTML converter (`markdown_to_telegram_html`) and delivery helpers (`safe_edit_text`, `safe_answer_text`) enforcing HTML escaping, 4096-char limits, and plain-text fallback on `TelegramBadRequest`. |
| **`SDDGate`** | Verification Policy | Automated 4-stage audit executed by `scripts/gate_verify.py` (unit tests, code convention lint, doc audit, RTM audit). |
