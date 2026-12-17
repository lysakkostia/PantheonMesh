**English** | [Українська](CODING_CONVENTION.uk.md)

# Coding Convention — PantheonMesh

**Document Identifier:** `CONV-PANTHEONMESH-2026-V1`  
**Technology Stack:** Python 3.14 (`C:\Python314\python.exe`), `aiogram 3`, `python-dotenv`, Stdlib `sqlite3`, `asyncio`, `unittest`  
**Baseline Reference:** PEP 8 + [`spec/srs.md`](../spec/srs.md)  
**Status:** Active / Enforced by [`scripts/lint_convention.py`](../scripts/lint_convention.py)

---

## 1. Runtime & Environment Standards

1. **Direct Interpreter Invocation (Windows `AllSigned`)**:
   * PowerShell `LocalMachine` policy is `AllSigned`, which blocks `.ps1` scripts such as `.venv\Scripts\Activate.ps1`.
   * Always run Python and tools via `.venv\Scripts\python.exe` (never rely on `Activate.ps1`).
2. **Minimal Dependencies**:
   * Prefer Python standard library (`sqlite3`, `asyncio`, `pathlib`, `dataclasses`, `unittest`, `json`, `re`) over heavy third-party packages.

---

## 2. Formatting & Syntax Rules

| Rule | Standard | Rationale |
|---|---|---|
| **Indentation** | 4 spaces; tabs (`\t`) forbidden | Standard PEP 8 readability |
| **Trailing Whitespace** | Forbidden at line ends | Keeps Git diffs clean |
| **Encoding & Line Endings** | UTF-8 (`encoding="utf-8"`) | Cross-platform Windows/macOS parity for Ukrainian & Turkish text |
| **Future Annotations** | `from __future__ import annotations` at top of modules | Clean type hints across Python 3.10+ |

---

## 3. Naming Conventions & Domain Glossary Alignment

All identifiers align with [`spec/glossary.md`](../spec/glossary.md):

* **`snake_case`**: Modules, functions, methods, variables (`run_prompt`, `get_topic`, `normalize_thread_id`).
* **`PascalCase`**: Classes and dataclasses (`Settings`, `TopicState`, `AgyResult`, `AccessControlMiddleware`).
* **`UPPER_SNAKE_CASE`**: Module-level constants and configuration keys (`BOT_COMMANDS`, `VALID_MODES`, `ALLOWED_UPDATE_FIELDS`).

---

## 4. Security, Subprocess & Concurrency Invariants

1. **No Shell Execution (`REQ-NFR-01`)**:
   * Always spawn `agy` via `asyncio.create_subprocess_exec(*args, ...)`.
   * `shell=True` and `asyncio.create_subprocess_shell` are strictly prohibited in `pantheonmesh/`.
   * Never pass `--dangerously-skip-permissions`.
2. **Bounded Subprocess Lifecycle (`REQ-NFR-02`)**:
   * Always set `stdin=asyncio.subprocess.DEVNULL`.
   * Decode `stdout`/`stderr` with `.decode("utf-8", errors="replace")`.
   * Wrap `proc.communicate()` in `asyncio.wait_for(..., timeout=...)` and kill hung processes with `proc.kill(); await proc.wait()`.
3. **Non-Blocking I/O**:
   * Offload blocking `sqlite3` calls via `asyncio.to_thread`.
   * Never serialize topics globally behind one lock; use per-topic `asyncio.Lock` plus global `asyncio.Semaphore(MAX_PARALLEL)`.
4. **Path Sandboxing**:
   * Validate `/project` targets with `Path.resolve()` and `is_relative_to(root)` against `Settings.ALLOWED_ROOTS`.

---

## 5. Docstring & Verification Standards

* Every module, public class, and public function in `pantheonmesh/` must have a concise docstring describing its purpose.
* Run automated verification via:
  * **Unit Tests**: `.venv\Scripts\python.exe -m unittest discover -s tests -v`
  * **Convention Linter**: `.venv\Scripts\python.exe scripts/lint_convention.py`
  * **Documentation Audit**: `.venv\Scripts\python.exe scripts/audit_docs.py`
  * **RTM Audit**: `.venv\Scripts\python.exe scripts/audit_rtm.py`
  * **Full SDD Gate**: `.venv\Scripts\python.exe scripts/gate_verify.py`
