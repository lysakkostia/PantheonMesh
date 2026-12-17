"""PantheonMesh — Documentation Links & Command Registration Auditor."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
LINK_PATTERN = re.compile(r"\[[^\]]+\]\(([^)\s]+)\)")
REQUIRED_COMMANDS = (
    "id",
    "status",
    "model",
    "mode",
    "project",
    "send",
    "ls",
    "git_status",
    "diff",
    "list",
    "context",
    "plan",
    "cancel",
    "web",
    "new",
    "help",
)


def _markdown_files() -> list[Path]:
    files = [ROOT_DIR / "README.md"]
    for sub in ("spec", "docs"):
        folder = ROOT_DIR / sub
        if folder.exists():
            files.extend(sorted(folder.glob("*.md")))
    return [f for f in files if f.exists()]


def run_documentation_audit() -> tuple[bool, int, list[str]]:
    """Verify relative markdown links and bot command coverage."""
    errors: list[str] = []
    checked_links = 0

    for md_file in _markdown_files():
        text = md_file.read_text(encoding="utf-8")
        for match in LINK_PATTERN.finditer(text):
            raw_target = match.group(1).strip()
            if raw_target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path_only = raw_target.split("#", 1)[0]
            if not path_only:
                continue
            checked_links += 1
            resolved = (md_file.parent / path_only).resolve()
            if not resolved.exists():
                rel = md_file.relative_to(ROOT_DIR).as_posix()
                errors.append(f"{rel}: broken relative link -> {raw_target}")

    handlers_text = (ROOT_DIR / "pantheonmesh" / "handlers.py").read_text(encoding="utf-8")
    readme_text = (ROOT_DIR / "README.md").read_text(encoding="utf-8")
    for cmd in REQUIRED_COMMANDS:
        if f"/{cmd}" not in readme_text:
            errors.append(f"README.md missing documented command `/{cmd}`.")
        if f'"{cmd}"' not in handlers_text:
            errors.append(f"pantheonmesh/handlers.py missing handler registration for `/{cmd}`.")

    return len(errors) == 0, checked_links, errors


def main() -> int:
    passed, checked_links, errors = run_documentation_audit()
    print(f"=== PantheonMesh Documentation Audit ({checked_links} local links, {len(REQUIRED_COMMANDS)} commands) ===")
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    if not passed:
        print(f"Documentation Audit FAILED ({len(errors)} errors).", file=sys.stderr)
        return 1
    print("Documentation Audit PASSED: all relative links and bot commands synchronized.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
