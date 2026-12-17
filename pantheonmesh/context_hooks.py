"""Deterministic context optimization, workspace inspection, and lifecycle helpers (REQ-FR-16)."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from pantheonmesh.agy_runner import AgyResult
from pantheonmesh.config import Settings
from pantheonmesh.file_bridge import SKIP_SEARCH_DIRS
from pantheonmesh.i18n import DEFAULT_LANGUAGE, resolve_topic_language, t
from pantheonmesh.remote_control import build_remote_url
from pantheonmesh.storage import TopicState

VALID_CONTEXT_POLICIES = ("ephemeral", "auto", "sticky")
CALLBACK_POLICY_PREFIX = "ctx:pol:"
CALLBACK_NEW_SESSION = "ctx:new"
CALLBACK_LS_PREFIX = "ls:"

_SKIP_INDEX_DIRS = SKIP_SEARCH_DIRS | {".pytest_cache", ".mypy_cache", ".ruff_cache"}
_PROJECT_MARKERS = (
    "README.md",
    "GEMINI.md",
    "AGENTS.md",
    "spec/srs.md",
    "spec/traceability_matrix.md",
    ".agents/handover.md",
    "pyproject.toml",
    "requirements.txt",
    "package.json",
)

_MD_FILE_LINK_RE = re.compile(r"\[([^\]]+)\]\((file:///[^)\s]+)\)", re.IGNORECASE)
_BARE_FILE_LINK_RE = re.compile(r"file:///[^\s)\]>\"']+", re.IGNORECASE)
_CHECKBOX_UNCHECKED_RE = re.compile(r"^(\s*-\s*)\[\s*\](\s+.*)$")


@dataclass(frozen=True)
class RecentFileEntry:
    """Metadata for a recently modified file inside an allowed directory."""

    path: Path
    root: Path
    size: int
    mtime: float


@dataclass(frozen=True)
class GitStatusInfo:
    """Compact git repository status summary."""

    is_repo: bool
    branch: str
    dirty_count: int
    summary_line: str
    raw_output: str


@dataclass(frozen=True)
class ContextDecision:
    """Result of evaluating a topic's session retention policy."""

    conversation_id: str | None
    reset_reason: str = ""


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _relative_label(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


def collect_recent_files(
    roots: tuple[Path, ...],
    limit: int = 10,
    max_depth: int = 3,
    query: str = "",
) -> list[RecentFileEntry]:
    """Collect recently modified files across roots up to `max_depth`, sorted newest first."""
    needle = query.strip().lower()
    entries: list[RecentFileEntry] = []
    seen: set[Path] = set()
    unique_roots: list[Path] = []
    for raw_root in roots:
        try:
            resolved = raw_root.resolve()
        except OSError:
            continue
        if resolved.exists() and resolved.is_dir() and resolved not in unique_roots:
            unique_roots.append(resolved)

    for root in unique_roots:
        root_depth = len(root.parts)
        for current_dir, dirnames, filenames in os.walk(root):
            cur_path = Path(current_dir)
            depth = len(cur_path.parts) - root_depth
            if depth >= max_depth:
                dirnames[:] = []
            else:
                dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_INDEX_DIRS)

            for filename in filenames:
                file_path = cur_path / filename
                try:
                    resolved_file = file_path.resolve()
                    if resolved_file in seen or not resolved_file.is_file():
                        continue
                    stat = resolved_file.stat()
                except OSError:
                    continue

                if needle:
                    rel_lower = _relative_label(resolved_file, root).lower()
                    if needle not in filename.lower() and needle not in rel_lower:
                        continue

                seen.add(resolved_file)
                entries.append(
                    RecentFileEntry(
                        path=resolved_file,
                        root=root,
                        size=stat.st_size,
                        mtime=stat.st_mtime,
                    )
                )

    entries.sort(key=lambda item: (-item.mtime, str(item.path)))
    return entries[: max(1, limit)]


def format_recent_files_index(
    entries: list[RecentFileEntry],
    max_chars: int = 1200,
    *,
    lang: str = DEFAULT_LANGUAGE,
) -> str:
    """Render recent file entries into a compact multi-line index bounded by `max_chars`."""
    if not entries:
        return t("context_hooks.no_recent_files", lang)
    lines: list[str] = []
    total_len = 0
    for idx, entry in enumerate(entries, start=1):
        label = _relative_label(entry.path, entry.root)
        line = f"{idx}. {label} ({_format_size(entry.size)})"
        if total_len + len(line) + 1 > max_chars:
            if not lines:
                lines.append(line[: max_chars - 1] + "…")
            break
        lines.append(line)
        total_len += len(line) + 1
    return "\n".join(lines)


def is_git_repo(cwd: Path | str) -> bool:
    """Return True if `cwd` or any parent directory contains a `.git` entry."""
    try:
        current = Path(cwd).resolve()
    except OSError:
        return False
    if current.is_file():
        current = current.parent
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return True
    return False


def _run_git(cwd: Path, args: list[str], timeout: float = 5.0) -> tuple[int | None, str, str]:
    try:
        completed = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        return completed.returncode, completed.stdout, completed.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, "", str(exc)


def get_git_status_summary(
    cwd: Path | str,
    timeout: float = 5.0,
    *,
    lang: str = DEFAULT_LANGUAGE,
) -> GitStatusInfo:
    """Return a compact branch and dirty-file summary via `git status -sb`."""
    try:
        target = Path(cwd).resolve()
    except OSError:
        return GitStatusInfo(
            is_repo=False,
            branch="",
            dirty_count=0,
            summary_line=t("context_hooks.git_invalid_path", lang),
            raw_output="",
        )

    if not is_git_repo(target):
        return GitStatusInfo(
            is_repo=False,
            branch="",
            dirty_count=0,
            summary_line=t("context_hooks.git_not_repo", lang),
            raw_output="",
        )

    rc, stdout, stderr = _run_git(target, ["status", "-sb"], timeout=timeout)
    raw = (stdout or stderr).strip()
    if rc != 0:
        return GitStatusInfo(
            is_repo=True,
            branch="?",
            dirty_count=0,
            summary_line=t("context_hooks.git_status_err", lang, detail=raw or t("context_hooks.git_unknown", lang)),
            raw_output=raw,
        )

    lines = [line for line in stdout.splitlines() if line.strip()]
    branch = "HEAD"
    if lines and lines[0].startswith("## "):
        header = lines[0][3:].strip()
        branch = header.split("...", 1)[0].strip() or "HEAD"
        if branch.startswith("No commits yet on "):
            branch = branch.removeprefix("No commits yet on ").strip()
    dirty_count = max(0, len(lines) - 1) if lines and lines[0].startswith("## ") else len(lines)
    state_label = (
        t("context_hooks.git_dirty", lang, count=dirty_count)
        if dirty_count > 0
        else t("context_hooks.git_clean", lang)
    )
    summary_line = f"git: {branch} ({state_label})"
    return GitStatusInfo(
        is_repo=True,
        branch=branch,
        dirty_count=dirty_count,
        summary_line=summary_line,
        raw_output=raw,
    )


def get_git_diff_summary(
    cwd: Path | str,
    stat_only: bool = False,
    max_chars: int = 3200,
    timeout: float = 5.0,
    *,
    lang: str = DEFAULT_LANGUAGE,
) -> str:
    """Return unstaged (or staged fallback) git diff text bounded by `max_chars`."""
    try:
        target = Path(cwd).resolve()
    except OSError:
        return t("context_hooks.git_invalid_path", lang)
    if not is_git_repo(target):
        return t("context_hooks.git_not_repo", lang)

    base_args = ["diff", "--stat"] if stat_only else ["diff"]
    rc, stdout, stderr = _run_git(target, base_args, timeout=timeout)
    if rc != 0:
        return t("context_hooks.git_diff_err", lang, detail=(stderr or stdout).strip())

    diff_text = stdout.strip()
    if not diff_text:
        cached_args = ["diff", "--cached", "--stat"] if stat_only else ["diff", "--cached"]
        rc2, stdout2, _ = _run_git(target, cached_args, timeout=timeout)
        if rc2 == 0 and stdout2.strip():
            diff_text = f"(staged)\n{stdout2.strip()}"

    if not diff_text:
        return t("context_hooks.git_diff_empty", lang)
    if len(diff_text) > max_chars:
        suffix = t("context_hooks.git_diff_truncated", lang)
        return diff_text[: max(1, max_chars - len(suffix))].rstrip() + suffix
    return diff_text


def build_workspace_snapshot(
    cwd: Path | str,
    extra_roots: tuple[Path, ...] = (),
    max_files: int = 8,
    max_chars: int = 1500,
    *,
    lang: str = DEFAULT_LANGUAGE,
) -> str:
    """Build a compact zero-LLM workspace snapshot (git state, key markers, recent files)."""
    try:
        workspace = Path(cwd).resolve()
    except OSError:
        return ""
    if not workspace.exists() or not workspace.is_dir():
        return ""

    parts = [f"Workspace: {workspace.name} ({workspace})"]
    git_info = get_git_status_summary(workspace, lang=lang)
    if git_info.is_repo:
        parts.append(git_info.summary_line)

    found_markers = [marker for marker in _PROJECT_MARKERS if (workspace / marker).exists()]
    if found_markers:
        parts.append("Markers: " + ", ".join(found_markers))

    roots = (workspace, *extra_roots)
    recent = collect_recent_files(roots, limit=max_files, max_depth=3)
    if recent:
        parts.append(
            "Recent files:\n"
            + format_recent_files_index(recent, max_chars=max(300, max_chars - 300), lang=lang)
        )

    snapshot = "\n".join(parts)
    if len(snapshot) > max_chars:
        return snapshot[: max_chars - 1].rstrip() + "…"
    return snapshot


def build_first_turn_enrichment(
    project_path: Path | str,
    allowed_roots: tuple[Path, ...],
    *,
    max_files: int = 8,
    lang: str = DEFAULT_LANGUAGE,
) -> str:
    """Build lightweight workspace + recent-file context injected only on turn 1 of a session."""
    snapshot = build_workspace_snapshot(
        project_path,
        extra_roots=allowed_roots,
        max_files=max_files,
        max_chars=1200,
        lang=lang,
    )
    if not snapshot:
        return ""
    return t("context_hooks.first_turn_wrapper", lang, snapshot=snapshot)


def _resolve_workspace_file(project_path: Path | str, filename: str) -> Path | None:
    clean_name = filename.strip().strip('"').strip("'") or "shopping.md"
    try:
        root = Path(project_path).resolve()
        candidate = (root / clean_name).resolve()
    except OSError:
        return None
    if not candidate.is_relative_to(root) or candidate == root:
        return None
    return candidate


def apply_list_shortcut(
    project_path: Path | str,
    *,
    filename: str = "shopping.md",
    action: str = "show",
    item_text: str = "",
    lang: str = DEFAULT_LANGUAGE,
) -> tuple[bool, str]:
    """Read or deterministically mutate a Markdown checklist file inside `project_path`."""
    target = _resolve_workspace_file(project_path, filename)
    if target is None:
        return False, t("list.outside_workspace", lang)

    clean_action = action.strip().lower() or "show"
    clean_item = item_text.strip()
    if clean_action not in {"show", "add", "done", "rm"}:
        return False, t("list.unknown_action", lang)

    existing_lines = target.read_text(encoding="utf-8").splitlines() if target.exists() else []

    if clean_action == "show":
        if not existing_lines:
            return True, t("list.empty", lang, filename=target.name)
        return True, t("list.header", lang, filename=target.name, body="\n".join(existing_lines))

    if not clean_item:
        return False, t("list.missing_item", lang, action=clean_action)

    if clean_action == "add":
        if not existing_lines:
            existing_lines = [f"# {target.stem}"]
        existing_lines.append(f"- [ ] {clean_item}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")
        return True, t("list.added", lang, filename=target.name, body="\n".join(existing_lines))

    needle = clean_item.lower()
    if clean_action == "done":
        updated = False
        new_lines: list[str] = []
        for line in existing_lines:
            if needle in line.lower():
                match = _CHECKBOX_UNCHECKED_RE.match(line)
                if match:
                    line = f"{match.group(1)}[x]{match.group(2)}"
                    updated = True
            new_lines.append(line)
        if not updated:
            return False, t("list.not_unchecked", lang, item=clean_item, filename=target.name)
        target.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        return True, t("list.marked_done", lang, filename=target.name, body="\n".join(new_lines))

    # clean_action == "rm"
    remaining = [line for line in existing_lines if needle not in line.lower()]
    if len(remaining) == len(existing_lines):
        return False, t("list.item_not_found", lang, item=clean_item, filename=target.name)
    target.write_text(("\n".join(remaining) + "\n") if remaining else "", encoding="utf-8")
    body = "\n".join(remaining) if remaining else t("list.empty_body", lang)
    return True, t("list.removed", lang, filename=target.name, body=body)


def _file_uri_basename(uri: str) -> str:
    without_fragment = uri.split("#", 1)[0].split("?", 1)[0]
    path_part = unquote(without_fragment[len("file:///") :]) if without_fragment.lower().startswith("file:///") else without_fragment
    cleaned = path_part.rstrip("/\\")
    name = Path(cleaned).name
    return name or cleaned or uri


def sanitize_agent_output(text: str) -> str:
    """Strip raw `file:///` Markdown links from agent text while keeping HTTP/HTTPS links."""
    if "file:///" not in text.lower():
        return text

    def _replace_md(match: re.Match[str]) -> str:
        label = match.group(1).strip()
        uri = match.group(2).strip()
        if label.lower().startswith("file:///"):
            return _file_uri_basename(uri)
        return label

    cleaned = _MD_FILE_LINK_RE.sub(_replace_md, text)
    return _BARE_FILE_LINK_RE.sub(lambda m: _file_uri_basename(m.group(0)), cleaned)


def format_usage_footer(model: str, duration: float | None, result: AgyResult) -> str:
    """Format the compact model, duration, and token (new vs cached) response footer."""
    dur_part = f"{duration:.1f}s" if duration is not None else "?s"
    cached = result.cache_read_tokens
    if cached is not None and cached > 0:
        if result.tokens is not None:
            new_tokens: int | None = max(0, result.tokens - cached)
        elif result.input_tokens is not None:
            new_tokens = max(0, result.input_tokens - cached) + (result.output_tokens or 0)
        else:
            new_tokens = None
        tok_part = f"{new_tokens} new / {cached} cached tok" if new_tokens is not None else f"{cached} cached tok"
    else:
        tok_part = f"{result.tokens} tok" if result.tokens is not None else "? tok"
    return f"— {model} · {dur_part} · {tok_part}"


def evaluate_context_policy(
    topic: TopicState,
    settings: Settings,
    *,
    now: datetime | None = None,
    lang: str | None = None,
) -> ContextDecision:
    """Decide whether to resume `topic.conversation_id` or start fresh per `context_policy`."""
    active_lang = lang or resolve_topic_language(topic.language, settings.BOT_LANGUAGE)
    policy = (topic.context_policy or settings.DEFAULT_CONTEXT_POLICY or "auto").strip().lower()
    if policy == "ephemeral":
        return ContextDecision(
            conversation_id=None,
            reset_reason="ephemeral" if topic.conversation_id else "",
        )

    conv_id = topic.conversation_id.strip()
    if not conv_id:
        return ContextDecision(conversation_id=None, reset_reason="")
    if policy == "sticky":
        return ContextDecision(conversation_id=conv_id, reset_reason="")

    # policy == "auto"
    if settings.CONTEXT_AUTO_MAX_TOKENS > 0 and topic.last_tokens >= settings.CONTEXT_AUTO_MAX_TOKENS:
        return ContextDecision(
            conversation_id=None,
            reset_reason=t(
                "context.reset_tokens",
                active_lang,
                last_tokens=topic.last_tokens,
                max_tokens=settings.CONTEXT_AUTO_MAX_TOKENS,
            ),
        )

    if settings.CONTEXT_AUTO_IDLE_MINUTES > 0 and topic.updated_at:
        try:
            updated_dt = datetime.fromisoformat(topic.updated_at)
            if updated_dt.tzinfo is None:
                updated_dt = updated_dt.replace(tzinfo=timezone.utc)
            current_now = now or datetime.now(timezone.utc)
            if current_now - updated_dt >= timedelta(minutes=settings.CONTEXT_AUTO_IDLE_MINUTES):
                return ContextDecision(
                    conversation_id=None,
                    reset_reason=t(
                        "context.reset_idle",
                        active_lang,
                        idle_minutes=settings.CONTEXT_AUTO_IDLE_MINUTES,
                    ),
                )
        except ValueError:
            pass

    return ContextDecision(conversation_id=conv_id, reset_reason="")


def build_response_markup(
    conversation_id: str | None,
    instance_id: str = "",
    *,
    include_new_session: bool = False,
    lang: str = DEFAULT_LANGUAGE,
) -> InlineKeyboardMarkup | None:
    """Build inline action buttons (Web Remote Control and optional sticky-session reset)."""
    row: list[InlineKeyboardButton] = []
    if conversation_id:
        row.append(
            InlineKeyboardButton(
                text=t("btn.open_web", lang),
                url=build_remote_url(conversation_id, instance_id),
            )
        )
    if include_new_session:
        row.append(InlineKeyboardButton(text=t("btn.new_session", lang), callback_data=CALLBACK_NEW_SESSION))
    if not row:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[row])


def build_context_policy_markup(current_policy: str) -> InlineKeyboardMarkup:
    """Build a 1-row inline keyboard to switch a topic's context retention policy."""
    normalized = current_policy.strip().lower()
    buttons = [
        InlineKeyboardButton(
            text=f"✓ {policy}" if policy == normalized else policy,
            callback_data=f"{CALLBACK_POLICY_PREFIX}{policy}",
        )
        for policy in VALID_CONTEXT_POLICIES
    ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def build_ls_markup(entries: list[RecentFileEntry]) -> InlineKeyboardMarkup:
    """Build a 2-column inline keyboard allowing 1-tap file delivery from `/ls`."""
    rows: list[list[InlineKeyboardButton]] = []
    current_row: list[InlineKeyboardButton] = []
    for idx, entry in enumerate(entries):
        name = entry.path.name
        label = name if len(name) <= 22 else name[:21] + "…"
        current_row.append(
            InlineKeyboardButton(
                text=f"📎 {label}",
                callback_data=f"{CALLBACK_LS_PREFIX}{idx}",
            )
        )
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)
    return InlineKeyboardMarkup(inline_keyboard=rows)
