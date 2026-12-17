# HermesMesh

Telegram-бот на **Python + aiogram 3** для керування **Antigravity CLI (`agy`)** з розмежуванням по темах супергрупи (кожна тема = окремий проєкт, модель і сесія).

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
   .venv\Scripts\python.exe -m hermesmesh
   ```
6. Надішліть `/id` у будь-якій темі супергрупи — скопіюйте `user_id` у `OWNER_USER_ID` та `chat_id` у `ALLOWED_CHAT_ID` у файлі `.env`, після чого перезапустіть бота.
7. Спробуйте в темі `/model`, виберіть модель і напишіть задачу. Для прив'язки теми до репозиторію використовуйте `/project S:\programiren\<репозиторій>`.

## Команди бота
- `/id` — показати `user_id`, `chat_id` і `thread_id` поточної теми
- `/status` — стан теми (папка, модель, режим, `conversation_id`, зайнятість)
- `/model [id]` — інтерактивний вибір або пряме встановлення моделі
- `/mode <plan|accept-edits|auto|default>` — режим виконання `agy`
- `/project <шлях>` — прив'язати тему до директорії всередині `ALLOWED_ROOTS`
- `/new` — скинути поточну сесію (`conversation_id`) і почати нову
- `/help` — список команд
