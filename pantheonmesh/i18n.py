"""Internationalization (i18n) catalog and UI localization helpers for PantheonMesh (REQ-FR-22)."""

from __future__ import annotations

from aiogram.types import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup

DEFAULT_LANGUAGE = "uk"
SUPPORTED_LANGUAGES: tuple[str, ...] = ("uk", "en")
VALID_LANGUAGES: frozenset[str] = frozenset(SUPPORTED_LANGUAGES)
CALLBACK_LANG_PREFIX = "lang:"

LANGUAGE_DISPLAY_NAMES: dict[str, str] = {
    "uk": "Українська",
    "en": "English",
}

COMMAND_ORDER: tuple[str, ...] = (
    "id",
    "status",
    "model",
    "mode",
    "project",
    "topic",
    "mute",
    "unmute",
    "send",
    "ls",
    "git_status",
    "diff",
    "list",
    "context",
    "lang",
    "plan",
    "cancel",
    "web",
    "new",
    "help",
)

CATALOG: dict[str, dict[str, str]] = {
    "uk": {
        "cmd_desc.id": "Показати user_id, chat_id і thread_id",
        "cmd_desc.status": "Стан поточної теми",
        "cmd_desc.model": "Обрати модель для теми",
        "cmd_desc.mode": "Режим agy (plan|accept-edits|auto|default)",
        "cmd_desc.project": "Прив'язати папку проєкту",
        "cmd_desc.topic": "Створити/налаштувати тему і файли контексту",
        "cmd_desc.mute": "Вимкнути бота в поточній темі (нотатки)",
        "cmd_desc.unmute": "Увімкнути бота в поточній темі",
        "cmd_desc.send": "Надіслати файл або фото з ПК",
        "cmd_desc.ls": "Останні файли з кнопками відправки",
        "cmd_desc.git_status": "Стан git у папці проєкту",
        "cmd_desc.diff": "Переглянути git diff у проєкті",
        "cmd_desc.list": "Керування Markdown-списком у темі",
        "cmd_desc.context": "Політика сесії (ephemeral|auto|sticky)",
        "cmd_desc.lang": "Мова інтерфейсу бота (uk|en|default)",
        "cmd_desc.plan": "Створити план із кнопками підтвердження",
        "cmd_desc.cancel": "Скасувати активний план у темі",
        "cmd_desc.web": "Відкрити сесію у Web Remote Control",
        "cmd_desc.new": "Почати нову сесію в темі",
        "cmd_desc.help": "Довідка по командах",
        "cli.missing_bot_token": (
            "Помилка: не задано BOT_TOKEN. Скопіюйте .env.example у .env і вкажіть токен бота з @BotFather."
        ),
        "btn.open_web": "🌐 Відкрити в Web",
        "btn.new_session": "🧹 Нова сесія",
        "btn.plan_exec": "✅ Виконати",
        "btn.plan_rev": "✏️ Правки",
        "btn.plan_cancel": "❌ Скасувати",
        "btn.lang_uk": "🇺🇦 Українська",
        "btn.lang_en": "🇬🇧 English",
        "help.text": (
            "PantheonMesh — Telegram-інтерфейс для Antigravity CLI (agy)\n\n"
            "Команди:\n"
            "/id — показати user_id, chat_id і thread_id поточної теми\n"
            "/status — стан поточної теми (папка, модель, режим, сесія)\n"
            "/model [id] — вибрати модель для цієї теми\n"
            "/mode <plan|accept-edits|auto|default> — режим виконання agy\n"
            "/project <шлях> — прив'язати тему до папки проєкту\n"
            "/topic [create|rename|close|reopen|preset|files|attach|detach] — керувати темою і правилами\n"
            "/mute — вимкнути бота у цій темі (тихий режим нотаток)\n"
            "/unmute — знову увімкнути бота у цій темі\n"
            "/send <шлях|назва> — надіслати файл або фото з дозволених папок\n"
            "/ls [фільтр] — останні файли в дозволених папках із кнопками відправки\n"
            "/git_status — стан git у прив'язаній папці проєкту\n"
            "/diff [stat] — перегляд git diff (або --stat) без витрати токенів\n"
            "/list [файл] [add|done|rm <текст>] — швидке керування Markdown-списком\n"
            "/context [ephemeral|auto|sticky] — політика збереження сесії теми\n"
            "/lang [uk|en|default] — мова інтерфейсу бота для поточної теми\n"
            "/plan <задача> — сформувати план із кнопками підтвердження\n"
            "/cancel — скасувати активний план у темі\n"
            "/web — статус Remote Control і посилання на сесію у браузері\n"
            "/new — скинути conversation_id і почати нову розмову\n"
            "/help — показати цю довідку\n\n"
            "Будь-яке звичайне текстове повідомлення у темі запускає agy у прив'язаній папці."
        ),
        "id.general_suffix": " (General / без теми)",
        "status.topic": "Тема: {title}",
        "status.folder": "Папка: {project_path}",
        "status.model": "Модель: {model}",
        "status.mode": "Режим: {mode}",
        "status.context": "Контекст: {policy}",
        "status.language": "Мова: {lang_label}",
        "status.lang_inherited": "{lang_name} (за замовчуванням)",
        "status.session": "Сесія: {conv_id}",
        "status.state": "Стан: {state}",
        "status.last_tokens": "Останній запит: {tokens} tok",
        "status.plan": "План: {plan_state} ({plan_id})",
        "status.bot_muted": "Бот у темі: вимкнено (тихий режим, /unmute щоб увімкнути)",
        "status.context_files": "Файли контексту: {files}",
        "status.busy": "виконується задача",
        "status.idle": "вільна",
        "status.new_session": "нова",
        "status.plan_approval": "очікує підтвердження",
        "status.plan_revision": "очікує правок",
        "model.list_error": "❌ Не вдалося отримати список моделей: {exc}",
        "model.unknown": "❌ Невідома модель: {requested}\nДоступні: {available}",
        "model.selected": "✅ Модель: {name} ({model_id})",
        "model.prompt_choose": "Поточна модель: {model}\nОбери модель для цієї теми:",
        "model.cb_error": "Помилка: {exc}",
        "model.not_found": "Модель не знайдена",
        "model.updated_cb": "Модель оновлено",
        "mode.usage": "Використання: /mode <plan|accept-edits|auto|default>",
        "mode.invalid": "Неприпустимий режим. Доступні: plan, accept-edits, auto, default",
        "mode.updated": "✅ Режим для теми: {mode}",
        "project.usage": "Використання: /project <абсолютний_шлях>\nДозволені корені:\n{roots}",
        "project.invalid_path": "❌ Некоректний шлях: {exc}",
        "project.outside_roots": "❌ Шлях має бути всередині дозволених директорій: {roots}",
        "project.not_dir": "❌ Папка не існує або не є директорією: {path}",
        "project.updated": "✅ Папку теми змінено на: {path}\nРозмову скинуто (нова сесія).",
        "context.overview": (
            "Політика контексту теми: {policy}\n"
            "• ephemeral — кожен запит без історії\n"
            "• auto — автоскидання після {idle_minutes} хв або {max_tokens} tok\n"
            "• sticky — тримати сесію до /new або [🧹 Нова сесія]"
        ),
        "context.invalid": "Неприпустима політика. Доступні: ephemeral, auto, sticky",
        "context.updated": "✅ Політика контексту теми: {policy}",
        "context.unknown_cb": "Невідома політика контексту",
        "context.updated_cb": "Політику оновлено",
        "context.new_session_cb": "Нову сесію розпочато",
        "context.new_session_msg": "🧹 Сесію скинуто. Наступне повідомлення почне новий чат.",
        "lang.overview": (
            "Мова інтерфейсу теми: {lang_label}\n"
            "Використання: /lang <uk|en|default>"
        ),
        "lang.invalid": "Неприпустима мова. Доступні: uk, en, default",
        "lang.updated": "✅ Мову теми змінено на: {lang_name} ({lang_code})",
        "lang.reset_default": "✅ Мову теми скинуто до глобальної за замовчуванням: {lang_name} ({lang_code})",
        "lang.unknown_cb": "Невідома мова",
        "lang.updated_cb": "Мову оновлено: {lang_name}",
        "ls.empty": "Файлів за запитом не знайдено у дозволених папках.",
        "ls.header": "📂 Останні файли:\n{index_text}",
        "ls.invalid_idx": "Некоректний індекс файлу",
        "ls.stale": "Список застарів — викличте /ls ще раз.",
        "ls.unavailable": "Файл недоступний",
        "ls.sent_cb": "Надіслано: {filename}",
        "diff.attached_summary": "{preview}…\n\n📎 Повний diff у файлі diff.patch",
        "send.usage": "Використання: /send <шлях_або_назва_файлу>\nДозволені папки:\n{roots}",
        "send.error": "❌ {err}",
        "send.not_found": "❌ Файл за запитом «{query}» не знайдено у дозволених папках.",
        "send.multiple": "Знайдено кілька файлів. Уточніть командою /send <шлях>:\n{listing}",
        "web.running": "активний",
        "web.registered": "зареєстрований (не активний)",
        "web.stopped": "не запущений",
        "web.not_assigned": "не призначено",
        "web.conv_new": "нова (ще не створено)",
        "web.body": (
            "Remote Control демон: {daemon_state}\n"
            "Інстанс CLI: {instance_label}\n"
            "Сесія теми (conversation_id): {conv_label}"
        ),
        "web.start_hint": (
            "Для доступу з браузера запусти на ПК:\n"
            'agy remote-control start --name "{suggested_name}" --session'
        ),
        "web.seq_hint": "Працюй по черзі (Telegram → Web → Telegram), щоб не писати в одну сесію одночасно.",
        "plan.usage": (
            "Використання: /plan <опис задачі>\n"
            "Сформує план без змін у файлах і покаже кнопки [✅ Виконати], [✏️ Правки], [❌ Скасувати]."
        ),
        "plan.active": "📋 Активний план ({plan_id}) — {state_label}:\n\n{preview}",
        "plan.busy": "⏳ У цій темі вже виконується задача",
        "plan.blocked": "⛔ Планування заблоковано: {reason}",
        "plan.status_updating": "⏳ Оновлюю план… ({model})",
        "plan.status_creating": "⏳ Складаю план… ({model})",
        "plan.header": "📋 План дій:\n\n",
        "plan.none_to_cancel": "Немає активного плану для скасування.",
        "plan.cancelled": "❌ План скасовано.",
        "plan.cb_invalid": "Некоректна дія плану.",
        "plan.cb_unknown": "Невідома дія плану.",
        "plan.cb_stale": "Цей план уже неактивний або виконаний.",
        "plan.cb_cancelled": "План скасовано",
        "plan.cb_rev_prompt": "✏️ Напишіть правки до плану наступним повідомленням у цій темі.",
        "plan.cb_rev_answer": "Очікую правки",
        "plan.cb_exec_blocked": "⛔ Виконання заблоковано: {reason}",
        "plan.cb_exec_blocked_cb": "Виконання заблоковано",
        "plan.cb_exec_starting": "Запускаю виконання…",
        "plan.status_executing": "⏳ Виконую затверджений план… ({model}, режим: {execute_mode})",
        "new.reset": "✅ Сесію розмови скинуто. Наступне повідомлення почне новий чат.",
        "prompt.busy": "⏳ У цій темі вже виконується задача",
        "prompt.working": "⏳ Працюю… ({model})",
        "prompt.auto_reset": "\n🧹 Автоскидання контексту: {reason}",
        "prompt.file_sent": "📎 Файл надіслано.",
        "prompt.empty_reply": "(порожня відповідь)",
        "prompt.long_answer_summary": "{preview}…\n\n📎 Повна відповідь у файлі answer.md\n\n{footer}",
        "plan_flow.hook_blocked_default": "Виконання заблоковано hook-перевіркою.",
        "plan_flow.invalid_project_path": "Некоректний шлях робочої папки: {exc}",
        "plan_flow.project_missing": "Робоча папка не існує: {project_dir}",
        "plan_flow.project_outside_roots": "Папка {project_dir} знаходиться поза межами ALLOWED_ROOTS.",
        "plan_flow.build_plan": (
            "{prompt}\n\n"
            "[Фаза планування: підготуй чіткий покроковий план змін без внесення правок у файли. "
            "Опиши файли, кроки та перевірки — після цього користувач підтвердить виконання.]"
        ),
        "plan_flow.build_revision": (
            "Початкова задача:\n{original_prompt}\n\n"
            "Правки до плану від користувача:\n{revision_feedback}\n\n"
            "[Онови покроковий план відповідно до правок без редагування файлів і чекай на підтвердження.]"
        ),
        "plan_flow.build_execution": (
            "План затверджено користувачем. Виконай затверджений план крок за кроком, "
            "проведи необхідні перевірки та коротко прозвітуй про результат.\n\n"
            "Задача: {original_prompt}"
        ),
        "context_hooks.no_recent_files": "Немає останніх файлів.",
        "context_hooks.git_invalid_path": "Некоректний шлях робочої папки.",
        "context_hooks.git_not_repo": "Не є git-репозиторієм.",
        "context_hooks.git_status_err": "git status помилка: {detail}",
        "context_hooks.git_unknown": "невідомо",
        "context_hooks.git_dirty": "{count} змін",
        "context_hooks.git_clean": "чисто",
        "context_hooks.git_diff_err": "Помилка git diff: {detail}",
        "context_hooks.git_diff_empty": "Змін (diff) не виявлено.",
        "context_hooks.git_diff_truncated": "\n… (обрізано)",
        "context_hooks.first_turn_wrapper": "\n\n[Контекст першого ходу PantheonMesh:\n{snapshot}]",
        "list.outside_workspace": "Доступ заборонено: файл поза межами робочої папки.",
        "list.unknown_action": "Невідома дія списку. Використовуйте: show, add, done, rm.",
        "list.empty": "📋 {filename} порожній.",
        "list.header": "📋 {filename}:\n{body}",
        "list.missing_item": "Вкажіть текст пункту для дії `{action}`.",
        "list.added": "✅ Додано в {filename}:\n{body}",
        "list.not_unchecked": "Не знайдено невідмічений пункт «{item}» у {filename}.",
        "list.marked_done": "✅ Позначено виконаним у {filename}:\n{body}",
        "list.item_not_found": "Пункт «{item}» не знайдено у {filename}.",
        "list.removed": "🗑️ Видалено з {filename}:\n{body}",
        "list.empty_body": "(порожньо)",
        "context.reset_tokens": "перевищено ліміт токенів ({last_tokens} >= {max_tokens})",
        "context.reset_idle": "таймаут неактивності (>{idle_minutes} хв)",
        "file_bridge.empty_path": "Порожній шлях до файлу.",
        "file_bridge.invalid_path": "Некоректний шлях до файлу: {exc}",
        "file_bridge.outside_roots": "Доступ заборонено: шлях поза дозволеними папками ({name}).",
        "file_bridge.not_found": "Файл не знайдено: {path}",
        "file_bridge.stat_error": "Не вдалося прочитати розмір файлу: {exc}",
        "file_bridge.empty_file": "Файл порожній: {name}",
        "file_bridge.too_large": "Файл завеликий для Telegram Bot API (> 50 МБ): {name}",
        "file_bridge.prompt_hint": (
            "\n\n[Системна підказка PantheonMesh: якщо користувач просить надіслати файл або зображення з ПК, "
            "доступні дозволені папки: {joined}. "
            "Щоб бот надіслав файл у Telegram, додай у відповідь окремий рядок "
            "[SEND_PHOTO: <абсолютний_шлях>] або [SEND_FILE: <абсолютний_шлях>].]"
        ),
        "agy.models_timeout": "Таймаут отримання списку моделей (`agy models`).",
        "agy.models_error": "Помилка `agy models` (код {returncode}): {detail}",
        "agy.models_parse_error": "Не вдалося розпізнати список моделей із `agy models`: {detail}",
        "agy.prompt_timeout": "Перевищено час очікування ({timeout} + 60s).",
        "agy.no_json_response": "agy завершився з кодом {returncode} без JSON-відповіді.",
        "rc.timeout": "Таймаут виконання `agy {subargs}`.",
        "notify.header_ask": "❓ Чекає відповіді",
        "notify.header_error": "❌ Помилка · чекає вводу",
        "notify.header_stopped": "⏸️ Зупинено ({reason})",
        "notify.header_done": "✅ Готово · чекає вводу",
        "notify.default_topic_name": "🔔 Черга",
        "notify.missing_target": "Не налаштовано ALLOWED_CHAT_ID або OWNER_USER_ID.",
        "notify.create_topic_missing_env": "Для створення теми потрібні BOT_TOKEN та ALLOWED_CHAT_ID у .env.",
        "notify.create_topic_http_err": "Не вдалося створити тему Telegram: {err_type}",
        "notify.create_topic_api_err": "Telegram API відхилив створення теми: {desc}",
        "notify.create_topic_unknown_err": "невідома помилка",
        "notify.create_topic_no_thread": "Telegram API не повернув message_thread_id для створеної теми.",
        "notify.test_missing_env": "Помилка: заповніть BOT_TOKEN та ALLOWED_CHAT_ID або OWNER_USER_ID у .env.\n",
        "notify.test_sample_input": "Тестове сповіщення REQ-FR-20 (черга)",
        "notify.test_send_failed": "Не вдалося надіслати тестове сповіщення в Telegram.\n",
        "notify.test_sent_ok": "Тестове сповіщення надіслано (chat_id={chat_id}, thread_id={thread_id}).\n",
        "notify.cli_installed": "Хук `{hook_name}` встановлено у {target}\n",
        "notify.cli_removed": "Хук `{hook_name}` видалено з {target}\n",
        "notify.cli_not_found": "Хук `{hook_name}` не знайдено у {target}\n",
        "notify.cli_topic_created": 'Створено тему "{name}" (NOTIFY_THREAD_ID={thread_id}).\n',
        "notify.cli_error": "Помилка: {exc}\n",
        "prompt.language_hint": "\n\n[Мова відповіді за замовчуванням: українська, якщо користувач не попросив інше.]",
        "topic.overview": (
            "Профіль теми «{title}» (thread_id={thread_id})\n"
            "• Бот: {bot_state}\n"
            "• Контекст: {policy} | Режим: {mode}\n"
            "• Файли контексту: {files}\n\n"
            "Команди:\n"
            "/topic create <назва> [preset] [--silent] [--project <шлях>] [--context <файл>]\n"
            "/topic rename <нова_назва> | /topic close | /topic reopen\n"
            "/topic preset <preset> | /topic files | /topic attach <файл> | /topic detach <файл> | /topic clear-files\n"
            "Пресети: {presets}"
        ),
        "topic.bot_active": "активний",
        "topic.bot_muted": "вимкнено (тихий режим)",
        "topic.files_none": "немає",
        "topic.create_usage": (
            "Використання: /topic create <назва> [preset] [--silent] [--project <шлях>] [--context <файл>]\n"
            "Пресети: {presets}"
        ),
        "topic.invalid_preset": "❌ Невідомий пресет «{preset}». Доступні: {presets}",
        "topic.invalid_args": "❌ Некоректні аргументи команди /topic: {detail}",
        "topic.api_error": "❌ Помилка Telegram API: {detail}",
        "topic.created": (
            "✅ Створено тему «{title}» (thread_id={thread_id})\n"
            "• Профіль: {preset} | Контекст: {policy} | Режим: {mode}\n"
            "• Бот: {bot_state}\n"
            "• Папка: {project_path}\n"
            "• Файли контексту: {files}"
        ),
        "topic.general_forbidden": "❌ Цю дію не можна виконати для General (thread_id=0).",
        "topic.rename_usage": "Використання: /topic rename <нова_назва>",
        "topic.renamed": "✅ Тему перейменовано на «{title}».",
        "topic.closed": "🔒 Тему закрито.",
        "topic.reopened": "🔓 Тему знову відкрито.",
        "topic.preset_usage": "Використання: /topic preset <назва>\nДоступні пресети: {presets}",
        "topic.preset_applied": (
            "✅ Застосовано пресет «{preset}»:\n"
            "• Контекст: {policy} | Режим: {mode} | Бот: {bot_state}\n"
            "• Файли контексту: {files}"
        ),
        "topic.files_empty": "📄 До цієї теми ще не прикріплено файлів контексту.\nДодати: /topic attach <шлях>",
        "topic.files_header": "📄 Прикріплені файли контексту:\n{listing}",
        "topic.file_present": "існує",
        "topic.file_missing": "ще не створено",
        "topic.attach_usage": "Використання: /topic attach <шлях_до_файлу>",
        "topic.file_attached": "✅ Прикріплено файл контексту: {entry}\nУсього файлів: {count}",
        "topic.detach_usage": "Використання: /topic detach <шлях_до_файлу>",
        "topic.file_not_attached": "Файл «{entry}» не прикріплений до цієї теми.",
        "topic.file_detached": "🗑️ Відкріплено файл контексту: {entry}",
        "topic.files_cleared": "🧹 Список файлів контексту теми очищено.",
        "topic.context_file_empty": "Порожній шлях до файлу контексту.",
        "topic.context_file_invalid": "Некоректний шлях до файлу контексту: {exc}",
        "topic.context_file_outside": "Доступ заборонено: файл контексту поза дозволеними папками ({entry}).",
        "topic.context_file_is_dir": "Очікується файл, але вказано папку: {entry}.",
        "topic.context_block_header": "\n\n[Прикріплені файли правил/контексту теми PantheonMesh:\n{body}\n]",
        "topic.context_truncated": "\n… (обрізано)",
        "topic.unknown_subcommand": (
            "Невідома підкоманда /topic «{sub}».\n"
            "Доступні: create, rename, close, reopen, preset, files, attach, detach, clear-files"
        ),
        "mute.enabled": "🔇 Бота вимкнено в цій темі (тихий режим нотаток). Щоб увімкнути знову, надішліть /unmute.",
        "unmute.enabled": "🔊 Бота знову увімкнено в цій темі.",
        "topic_cli.missing_env": "Для операцій Telegram API потрібні BOT_TOKEN та ALLOWED_CHAT_ID у .env.",
        "topic_cli.http_error": "Помилка запиту до Telegram API ({method}): {err_type}",
        "topic_cli.api_error": "Telegram API відхилив {method}: {desc}",
        "topic_cli.no_thread": "Telegram API не повернув message_thread_id для створеної теми.",
        "topic_cli.unknown_err": "невідома помилка",
    },
    "en": {
        "cmd_desc.id": "Show user_id, chat_id, and thread_id",
        "cmd_desc.status": "Show current topic state",
        "cmd_desc.model": "Select model for this topic",
        "cmd_desc.mode": "Set agy mode (plan|accept-edits|auto|default)",
        "cmd_desc.project": "Bind topic to a project folder",
        "cmd_desc.topic": "Create/manage forum topics and context files",
        "cmd_desc.mute": "Mute bot in this topic (silent notes mode)",
        "cmd_desc.unmute": "Re-enable bot in this topic",
        "cmd_desc.send": "Send a file or photo from PC",
        "cmd_desc.ls": "List recent files with send buttons",
        "cmd_desc.git_status": "Show git status in project folder",
        "cmd_desc.diff": "Inspect git diff in project folder",
        "cmd_desc.list": "Manage a Markdown checklist in topic",
        "cmd_desc.context": "Session policy (ephemeral|auto|sticky)",
        "cmd_desc.lang": "Bot interface language (uk|en|default)",
        "cmd_desc.plan": "Create a plan with approval buttons",
        "cmd_desc.cancel": "Cancel active plan in this topic",
        "cmd_desc.web": "Open session in Web Remote Control",
        "cmd_desc.new": "Start a new session in this topic",
        "cmd_desc.help": "Show command help",
        "cli.missing_bot_token": (
            "Error: BOT_TOKEN is not set. Copy .env.example to .env and provide your bot token from @BotFather."
        ),
        "btn.open_web": "🌐 Open in Web",
        "btn.new_session": "🧹 New session",
        "btn.plan_exec": "✅ Execute",
        "btn.plan_rev": "✏️ Revise",
        "btn.plan_cancel": "❌ Cancel",
        "btn.lang_uk": "🇺🇦 Українська",
        "btn.lang_en": "🇬🇧 English",
        "help.text": (
            "PantheonMesh — Telegram interface for Antigravity CLI (agy)\n\n"
            "Commands:\n"
            "/id — show user_id, chat_id, and thread_id for the current topic\n"
            "/status — current topic state (folder, model, mode, session)\n"
            "/model [id] — select a model for this topic\n"
            "/mode <plan|accept-edits|auto|default> — set agy execution mode\n"
            "/project <path> — bind topic to a project folder\n"
            "/topic [create|rename|close|reopen|preset|files|attach|detach] — manage topic & rules\n"
            "/mute — mute bot in this topic (silent notes-only mode)\n"
            "/unmute — re-enable bot in this topic\n"
            "/send <path|name> — send a file or photo from allowed directories\n"
            "/ls [filter] — recent files in allowed folders with quick-send buttons\n"
            "/git_status — git status in the bound project folder\n"
            "/diff [stat] — inspect git diff (or --stat) with zero LLM tokens\n"
            "/list [file] [add|done|rm <text>] — quick Markdown checklist manager\n"
            "/context [ephemeral|auto|sticky] — topic session retention policy\n"
            "/lang [uk|en|default] — bot interface language for the current topic\n"
            "/plan <task> — generate a plan with interactive approval buttons\n"
            "/cancel — cancel the active plan in this topic\n"
            "/web — Remote Control status and browser session link\n"
            "/new — reset conversation_id and start a fresh chat\n"
            "/help — show this help message\n\n"
            "Any plain text message in a topic runs agy inside the bound folder."
        ),
        "id.general_suffix": " (General / no topic)",
        "status.topic": "Topic: {title}",
        "status.folder": "Folder: {project_path}",
        "status.model": "Model: {model}",
        "status.mode": "Mode: {mode}",
        "status.context": "Context: {policy}",
        "status.language": "Language: {lang_label}",
        "status.lang_inherited": "{lang_name} (default)",
        "status.session": "Session: {conv_id}",
        "status.state": "State: {state}",
        "status.last_tokens": "Last turn: {tokens} tok",
        "status.plan": "Plan: {plan_state} ({plan_id})",
        "status.bot_muted": "Topic bot: muted (silent mode, send /unmute to re-enable)",
        "status.context_files": "Context files: {files}",
        "status.busy": "task running",
        "status.idle": "idle",
        "status.new_session": "new",
        "status.plan_approval": "awaiting approval",
        "status.plan_revision": "awaiting revision",
        "model.list_error": "❌ Failed to list models: {exc}",
        "model.unknown": "❌ Unknown model: {requested}\nAvailable: {available}",
        "model.selected": "✅ Model: {name} ({model_id})",
        "model.prompt_choose": "Current model: {model}\nChoose a model for this topic:",
        "model.cb_error": "Error: {exc}",
        "model.not_found": "Model not found",
        "model.updated_cb": "Model updated",
        "mode.usage": "Usage: /mode <plan|accept-edits|auto|default>",
        "mode.invalid": "Invalid mode. Available: plan, accept-edits, auto, default",
        "mode.updated": "✅ Topic mode: {mode}",
        "project.usage": "Usage: /project <abs_path>\nAllowed roots:\n{roots}",
        "project.invalid_path": "❌ Invalid path: {exc}",
        "project.outside_roots": "❌ Path must be inside allowed directories: {roots}",
        "project.not_dir": "❌ Path does not exist or is not a directory: {path}",
        "project.updated": "✅ Topic folder changed to: {path}\nConversation reset (new session).",
        "context.overview": (
            "Topic context policy: {policy}\n"
            "• ephemeral — every prompt starts without history\n"
            "• auto — auto-reset after {idle_minutes} min or {max_tokens} tok\n"
            "• sticky — keep session until /new or [🧹 New session]"
        ),
        "context.invalid": "Invalid policy. Available: ephemeral, auto, sticky",
        "context.updated": "✅ Topic context policy: {policy}",
        "context.unknown_cb": "Unknown context policy",
        "context.updated_cb": "Policy updated",
        "context.new_session_cb": "New session started",
        "context.new_session_msg": "🧹 Session reset. The next message will start a fresh chat.",
        "lang.overview": (
            "Topic interface language: {lang_label}\n"
            "Usage: /lang <uk|en|default>"
        ),
        "lang.invalid": "Invalid language. Available: uk, en, default",
        "lang.updated": "✅ Topic language changed to: {lang_name} ({lang_code})",
        "lang.reset_default": "✅ Topic language reset to global default: {lang_name} ({lang_code})",
        "lang.unknown_cb": "Unknown language",
        "lang.updated_cb": "Language updated: {lang_name}",
        "ls.empty": "No matching files found in allowed directories.",
        "ls.header": "📂 Recent files:\n{index_text}",
        "ls.invalid_idx": "Invalid file index",
        "ls.stale": "List expired — run /ls again.",
        "ls.unavailable": "File unavailable",
        "ls.sent_cb": "Sent: {filename}",
        "diff.attached_summary": "{preview}…\n\n📎 Full diff attached in diff.patch",
        "send.usage": "Usage: /send <path_or_filename>\nAllowed directories:\n{roots}",
        "send.error": "❌ {err}",
        "send.not_found": "❌ No file matching «{query}» found in allowed directories.",
        "send.multiple": "Multiple files matched. Specify with /send <path>:\n{listing}",
        "web.running": "running",
        "web.registered": "registered (inactive)",
        "web.stopped": "not running",
        "web.not_assigned": "not assigned",
        "web.conv_new": "new (not created yet)",
        "web.body": (
            "Remote Control daemon: {daemon_state}\n"
            "CLI instance: {instance_label}\n"
            "Topic session (conversation_id): {conv_label}"
        ),
        "web.start_hint": (
            "To enable browser access, run on PC:\n"
            'agy remote-control start --name "{suggested_name}" --session'
        ),
        "web.seq_hint": "Work sequentially (Telegram → Web → Telegram) to avoid concurrent writes to the same session.",
        "plan.usage": (
            "Usage: /plan <task description>\n"
            "Creates a plan without modifying files and shows [✅ Execute], [✏️ Revise], [❌ Cancel] buttons."
        ),
        "plan.active": "📋 Active plan ({plan_id}) — {state_label}:\n\n{preview}",
        "plan.busy": "⏳ A task is already running in this topic",
        "plan.blocked": "⛔ Planning blocked: {reason}",
        "plan.status_updating": "⏳ Updating plan… ({model})",
        "plan.status_creating": "⏳ Creating plan… ({model})",
        "plan.header": "📋 Action plan:\n\n",
        "plan.none_to_cancel": "No active plan to cancel.",
        "plan.cancelled": "❌ Plan cancelled.",
        "plan.cb_invalid": "Invalid plan action.",
        "plan.cb_unknown": "Unknown plan action.",
        "plan.cb_stale": "This plan is no longer active or already executed.",
        "plan.cb_cancelled": "Plan cancelled",
        "plan.cb_rev_prompt": "✏️ Send your plan revisions as the next message in this topic.",
        "plan.cb_rev_answer": "Awaiting revisions",
        "plan.cb_exec_blocked": "⛔ Execution blocked: {reason}",
        "plan.cb_exec_blocked_cb": "Execution blocked",
        "plan.cb_exec_starting": "Starting execution…",
        "plan.status_executing": "⏳ Executing approved plan… ({model}, mode: {execute_mode})",
        "new.reset": "✅ Conversation session reset. The next message will start a fresh chat.",
        "prompt.busy": "⏳ A task is already running in this topic",
        "prompt.working": "⏳ Working… ({model})",
        "prompt.auto_reset": "\n🧹 Context auto-reset: {reason}",
        "prompt.file_sent": "📎 File sent.",
        "prompt.empty_reply": "(empty response)",
        "prompt.long_answer_summary": "{preview}…\n\n📎 Full response attached in answer.md\n\n{footer}",
        "plan_flow.hook_blocked_default": "Execution blocked by hook check.",
        "plan_flow.invalid_project_path": "Invalid working folder path: {exc}",
        "plan_flow.project_missing": "Working folder does not exist: {project_dir}",
        "plan_flow.project_outside_roots": "Folder {project_dir} is outside ALLOWED_ROOTS.",
        "plan_flow.build_plan": (
            "{prompt}\n\n"
            "[Planning phase: prepare a clear step-by-step plan of changes without editing any files. "
            "Describe files, steps, and checks — the user will confirm execution afterwards.]"
        ),
        "plan_flow.build_revision": (
            "Original task:\n{original_prompt}\n\n"
            "User plan revisions:\n{revision_feedback}\n\n"
            "[Update the step-by-step plan according to the revisions without editing files and wait for approval.]"
        ),
        "plan_flow.build_execution": (
            "The user approved the plan. Execute the approved plan step by step, "
            "run the required checks, and briefly report the outcome.\n\n"
            "Task: {original_prompt}"
        ),
        "context_hooks.no_recent_files": "No recent files.",
        "context_hooks.git_invalid_path": "Invalid working directory path.",
        "context_hooks.git_not_repo": "Not a git repository.",
        "context_hooks.git_status_err": "git status error: {detail}",
        "context_hooks.git_unknown": "unknown",
        "context_hooks.git_dirty": "{count} dirty",
        "context_hooks.git_clean": "clean",
        "context_hooks.git_diff_err": "git diff error: {detail}",
        "context_hooks.git_diff_empty": "No changes (diff) detected.",
        "context_hooks.git_diff_truncated": "\n… (truncated)",
        "context_hooks.first_turn_wrapper": "\n\n[PantheonMesh first-turn context:\n{snapshot}]",
        "list.outside_workspace": "Access denied: file is outside the working directory.",
        "list.unknown_action": "Unknown list action. Use: show, add, done, rm.",
        "list.empty": "📋 {filename} is empty.",
        "list.header": "📋 {filename}:\n{body}",
        "list.missing_item": "Provide item text for action `{action}`.",
        "list.added": "✅ Added to {filename}:\n{body}",
        "list.not_unchecked": "Unchecked item «{item}» not found in {filename}.",
        "list.marked_done": "✅ Marked done in {filename}:\n{body}",
        "list.item_not_found": "Item «{item}» not found in {filename}.",
        "list.removed": "🗑️ Removed from {filename}:\n{body}",
        "list.empty_body": "(empty)",
        "context.reset_tokens": "token limit reached ({last_tokens} >= {max_tokens})",
        "context.reset_idle": "idle timeout (>{idle_minutes} min)",
        "file_bridge.empty_path": "Empty file path.",
        "file_bridge.invalid_path": "Invalid file path: {exc}",
        "file_bridge.outside_roots": "Access denied: path is outside allowed directories ({name}).",
        "file_bridge.not_found": "File not found: {path}",
        "file_bridge.stat_error": "Failed to read file size: {exc}",
        "file_bridge.empty_file": "File is empty: {name}",
        "file_bridge.too_large": "File exceeds Telegram Bot API limit (> 50 MB): {name}",
        "file_bridge.prompt_hint": (
            "\n\n[PantheonMesh system hint: if the user asks to send a file or image from PC, "
            "allowed folders are: {joined}. "
            "To make the bot deliver a file to Telegram, include a separate line in your reply: "
            "[SEND_PHOTO: <abs_path>] or [SEND_FILE: <abs_path>].]"
        ),
        "agy.models_timeout": "Timed out fetching model list (`agy models`).",
        "agy.models_error": "`agy models` failed (exit code {returncode}): {detail}",
        "agy.models_parse_error": "Could not parse model list from `agy models`: {detail}",
        "agy.prompt_timeout": "Execution timed out ({timeout} + 60s).",
        "agy.no_json_response": "agy exited with code {returncode} without a JSON response.",
        "rc.timeout": "Timed out running `agy {subargs}`.",
        "notify.header_ask": "❓ Waiting for answer",
        "notify.header_error": "❌ Error · waiting for input",
        "notify.header_stopped": "⏸️ Stopped ({reason})",
        "notify.header_done": "✅ Done · waiting for input",
        "notify.default_topic_name": "🔔 Queue",
        "notify.missing_target": "ALLOWED_CHAT_ID or OWNER_USER_ID is not configured.",
        "notify.create_topic_missing_env": "Creating a topic requires BOT_TOKEN and ALLOWED_CHAT_ID in .env.",
        "notify.create_topic_http_err": "Failed to create Telegram topic: {err_type}",
        "notify.create_topic_api_err": "Telegram API rejected topic creation: {desc}",
        "notify.create_topic_unknown_err": "unknown error",
        "notify.create_topic_no_thread": "Telegram API did not return message_thread_id for the created topic.",
        "notify.test_missing_env": "Error: set BOT_TOKEN and ALLOWED_CHAT_ID or OWNER_USER_ID in .env.\n",
        "notify.test_sample_input": "Test notification REQ-FR-20 (queue)",
        "notify.test_send_failed": "Failed to send test notification to Telegram.\n",
        "notify.test_sent_ok": "Test notification sent (chat_id={chat_id}, thread_id={thread_id}).\n",
        "notify.cli_installed": "Hook `{hook_name}` installed in {target}\n",
        "notify.cli_removed": "Hook `{hook_name}` removed from {target}\n",
        "notify.cli_not_found": "Hook `{hook_name}` not found in {target}\n",
        "notify.cli_topic_created": 'Created topic "{name}" (NOTIFY_THREAD_ID={thread_id}).\n',
        "notify.cli_error": "Error: {exc}\n",
        "prompt.language_hint": "\n\n[Default response language: English, unless the user requests another language.]",
        "topic.overview": (
            "Topic profile «{title}» (thread_id={thread_id})\n"
            "• Bot: {bot_state}\n"
            "• Context: {policy} | Mode: {mode}\n"
            "• Context files: {files}\n\n"
            "Commands:\n"
            "/topic create <name> [preset] [--silent] [--project <path>] [--context <file>]\n"
            "/topic rename <new_name> | /topic close | /topic reopen\n"
            "/topic preset <preset> | /topic files | /topic attach <file> | /topic detach <file> | /topic clear-files\n"
            "Presets: {presets}"
        ),
        "topic.bot_active": "active",
        "topic.bot_muted": "muted (silent mode)",
        "topic.files_none": "none",
        "topic.create_usage": (
            "Usage: /topic create <name> [preset] [--silent] [--project <path>] [--context <file>]\n"
            "Presets: {presets}"
        ),
        "topic.invalid_preset": "❌ Unknown preset «{preset}». Available: {presets}",
        "topic.invalid_args": "❌ Invalid /topic arguments: {detail}",
        "topic.api_error": "❌ Telegram API error: {detail}",
        "topic.created": (
            "✅ Created topic «{title}» (thread_id={thread_id})\n"
            "• Preset: {preset} | Context: {policy} | Mode: {mode}\n"
            "• Bot: {bot_state}\n"
            "• Folder: {project_path}\n"
            "• Context files: {files}"
        ),
        "topic.general_forbidden": "❌ This action cannot be performed on General (thread_id=0).",
        "topic.rename_usage": "Usage: /topic rename <new_name>",
        "topic.renamed": "✅ Topic renamed to «{title}».",
        "topic.closed": "🔒 Topic closed.",
        "topic.reopened": "🔓 Topic reopened.",
        "topic.preset_usage": "Usage: /topic preset <name>\nAvailable presets: {presets}",
        "topic.preset_applied": (
            "✅ Applied preset «{preset}»:\n"
            "• Context: {policy} | Mode: {mode} | Bot: {bot_state}\n"
            "• Context files: {files}"
        ),
        "topic.files_empty": "📄 No context files attached to this topic yet.\nAttach one: /topic attach <path>",
        "topic.files_header": "📄 Attached context files:\n{listing}",
        "topic.file_present": "exists",
        "topic.file_missing": "not created yet",
        "topic.attach_usage": "Usage: /topic attach <file_path>",
        "topic.file_attached": "✅ Attached context file: {entry}\nTotal files: {count}",
        "topic.detach_usage": "Usage: /topic detach <file_path>",
        "topic.file_not_attached": "File «{entry}» is not attached to this topic.",
        "topic.file_detached": "🗑️ Detached context file: {entry}",
        "topic.files_cleared": "🧹 Cleared attached context files for this topic.",
        "topic.context_file_empty": "Empty context file path.",
        "topic.context_file_invalid": "Invalid context file path: {exc}",
        "topic.context_file_outside": "Access denied: context file is outside allowed folders ({entry}).",
        "topic.context_file_is_dir": "Expected a file, but got a directory: {entry}.",
        "topic.context_block_header": "\n\n[PantheonMesh attached topic rule/context files:\n{body}\n]",
        "topic.context_truncated": "\n… (truncated)",
        "topic.unknown_subcommand": (
            "Unknown /topic subcommand «{sub}».\n"
            "Available: create, rename, close, reopen, preset, files, attach, detach, clear-files"
        ),
        "mute.enabled": "🔇 Bot muted in this topic (silent notes-only mode). Send /unmute to re-enable.",
        "unmute.enabled": "🔊 Bot re-enabled in this topic.",
        "topic_cli.missing_env": "Telegram API operations require BOT_TOKEN and ALLOWED_CHAT_ID in .env.",
        "topic_cli.http_error": "Telegram API request failed ({method}): {err_type}",
        "topic_cli.api_error": "Telegram API rejected {method}: {desc}",
        "topic_cli.no_thread": "Telegram API did not return message_thread_id for the created topic.",
        "topic_cli.unknown_err": "unknown error",
    },
}


def normalize_language(lang: str | None, fallback: str = DEFAULT_LANGUAGE) -> str:
    """Normalize a language code to a supported locale ('uk' or 'en'), falling back cleanly."""
    clean_fallback = fallback.strip().lower() if isinstance(fallback, str) else DEFAULT_LANGUAGE
    if clean_fallback not in VALID_LANGUAGES:
        clean_fallback = DEFAULT_LANGUAGE
    if not isinstance(lang, str):
        return clean_fallback
    cleaned = lang.strip().lower()
    if cleaned in VALID_LANGUAGES:
        return cleaned
    return clean_fallback


def resolve_topic_language(topic_language: str | None, default_language: str = DEFAULT_LANGUAGE) -> str:
    """Resolve the active locale for a topic, falling back to `default_language` when unset."""
    clean_topic = topic_language.strip().lower() if isinstance(topic_language, str) else ""
    if clean_topic in VALID_LANGUAGES:
        return clean_topic
    return normalize_language(default_language)


def t(key: str, lang: str = DEFAULT_LANGUAGE, **kwargs: object) -> str:
    """Translate `key` using the selected locale (falling back to `DEFAULT_LANGUAGE`) and format placeholders."""
    active_lang = normalize_language(lang)
    template = CATALOG[active_lang].get(key)
    if template is None:
        template = CATALOG[DEFAULT_LANGUAGE].get(key, key)
    if kwargs:
        return template.format(**kwargs)
    return template


def get_bot_commands(lang: str = DEFAULT_LANGUAGE) -> list[BotCommand]:
    """Build the ordered list of Telegram `BotCommand` objects localized for `lang`."""
    active_lang = normalize_language(lang)
    return [
        BotCommand(command=cmd, description=t(f"cmd_desc.{cmd}", active_lang))
        for cmd in COMMAND_ORDER
    ]


def build_language_markup(current_lang: str) -> InlineKeyboardMarkup:
    """Build a 1-row inline keyboard for selecting the bot UI language (`uk` / `en`)."""
    active = normalize_language(current_lang)
    buttons = []
    for code in SUPPORTED_LANGUAGES:
        base_label = t(f"btn.lang_{code}", code)
        text = f"✓ {base_label}" if code == active else base_label
        buttons.append(
            InlineKeyboardButton(
                text=text,
                callback_data=f"{CALLBACK_LANG_PREFIX}{code}",
            )
        )
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def build_language_hint(lang: str) -> str:
    """Return a compact first-turn language hint matching the active topic locale."""
    return t("prompt.language_hint", lang)
