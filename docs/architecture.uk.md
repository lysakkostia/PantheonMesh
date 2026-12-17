[English](architecture.md) | **Українська**

# Огляд архітектури — PantheonMesh

**Ідентифікатор документа:** `ARCH-PANTHEONMESH-2026-V1`  
**Пов'язане SRS:** [`spec/srs.md`](../spec/srs.md)  
**Дата:** 2026-12-17

---

## 1. Архітектура компонентів

PantheonMesh побудовано як тонкий, відмовостійкий шар оркестрації на Python між Telegram Bot API та Antigravity CLI (`agy`):

| Модуль | Відповідальність |
|---|---|
| [`pantheonmesh/__main__.py`](../pantheonmesh/__main__.py) | Точка входу: налаштування логування, перевірка `BOT_TOKEN`, ініціалізація БД, автозапуск Remote Control, синхронізація lifecycle/контекстних хуків (`ensure_notify_hook_installed`, `ensure_local_hooks_installed`), підключення middleware/роутера, `set_my_commands` і цикл polling. |
| [`pantheonmesh/config.py`](../pantheonmesh/config.py) | Завантажує `.env` у незмінний `Settings`, резолвить `AGY_PATH`, `DATA_DIR`, `ALLOWED_ROOTS`, `ALLOWED_FILE_ROOTS`, `BOT_LANGUAGE`, `PROMPT_LANGUAGE_HINT` та парсить тривалості у стилі Go (`parse_duration_seconds`). |
| [`pantheonmesh/i18n.py`](../pantheonmesh/i18n.py) | Внутрішній `LocaleCatalog` (`uk` / `en`), що забезпечує `t()`, локалізовані списки `BotCommand` (`get_bot_commands`), клавіатуру `/lang` (`build_language_markup`) і мовні підказки першого ходу. |
| [`pantheonmesh/security.py`](../pantheonmesh/security.py) | `AccessControlMiddleware` (`SetupMode` лише `/id` або суворий білий список `OWNER_USER_ID` + `ALLOWED_CHAT_ID`) і `TopicMuteMiddleware` (ігнорує оновлення в темах `bot_enabled=False`, крім `/unmute`). |
| [`pantheonmesh/storage.py`](../pantheonmesh/storage.py) | Асинхронно обгорнуте сховище SQLite (`data/pantheon.db`, автоматично мігрує зі старого `hermes.db`), що зберігає пер-топікові `TopicState` (включно з `bot_enabled` та `context_files`) і `PendingPlan` за ключем `(chat_id, thread_id)`. |
| [`pantheonmesh/agy_runner.py`](../pantheonmesh/agy_runner.py) | Обгортка підпроцесів для `agy models` (кеш 600 с) і `agy -p --output-format json --conversation`, що забезпечує пер-топікові блокування, семафор `MAX_PARALLEL`, `--add-dir`, `--settings` і примусове завершення за таймаутом. |
| [`pantheonmesh/file_bridge.py`](../pantheonmesh/file_bridge.py) | Дозволений міст вихідних медіа та файлів: парсить директиви `[SEND_PHOTO]`/`[SEND_FILE]`, шукає в `ALLOWED_FILE_ROOTS` і перевіряє шлях та ліміти розміру Telegram. |
| [`pantheonmesh/formatting.py`](../pantheonmesh/formatting.py) | Безпечний конвертер Markdown у Telegram HTML (`markdown_to_telegram_html`) і помічники відправки (`safe_edit_text`, `safe_answer_text`) з `html.escape`, захистом ліміту 4096 символів і авто-фолбеком у plain text при `TelegramBadRequest`. |
| [`pantheonmesh/plan_flow.py`](../pantheonmesh/plan_flow.py) | Розмітка кнопок двофазного схвалення плану (`[✅ Виконати]`, `[✏️ Правки]`, `[❌ Скасувати]`), конструктори промптів і типізований реєстр хуків життєвого циклу `PlanHookRegistry`. |
| [`pantheonmesh/remote_control.py`](../pantheonmesh/remote_control.py) | Перевіряє `agy remote-control status` / активний процес `serve`, автоматично запускає демон `--session` для бекенда `agy` і формує посилання переходу `https://antigravity.google.com` (`🌐 Відкрити в Web`). |
| [`pantheonmesh/context_hooks.py`](../pantheonmesh/context_hooks.py) | Спільні zero-LLM утиліти: індексація останніх файлів, зведення `git status`/`diff`, швидке керування Markdown-списками, санітизація `file:///` посилань, футери кешу токенів і політики контексту `ephemeral`/`auto`/`sticky`. |
| [`pantheonmesh/local_hooks.py`](../pantheonmesh/local_hooks.py) | Перевикористовувані хуки життєвого циклу Antigravity `SessionStart`/`PreInvocation` (`hooks.json`) і автономний мультипроєктний CLI (`snapshot`, `recent`, `git-status`, `diff`, `list`, `sanitize`). |
| [`pantheonmesh/notify_hook.py`](../pantheonmesh/notify_hook.py) | Автономний fail-open сповіщувач Antigravity `hooks.json` (`Stop`, `PreToolUse:ask_question`), що надсилає в Telegram алерти про завершення ходу з посиланнями Remote Control для App, IDE та CLI. |
| [`pantheonmesh/topic_profiles.py`](../pantheonmesh/topic_profiles.py) | Програмне керування темами форуму Telegram (`createForumTopic`/`editForumTopic`/`closeForumTopic`/`reopenForumTopic` + локальний CLI), пресети `TopicPreset` та ізольована інжекція `context_files` у промпти (`REQ-FR-17`). |
| [`pantheonmesh/handlers.py`](../pantheonmesh/handlers.py) | Роутер `aiogram`, що обробляє `/id`, `/start`, `/help`, `/status`, `/model`, `/mode`, `/project`, `/topic`, `/mute`, `/unmute`, `/send`, `/ls`, `/git_status`, `/diff`, `/list`, `/context`, `/lang`, `/plan`, `/cancel`, `/web`, `/new`, колбеки планів/контексту/мови й виконання промптів з експортом `answer.md`. |

---

## 2. Схема збереження даних (`data/pantheon.db`)

Таблиця `topics`:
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
Таблиця `pending_plans`:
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
* Загальна тема (General) або приватний чат (`message_thread_id is None`) нормалізуються до `thread_id = 0`.
* Робочі директорії за замовчуванням автоматично створюються в `DATA_DIR/topics/<chat_id>_<thread_id>`.

---

## 3. Модель безпеки та ізоляції

1. **Setup Mode**: коли `OWNER_USER_ID` не задано, усі оновлення, крім `/id`, відкидаються, щоб власник міг безпечно отримати ID у власній супергрупі без доступу до `agy`.
2. **Locked-Down Mode**: щойно налаштовано `OWNER_USER_ID` (і за потреби `ALLOWED_CHAT_ID`), оновлення від будь-яких інших користувачів чи неавторизованих груп мовчки відкидаються до потрапляння в обробники.
3. **Пісочниця файлової системи**: `/project` резолвить шляхи через `Path.resolve()` і перевіряє `is_relative_to` відносно `ALLOWED_ROOTS` перед оновленням `project_path` і скиданням `conversation_id`.
4. **Гігієна секретів**: `.env` виключено через `.gitignore`, а `BOT_TOKEN` ніколи не виводиться в логи й не передається в `agy`.

---

## 4. Модель паралелізму та процесів

* **Пер-топіковий м'ютекс**: кожна пара `(chat_id, thread_id)` має власний `asyncio.Lock`. Одночасні промпти в тій самій темі одразу відповідають `"⏳ У цій темі вже виконується задача"`, щоб ходи не пошкодили спільний `conversation_id` чи робоче дерево.
* **Глобальний обмежений паралелізм**: різні теми виконуються паралельно в межах `MAX_PARALLEL` через `asyncio.Semaphore`.
* **Захист за таймаутом**: `asyncio.wait_for` додає 60-секундний запас до `AGY_TIMEOUT` і викликає `proc.kill()`, якщо `agy` зависає.

---

## 5. Активні інтеграції та заплановані розширення (`REQ-FR-11`, `REQ-FR-13` .. `REQ-FR-20`)

* **Гібридний Telegram + Remote Control (`REQ-FR-09`, активно)**: запуск `agy remote-control start --name "<hostname>-cli" --session` поруч із PantheonMesh відкриває той самий `conversation_id` CLI на `https://antigravity.google.com`, дозволяючи безшовний перехід із тем Telegram у повноцінний Web UI для перегляду diff/плану та назад.
* **Мультихост-воркери (`REQ-FR-13`)**: майбутній розподіл призначає постійні фонові рутини на `@mac`, а важкі локальні збірки на `@win`, координуючись через оренду задач і двосторонню синхронізацію Git + Google Drive (`REQ-FR-14`).
* **Багатоаватарні персони Pantheon (`REQ-FR-18`)**: опційні окремі токени ботів Telegram дозволяють персонам Zeus, Athena, Demeter і Hermes з'являтися з різними аватарами та іменами в тій самій супергрупі, працюючи на одному процесі бекенда та базі даних.
* **Крос-поверхневі сповіщення про завершення ходу (`REQ-FR-20`, активно)**: нативні хуки життєвого циклу Antigravity (`~/.gemini/config/hooks.json` або `.agents/hooks.json`) запускають легкий fail-open сповіщувач (`pantheonmesh.notify_hook`) на подіях `Stop` і `ask_question` для Antigravity App, IDE та CLI, надсилаючи в Telegram односторонній алерт із посиланням Remote Control відповідно до поверхні та пригнічуючи дублікати від ходів `agy -p`, запущених із Telegram.
* **Оптимізація токенів і перевикористовувані контекстні хуки (`REQ-FR-16`, активно)**: спільний детермінований набір утиліт (`context_hooks.py` + `local_hooks.py`) зменшує витрати токенів завдяки zero-token обробникам `/ls`, `/git_status`, `/diff`, `/list`, збагаченню контексту на першому ході, життєвому циклу сесій `ephemeral`/`auto`/`sticky`, санітизації `file:///` посилань і перевикористовуваним хукам `SessionStart`/`PreInvocation` у PantheonMesh та зовнішніх репозиторіях.
* **Вибір мови інтерфейсу бота (`REQ-FR-22`, активно)**: `pantheonmesh/i18n.py` централізує рядки інтерфейсу `uk`/`en`, підписи кнопок, сповіщення `notify_hook`, локалізовані `set_my_commands` (`language_code`), глобальний `BOT_LANGUAGE`, пер-топікові перевизначення `/lang` у `topics.language` та опційну мовну підказку на першому ході (`PROMPT_LANGUAGE_HINT`).
* **Безпечне форматування Markdown → Telegram HTML (`REQ-FR-19`, активно)**: `pantheonmesh/formatting.py` перетворює Markdown-відповіді агента (заголовки, жирний/курсив/закреслення, inline/fenced код, списки, цитати, HTTP-посилання) у безпечний екранований Telegram HTML (`parse_mode="HTML"`), очищує `file:///` посилання, експортує `answer.md` при перевищенні 3500 plain або 4096 HTML символів і автоматично падає у plain text при `TelegramBadRequest`.
* **Програмні теми форуму та пер-топікові профілі правил (`REQ-FR-17`, активно)**: `pantheonmesh/topic_profiles.py`, `TopicMuteMiddleware` і команди `/topic` / `/mute` / `/unmute` дозволяють створювати, перейменовувати, закривати й відкривати теми (через Telegram або CLI), застосовувати пресети (`default`, `code`, `plan`, `quick`, `notes`, `life`), автоматично підставляти безпечні `context_files` у промпти та вмикати тихий режим нотаток (`bot_enabled=False`).
