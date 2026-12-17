"""PantheonMesh — Documentation Links, Bilingual Mirror & Command Registration Auditor."""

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
    "topic",
    "mute",
    "unmute",
    "send",
    "ls",
    "git_status",
    "diff",
    "list",
    "context",
    "lang",
    "plan",
    "cancel",
    "web",
    "new",
    "help",
)


def _markdown_files(root_dir: Path = ROOT_DIR) -> list[Path]:
    files = [root_dir / "README.md", root_dir / "README.uk.md"]
    for sub in ("spec", "docs"):
        folder = root_dir / sub
        if folder.exists():
            files.extend(sorted(folder.glob("*.md")))
    return [f for f in files if f.exists()]


def _has_switcher_link(text: str, expected_target: str) -> bool:
    """Return True if the top lines contain an English | Українська switcher to *expected_target*."""
    top_lines = [line for line in text.splitlines() if line.strip()][:5]
    header = "\n".join(top_lines)
    if "English" not in header or "Українська" not in header:
        return False
    for match in LINK_PATTERN.finditer(header):
        target = match.group(1).strip().split("#", 1)[0]
        if target == expected_target:
            return True
    return False


def audit_bilingual_docs(root_dir: Path = ROOT_DIR) -> tuple[int, list[str]]:
    """Verify EN/UK bilingual documentation pairs, switchers, and EN-only spec SSOT."""
    errors: list[str] = []
    pair_count = 0

    spec_dir = root_dir / "spec"
    if spec_dir.exists():
        for uk_spec in sorted(spec_dir.glob("*.uk.md")):
            rel = uk_spec.relative_to(root_dir).as_posix()
            errors.append(f"{rel}: spec/ must remain English-only SSOT (unexpected *.uk.md mirror).")

    def _check_pair(en_path: Path, uk_path: Path) -> None:
        nonlocal pair_count
        en_rel = en_path.relative_to(root_dir).as_posix()
        uk_rel = uk_path.relative_to(root_dir).as_posix()
        if not en_path.exists():
            errors.append(f"{uk_rel}: orphaned Ukrainian mirror without primary {en_rel}.")
            return
        if not uk_path.exists():
            errors.append(f"{en_rel}: missing Ukrainian mirror {uk_rel}.")
            return
        pair_count += 1
        en_text = en_path.read_text(encoding="utf-8")
        uk_text = uk_path.read_text(encoding="utf-8")
        if not _has_switcher_link(en_text, uk_path.name):
            errors.append(
                f"{en_rel}: missing or invalid language switcher linking to `{uk_path.name}`."
            )
        if not _has_switcher_link(uk_text, en_path.name):
            errors.append(
                f"{uk_rel}: missing or invalid language switcher linking to `{en_path.name}`."
            )

    readme_en = root_dir / "README.md"
    readme_uk = root_dir / "README.uk.md"
    if readme_en.exists() or readme_uk.exists():
        _check_pair(readme_en, readme_uk)

    docs_dir = root_dir / "docs"
    if docs_dir.exists():
        all_docs = sorted(docs_dir.glob("*.md"))
        en_docs = [p for p in all_docs if not p.name.endswith(".uk.md")]
        uk_docs = [p for p in all_docs if p.name.endswith(".uk.md")]

        for en_doc in en_docs:
            uk_doc = en_doc.with_name(f"{en_doc.stem}.uk.md")
            _check_pair(en_doc, uk_doc)

        for uk_doc in uk_docs:
            en_name = uk_doc.name[:-len(".uk.md")] + ".md"
            en_doc = uk_doc.with_name(en_name)
            if not en_doc.exists():
                uk_rel = uk_doc.relative_to(root_dir).as_posix()
                en_rel = en_doc.relative_to(root_dir).as_posix()
                errors.append(f"{uk_rel}: orphaned Ukrainian mirror without primary {en_rel}.")

    return pair_count, errors


def run_documentation_audit(root_dir: Path = ROOT_DIR) -> tuple[bool, int, list[str]]:
    """Verify relative markdown links, bilingual pairs, and bot command coverage."""
    errors: list[str] = []
    checked_links = 0

    for md_file in _markdown_files(root_dir):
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
                rel = md_file.relative_to(root_dir).as_posix()
                errors.append(f"{rel}: broken relative link -> {raw_target}")

    _, bilingual_errors = audit_bilingual_docs(root_dir)
    errors.extend(bilingual_errors)

    handlers_path = root_dir / "pantheonmesh" / "handlers.py"
    handlers_text = handlers_path.read_text(encoding="utf-8") if handlers_path.exists() else ""

    readme_en_path = root_dir / "README.md"
    readme_en_text = readme_en_path.read_text(encoding="utf-8") if readme_en_path.exists() else ""

    readme_uk_path = root_dir / "README.uk.md"
    readme_uk_text = readme_uk_path.read_text(encoding="utf-8") if readme_uk_path.exists() else ""

    for cmd in REQUIRED_COMMANDS:
        if readme_en_path.exists() and f"/{cmd}" not in readme_en_text:
            errors.append(f"README.md missing documented command `/{cmd}`.")
        if readme_uk_path.exists() and f"/{cmd}" not in readme_uk_text:
            errors.append(f"README.uk.md missing documented command `/{cmd}`.")
        if handlers_path.exists() and f'"{cmd}"' not in handlers_text:
            errors.append(f"pantheonmesh/handlers.py missing handler registration for `/{cmd}`.")

    return len(errors) == 0, checked_links, errors


def main() -> int:
    """Run documentation audit CLI entrypoint."""
    pair_count, _ = audit_bilingual_docs()
    passed, checked_links, errors = run_documentation_audit()
    print(
        f"=== PantheonMesh Documentation Audit "
        f"({checked_links} local links, {pair_count} bilingual pairs, {len(REQUIRED_COMMANDS)} commands) ==="
    )
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    if not passed:
        print(f"Documentation Audit FAILED ({len(errors)} errors).", file=sys.stderr)
        return 1
    print("Documentation Audit PASSED: all relative links, bilingual pairs, and bot commands synchronized.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
