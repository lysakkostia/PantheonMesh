**English** | [Українська](README.uk.md)

# PantheonMesh

A **Python + aiogram 3** Telegram bot for orchestrating **Antigravity CLI (`agy`)** with per-topic isolation in a Telegram supergroup (each forum topic = its own project directory, model, agent profile, and session).

## Requirements
- Windows with Antigravity CLI (`agy.exe`) installed
- Python 3.14 (`C:\Python314\python.exe`, verified for `.venv`)

## Environment Setup
```powershell
C:\Python314\python.exe -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```
*(Do not run `.ps1` activation scripts in PowerShell — invoke `.venv\Scripts\python.exe` directly.)*

## Telegram Bot Setup
1. In `@BotFather`, run `/newbot`, choose a display name and username, and copy the bot token.
2. Also in `@BotFather`, run `/setprivacy` → select your bot → **Disable** (so the bot can read topic messages without `@mention`).
3. Add the bot to your forum-enabled supergroup and grant it **administrator** rights.
4. Create `.env` from the template and fill in `BOT_TOKEN` (leave `OWNER_USER_ID` empty for now):
   ```powershell
   copy .env.example .env
   ```
5. Start the bot:
   ```powershell
   .venv\Scripts\python.exe -m pantheonmesh
   ```
6. Send `/id` in any topic of the supergroup — copy `user_id` into `OWNER_USER_ID` and `chat_id` into `ALLOWED_CHAT_ID` in `.env`, then restart the bot.
7. Run `/model` in a topic, pick a model, and send a task. Bind a topic to a local repository with `/project S:\programiren\<repo>`.

## Bot Commands
- `/id` — show `user_id`, `chat_id`, and `thread_id` of the current topic
- `/status` — show topic state (directory, model, mode, `conversation_id`, lock status)
- `/model [id]` — interactive model picker or direct model selection
- `/mode <plan|accept-edits|auto|default>` — set `agy` execution mode
- `/project <path>` — bind the topic to a directory inside `ALLOWED_ROOTS`
- `/topic [create|rename|close|reopen|preset|files|attach|detach|clear-files]` — programmatically create/manage forum topics, presets (`default`, `code`, `plan`, `quick`, `notes`, `life`), and attached `context_files`
- `/mute` — mute the bot in the current topic (silent notes-only mode, `bot_enabled = False`)
- `/unmute` — re-enable the bot in a muted topic
- `/send <path|name>` — find and send a file or photo from allowed directories (`ALLOWED_FILE_ROOTS`, defaulting to Desktop, Downloads, and the topic folder)
- `/ls [filter]` — list recent files from allowed directories with 1-tap send buttons (zero LLM tokens)
- `/git_status` — show git status in the bound project directory (zero LLM tokens)
- `/diff [stat]` — view `git diff` (or `--stat`) in the project
- `/list [file] [add|done|rm <text>]` — manage a Markdown checklist quickly (defaults to `shopping.md`)
- `/context [ephemeral|auto|sticky]` — configure the topic's context retention policy
- `/lang [uk|en|default]` — set bot UI language (`uk` or `en`) for the current topic (or inherit `BOT_LANGUAGE`)
- `/plan <task>` — generate a plan (`--mode plan`) with interactive approval buttons `[✅ Виконати]` (Execute), `[✏️ Правки]` (Revise), `[❌ Скасувати]` (Cancel)
- `/cancel` — cancel the active pending plan in the current topic
- `/web` — show `agy remote-control` status and a button to open the current session in the Web UI
- `/new` — reset the current session (`conversation_id`) and start fresh
- `/help` — show available commands

## SDD Documentation & Quality Gate
The project follows **Specification-Driven Development (SDD)** (local agent process files `GEMINI.md` and `.agents/` are excluded via `.gitignore`):
- [spec/srs.md](spec/srs.md) — Software Requirements Specification (`SRS-PANTHEONMESH-2026-V1`, MVP + Roadmap)
- [spec/glossary.md](spec/glossary.md) — domain ubiquitous language glossary
- [spec/traceability_matrix.md](spec/traceability_matrix.md) — bidirectional Requirements Traceability Matrix (RTM)
- [docs/CODING_CONVENTION.md](docs/CODING_CONVENTION.md) — Python coding and security standards
- [docs/architecture.md](docs/architecture.md) — system architecture, database schema, and concurrency model
- [docs/USER_GUIDE.md](docs/USER_GUIDE.md) — user guide and self-hosted bot setup
- [logs/spec_gate_decision.md](logs/spec_gate_decision.md) — SDD Gate decision record (`SPEC-GATE-01`)

Run unit tests and the SDD Gate:
```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe scripts/gate_verify.py
```

Local context hooks and utilities (`REQ-FR-16`, reusable across any repository):
```powershell
.venv\Scripts\python.exe -m pantheonmesh.local_hooks --install-global
.venv\Scripts\python.exe -m pantheonmesh.local_hooks --install-workspace S:\path\to\other-repo
.venv\Scripts\python.exe -m pantheonmesh.local_hooks snapshot .
```

Programmatic forum topic provisioning CLI (`REQ-FR-17`):
```powershell
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles presets
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles create "Food Log" --preset life --project S:\programiren\Life
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles create "Private Notes" --silent
```
