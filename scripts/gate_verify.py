"""PantheonMesh — Automated 4-Stage SDD Gate Verification Script."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _run_step(label: str, args: list[str]) -> bool:
    print(f"\n{label}")
    result = subprocess.run(args, cwd=str(ROOT_DIR))
    return result.returncode == 0


def main() -> int:
    print("=== PantheonMesh SDD Gate Verification ===")
    steps = [
        ("[1/4] Running Unit Tests (unittest)...", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]),
        ("[2/4] Running Coding Convention & Security Lint...", [sys.executable, "scripts/lint_convention.py"]),
        ("[3/4] Running Documentation & Command Audit...", [sys.executable, "scripts/audit_docs.py"]),
        ("[4/4] Running Bidirectional RTM Audit...", [sys.executable, "scripts/audit_rtm.py"]),
    ]

    all_passed = True
    for label, cmd in steps:
        if not _run_step(label, cmd):
            all_passed = False

    print("\n" + "=" * 50)
    if all_passed:
        print("SDD GATE AUDIT PASSED: All 4 checks succeeded.")
        return 0
    print("SDD GATE AUDIT FAILED: Resolve the errors above.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
