"""Whitelisted outbound file/photo discovery, validation, and directive bridge."""

from __future__ import annotations

import os
import re
from pathlib import Path

IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
MAX_DOCUMENT_BYTES = 50 * 1024 * 1024
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_DIRECTIVES_PER_REPLY = 5
SKIP_SEARCH_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__"})

_DIRECTIVE_RE = re.compile(r"^\s*\[SEND_(PHOTO|FILE)\s*:\s*(.+?)\]\s*$", re.IGNORECASE)


def _strip_quotes(raw: str) -> str:
    return raw.strip().strip('"').strip("'").strip("`").strip()


def extract_file_directives(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Extract `[SEND_PHOTO: ...]` and `[SEND_FILE: ...]` directives and strip them from text."""
    directives: list[tuple[str, str]] = []
    kept_lines: list[str] = []

    for line in text.splitlines():
        match = _DIRECTIVE_RE.match(line)
        if match:
            kind = match.group(1).lower()
            target = _strip_quotes(match.group(2))
            if target:
                directives.append((kind, target))
            continue
        kept_lines.append(line)

    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(kept_lines)).strip()
    return cleaned, directives


def validate_outbound_file(raw_path: str | Path, allowed_roots: tuple[Path, ...]) -> tuple[Path | None, str | None]:
    """Resolve a path and verify it is an existing non-empty file <= 50 MB inside allowed_roots."""
    cleaned = _strip_quotes(str(raw_path))
    if not cleaned:
        return None, "Порожній шлях до файлу."

    try:
        candidate = Path(cleaned).expanduser().resolve()
    except OSError as exc:
        return None, f"Некоректний шлях до файлу: {exc}"

    resolved_roots = [root.resolve() for root in allowed_roots]
    if not any(candidate.is_relative_to(root) for root in resolved_roots):
        return None, f"Доступ заборонено: шлях поза дозволеними папками ({candidate.name})."

    if not candidate.exists() or not candidate.is_file():
        return None, f"Файл не знайдено: {candidate}"

    try:
        size = candidate.stat().st_size
    except OSError as exc:
        return None, f"Не вдалося прочитати розмір файлу: {exc}"

    if size <= 0:
        return None, f"Файл порожній: {candidate.name}"
    if size > MAX_DOCUMENT_BYTES:
        return None, f"Файл завеликий для Telegram Bot API (> 50 МБ): {candidate.name}"

    return candidate, None


def is_telegram_photo(path: Path) -> bool:
    """Return True if the file extension and size (<= 10 MB) suit Telegram sendPhoto."""
    if path.suffix.lower() not in IMAGE_EXTENSIONS:
        return False
    try:
        return path.stat().st_size <= MAX_PHOTO_BYTES
    except OSError:
        return False


def find_matching_files(
    query: str,
    search_roots: tuple[Path, ...],
    max_results: int = 5,
    max_depth: int = 3,
) -> list[Path]:
    """Search allowed directories (bounded depth) for case-insensitive filename matches."""
    needle = _strip_quotes(query).lower()
    if not needle:
        return []

    matches: list[Path] = []
    seen: set[Path] = set()

    for root in search_roots:
        resolved_root = root.resolve()
        if not resolved_root.exists() or not resolved_root.is_dir():
            continue

        root_depth = len(resolved_root.parts)
        for current_dir, dirnames, filenames in os.walk(resolved_root):
            cur_path = Path(current_dir)
            depth = len(cur_path.parts) - root_depth
            if depth >= max_depth:
                dirnames[:] = []
            else:
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_SEARCH_DIRS)

            for filename in sorted(filenames):
                if needle in filename.lower():
                    resolved_file = (cur_path / filename).resolve()
                    if resolved_file not in seen:
                        seen.add(resolved_file)
                        matches.append(resolved_file)
                        if len(matches) >= max_results:
                            return matches

    return matches


def build_file_bridge_hint(allowed_roots: tuple[Path, ...]) -> str:
    """Build a concise prompt addendum instructing `agy` how to attach whitelisted files."""
    existing = [str(root) for root in allowed_roots if root.exists() and root.is_dir()]
    if not existing:
        return ""
    joined = "; ".join(existing)
    return (
        "\n\n[Системна підказка PantheonMesh: якщо користувач просить надіслати файл або зображення з ПК, "
        f"доступні дозволені папки: {joined}. "
        "Щоб бот надіслав файл у Telegram, додай у відповідь окремий рядок "
        "[SEND_PHOTO: <абсолютний_шлях>] або [SEND_FILE: <абсолютний_шлях>].]"
    )
