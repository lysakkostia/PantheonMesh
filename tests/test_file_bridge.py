"""Unit tests for pantheonmesh.file_bridge."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pantheonmesh.file_bridge import (
    MAX_DOCUMENT_BYTES,
    extract_file_directives,
    find_matching_files,
    is_telegram_photo,
    validate_outbound_file,
)


class TestFileBridge(unittest.TestCase):
    """Verify outbound directive parsing, path sandboxing, size limits, and search."""

    def test_extract_file_directives(self) -> None:
        raw = (
            "Ось знайдене фото пінгвіна:\n"
            "[SEND_PHOTO: \"C:\\Users\\proto\\Desktop\\penguin.png\"]\n"
            "[SEND_FILE: `S:\\programiren\\HermesMesh\\README.md`]\n"
            "Готово!"
        )
        cleaned, directives = extract_file_directives(raw)
        self.assertEqual(cleaned, "Ось знайдене фото пінгвіна:\nГотово!")
        self.assertEqual(
            directives,
            [
                ("photo", r"C:\Users\proto\Desktop\penguin.png"),
                ("file", r"S:\programiren\HermesMesh\README.md"),
            ],
        )

    def test_validate_outbound_file_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed = tmp_path / "desktop"
            allowed.mkdir()
            outside = tmp_path / "secret"
            outside.mkdir()

            valid_png = allowed / "penguin.png"
            valid_png.write_bytes(b"\x89PNG\r\n\x1a\n")
            empty_file = allowed / "empty.txt"
            empty_file.write_bytes(b"")
            secret_file = outside / "key.txt"
            secret_file.write_text("secret", encoding="utf-8")

            roots = (allowed.resolve(),)

            ok_path, err = validate_outbound_file(valid_png, roots)
            self.assertEqual(ok_path, valid_png.resolve())
            self.assertIsNone(err)

            # Traversal outside allowed root
            bad_path, err = validate_outbound_file(allowed / ".." / "secret" / "key.txt", roots)
            self.assertIsNone(bad_path)
            self.assertIsNotNone(err)

            # Non-existent
            bad_path, err = validate_outbound_file(allowed / "missing.png", roots)
            self.assertIsNone(bad_path)
            self.assertIsNotNone(err)

            # Directory
            bad_path, err = validate_outbound_file(allowed, roots)
            self.assertIsNone(bad_path)
            self.assertIsNotNone(err)

            # Empty file
            bad_path, err = validate_outbound_file(empty_file, roots)
            self.assertIsNone(bad_path)
            self.assertIsNotNone(err)

            # Exceeds 50 MB limit
            fake_stat = os.stat_result((0o100644, 0, 0, 1, 0, 0, MAX_DOCUMENT_BYTES + 1, 0, 0, 0))
            with patch.object(Path, "stat", return_value=fake_stat):
                bad_path, err = validate_outbound_file(valid_png, roots)
            self.assertIsNone(bad_path)
            self.assertIn("50", err or "")

    def test_is_telegram_photo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = root / "pic.JPG"
            img.write_bytes(b"jpgdata")
            doc = root / "notes.txt"
            doc.write_text("hello", encoding="utf-8")

            self.assertTrue(is_telegram_photo(img))
            self.assertFalse(is_telegram_photo(doc))

    def test_find_matching_files_skips_ignored_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            (root / ".git" / "penguin.png").write_bytes(b"ignored")
            (root / ".venv").mkdir()
            (root / ".venv" / "penguin.png").write_bytes(b"ignored")
            sub = root / "photos"
            sub.mkdir()
            target = sub / "Мультяшний_Пінгвін.png"
            target.write_bytes(b"png")

            matches = find_matching_files("пінгвін", (root.resolve(),))
            self.assertEqual(matches, [target.resolve()])


if __name__ == "__main__":
    unittest.main()
