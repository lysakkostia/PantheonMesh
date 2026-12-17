[English](USER_GUIDE.md) | **Українська**

# Посібник користувача — PantheonMesh

**PantheonMesh** — це персональний self-hosted оркестратор. Усі файли, сесії та база даних (`data/pantheon.db`) зберігаються локально на вашому ПК, а Telegram використовується лише як зручний мобільний інтерфейс.

---

## 1. Модель безпеки: 1 користувач = 1 власний бот

- Кожен користувач приблизно за 1 хвилину створює **власного одного бота** у `@BotFather` під свій ПК.
- **Ніколи не передавайте свій `BOT_TOKEN` іншим людям:** один токен обслуговує лише один активний процес (`polling`), а власник токена може читати оновлення з вашої групи.
- Після налаштування `.env` (`OWNER_USER_ID` та `ALLOWED_CHAT_ID`) бот на рівні middleware ігнорує будь-які сторонні повідомлення та чати.

---

## 2. Покрокове налаштування Telegram

1. **Створіть бота:** у `@BotFather` виконайте `/newbot`, задайте назву (можна просто `Pantheon`) та вільний `@username`, скопіюйте `BOT_TOKEN`.
2. **Вимкніть Group Privacy:** там же виконайте `/setprivacy` → виберіть вашого бота → **Disable** (щоб бот бачив повідомлення у темах супергрупи без `@згадки`).
3. **Створіть приватну супергрупу з темами:** у налаштуваннях групи увімкніть **Теми (Topics)**, додайте свого бота та видайте йому права **адміністратора**.
4. **Забороніть додавання в чужі групи:** після того як додали бота у свою супергрупу, виконайте у `@BotFather` `/setjoingroups` → виберіть свого бота → **Disable**, щоб сторонні користувачі не могли додавати ваш інстанс у чужі чати.
5. **Запустіть у setup-режимі та прив'яжіть ID:**
   - Скопіюйте `.env.example` у `.env` і впишіть `BOT_TOKEN` (поля `OWNER_USER_ID` і `ALLOWED_CHAT_ID` поки залиште порожніми).
   - Запустіть `.venv\Scripts\python.exe -m pantheonmesh`.
   - Надішліть `/id` у будь-якій темі групи, скопіюйте `user_id` в `OWNER_USER_ID` та `chat_id` в `ALLOWED_CHAT_ID` у `.env`, після чого перезапустіть бота.

---

## 3. Щоденні команди

- `/id` — показати `user_id`, `chat_id` і `thread_id` поточної теми.
- `/status` — поточна папка, модель, режим, `conversation_id` та зайнятість теми.
- `/model [id]` — інтерактивний вибір або перемикання моделі (Gemini / Claude / Orchestrator) для конкретної теми.
- `/mode <plan|accept-edits|auto|default>` — режим виконання `agy`.
- `/project <шлях>` — прив'язати тему до проєкту всередині `ALLOWED_ROOTS` (скидає стару сесію).
- `/topic [create|rename|close|reopen|preset|files|attach|detach|clear-files]` — програмно створювати, перейменовувати, закривати чи відкривати теми супергрупи, застосовувати пресети правил (`default`, `code`, `plan`, `quick`, `notes`, `life`) та прикріплювати `context_files` (наприклад, `Ration.md`, `shopping.md`), які автоматично підставляються в промпти.
- `/mute` / `/unmute` — перемкнути тихий режим нотаток (`bot_enabled = False`): у заглушеній темі бот ігнорує всі повідомлення та кнопки, доки ви не надішлете `/unmute`.
- `/send <шлях|назва>` — миттєво надіслати файл або фото з дозволених папок (`ALLOWED_FILE_ROOTS`, за замовчуванням Desktop, Downloads і папка теми) без витрати токенів.
- `/ls [фільтр]` — список останніх файлів із дозволених папок і 2-колонкові кнопки для швидкого надсилання в Telegram без виклику LLM.
- `/git_status` — миттєво показати `git status -sb` у прив'язаній папці проєкту.
- `/diff [stat]` — переглянути `git diff` (або компактний `--stat`) без витрати токенів.
- `/list [файл] [add|done|rm <текст>]` — локально оновити Markdown-список у темі (за замовчуванням `shopping.md`).
- `/context [ephemeral|auto|sticky]` — вибрати політику сесії для теми: `ephemeral` (без історії), `auto` (автоскидання за таймаутом/токенами) або `sticky` (з кнопкою `[🧹 Нова сесія]`).
- `/lang [uk|en|default]` — змінити мову інтерфейсу бота (`uk` або `en`) для поточної теми або повернутися до глобального `BOT_LANGUAGE` у `.env` (за замовчуванням `uk`). Коли `PROMPT_LANGUAGE_HINT=true`, на 1-му ході нової сесії агент також отримує компактну мовну підказку.
- `/plan <задача>` — двофазне планування: спочатку `agy --mode plan` формує покроковий план із кнопками `[✅ Виконати]`, `[✏️ Правки]`, `[❌ Скасувати]`, і лише після підтвердження виконує зміни.
- `/cancel` — скасувати активний план у поточній темі.
- `/web` — статус `agy remote-control` та кнопка **`🌐 Відкрити в Web`** для продовження сесії на [antigravity.google.com](https://antigravity.google.com).
- `/new` — скинути `conversation_id` і почати чисту розмову в темі.
- `/help` — коротка довідка.

Відповіді агента автоматично форматуються з Markdown (заголовки, жирний/курсив, блоки коду, списки, HTTP-посилання) у безпечний Telegram HTML (`parse_mode="HTML"`), експортуються у `answer.md` при перевищенні лімітів і автоматично падають у plain text, якщо Telegram відхилить розмітку.

---

## 4. Сповіщення в Telegram про завершення чатів (App / IDE / CLI)

Щоб отримувати в супергрупу миттєве сповіщення, коли будь-який чат в **Antigravity App**, **Antigravity IDE** або **Antigravity CLI** завершує хід (`Stop`) або ставить уточнювальне питання (`ask_question`) і чекає вводу:

1. У `.env` переконайтеся, що задано `BOT_TOKEN` і `ALLOWED_CHAT_ID` (або `OWNER_USER_ID`). За бажанням додайте:
   - `REMOTE_CONTROL_APP_INSTANCE_ID=<id>` — для прямого посилання `🌐 Відкрити в Web` у сповіщеннях з Antigravity App;
   - `NOTIFY_THREAD_ID=<thread_id>` — ID конкретної теми для сповіщень (якщо порожньо — надходить у General);
   - `NOTIFY_ROUTE_BY_PROJECT=true` — автоматично маршрутизувати сповіщення у тему, прив'язану до відповідного проєкту (`/project`);
   - `NOTIFY_INCLUDE_USAGE=true` — додавати залишок квот (`Gemini` та `Claude/GPT` на `5h` і `7d`) з `agy usage --json` (увімкнено за замовчуванням).
2. Створіть окрему тему-чергу (наприклад, `🔔 Черга`) або активуйте глобальний lifecycle-хук у `~/.gemini/config/hooks.json` (при запуску `python -m pantheonmesh` хук також синхронізується автоматично):
   ```powershell
   .venv\Scripts\python.exe -m pantheonmesh.notify_hook --create-topic "🔔 Черга"
   .venv\Scripts\python.exe -m pantheonmesh.notify_hook --install-global
   ```
3. Перевірте доставку в Telegram:
   ```powershell
   .venv\Scripts\python.exe -m pantheonmesh.notify_hook --test-notify
   ```
*(За потреби вимкнути тимчасово без видалення хука можна через `NOTIFY_ENABLED=false` у `.env`, або повністю видалити через `--uninstall-global`.)*

---

## 5. Контекстні хуки та локальний CLI для будь-яких проєктів (`REQ-FR-16`)

Модуль `pantheonmesh.local_hooks` дозволяє використовувати ті самі оптимізації як у Telegram, так і в локальних сесіях **Antigravity App / IDE / CLI** для будь-якого репозиторію на ПК:

1. **Автоінжекція контексту та контроль бюджету кроків (`hooks.json`):**
   - `SessionStart` автоматично додає компактний знімок репозиторію (`git`-гілка, ключові файли, останні зміни) без зайвих tool-викликів.
   - `PreInvocation` однораво нагадує про `/compact` або новий чат і `.agents/handover.md`, коли сесія перевищує `LOCAL_CONTEXT_BUDGET_STEPS` (за замовчуванням `35`).
   ```powershell
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks --install-global
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks --install-workspace S:\programiren\OtherProject
   ```
2. **Швидкі zero-token CLI-утиліти для розробки:**
   ```powershell
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks snapshot .
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks recent . --limit 10
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks git-status .
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks diff . --stat
   .venv\Scripts\python.exe -m pantheonmesh.local_hooks list .\shopping.md add "Молоко"
   ```

---

## 6. Програмні теми, пресети та тихий режим нотаток (`REQ-FR-17`)

Створювати та налаштовувати теми супергрупи можна як із Telegram (`/topic`), так і з локального термінала ПК:

```powershell
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles presets
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles create "Раціон" --preset life --project S:\programiren\Life
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles create "Нотатки" --silent
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles rename 123 "Харчування"
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles mute 123
.venv\Scripts\python.exe -m pantheonmesh.topic_profiles unmute 123
```

Вбудовані пресети: `default` (`auto`), `code` (`sticky`, `accept-edits`), `plan` (`sticky`, `plan`), `quick`/`btw` (`ephemeral`), `notes`/`silent` (`bot_enabled=False`) та `life`/`ration` (`auto` + `Ration.md`, `shopping.md`).
