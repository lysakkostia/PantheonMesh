[English](README.md) | **Українська**

# PantheonMesh

Telegram-бот на **Python + aiogram 3** для керування **Antigravity CLI (`agy`)** з розмежуванням по темах супергрупи (кожна тема = окремий проєкт, модель, профіль агента та сесія).

## Вимоги
- Windows із встановленим Antigravity CLI (`agy.exe`)
- Python 3.14 (`C:\Python314\python.exe`, перевірено для `.venv`)

## Встановлення середовища
```powershell
C:\Python314\python.exe -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```
*(У PowerShell не запускайте `.ps1` скрипти активації — викликайте `.venv\Scripts\python.exe` напряму.)*

## Налаштування Telegram-бота
1. У `@BotFather` виконайте `/newbot`, задайте назву та username і скопіюйте токен.
2. Там же виконайте `/setprivacy` → виберіть вашого бота → **Disable** (щоб бот бачив повідомлення в темах без `@згадки`).
3. Додайте бота у вашу супергрупу з темами і надайте йому права **адміністратора**.
4. Створіть `.env` із шаблону та впишіть `BOT_TOKEN` (поле `OWNER_USER_ID` поки залиште порожнім):
   ```powershell
   copy .env.example .env
   ```
5. Запустіть бота:
   ```powershell
   .venv\Scripts\python.exe -m pantheonmesh
   ```
6. Надішліть `/id` у будь-якій темі супергрупи — скопіюйте `user_id` у `OWNER_USER_ID` та `chat_id` у `ALLOWED_CHAT_ID` у файлі `.env`, після чого перезапустіть бота.
7. Спробуйте в темі `/model`, виберіть модель і напишіть задачу. Для прив'язки теми до репозиторію використовуйте `/project S:\programiren\<репозиторій>`.

## Команди бота
- `/id` — показати `user_id`, `chat_id` і `thread_id` поточної теми
- `/status` — стан теми (папка, модель, режим, `conversation_id`, зайнятість)
- `/model [id]` — інтерактивний вибір або пряме встановлення моделі
- `/mode <plan|accept-edits|auto|default>` — режим виконання `agy`
- `/project <шлях>` — прив'язати тему до директорії всередині `ALLOWED_ROOTS`
- `/topic [create|rename|close|reopen|preset|files|attach|detach|clear-files]` — програмно створювати та налаштовувати теми супергрупи, пресети (`default`, `code`, `plan`, `quick`, `notes`, `life`) і прикріплені `context_files`
- `/mute` — вимкнути бота в поточній темі (тихий режим нотаток, `bot_enabled = False`)
- `/unmute` — знову увімкнути бота в заглушеній темі
- `/send <шлях|назва>` — знайти і надіслати файл або фото з дозволених папок (`ALLOWED_FILE_ROOTS`, за замовчуванням Desktop, Downloads і папка теми)
- `/ls [фільтр]` — показати останні файли з дозволених папок із кнопками миттєвої відправки (без витрати токенів)
- `/git_status` — стан git у прив'язаній папці проєкту (без витрати токенів)
- `/diff [stat]` — перегляд `git diff` (або `--stat`) у проєкті
- `/list [файл] [add|done|rm <текст>]` — швидке керування Markdown-списком (за замовчуванням `shopping.md`)
- `/context [ephemeral|auto|sticky]` — політика збереження контексту теми
- `/lang [uk|en|default]` — змінити мову інтерфейсу бота (`uk` або `en`) для поточної теми (або повернути до `BOT_LANGUAGE`)
- `/plan <задача>` — сформувати план (`--mode plan`) з інтерактивними кнопками `[✅ Виконати]`, `[✏️ Правки]`, `[❌ Скасувати]`
- `/cancel` — скасувати активний план у поточній темі
- `/web` — статус `agy remote-control` і кнопка переходу у Web-інтерфейс для поточної сесії
- `/new` — скинути поточну сесію (`conversation_id`) і почати нову
- `/help` — список команд

## SDD Документація та контроль якості (Gate)
Проєкт ведеться за методологією **Specification-Driven Development (SDD)** (приватні локальні файли агентських процесів `GEMINI.md` та `.agents/` винесено в `.gitignore`):
- [spec/srs.md](spec/srs.md) — специфікація вимог (`SRS-PANTHEONMESH-2026-V1`, MVP + Roadmap, EN)
- [spec/glossary.md](spec/glossary.md) — словник доменних термінів (EN)
- [spec/traceability_matrix.md](spec/traceability_matrix.md) — двостороння матриця трасування вимог (RTM, EN)
- [docs/CODING_CONVENTION.uk.md](docs/CODING_CONVENTION.uk.md) — стандарти Python-коду та безпеки
- [docs/architecture.uk.md](docs/architecture.uk.md) — архітектура системи, схема БД та модель паралелізму
- [docs/USER_GUIDE.uk.md](docs/USER_GUIDE.uk.md) — посібник користувача та налаштування власного бота
- [logs/spec_gate_decision.md](logs/spec_gate_decision.md) — рішення SDD Gate (`SPEC-GATE-01`)

Перевірка тестів та SDD Gate:
```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe scripts/gate_verify.py
```

Локальні контекстні хуки та утиліти (`REQ-FR-16`, придатні для перевикористання в будь-якому репозиторії):
```powershell
.venv\Scripts\python.exe -m pantheonmesh.local_hooks --install-global
.venv\Scripts\python.exe -m pantheonmesh.local_hooks --install-workspace S:\path\to\other-repo
.venv\Scripts\python.exe -m pantheonmesh.local_hooks snapshot .
```

Локальний CLI для програмного створення тем та профілів (`REQ-FR-17`):
```powershell
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles presets
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles create "Раціон" --preset life --project S:\programiren\Life
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles create "Особисті нотатки" --silent
```
