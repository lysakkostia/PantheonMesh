"""PantheonMesh — Python Coding Convention, Security & Docstring Linter."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SCAN_DIRS = ("pantheonmesh", "tests", "scripts")
SHELL_PATTERN = re.compile(r"\bcreate_subprocess_shell\b|\bshell\s*=\s*True\b")


def collect_python_files() -> list[Path]:
    """Collect sorted Python files across hermesmesh/, tests/, and scripts/."""
    files: list[Path] = []
    for folder in SCAN_DIRS:
        target = ROOT_DIR / folder
        if not target.exists():
            continue
        files.extend(sorted(target.rglob("*.py")))
    return files


def lint_file(file_path: Path) -> tuple[list[str], list[str]]:
    """Audit a single Python file for syntax, PEP 8 whitespace, security, and docstrings."""
    rel = file_path.relative_to(ROOT_DIR).as_posix()
    is_pkg = rel.startswith("pantheonmesh/")
    content = file_path.read_text(encoding="utf-8")
    lines = content.splitlines()

    errors: list[str] = []
    warnings: list[str] = []

    try:
        tree = ast.parse(content, filename=str(file_path))
    except SyntaxError as exc:
        errors.append(f"{rel}:{exc.lineno}: SyntaxError: {exc.msg}")
        return errors, warnings

    for idx, line in enumerate(lines, start=1):
        if "\t" in line:
            errors.append(f"{rel}:{idx}: Tab character detected (use 4 spaces).")
        if line.rstrip(" \t") != line:
            warnings.append(f"{rel}:{idx}: Trailing whitespace.")

    if is_pkg:
        for idx, line in enumerate(lines, start=1):
            if SHELL_PATTERN.search(line):
                errors.append(f"{rel}:{idx}: Prohibited shell execution pattern in production package.")

        if ast.get_docstring(tree) is None:
            errors.append(f"{rel}: Missing module docstring.")

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                if ast.get_docstring(node) is None:
                    errors.append(f"{rel}:{node.lineno}: Public function `{node.name}` missing docstring.")
            elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                if ast.get_docstring(node) is None:
                    errors.append(f"{rel}:{node.lineno}: Public class `{node.name}` missing docstring.")

    return errors, warnings


def run_convention_lint() -> tuple[bool, int, list[str], list[str]]:
    """Run convention lint across all target directories."""
    files = collect_python_files()
    all_errors: list[str] = []
    all_warnings: list[str] = []
    for path in files:
        errs, warns = lint_file(path)
        all_errors.extend(errs)
        all_warnings.extend(warns)
    passed = len(all_errors) == 0 and len(all_warnings) == 0
    return passed, len(files), all_errors, all_warnings


def main() -> int:
    passed, count, errors, warnings = run_convention_lint()
    print(f"=== PantheonMesh Convention Lint ({count} Python files) ===")
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    for warn in warnings:
        print(f"WARN:  {warn}", file=sys.stderr)
    if not passed:
        print(f"Convention Lint FAILED ({len(errors)} errors, {len(warnings)} warnings).", file=sys.stderr)
        return 1
    print("Convention Lint PASSED: 0 errors, 0 warnings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
