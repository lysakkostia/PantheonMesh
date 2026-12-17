"""Programmatic forum topic provisioning, per-topic rule profiles, and context_files injection (REQ-FR-17)."""

from __future__ import annotations

import argparse
import json
import shlex
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from pantheonmesh.config import Settings, load_settings
from pantheonmesh.i18n import DEFAULT_LANGUAGE, t
from pantheonmesh.storage import TopicState, _init_db_sync, _update_topic_sync

TELEGRAM_API_BASE = "https://api.telegram.org"
DEFAULT_API_TIMEOUT = 15.0
MAX_CONTEXT_FILE_CHARS = 2500
MAX_CONTEXT_TOTAL_CHARS = 6000


@dataclass(frozen=True)
class TopicPreset:
    """Named rule template applied when provisioning or configuring a Telegram topic."""

    name: str
    context_policy: str
    mode: str
    bot_enabled: bool
    context_files: tuple[str, ...] = ()
    model: str = ""


@dataclass(frozen=True)
class TopicCreateArgs:
    """Parsed arguments for `/topic create <name> [preset] [--silent] [--project ...] [--context ...]`."""

    name: str
    preset: str = ""
    silent: bool = False
    project: str = ""
    context_files: tuple[str, ...] = ()


BUILTIN_PRESETS: dict[str, TopicPreset] = {
    "default": TopicPreset(
        name="default",
        context_policy="auto",
        mode="",
        bot_enabled=True,
    ),
    "code": TopicPreset(
        name="code",
        context_policy="sticky",
        mode="accept-edits",
        bot_enabled=True,
    ),
    "plan": TopicPreset(
        name="plan",
        context_policy="sticky",
        mode="plan",
        bot_enabled=True,
    ),
    "quick": TopicPreset(
        name="quick",
        context_policy="ephemeral",
        mode="",
        bot_enabled=True,
    ),
    "notes": TopicPreset(
        name="notes",
        context_policy="ephemeral",
        mode="",
        bot_enabled=False,
    ),
    "life": TopicPreset(
        name="life",
        context_policy="auto",
        mode="",
        bot_enabled=True,
        context_files=("Ration.md", "shopping.md"),
    ),
}

PRESET_ALIASES: dict[str, str] = {
    "btw": "quick",
    "silent": "notes",
    "ration": "life",
}


def resolve_topic_preset(name: str) -> TopicPreset | None:
    """Resolve a built-in topic preset name or alias (case-insensitive)."""
    cleaned = name.strip().lower()
    if not cleaned:
        return None
    canonical = PRESET_ALIASES.get(cleaned, cleaned)
    return BUILTIN_PRESETS.get(canonical)


def list_topic_presets() -> tuple[TopicPreset, ...]:
    """Return all built-in topic presets in stable order."""
    return tuple(BUILTIN_PRESETS.values())


def format_preset_names() -> str:
    """Format canonical preset names for usage hints."""
    return ", ".join(BUILTIN_PRESETS.keys())


def parse_topic_create_args(raw_args: str) -> TopicCreateArgs:
    """Parse `/topic create` arguments into a structured `TopicCreateArgs` object."""
    stripped = raw_args.strip()
    if not stripped:
        raise ValueError("missing topic name")
    try:
        tokens = shlex.split(stripped, posix=True)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc

    positional: list[str] = []
    silent = False
    project = ""
    context_files: list[str] = []

    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        low = tok.lower()
        if low in {"--silent", "--mute", "-s"}:
            silent = True
            idx += 1
        elif low in {"--project", "-p"}:
            if idx + 1 >= len(tokens):
                raise ValueError("missing value after --project")
            project = tokens[idx + 1].strip()
            idx += 2
        elif low.startswith("--project="):
            project = tok.split("=", 1)[1].strip()
            idx += 1
        elif low in {"--context", "--file", "-c"}:
            if idx + 1 >= len(tokens):
                raise ValueError("missing value after --context")
            val = tokens[idx + 1].strip()
            if val:
                context_files.append(val)
            idx += 2
        elif low.startswith("--context="):
            val = tok.split("=", 1)[1].strip()
            if val:
                context_files.append(val)
            idx += 1
        elif low in {"--preset"}:
            if idx + 1 >= len(tokens):
                raise ValueError("missing value after --preset")
            positional.append(tokens[idx + 1].strip())
            idx += 2
        elif tok.startswith("--"):
            raise ValueError(f"unknown flag: {tok}")
        else:
            positional.append(tok)
            idx += 1

    if not positional or not positional[0].strip():
        raise ValueError("missing topic name")

    name = positional[0].strip()
    preset = positional[1].strip().lower() if len(positional) >= 2 else ""
    if len(positional) > 2:
        raise ValueError("unexpected extra arguments (quote multi-word topic names)")

    deduped_files: list[str] = []
    for item in context_files:
        if item not in deduped_files:
            deduped_files.append(item)

    return TopicCreateArgs(
        name=name,
        preset=preset,
        silent=silent,
        project=project,
        context_files=tuple(deduped_files),
    )


def _is_within_roots(target: Path, roots: tuple[Path, ...]) -> bool:
    for root in roots:
        if target.is_relative_to(root):
            return True
    return False


def allowed_context_roots(project_path: str | Path, settings: Settings) -> tuple[Path, ...]:
    """Return deduplicated resolved roots permitted for per-topic context_files."""
    roots: list[Path] = []
    for candidate in (Path(project_path), *settings.ALLOWED_ROOTS, *settings.ALLOWED_FILE_ROOTS):
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            continue
        if resolved not in roots:
            roots.append(resolved)
    return tuple(roots)


def resolve_context_file_path(
    raw_entry: str,
    project_path: str | Path,
    allowed_roots: tuple[Path, ...],
) -> tuple[Path | None, str | None]:
    """Resolve *raw_entry* relative to *project_path* and check it stays inside *allowed_roots*."""
    cleaned = raw_entry.strip().strip('"').strip("'")
    if not cleaned:
        return None, "empty"
    try:
        proj_resolved = Path(project_path).expanduser().resolve()
        candidate = Path(cleaned).expanduser()
        if not candidate.is_absolute():
            candidate = proj_resolved / candidate
        resolved = candidate.resolve()
    except OSError as exc:
        return None, f"invalid:{exc}"

    effective_roots = allowed_roots if proj_resolved in allowed_roots else (proj_resolved, *allowed_roots)
    if not _is_within_roots(resolved, effective_roots):
        return None, "outside"
    if resolved.exists() and resolved.is_dir():
        return None, "is_dir"
    return resolved, None


def validate_context_file_entry(
    raw_entry: str,
    project_path: str | Path,
    allowed_roots: tuple[Path, ...],
    *,
    lang: str = DEFAULT_LANGUAGE,
) -> tuple[str | None, str | None]:
    """Validate and normalize a context_file entry; returns `(normalized_entry, error_message)`."""
    cleaned = raw_entry.strip().strip('"').strip("'")
    resolved, reason = resolve_context_file_path(cleaned, project_path, allowed_roots)
    if resolved is None:
        if reason == "empty":
            return None, t("topic.context_file_empty", lang)
        if reason == "outside":
            return None, t("topic.context_file_outside", lang, entry=cleaned)
        if reason == "is_dir":
            return None, t("topic.context_file_is_dir", lang, entry=cleaned)
        detail = (reason or "").removeprefix("invalid:")
        return None, t("topic.context_file_invalid", lang, exc=detail)

    proj_resolved = Path(project_path).expanduser().resolve()
    if resolved.is_relative_to(proj_resolved):
        rel = resolved.relative_to(proj_resolved).as_posix()
        return rel, None
    return str(resolved), None


def build_context_files_prompt_block(
    context_files: tuple[str, ...],
    project_path: str | Path,
    allowed_roots: tuple[Path, ...],
    *,
    max_file_chars: int = MAX_CONTEXT_FILE_CHARS,
    max_total_chars: int = MAX_CONTEXT_TOTAL_CHARS,
    lang: str = DEFAULT_LANGUAGE,
) -> str:
    """Read existing whitelisted context_files and return a bounded prompt injection block."""
    if not context_files:
        return ""

    sections: list[str] = []
    remaining = max_total_chars
    trunc_marker = t("topic.context_truncated", lang)

    for entry in context_files:
        if remaining <= 40:
            break
        resolved, err = resolve_context_file_path(entry, project_path, allowed_roots)
        if resolved is None or err is not None or not resolved.exists() or not resolved.is_file():
            continue
        try:
            content = resolved.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if not content:
            continue

        cap = min(max_file_chars, remaining)
        if len(content) > cap:
            content = content[: max(1, cap - len(trunc_marker))].rstrip() + trunc_marker
        section = f"--- {entry} ---\n{content}"
        sections.append(section)
        remaining -= len(section) + 2

    if not sections:
        return ""
    return t("topic.context_block_header", lang, body="\n\n".join(sections))


def _call_telegram_api(
    settings: Settings,
    method: str,
    payload: dict[str, object],
    *,
    timeout: float = DEFAULT_API_TIMEOUT,
    lang: str | None = None,
) -> dict[str, object]:
    active_lang = lang or settings.BOT_LANGUAGE
    if not settings.BOT_TOKEN:
        raise RuntimeError(t("topic_cli.missing_env", active_lang))

    endpoint = f"{TELEGRAM_API_BASE}/bot{settings.BOT_TOKEN}/{method}"
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except (OSError, urllib.error.URLError) as exc:
        raise RuntimeError(
            t("topic_cli.http_error", active_lang, method=method, err_type=type(exc).__name__)
        ) from exc

    parsed = json.loads(raw)
    if not isinstance(parsed, dict) or not parsed.get("ok"):
        desc = parsed.get("description") if isinstance(parsed, dict) else t("topic_cli.unknown_err", active_lang)
        raise RuntimeError(t("topic_cli.api_error", active_lang, method=method, desc=desc))
    return parsed


def _require_chat_id(settings: Settings, chat_id: int | None, lang: str | None = None) -> int:
    target = chat_id if chat_id is not None else settings.ALLOWED_CHAT_ID
    if target is None:
        raise RuntimeError(t("topic_cli.missing_env", lang or settings.BOT_LANGUAGE))
    return target


def create_forum_topic_api(
    settings: Settings,
    name: str,
    *,
    chat_id: int | None = None,
    timeout: float = DEFAULT_API_TIMEOUT,
    lang: str | None = None,
) -> int:
    """Create a Telegram supergroup forum topic via Bot API and return `message_thread_id`."""
    active_lang = lang or settings.BOT_LANGUAGE
    target_chat = _require_chat_id(settings, chat_id, active_lang)
    parsed = _call_telegram_api(
        settings,
        "createForumTopic",
        {"chat_id": target_chat, "name": name.strip()},
        timeout=timeout,
        lang=active_lang,
    )
    result = parsed.get("result")
    thread_id = result.get("message_thread_id") if isinstance(result, dict) else None
    if not isinstance(thread_id, int):
        raise RuntimeError(t("topic_cli.no_thread", active_lang))
    return thread_id


def edit_forum_topic_api(
    settings: Settings,
    thread_id: int,
    name: str,
    *,
    chat_id: int | None = None,
    timeout: float = DEFAULT_API_TIMEOUT,
    lang: str | None = None,
) -> bool:
    """Rename an existing Telegram forum topic via Bot API `editForumTopic`."""
    active_lang = lang or settings.BOT_LANGUAGE
    if thread_id <= 0:
        raise ValueError(t("topic.general_forbidden", active_lang))
    target_chat = _require_chat_id(settings, chat_id, active_lang)
    _call_telegram_api(
        settings,
        "editForumTopic",
        {"chat_id": target_chat, "message_thread_id": thread_id, "name": name.strip()},
        timeout=timeout,
        lang=active_lang,
    )
    return True


def close_forum_topic_api(
    settings: Settings,
    thread_id: int,
    *,
    chat_id: int | None = None,
    timeout: float = DEFAULT_API_TIMEOUT,
    lang: str | None = None,
) -> bool:
    """Close a Telegram forum topic via Bot API `closeForumTopic`."""
    active_lang = lang or settings.BOT_LANGUAGE
    if thread_id <= 0:
        raise ValueError(t("topic.general_forbidden", active_lang))
    target_chat = _require_chat_id(settings, chat_id, active_lang)
    _call_telegram_api(
        settings,
        "closeForumTopic",
        {"chat_id": target_chat, "message_thread_id": thread_id},
        timeout=timeout,
        lang=active_lang,
    )
    return True


def reopen_forum_topic_api(
    settings: Settings,
    thread_id: int,
    *,
    chat_id: int | None = None,
    timeout: float = DEFAULT_API_TIMEOUT,
    lang: str | None = None,
) -> bool:
    """Reopen a closed Telegram forum topic via Bot API `reopenForumTopic`."""
    active_lang = lang or settings.BOT_LANGUAGE
    if thread_id <= 0:
        raise ValueError(t("topic.general_forbidden", active_lang))
    target_chat = _require_chat_id(settings, chat_id, active_lang)
    _call_telegram_api(
        settings,
        "reopenForumTopic",
        {"chat_id": target_chat, "message_thread_id": thread_id},
        timeout=timeout,
        lang=active_lang,
    )
    return True


def provision_topic_state_sync(
    settings: Settings,
    chat_id: int,
    thread_id: int,
    *,
    title: str,
    preset: TopicPreset | None = None,
    silent: bool = False,
    project_path: Path | None = None,
    extra_context_files: tuple[str, ...] = (),
) -> TopicState:
    """Initialize and persist a `TopicState` row in SQLite using preset and option overrides."""
    _init_db_sync(settings)
    base_preset = preset or BUILTIN_PRESETS["default"]
    bot_enabled = False if silent else base_preset.bot_enabled
    merged_files: list[str] = list(base_preset.context_files)
    for item in extra_context_files:
        if item not in merged_files:
            merged_files.append(item)

    fields: dict[str, object] = {
        "title": title.strip(),
        "context_policy": base_preset.context_policy,
        "mode": base_preset.mode,
        "bot_enabled": bot_enabled,
        "context_files": tuple(merged_files),
    }
    if base_preset.model:
        fields["model"] = base_preset.model
    if project_path is not None:
        fields["project_path"] = str(project_path.resolve())
        fields["conversation_id"] = ""
        fields["last_tokens"] = 0
    return _update_topic_sync(settings, chat_id, thread_id, **fields)


def _validate_project_dir(raw_path: str, settings: Settings, lang: str) -> Path:
    try:
        candidate = Path(raw_path.strip().strip('"').strip("'")).expanduser().resolve()
    except OSError as exc:
        raise ValueError(t("project.invalid_path", lang, exc=exc)) from exc
    if not _is_within_roots(candidate, settings.ALLOWED_ROOTS):
        roots_text = ", ".join(str(r) for r in settings.ALLOWED_ROOTS)
        raise ValueError(t("project.outside_roots", lang, roots=roots_text))
    if not candidate.exists() or not candidate.is_dir():
        raise ValueError(t("project.not_dir", lang, path=candidate))
    return candidate


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for programmatic forum topic provisioning and per-topic rule profiles."""
    parser = argparse.ArgumentParser(
        prog="python -m pantheonmesh.topic_profiles",
        description="Manage PantheonMesh Telegram forum topics and per-topic rule profiles.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="Create a Telegram forum topic and initialize TopicState.")
    p_create.add_argument("name", help="Forum topic title.")
    p_create.add_argument("--preset", default="", help=f"Topic preset ({format_preset_names()}).")
    p_create.add_argument("--silent", action="store_true", help="Provision topic with bot_enabled=False.")
    p_create.add_argument("--project", default="", help="Project folder path inside ALLOWED_ROOTS.")
    p_create.add_argument("--context", action="append", default=[], help="Attach context file (repeatable).")
    p_create.add_argument("--chat-id", type=int, default=None, help="Override ALLOWED_CHAT_ID.")

    p_rename = sub.add_parser("rename", help="Rename a Telegram forum topic and update SQLite title.")
    p_rename.add_argument("thread_id", type=int, help="Target message_thread_id.")
    p_rename.add_argument("name", help="New topic title.")
    p_rename.add_argument("--chat-id", type=int, default=None, help="Override ALLOWED_CHAT_ID.")

    p_close = sub.add_parser("close", help="Close a Telegram forum topic.")
    p_close.add_argument("thread_id", type=int, help="Target message_thread_id.")
    p_close.add_argument("--chat-id", type=int, default=None, help="Override ALLOWED_CHAT_ID.")

    p_reopen = sub.add_parser("reopen", help="Reopen a closed Telegram forum topic.")
    p_reopen.add_argument("thread_id", type=int, help="Target message_thread_id.")
    p_reopen.add_argument("--chat-id", type=int, default=None, help="Override ALLOWED_CHAT_ID.")

    p_mute = sub.add_parser("mute", help="Mute bot in a topic (bot_enabled=False) in SQLite.")
    p_mute.add_argument("thread_id", type=int, help="Target message_thread_id.")
    p_mute.add_argument("--chat-id", type=int, default=None, help="Override ALLOWED_CHAT_ID.")

    p_unmute = sub.add_parser("unmute", help="Re-enable bot in a topic (bot_enabled=True) in SQLite.")
    p_unmute.add_argument("thread_id", type=int, help="Target message_thread_id.")
    p_unmute.add_argument("--chat-id", type=int, default=None, help="Override ALLOWED_CHAT_ID.")

    sub.add_parser("presets", help="List built-in topic presets.")

    args = parser.parse_args(argv)
    settings = load_settings()
    lang = settings.BOT_LANGUAGE

    try:
        if args.command == "presets":
            for preset in list_topic_presets():
                files = ", ".join(preset.context_files) if preset.context_files else "-"
                print(
                    f"{preset.name}: context={preset.context_policy}, mode={preset.mode or 'default'}, "
                    f"bot_enabled={preset.bot_enabled}, files={files}"
                )
            return 0

        if args.command == "create":
            preset_obj: TopicPreset | None = None
            if args.preset:
                preset_obj = resolve_topic_preset(args.preset)
                if preset_obj is None:
                    raise ValueError(
                        t("topic.invalid_preset", lang, preset=args.preset, presets=format_preset_names())
                    )
            project_dir = _validate_project_dir(args.project, settings, lang) if args.project else None
            base_dir = project_dir or settings.topics_dir
            roots = allowed_context_roots(base_dir, settings)
            validated_files: list[str] = []
            for raw_file in args.context:
                norm, err = validate_context_file_entry(raw_file, base_dir, roots, lang=lang)
                if norm is None:
                    raise ValueError(err or raw_file)
                if norm not in validated_files:
                    validated_files.append(norm)

            target_chat = _require_chat_id(settings, args.chat_id, lang)
            thread_id = create_forum_topic_api(settings, args.name, chat_id=target_chat, lang=lang)
            topic = provision_topic_state_sync(
                settings,
                target_chat,
                thread_id,
                title=args.name,
                preset=preset_obj,
                silent=bool(args.silent),
                project_path=project_dir,
                extra_context_files=tuple(validated_files),
            )
            print(
                f"Created topic '{topic.title}' (chat_id={topic.chat_id}, thread_id={topic.thread_id}, "
                f"context={topic.context_policy}, bot_enabled={topic.bot_enabled})"
            )
            return 0

        if args.command == "rename":
            target_chat = _require_chat_id(settings, args.chat_id, lang)
            edit_forum_topic_api(settings, args.thread_id, args.name, chat_id=target_chat, lang=lang)
            _init_db_sync(settings)
            _update_topic_sync(settings, target_chat, args.thread_id, title=args.name.strip())
            print(f"Renamed thread_id={args.thread_id} to '{args.name.strip()}'")
            return 0

        if args.command == "close":
            target_chat = _require_chat_id(settings, args.chat_id, lang)
            close_forum_topic_api(settings, args.thread_id, chat_id=target_chat, lang=lang)
            print(f"Closed thread_id={args.thread_id}")
            return 0

        if args.command == "reopen":
            target_chat = _require_chat_id(settings, args.chat_id, lang)
            reopen_forum_topic_api(settings, args.thread_id, chat_id=target_chat, lang=lang)
            print(f"Reopened thread_id={args.thread_id}")
            return 0

        if args.command in {"mute", "unmute"}:
            target_chat = _require_chat_id(settings, args.chat_id, lang)
            _init_db_sync(settings)
            enabled = args.command == "unmute"
            _update_topic_sync(settings, target_chat, args.thread_id, bot_enabled=enabled)
            print(f"Updated thread_id={args.thread_id}: bot_enabled={enabled}")
            return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
