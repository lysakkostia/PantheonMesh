# Requirements Traceability Matrix (RTM)
## PantheonMesh — SDD Lifecycle Baseline

**Document Identifier:** `RTM-PANTHEONMESH-2026-V1`  
**Associated SRS:** [`spec/srs.md`](srs.md) (`SRS-PANTHEONMESH-2026-V1`)  
**Status:** Active MVP Baseline (`SPEC-GATE-01`)  
**Date:** 2026-12-17

---

## 1. Overview & SDD Traceability Guarantee

In accordance with **Specification-Driven Development (SDD)**, every module in `pantheonmesh/`, every test suite in `tests/`, and every documentation artifact in `docs/` & `README.md` maps bidirectionally to a requirement in [`spec/srs.md`](srs.md):
1. **Zero orphaned requirements**: All `12` implemented Functional Requirements (`REQ-FR-01`..`REQ-FR-10`, `REQ-FR-12`, `REQ-FR-20`) and `4` Non-Functional Requirements (`REQ-NFR-01`..`REQ-NFR-04`) are verified by automated tests and gate scripts.
2. **Tracked Roadmap**: Planned capabilities (`REQ-FR-11`, `REQ-FR-13`..`REQ-FR-19`) are registered explicitly with `PLANNED` status so future increments follow `SPEC -> TEST -> CODE -> GATE`.
3. **Automated Audit**: Verified programmatically via [`scripts/audit_rtm.py`](../scripts/audit_rtm.py) and [`scripts/gate_verify.py`](../scripts/gate_verify.py).

---

## 2. Bidirectional Traceability Mapping

| Business Goal / Need | SRS Requirement | Ticket ID | Acceptance Criterion | Test Identifier | Implementation Component | Bot Command / UX | Documentation Section | Verification Status |
|---|---|---|---|---|---|---|---|---|
| **Isolate bot access to single owner & supergroup** | `REQ-FR-01` | `PM-MVP-01` | Setup mode allows `/id` only; strict `OWNER_USER_ID` & `ALLOWED_CHAT_ID` whitelist | `tests/test_security.py`<br>`tests/test_handlers.py` | `pantheonmesh/security.py` (`AccessControlMiddleware`)<br>`pantheonmesh/handlers.py` (`cmd_id`) | `/id` | `docs/architecture.md` §3<br>`README.md` §Налаштування | **VERIFIED (PASS)** |
| **Persist per-topic folder, model, mode, and session** | `REQ-FR-02` | `PM-MVP-02` | SQLite `(chat_id, thread_id)` PK, `None->0`, auto topic dir, whitelisted fields | `tests/test_storage.py` | `pantheonmesh/storage.py` (`init_db`, `get_topic`, `update_topic`, `list_topics`) | Automatic per Telegram topic | `docs/architecture.md` §2<br>`spec/glossary.md` (`TopicState`) | **VERIFIED (PASS)** |
| **Discover & switch Gemini/Claude models per topic** | `REQ-FR-03` | `PM-MVP-03` | `agy models` TAB parser + 600s cache + 2-col inline keyboard `m:<id>` | `tests/test_agy_runner.py` (`TestListModels`) | `pantheonmesh/agy_runner.py` (`list_models`)<br>`pantheonmesh/handlers.py` (`cmd_model`, `cb_model`) | `/model [id]` & inline buttons | `docs/architecture.md` §1<br>`README.md` §Команди | **VERIFIED (PASS)** |
| **Control `agy` execution mode per topic** | `REQ-FR-04` | `PM-MVP-04` | Validate `plan`, `accept-edits`, `auto`, `default` (`""`) | `tests/test_handlers.py` (`TestHandlers.test_mode_command`) | `pantheonmesh/handlers.py` (`VALID_MODES`, `cmd_mode`) | `/mode <preset>` | `README.md` §Команди | **VERIFIED (PASS)** |
| **Bind topic safely to allowed local repo** | `REQ-FR-05` | `PM-MVP-05` | `Path.resolve()` + `is_relative_to(ALLOWED_ROOTS)` + reset `conversation_id` | `tests/test_handlers.py` (`TestHandlers.test_project_sandbox`) | `pantheonmesh/handlers.py` (`_is_within_allowed_roots`, `cmd_project`) | `/project <abs_path>` | `docs/architecture.md` §3<br>`README.md` §Команди | **VERIFIED (PASS)** |
| **Run headless prompts with session resume & locks** | `REQ-FR-06` | `PM-MVP-06` | Per-topic `asyncio.Lock`, `MAX_PARALLEL` semaphore, `--conversation` resume | `tests/test_agy_runner.py`<br>`tests/test_handlers.py` | `pantheonmesh/agy_runner.py` (`run_prompt`, `get_topic_lock`)<br>`pantheonmesh/handlers.py` (`handle_prompt`, `cmd_new`, `cmd_status`) | Text prompt, `/new`, `/status` | `docs/architecture.md` §4<br>`README.md` §Команди | **VERIFIED (PASS)** |
| **Prevent Telegram formatting & length crashes** | `REQ-FR-07` | `PM-MVP-07` | Plain text output (`parse_mode=None`), footer, `>3500` chars exported as `answer.md` | `tests/test_handlers.py` (`TestHandlers.test_long_response_exports_md`) | `pantheonmesh/handlers.py` (`handle_prompt`) | `answer.md` attachment + footer | `docs/architecture.md` §1 | **VERIFIED (PASS)** |
| **Load `.env` cleanly and fail fast without token** | `REQ-FR-08` | `PM-MVP-08` | Import-safe `load_settings`, duration parser, exit code `1` if `BOT_TOKEN` missing | `tests/test_config.py` | `pantheonmesh/config.py` (`Settings`, `load_settings`, `parse_duration_seconds`)<br>`pantheonmesh/__main__.py` (`main`) | CLI startup & `/help` | `docs/CODING_CONVENTION.md` §3<br>`README.md` §Встановлення | **VERIFIED (PASS)** |
| **Hybrid Telegram + Remote Control Web handoff** | `REQ-FR-09` | `PM-MVP-10` | `REMOTE_CONTROL_INSTANCE_ID`, `build_remote_url`, `/web`, `🌐 Відкрити в Web` button | `tests/test_remote_control.py`<br>`tests/test_handlers.py` | `pantheonmesh/remote_control.py`<br>`pantheonmesh/handlers.py`<br>`pantheonmesh/config.py` | `/web` & `🌐 Відкрити в Web` | `docs/architecture.md` §1, §5<br>`README.md` §Команди | **VERIFIED (PASS)** |
| **Two-phase interactive plan & approval buttons** | `REQ-FR-10` | `PM-ROAD-02` | Plan preview + `[✅ Виконати]` `[✏️ Правки]` `[❌ Скасувати]` & `PlanHookRegistry` | `tests/test_plan_flow.py`<br>`tests/test_config.py`<br>`tests/test_agy_runner.py` | `pantheonmesh/plan_flow.py`<br>`pantheonmesh/handlers.py`<br>`pantheonmesh/storage.py`<br>`pantheonmesh/agy_runner.py`<br>`pantheonmesh/config.py` | `/plan`, `/cancel` & approval buttons | `docs/architecture.md` §1, §2<br>`README.md` §Команди | **VERIFIED (PASS)** |
| **Voice messages & video notes transcription** | `REQ-FR-11` | `PM-ROAD-03` | `ffmpeg` extraction + `faster-whisper` STT + recognized text echo | `TBD (Roadmap)` | `TBD (Roadmap)` | Voice / `video_note` (planned) | `spec/srs.md` §3.2 | **PLANNED** |
| **Send whitelisted photos & files from PC** | `REQ-FR-12` | `PM-MVP-09` | `ALLOWED_FILE_ROOTS`, `--add-dir`, `/send`, `[SEND_PHOTO]`/`[SEND_FILE]` bridge | `tests/test_file_bridge.py`<br>`tests/test_handlers.py` | `pantheonmesh/file_bridge.py`<br>`pantheonmesh/handlers.py`<br>`pantheonmesh/agy_runner.py` | `/send <path\|name>` & outbound attachments | `docs/architecture.md` §1<br>`README.md` §Команди | **VERIFIED (PASS)** |
| **Multi-host worker routing (`@mac` / `@win`)** | `REQ-FR-13` | `PM-ROAD-05` | Topic host defaults, `@mac`/`@win` overrides, task leases, offline queue | `TBD (Roadmap)` | `TBD (Roadmap)` | `/host` / `@node` (planned) | `spec/srs.md` §3.2<br>`docs/architecture.md` §5 | **PLANNED** |
| **Dual-repo Git & Google Drive sync** | `REQ-FR-14` | `PM-ROAD-06` | Public code repo vs private data repo, scheduled/on-demand `/sync`, Drive media | `TBD (Roadmap)` | `TBD (Roadmap)` | `/sync` (planned) | `spec/srs.md` §3.2 | **PLANNED** |
| **Life assistant receipts & product catalog** | `REQ-FR-15` | `PM-ROAD-07` | Turkish receipt parsing, Pillow product photos, `nutrition.md`/`shopping.md` | `TBD (Roadmap)` | `TBD (Roadmap)` | Photo / life workflows (planned) | `spec/srs.md` §3.2 | **PLANNED** |
| **Token optimization, context policies & local hooks** | `REQ-FR-16` | `PM-ROAD-08` | Pre-LLM `/ls`/shortcuts, recent-files pre-hook, `ephemeral\|auto\|sticky`, post-run cleanup | `TBD (Roadmap)` | `TBD (Roadmap)` | `/context`, `/ls`, `[🧹 Нова сесія]` (planned) | `spec/srs.md` §3.2 | **PLANNED** |
| **Programmatic forum topic provisioning & rules** | `REQ-FR-17` | `PM-ROAD-09` | Bot API `create_forum_topic` (`/topic`), per-topic `context_policy`, `context_files` (`Ration.md`), silent/no-bot notes mode (`/mute`) | `TBD (Roadmap)` | `TBD (Roadmap)` | `/topic`, `/mute` & CLI (planned) | `spec/srs.md` §3.2 | **PLANNED** |
| **Pantheon personas & multi-avatar bots** | `REQ-FR-18` | `PM-ROAD-10` | `AgentProfile` personas (`/agent`, `@name`), optional `BOT_TOKEN_<NAME>` distinct avatars | `TBD (Roadmap)` | `TBD (Roadmap)` | `/agent`, persona bots (planned) | `spec/srs.md` §3.2<br>`spec/glossary.md` | **PLANNED** |
| **Safe Markdown-to-Telegram HTML formatting** | `REQ-FR-19` | `PM-ROAD-11` | Convert Markdown (`###`, `**`, `` ` ``) to escaped HTML (`parse_mode="HTML"`) with plain-text fallback | `TBD (Roadmap)` | `TBD (Roadmap)` | Formatted Telegram replies (planned) | `spec/srs.md` §3.2 | **PLANNED** |
| **Push Telegram alerts on Antigravity turn completion** | `REQ-FR-20` | `PM-ROAD-12` | Native `hooks.json` (`Stop` + `ask_question`), `PANTHEONMESH_ORIGIN` dedup, App/CLI Remote Control button, topic routing | `tests/test_notify_hook.py`<br>`tests/test_config.py`<br>`tests/test_agy_runner.py` | `pantheonmesh/notify_hook.py`<br>`pantheonmesh/config.py`<br>`pantheonmesh/agy_runner.py` | `hooks.json` alert + `🌐 Відкрити в Web` & `--install-global` | `docs/architecture.md` §1, §5<br>`docs/USER_GUIDE.md` §4 | **VERIFIED (PASS)** |
| **Zero shell injection & secret hygiene** | `REQ-NFR-01` | `PM-NFR-01` | Only `create_subprocess_exec`, no `--dangerously-skip-permissions`, `.env` gitignored | `tests/test_agy_runner.py`<br>`scripts/lint_convention.py` | `pantheonmesh/agy_runner.py`<br>`.gitignore` | Internal security invariant | `docs/CODING_CONVENTION.md` §4 | **VERIFIED (PASS)** |
| **Bounded subprocess timeouts & UTF-8 safety** | `REQ-NFR-02` | `PM-NFR-02` | Outer `wait_for` (`AGY_TIMEOUT + 60s`) with `proc.kill()`, `errors="replace"` | `tests/test_agy_runner.py` (`test_run_prompt_timeout_kills_process`) | `pantheonmesh/agy_runner.py` (`_terminate_process`, `run_prompt`) | Internal reliability invariant | `docs/CODING_CONVENTION.md` §4 | **VERIFIED (PASS)** |
| **Windows PowerShell `AllSigned` compatibility** | `REQ-NFR-03` | `PM-NFR-03` | Direct `.venv\Scripts\python.exe` and `agy.exe` invocation (no `.ps1`) | `scripts/gate_verify.py` | `pantheonmesh/config.py`<br>`scripts/gate_verify.py` | Direct CLI execution | `docs/CODING_CONVENTION.md` §1<br>`README.md` §Встановлення | **VERIFIED (PASS)** |
| **Automated tests, convention lint & SDD gate** | `REQ-NFR-04` | `PM-NFR-04` | 100% passing unit tests, PEP 8 / docstrings, doc links & RTM audit | `scripts/gate_verify.py` | `scripts/lint_convention.py`<br>`scripts/audit_docs.py`<br>`scripts/audit_rtm.py` | `gate_verify.py` | `docs/CODING_CONVENTION.md` §5<br>`README.md` §SDD | **VERIFIED (PASS)** |

---

## 3. Coverage Analysis Summary

* **Implemented Functional Requirements:** `12 / 12` (`REQ-FR-01`..`REQ-FR-10`, `REQ-FR-12`, `REQ-FR-20`, `100% VERIFIED (PASS)`).
* **Non-Functional Requirements:** `4 / 4` (`REQ-NFR-01`..`REQ-NFR-04`, `100% VERIFIED (PASS)`).
* **Roadmap Functional Requirements:** `8` (`REQ-FR-11`, `REQ-FR-13`..`REQ-FR-19`, `PLANNED`).
* **Orphaned Requirements / Unreferenced Test Suites / Broken File Links:** `0` (enforced by `scripts/audit_rtm.py`).
