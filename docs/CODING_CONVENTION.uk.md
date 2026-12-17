[English](CODING_CONVENTION.md) | **Українська**

# Стандарти кодування — PantheonMesh

**Ідентифікатор документа:** `CONV-PANTHEONMESH-2026-V1`  
**Технологічний стек:** Python 3.14 (`C:\Python314\python.exe`), `aiogram 3`, `python-dotenv`, стандартні `sqlite3`, `asyncio`, `unittest`  
**Базовий стандарт:** PEP 8 + [`spec/srs.md`](../spec/srs.md)  
**Статус:** Активний / перевіряється скриптом [`scripts/lint_convention.py`](../scripts/lint_convention.py)

---

## 1. Стандарти середовища виконання

1. **Прямий виклик інтерпретатора (політика Windows `AllSigned`)**:
   * Політика PowerShell `LocalMachine` має значення `AllSigned`, що блокує `.ps1` скрипти на кшталт `.venv\Scripts\Activate.ps1`.
   * Завжди запускайте Python та інструменти через `.venv\Scripts\python.exe` (ніколи не покладайтеся на `Activate.ps1`).
2. **Мінімальні залежності**:
   * Надавайте перевагу стандартній бібліотеці Python (`sqlite3`, `asyncio`, `pathlib`, `dataclasses`, `unittest`, `json`, `re`) замість важких сторонніх пакетів.

---

## 2. Правила форматування та синтаксису

| Правило | Стандарт | Обґрунтування |
|---|---|---|
| **Відступи** | 4 пробіли; табуляція (`\t`) заборонена | Стандартна читабельність PEP 8 |
| **Кінцеві пробіли** | Заборонені в кінці рядків | Зберігає Git diff чистим |
| **Кодування та закінчення рядків** | UTF-8 (`encoding="utf-8"`) | Сумісність Windows/macOS для українського й турецького тексту |
| **Відкладені анотації** | `from __future__ import annotations` на початку модулів | Чисті підказки типів у Python 3.10+ |

---

## 3. Іменування та узгодженість зі словником домену

Усі ідентифікатори узгоджені з [`spec/glossary.md`](../spec/glossary.md):

* **`snake_case`**: модулі, функції, методи, змінні (`run_prompt`, `get_topic`, `normalize_thread_id`).
* **`PascalCase`**: класи та датакласи (`Settings`, `TopicState`, `AgyResult`, `AccessControlMiddleware`).
* **`UPPER_SNAKE_CASE`**: константи рівня модуля та ключі конфігурації (`BOT_COMMANDS`, `VALID_MODES`, `ALLOWED_UPDATE_FIELDS`).

---

## 4. Інваріанти безпеки, підпроцесів та паралелізму

1. **Заборона виконання через shell (`REQ-NFR-01`)**:
   * Завжди запускайте `agy` через `asyncio.create_subprocess_exec(*args, ...)`.
   * `shell=True` та `asyncio.create_subprocess_shell` суворо заборонені в `pantheonmesh/`.
   * Ніколи не передавайте `--dangerously-skip-permissions`.
2. **Обмежений життєвий цикл підпроцесів (`REQ-NFR-02`)**:
   * Завжди задавайте `stdin=asyncio.subprocess.DEVNULL`.
   * Декодуйте `stdout`/`stderr` за допомогою `.decode("utf-8", errors="replace")`.
   * Обгортайте `proc.communicate()` у `asyncio.wait_for(..., timeout=...)` та завершуйте завислі процеси через `proc.kill(); await proc.wait()`.
3. **Неблокуючий ввід/вивід**:
   * Виносьте блокуючі виклики `sqlite3` через `asyncio.to_thread`.
   * Ніколи не серіалізуйте всі теми глобально одним блокуванням; використовуйте пер-топіковий `asyncio.Lock` і глобальний `asyncio.Semaphore(MAX_PARALLEL)`.
4. **Пісочниця шляхів**:
   * Перевіряйте цілі `/project` за допомогою `Path.resolve()` і `is_relative_to(root)` відносно `Settings.ALLOWED_ROOTS`.

---

## 5. Стандарти docstring та верифікації

* Кожен модуль, публічний клас і публічна функція в `pantheonmesh/` повинні мати стислий docstring із описом призначення.
* Запускайте автоматичну перевірку через:
  * **Модульні тести**: `.venv\Scripts\python.exe -m unittest discover -s tests -v`
  * **Лінтер стандартів**: `.venv\Scripts\python.exe scripts/lint_convention.py`
  * **Аудит документації**: `.venv\Scripts\python.exe scripts/audit_docs.py`
  * **Аудит RTM**: `.venv\Scripts\python.exe scripts/audit_rtm.py`
  * **Повний SDD Gate**: `.venv\Scripts\python.exe scripts/gate_verify.py`
