"""Unit tests for bilingual documentation and link auditing (`REQ-FR-21`)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.audit_docs import (
    REQUIRED_COMMANDS,
    audit_bilingual_docs,
    run_documentation_audit,
)


def _create_valid_repo(root: Path) -> None:
    """Create a minimal valid bilingual PantheonMesh workspace in *root*."""
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "spec").mkdir(parents=True, exist_ok=True)
    (root / "pantheonmesh").mkdir(parents=True, exist_ok=True)

    commands_md = "\n".join(f"- `/{cmd}`" for cmd in REQUIRED_COMMANDS)
    handlers_py = "\n".join(f'CMD_{idx} = "{cmd}"' for idx, cmd in enumerate(REQUIRED_COMMANDS))

    (root / "README.md").write_text(
        "**English** | [Українська](README.uk.md)\n\n"
        "# PantheonMesh\n\n"
        "[User Guide](docs/USER_GUIDE.md)\n\n"
        f"{commands_md}\n",
        encoding="utf-8",
    )
    (root / "README.uk.md").write_text(
        "[English](README.md) | **Українська**\n\n"
        "# PantheonMesh\n\n"
        "[Посібник](docs/USER_GUIDE.uk.md)\n\n"
        f"{commands_md}\n",
        encoding="utf-8",
    )
    (root / "docs" / "USER_GUIDE.md").write_text(
        "**English** | [Українська](USER_GUIDE.uk.md)\n\n"
        "# User Guide\n\n"
        "[Spec](../spec/srs.md)\n",
        encoding="utf-8",
    )
    (root / "docs" / "USER_GUIDE.uk.md").write_text(
        "[English](USER_GUIDE.md) | **Українська**\n\n"
        "# Посібник користувача\n\n"
        "[Spec](../spec/srs.md)\n",
        encoding="utf-8",
    )
    (root / "spec" / "srs.md").write_text("# SRS\n", encoding="utf-8")
    (root / "pantheonmesh" / "handlers.py").write_text(
        f'"""Handlers."""\n\n{handlers_py}\n',
        encoding="utf-8",
    )


class TestAuditDocs(unittest.TestCase):
    """Verify bilingual mirror pairing, language switchers, and command coverage."""

    def test_valid_bilingual_workspace_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            _create_valid_repo(root)

            pair_count, bilingual_errors = audit_bilingual_docs(root)
            self.assertEqual(pair_count, 2)
            self.assertEqual(bilingual_errors, [])

            passed, checked_links, errors = run_documentation_audit(root)
            self.assertTrue(passed, errors)
            self.assertGreater(checked_links, 0)
            self.assertEqual(errors, [])

    def test_missing_uk_sibling_and_orphan_uk_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            _create_valid_repo(root)

            (root / "README.uk.md").unlink()
            (root / "docs" / "guide.md").write_text(
                "**English** | [Українська](guide.uk.md)\n# Guide\n",
                encoding="utf-8",
            )
            (root / "docs" / "orphan.uk.md").write_text(
                "[English](orphan.md) | **Українська**\n# Orphan\n",
                encoding="utf-8",
            )

            _, errors = audit_bilingual_docs(root)
            joined = "\n".join(errors)
            self.assertIn("README.uk.md", joined)
            self.assertIn("docs/guide.uk.md", joined)
            self.assertIn("docs/orphan.uk.md", joined)

    def test_missing_or_wrong_language_switcher_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            _create_valid_repo(root)

            (root / "docs" / "USER_GUIDE.md").write_text(
                "**English** | [Українська](WRONG.uk.md)\n\n# User Guide\n",
                encoding="utf-8",
            )
            (root / "docs" / "USER_GUIDE.uk.md").write_text(
                "# Посібник без перемикача\n",
                encoding="utf-8",
            )

            _, errors = audit_bilingual_docs(root)
            joined = "\n".join(errors)
            self.assertIn("docs/USER_GUIDE.md", joined)
            self.assertIn("docs/USER_GUIDE.uk.md", joined)

    def test_spec_uk_mirror_rejected_and_readme_uk_commands_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            _create_valid_repo(root)

            (root / "spec" / "srs.uk.md").write_text("# Invalid\n", encoding="utf-8")
            readme_uk = (root / "README.uk.md").read_text(encoding="utf-8").replace("/web", "/removed")
            (root / "README.uk.md").write_text(readme_uk, encoding="utf-8")

            passed, _, errors = run_documentation_audit(root)
            self.assertFalse(passed)
            joined = "\n".join(errors)
            self.assertIn("spec/srs.uk.md", joined)
            self.assertIn("README.uk.md missing documented command `/web`", joined)

    def test_live_repository_audit_passes(self) -> None:
        passed, checked_links, errors = run_documentation_audit()
        self.assertTrue(passed, errors)
        self.assertGreater(checked_links, 0)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
