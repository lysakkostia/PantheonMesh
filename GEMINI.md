# HermesMesh — Agent Context & Code Style Guidelines (GEMINI.md)

This document defines the mandatory project context, architectural principles, SDD rules, and Python code style conventions for AI coding agents and developers working on **HermesMesh**.

---

## 1. Project Overview & Mission

* **Project Name**: HermesMesh (Telegram-First Multi-Topic Orchestrator for Antigravity CLI).
* **Domain**: Remote AI-agent orchestration, multi-project thread isolation, and personal/developer workflow automation.
* **Goal**: Route Telegram supergroup topics cleanly to isolated Antigravity CLI (`agy`) sessions, project directories, and selectable models (Gemini / Claude / Orchestrator), while preserving full interoperability with Antigravity Remote Control (`agy remote-control`).
* **Methodology**: Specification-Driven Development (SDD).

---

## 2. SDD Core Principles & Repository Layout

The repository is the **Single Source of Truth (SSOT)** for all artifacts:

```text
HermesMesh/
├── .agents/                # Custom SDD workflows and agent profiles
│   ├── skills/             # On-demand runbooks (sdd-workflow)
│   └── agents/             # Dedicated subagent profiles (spec-analyst)
├── GEMINI.md               # Always-on project guidelines and conventions (this file)
├── spec/                   # Authoritative specifications (Single Source of Truth)
│   ├── srs.md              # Software Requirements Specification (REQ-FR-*, REQ-NFR-*)
│   ├── glossary.md         # Domain Ubiquitous Language
│   └── traceability_matrix.md  # Bidirectional Requirements Traceability Matrix (RTM)
├── hermesmesh/             # Python 3.14 production package (aiogram 3 + agy subprocesses)
├── tests/                  # Automated unittest suites (stdlib unittest)
├── scripts/                # Automated SDD gate, convention linter, doc & RTM auditors
├── docs/                   # Coding convention & architecture blueprints
└── logs/                   # SDD gate decision records
```

### Critical SDD Rules
1. **Spec as Ground Truth**: Implementation in `hermesmesh/` and tests in `tests/` must trace directly to an approved requirement in [`spec/srs.md`](spec/srs.md).
2. **Never Invent Undefined Logic**: If a business rule, security boundary, or behavior is ambiguous or missing in `spec/srs.md`, document it as an open issue in `spec/` or `logs/` rather than guessing.
3. **Conflict Resolution (GATE)**: Any conflict between competing changes is resolved strictly against `spec/srs.md` and recorded in `logs/`.

---

## 3. Technology Stack & Runtime Standards

* **Runtime**: Python 3.14 (`C:\Python314\python.exe`), isolated in `.venv/`.
* **Windows ExecutionPolicy Rule**: PowerShell `LocalMachine` policy is `AllSigned`. Never execute `.ps1` scripts (including `.venv\Scripts\Activate.ps1`). Always invoke `.venv\Scripts\python.exe` directly.
* **Bot Framework**: `aiogram>=3.13,<4` (async Telegram Bot API) + `python-dotenv>=1.0`.
* **Persistence & Concurrency**: Standard library `sqlite3` (executed via `asyncio.to_thread`), `asyncio.create_subprocess_exec`, `asyncio.Lock`, and `asyncio.Semaphore`.
* **Testing Engine**: Standard library `unittest` (`IsolatedAsyncioTestCase` and `TestCase`), executed via `.venv\Scripts\python.exe -m unittest discover -s tests -v`.

---

## 4. Python Code Style & Security Guidelines

See [`docs/CODING_CONVENTION.md`](docs/CODING_CONVENTION.md) for the complete enforced standard:

* **Formatting**: PEP 8 — 4-space indentation, tabs (`\t`) forbidden, trailing whitespace forbidden, UTF-8 encoding.
* **Naming**: `snake_case` for functions/variables/modules, `PascalCase` for classes/dataclasses, `UPPER_SNAKE_CASE` for constants.
* **Type Annotations & Docstrings**: Every module, public class, and public function in `hermesmesh/` must carry a concise docstring and Python 3.10+ type hints (`from __future__ import annotations`).
* **Subprocess & Shell Safety**: Never use `shell=True` or `asyncio.create_subprocess_shell`. Always pass argv lists to `asyncio.create_subprocess_exec`, decode `stdout`/`stderr` as UTF-8 with `errors="replace"`, and enforce an outer `asyncio.wait_for` kill guard.
* **Secrets & Data Hygiene**: Never commit `.env`, `.venv/`, `data/`, or log `BOT_TOKEN` values.

---

## 5. Git Commit Convention

All commits must use semantic SDD prefixes:

| Prefix | Artifact Category / Intended Action |
|---|---|
| `spec:` | Requirements, SRS, glossary, or RTM updates in `spec/` |
| `test:` | Unit or integration test cases in `tests/` |
| `feat:` | Production feature implementation or updates in `hermesmesh/` |
| `docs:` | Documentation, `README.md`, conventions, or architecture guides in `docs/` |
| `gate:` | Formal gate resolutions and audit scripts in `logs/` / `scripts/` |
| `fix:` | Defect fixes in code or tests |
| `refactor:` | Code reorganization without functional changes |

---

## 6. Pre-Commit Checklist for Agents

Before completing any task or proposing a commit:
1. Run `.venv\Scripts\python.exe scripts/gate_verify.py` and confirm all 4 checks pass with exit code `0`.
2. Ensure new production code has matching requirements in `spec/srs.md`, rows in `spec/traceability_matrix.md`, and unit tests in `tests/`.
3. Verify `git status --ignored -s` confirms `.env`, `.venv/`, and `data/` remain untracked and ignored.
