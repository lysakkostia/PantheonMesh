---
name: sdd-workflow
description: >-
  Use this skill when developing new features, creating or updating specifications in spec/,
  validating compliance between code and specifications, or running the HermesMesh SDD gate.
---

# SDD Workflow Skill for HermesMesh

This skill instructs the agent on how to execute changes following the **Specification-Driven Development (SDD)** paradigm.

---

## 1. The SDD Lifecycle Loop

Every feature, handler, or runner modification must follow these four phases in order:

```text
[ Phase 1: SPEC ] ──▶ [ Phase 2: TEST ] ──▶ [ Phase 3: CODE ] ──▶ [ Phase 4: GATE ]
   (spec/*.md)         (tests/test_*.py)     (hermesmesh/*.py)     (scripts/gate_verify.py)
```

### Phase 1: Specification (`spec/`)
1. Review `spec/srs.md`, `spec/glossary.md`, and `spec/traceability_matrix.md`.
2. Define or update the requirement (`REQ-FR-XX` / `REQ-NFR-XX`) and acceptance criteria before coding.
3. Commit with semantic prefix: `spec: <description>`.

### Phase 2: Test Definition (`tests/`)
1. Write unit tests under `tests/test_*.py` using `unittest` / `IsolatedAsyncioTestCase` encoding the expected behavior and failure guards.
2. Cover normal paths, edge cases (path traversal, missing token, timeout kills, unauthorized users), and Telegram message limits.
3. Commit with semantic prefix: `test: <description>`.

### Phase 3: Implementation (`hermesmesh/`)
1. Implement clean, minimal, typed Python code in `hermesmesh/` adhering to `docs/CODING_CONVENTION.md`.
2. Run `.venv\Scripts\python.exe -m unittest discover -s tests -v` to confirm all tests pass.
3. Commit with semantic prefix: `feat: <description>`.

### Phase 4: Gate Verification & Decision Record (`scripts/` & `logs/`)
1. Update `spec/traceability_matrix.md` and `docs/` so bidirectional links are complete.
2. Run the full SDD Gate:
   ```powershell
   .venv\Scripts\python.exe scripts/gate_verify.py
   ```
3. Record formal baseline or conflict resolutions in `logs/` and commit with `gate: <description>`.
