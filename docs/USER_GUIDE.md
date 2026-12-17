**English** | [Українська](USER_GUIDE.uk.md)

# User Guide — PantheonMesh

**PantheonMesh** is a personal self-hosted orchestrator. All files, sessions, and the SQLite database (`data/pantheon.db`) stay locally on your PC, while Telegram acts solely as a convenient mobile control surface.

---

## 1. Security Model: 1 User = 1 Personal Bot

- Each user creates **their own single bot** in `@BotFather` in about one minute for their own PC.
- **Never share your `BOT_TOKEN` with anyone else:** a single token supports only one active `polling` process, and anyone holding the token can read updates from your group.
- Once `.env` (`OWNER_USER_ID` and `ALLOWED_CHAT_ID`) is configured, middleware silently drops all updates from unauthorized users or chats.

---

## 2. Step-by-Step Telegram Setup

1. **Create a bot:** in `@BotFather`, run `/newbot`, choose a name (e.g., `Pantheon`) and an available `@username`, then copy `BOT_TOKEN`.
2. **Disable Group Privacy:** in `@BotFather`, run `/setprivacy` → select your bot → **Disable** (so the bot can see messages in supergroup topics without `@mention`).
3. **Create a private forum supergroup:** enable **Topics** in group settings, add your bot, and grant it **administrator** permissions.
4. **Block adding the bot to other groups:** after adding the bot to your supergroup, run `/setjoingroups` in `@BotFather` → select your bot → **Disable**, preventing outsiders from adding your instance to other chats.
5. **Start in Setup Mode and bind IDs:**
   - Copy `.env.example` to `.env` and fill in `BOT_TOKEN` (leave `OWNER_USER_ID` and `ALLOWED_CHAT_ID` empty for now).
   - Run `.venv\Scripts\python.exe -m pantheonmesh`.
   - Send `/id` in any topic of your group, copy `user_id` to `OWNER_USER_ID` and `chat_id` to `ALLOWED_CHAT_ID` in `.env`, then restart the bot.

---

## 3. Daily Commands

- `/id` — display `user_id`, `chat_id`, and `thread_id` for the current topic.
- `/status` — display the topic's directory, model, mode, `conversation_id`, and lock status.
- `/model [id]` — interactive picker or direct model switch (Gemini / Claude / Orchestrator) for the current topic.
- `/mode <plan|accept-edits|auto|default>` — set the `agy` execution mode.
- `/project <path>` — bind the topic to a project directory inside `ALLOWED_ROOTS` (resets the previous session).
- `/topic [create|rename|close|reopen|preset|files|attach|detach|clear-files]` — programmatically create, rename, close, or reopen forum topics, apply rule presets (`default`, `code`, `plan`, `quick`, `notes`, `life`), and attach per-topic `context_files` (e.g., `Ration.md`, `shopping.md`) that are injected automatically into prompts.
- `/mute` / `/unmute` — toggle silent notes-only mode (`bot_enabled = False`): while muted, the bot ignores all messages and callbacks in that thread until `/unmute` is sent.
- `/send <path|name>` — immediately send a file or photo from allowed directories (`ALLOWED_FILE_ROOTS`, defaulting to Desktop, Downloads, and the topic folder) without spending LLM tokens.
- `/ls [filter]` — list recent files from allowed directories with 2-column buttons for instant delivery to Telegram without calling an LLM.
- `/git_status` — show `git status -sb` in the bound project folder immediately.
- `/diff [stat]` — inspect `git diff` (or compact `--stat`) without spending tokens.
- `/list [file] [add|done|rm <text>]` — update a local Markdown checklist in the topic (defaults to `shopping.md`).
- `/context [ephemeral|auto|sticky]` — choose the topic's session retention policy: `ephemeral` (no history), `auto` (auto-reset on idle timeout or token threshold), or `sticky` (with a `[🧹 Нова сесія]` (New session) button).
- `/lang [uk|en|default]` — switch the bot UI language (`uk` or `en`) for the current topic or reset to the global `BOT_LANGUAGE` (`.env`, default `uk`). When `PROMPT_LANGUAGE_HINT=true`, turn 1 of a fresh session also passes a compact language hint to `agy`.
- `/plan <task>` — two-phase planning: `agy --mode plan` first produces a step-by-step plan with `[✅ Виконати]` (Execute), `[✏️ Правки]` (Revise), `[❌ Скасувати]` (Cancel) buttons and applies changes only after approval.
- `/cancel` — cancel the active pending plan in the current topic.
- `/web` — show `agy remote-control` status and the **`🌐 Відкрити в Web`** (Open in Web) button to continue the session on [antigravity.google.com](https://antigravity.google.com).
- `/new` — clear `conversation_id` and start a fresh conversation in the topic.
- `/help` — show concise command help.

Agent replies automatically format Markdown (headings, bold/italic, code blocks, lists, HTTP links) into safe Telegram HTML (`parse_mode="HTML"`), export `answer.md` when exceeding message limits, and fall back to plain text if Telegram rejects any entity.

---

## 4. Telegram Notifications for Chat Completion (App / IDE / CLI)

To receive an instant notification in your supergroup whenever any chat in **Antigravity App**, **Antigravity IDE**, or **Antigravity CLI** finishes a turn (`Stop`) or asks a clarifying question (`ask_question`) and waits for input:

1. In `.env`, verify `BOT_TOKEN` and `ALLOWED_CHAT_ID` (or `OWNER_USER_ID`) are set. Optionally configure:
   - `REMOTE_CONTROL_APP_INSTANCE_ID=<id>` — enables direct `🌐 Відкрити в Web` (Open in Web) links for Antigravity App notifications;
   - `NOTIFY_THREAD_ID=<thread_id>` — target topic ID for alerts (defaults to General if empty);
   - `NOTIFY_ROUTE_BY_PROJECT=true` — automatically route alerts to the topic bound to the matching project (`/project`);
   - `NOTIFY_INCLUDE_USAGE=true` — include remaining quota limits (`Gemini` and `Claude/GPT` `5h` / `7d`) from `agy usage --json` (enabled by default).
2. Create a dedicated queue topic (for example, `🔔 Черга`) or install the global lifecycle hook in `~/.gemini/config/hooks.json` (starting `python -m pantheonmesh` also syncs the hook automatically):
   ```powershell
   .venv\Scripts\python.exe -m pantheonmesh.notify_hook --create-topic "🔔 Черга"
   .venv\Scripts\python.exe -m pantheonmesh.notify_hook --install-global
   ```
3. Verify delivery to Telegram:
   ```powershell
   .venv\Scripts\python.exe -m pantheonmesh.notify_hook --test-notify
   ```
*(To disable alerts temporarily without removing the hook, set `NOTIFY_ENABLED=false` in `.env`, or remove the hook completely with `--uninstall-global`.)*

---

## 5. Context Hooks & Local CLI for Any Project (`REQ-FR-16`)

The `pantheonmesh.local_hooks` module brings the same optimizations to both Telegram and local **Antigravity App / IDE / CLI** sessions across any repository on your PC:

1. **Auto-injected context & step-budget guard (`hooks.json`):**
   - `SessionStart` automatically injects a compact repository snapshot (git branch, key files, recent changes) without extra tool calls.
   - `PreInvocation` emits a one-time reminder about `/compact` or starting a new chat and updating `.agents/handover.md` once a session reaches `LOCAL_CONTEXT_BUDGET_STEPS` (default `35`).
   ```powershell
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks --install-global
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks --install-workspace S:\programiren\OtherProject
   ```
2. **Fast zero-token CLI utilities for development:**
   ```powershell
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks snapshot .
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks recent . --limit 10
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks git-status .
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks diff . --stat
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks list .\shopping.md add "Milk"
   ```

---

## 6. Programmatic Topics, Presets & Silent Notes Mode (`REQ-FR-17`)

You can create and configure Telegram supergroup topics either from Telegram (`/topic`) or from your PC terminal:

```powershell
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles presets
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles create "Food Log" --preset life --project S:\programiren\Life
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles create "Notes" --silent
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles rename 123 "Nutrition"
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles mute 123
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles unmute 123
```

Built-in presets: `default` (`auto`), `code` (`sticky`, `accept-edits`), `plan` (`sticky`, `plan`), `quick`/`btw` (`ephemeral`), `notes`/`silent` (`bot_enabled=False`), and `life`/`ration` (`auto` + `Ration.md`, `shopping.md`).
