"""Cross-surface Antigravity lifecycle hook for Telegram turn-completion notifications (REQ-FR-20)."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from pantheonmesh.config import PROJECT_ROOT, Settings, load_settings  # noqa: E402
from pantheonmesh.i18n import DEFAULT_LANGUAGE, resolve_topic_language, t  # noqa: E402
from pantheonmesh.remote_control import REMOTE_BASE_URL, build_remote_url  # noqa: E402

HOOK_NAME = "pantheonmesh-notify"
ORIGIN_ENV_VAR = "PANTHEONMESH_ORIGIN"
DEFAULT_HTTP_TIMEOUT = 5.0
CONVERSATION_API_TIMEOUT = 1.5
TELEGRAM_API_BASE = "https://api.telegram.org"
MAX_PROMPT_SNIPPET = 120
MAX_TITLE_SNIPPET = 100
USAGE_CMD_TIMEOUT = 6.0
LOW_QUOTA_THRESHOLD = 15

_SURFACE_LABELS = {
    "app": "App",
    "cli": "CLI",
    "ide": "IDE",
    "unknown": "Antigravity",
}


def detect_surface(transcript_path: str | None) -> str:
    """Infer the Antigravity surface ('app', 'cli', 'ide', or 'unknown') from transcriptPath."""
    if not transcript_path:
        return "unknown"
    normalized = str(transcript_path).replace("\\", "/").lower()
    if "/antigravity-cli/" in normalized:
        return "cli"
    if "/antigravity-ide/" in normalized:
        return "ide"
    if "/antigravity/" in normalized:
        return "app"
    return "unknown"


def should_notify(
    payload: dict[str, object],
    env: Mapping[str, str],
    settings: Settings,
) -> tuple[bool, str]:
    """Decide whether a lifecycle hook event should emit a Telegram notification."""
    if not settings.NOTIFY_ENABLED:
        return False, "disabled"
    if str(env.get(ORIGIN_ENV_VAR, "")).strip().lower() == "telegram":
        return False, "telegram_origin"
    if not settings.BOT_TOKEN or (settings.ALLOWED_CHAT_ID is None and settings.OWNER_USER_ID is None):
        return False, "missing_telegram_target"

    conv_id = str(payload.get("conversationId") or "").strip()
    root_conv_id = str(env.get("ANTIGRAVITY_ROOT_CONVERSATION_ID") or "").strip()
    if root_conv_id and conv_id and root_conv_id != conv_id:
        return False, "subagent"

    event_name = str(payload.get("hookEventName") or "").strip()
    if not event_name:
        return False, "missing_event"
    if event_name == "PreToolUse":
        tool_call = payload.get("toolCall")
        tool_name = str(tool_call.get("name") or "").strip() if isinstance(tool_call, dict) else ""
        if tool_name == "ask_question":
            return True, "ask_question"
        return False, "ignored_tool"

    if event_name != "Stop":
        return False, "ignored_event"

    if payload.get("fullyIdle") is False:
        return False, "not_fully_idle"

    termination_reason = str(payload.get("terminationReason") or "").strip().upper()
    if termination_reason == "USER_CANCELED":
        return False, "user_canceled"

    return True, "stop"


def fetch_conversation_title(
    conversation_id: str,
    env: Mapping[str, str],
    timeout: float = CONVERSATION_API_TIMEOUT,
) -> str:
    """Optionally read conversation title or summary from local ConversationService."""
    ls_address = str(env.get("ANTIGRAVITY_LS_ADDRESS") or "").strip()
    csrf_token = str(env.get("ANTIGRAVITY_CSRF_TOKEN") or "").strip()
    clean_conv = conversation_id.strip()
    if not ls_address or not csrf_token or not clean_conv:
        return ""

    url = f"http://{ls_address}/product.v1.ConversationService/GetConversation"
    body = json.dumps({"conversationId": clean_conv}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf_token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
    except (OSError, urllib.error.URLError, ValueError, json.JSONDecodeError):
        return ""

    if not isinstance(data, dict):
        return ""
    annotations = data.get("annotations")
    if isinstance(annotations, dict):
        title = str(annotations.get("title") or "").strip()
        if title:
            return _truncate(title, MAX_TITLE_SNIPPET)
    state = data.get("state")
    if isinstance(state, dict):
        summary = str(state.get("summary") or "").strip()
        if summary:
            return _truncate(summary, MAX_TITLE_SNIPPET)
    return ""


def _candidate_workspace_paths(payload: dict[str, object]) -> list[Path]:
    raw_paths: list[str] = []
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        raw_paths.append(cwd.strip())
    workspace_paths = payload.get("workspacePaths")
    if isinstance(workspace_paths, list):
        for item in workspace_paths:
            if isinstance(item, str) and item.strip():
                raw_paths.append(item.strip())

    resolved: list[Path] = []
    for raw in raw_paths:
        try:
            path = Path(raw).resolve()
        except OSError:
            continue
        if path not in resolved:
            resolved.append(path)
    return resolved


def _lookup_topic_thread_by_project(settings: Settings, chat_id: int, candidates: list[Path]) -> int | None:
    if not candidates or not settings.db_path.exists():
        return None
    try:
        with closing(sqlite3.connect(settings.db_path, timeout=5.0)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT thread_id, project_path FROM topics WHERE chat_id = ?",
                (chat_id,),
            ).fetchall()
    except sqlite3.Error:
        return None

    best_match: tuple[int, int, int] | None = None
    for row in rows:
        raw_project = str(row["project_path"] or "").strip()
        if not raw_project:
            continue
        try:
            project_dir = Path(raw_project).resolve()
        except OSError:
            continue
        norm_project = os.path.normcase(str(project_dir))
        for candidate in candidates:
            norm_candidate = os.path.normcase(str(candidate))
            if norm_candidate == norm_project:
                score = (2, len(norm_project), int(row["thread_id"]))
            else:
                try:
                    Path(norm_candidate).relative_to(Path(norm_project))
                except ValueError:
                    continue
                score = (1, len(norm_project), int(row["thread_id"]))
            if best_match is None or score[:2] > best_match[:2]:
                best_match = score

    return best_match[2] if best_match is not None else None


def _lookup_topic_language(settings: Settings, chat_id: int, thread_id: int | None) -> str:
    if not settings.db_path.exists():
        return ""
    norm_thread = 0 if thread_id is None else int(thread_id)
    try:
        with closing(sqlite3.connect(settings.db_path, timeout=5.0)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT language FROM topics WHERE chat_id = ? AND thread_id = ?",
                (chat_id, norm_thread),
            ).fetchone()
            return str(row["language"] or "") if row is not None else ""
    except sqlite3.Error:
        return ""


def resolve_target_chat_and_thread(
    settings: Settings,
    payload: dict[str, object],
) -> tuple[int, int | None]:
    """Determine destination Telegram chat_id and optional message_thread_id."""
    if settings.ALLOWED_CHAT_ID is not None:
        chat_id = settings.ALLOWED_CHAT_ID
        if settings.NOTIFY_ROUTE_BY_PROJECT:
            matched_thread = _lookup_topic_thread_by_project(
                settings,
                chat_id,
                _candidate_workspace_paths(payload),
            )
            if matched_thread is not None:
                return chat_id, matched_thread if matched_thread > 0 else None
        thread_id = settings.NOTIFY_THREAD_ID
        if thread_id is not None and thread_id <= 0:
            thread_id = None
        return chat_id, thread_id

    if settings.OWNER_USER_ID is None:
        raise ValueError(t("notify.missing_target", settings.BOT_LANGUAGE))
    return settings.OWNER_USER_ID, None


def build_notification_url(surface: str, conversation_id: str, settings: Settings) -> str:
    """Build a surface-appropriate Antigravity Remote Control handoff URL."""
    clean_conv = conversation_id.strip()
    if surface == "app":
        instance_id = settings.REMOTE_CONTROL_APP_INSTANCE_ID.strip()
        return build_remote_url(clean_conv, instance_id) if instance_id else REMOTE_BASE_URL
    if surface == "cli":
        instance_id = settings.REMOTE_CONTROL_INSTANCE_ID.strip()
        return build_remote_url(clean_conv, instance_id) if instance_id else REMOTE_BASE_URL
    return REMOTE_BASE_URL


def _truncate(text: str, limit: int) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def _extract_project_name(payload: dict[str, object]) -> str:
    for path in _candidate_workspace_paths(payload):
        if path.name:
            return path.name
        return str(path)
    return "Workspace"


def _extract_ask_question_snippet(payload: dict[str, object]) -> str:
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return ""
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return ""
    questions = args.get("questions")
    if isinstance(questions, list) and questions:
        first = questions[0]
        if isinstance(first, dict):
            q_text = str(first.get("question") or "").strip()
            if q_text:
                return _truncate(q_text, MAX_PROMPT_SNIPPET)
    return ""


def _format_reset_delta(reset_time: str, now: datetime) -> str:
    clean = reset_time.strip()
    if not clean:
        return ""
    if clean.endswith("Z"):
        clean = clean[:-1] + "+00:00"
    try:
        reset_dt = datetime.fromisoformat(clean)
    except ValueError:
        return ""
    if reset_dt.tzinfo is None:
        reset_dt = reset_dt.replace(tzinfo=timezone.utc)
    total_sec = int((reset_dt - now).total_seconds())
    if total_sec <= 0:
        return ""
    days = total_sec // 86400
    hours = (total_sec % 86400) // 3600
    mins = (total_sec % 3600) // 60
    if days > 0:
        return f"{days}d {hours}h" if hours > 0 else f"{days}d"
    if hours > 0:
        return f"{hours}h {mins}m" if mins > 0 else f"{hours}h"
    return f"{max(1, mins)}m"


def format_quota_summary(
    usage_payload: Mapping[str, object],
    *,
    now: datetime | None = None,
) -> str:
    """Format `agy usage --json` remaining quota buckets into compact Telegram lines."""
    command = usage_payload.get("command")
    data = command.get("data") if isinstance(command, Mapping) else None
    groups = data.get("groups") if isinstance(data, Mapping) else None
    if not isinstance(groups, list):
        return ""

    ref_now = now or datetime.now(timezone.utc)
    window_order = {"5h": 0, "weekly": 1}
    window_labels = {"5h": "5h", "weekly": "7d"}
    lines: list[str] = []

    for group in groups:
        if not isinstance(group, Mapping):
            continue
        raw_name = str(group.get("name") or "").strip()
        lowered = raw_name.lower()
        if "gemini" in lowered:
            label = "Gemini"
        elif "claude" in lowered or "gpt" in lowered:
            label = "Claude/GPT"
        else:
            label = raw_name or "Quota"

        raw_buckets = group.get("buckets")
        if not isinstance(raw_buckets, list):
            continue

        parsed_buckets: list[tuple[int, str, int, str]] = []
        for bucket in raw_buckets:
            if not isinstance(bucket, Mapping):
                continue
            frac = bucket.get("remaining_fraction")
            if not isinstance(frac, (int, float)) or isinstance(frac, bool):
                continue
            pct = max(0, min(100, round(float(frac) * 100)))
            win = str(bucket.get("window") or "").strip().lower()
            order = window_order.get(win, 2)
            win_label = window_labels.get(win, win or str(bucket.get("name") or "").strip())
            delta = _format_reset_delta(str(bucket.get("reset_time") or ""), ref_now)
            parsed_buckets.append((order, win_label, pct, delta))

        if not parsed_buckets:
            continue

        parsed_buckets.sort(key=lambda item: item[0])
        min_pct = min(item[2] for item in parsed_buckets)
        icon = "🪫" if min_pct <= LOW_QUOTA_THRESHOLD else "📊"
        parts = [
            f"{win_label} {pct}% ({delta})" if delta else f"{win_label} {pct}%"
            for _, win_label, pct, delta in parsed_buckets
        ]
        lines.append(f"{icon} {label}: {' · '.join(parts)}")

    return "\n".join(lines)


def fetch_quota_summary(
    settings: Settings,
    *,
    timeout: float = USAGE_CMD_TIMEOUT,
    now: datetime | None = None,
) -> str:
    """Query `agy usage --json` fail-open and return a formatted quota summary."""
    if (
        not settings.NOTIFY_INCLUDE_USAGE
        or settings.AGENT_BACKEND.strip().lower() != "agy"
        or not settings.AGY_PATH.exists()
    ):
        return ""

    child_env = os.environ.copy()
    child_env[ORIGIN_ENV_VAR] = "telegram"
    try:
        proc = subprocess.run(
            [str(settings.AGY_PATH), "usage", "--json"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
            env=child_env,
        )
    except (OSError, subprocess.SubprocessError):
        return ""

    if proc.returncode != 0:
        return ""

    stdout = proc.stdout.decode("utf-8", errors="replace")
    parsed: dict[str, object] | None = None
    for line in reversed(stdout.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{"):
            try:
                candidate = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(candidate, dict):
                parsed = candidate
                break

    if parsed is None:
        return ""
    return format_quota_summary(parsed, now=now)


def format_notification_text(
    payload: dict[str, object],
    *,
    surface: str,
    title: str = "",
    machine_name: str = "",
    quota_summary: str = "",
    lang: str = DEFAULT_LANGUAGE,
) -> str:
    """Format a compact plain-text Telegram notification for turn completion or input wait."""
    surface_label = _SURFACE_LABELS.get(surface, "Antigravity")
    host = machine_name.strip() or socket.gethostname()
    project_name = _extract_project_name(payload)
    event_name = str(payload.get("hookEventName") or "Stop").strip()
    termination_reason = str(payload.get("terminationReason") or "").strip().upper()

    if event_name == "PreToolUse":
        header = t("notify.header_ask", lang)
        body_hint = _extract_ask_question_snippet(payload) or str(payload.get("lastUserInput") or "")
    elif termination_reason == "ERROR":
        header = t("notify.header_error", lang)
        body_hint = str(payload.get("error") or payload.get("lastUserInput") or "")
    elif termination_reason and termination_reason != "NO_TOOL_CALL":
        header = t("notify.header_stopped", lang, reason=termination_reason)
        body_hint = str(payload.get("lastUserInput") or "")
    else:
        header = t("notify.header_done", lang)
        body_hint = str(payload.get("lastUserInput") or "")

    lines = [header, f"🖥️ {host} · {surface_label} · {project_name}"]
    clean_title = title.strip()
    if clean_title:
        lines.append(f"💬 {_truncate(clean_title, MAX_TITLE_SNIPPET)}")
    clean_hint = body_hint.strip()
    if clean_hint and " ".join(clean_hint.split()) != " ".join(clean_title.split()):
        prefix = "⚠️" if termination_reason == "ERROR" else "📝"
        lines.append(f"{prefix} {_truncate(clean_hint, MAX_PROMPT_SNIPPET)}")
    if quota_summary.strip():
        lines.append(quota_summary.strip())
    return "\n".join(lines)


def send_telegram_notification(
    settings: Settings,
    *,
    chat_id: int,
    thread_id: int | None,
    text: str,
    web_url: str,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
    lang: str | None = None,
) -> bool:
    """Send a one-way notification with a Web Remote Control button via Telegram Bot API."""
    if not settings.BOT_TOKEN:
        return False

    active_lang = lang or settings.BOT_LANGUAGE
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
        "reply_markup": {
            "inline_keyboard": [[{"text": t("btn.open_web", active_lang), "url": web_url}]],
        },
    }
    if thread_id is not None:
        payload["message_thread_id"] = thread_id

    endpoint = f"{TELEGRAM_API_BASE}/bot{settings.BOT_TOKEN}/sendMessage"
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        return bool(isinstance(parsed, dict) and parsed.get("ok"))
    except (OSError, urllib.error.URLError, ValueError, json.JSONDecodeError):
        return False


def build_hook_stdout(payload: dict[str, object]) -> dict[str, object]:
    """Return the valid fail-open protojson response expected by Antigravity hooks."""
    if str(payload.get("hookEventName") or "").strip() == "PreToolUse":
        return {"decision": "allow"}
    return {}


def handle_hook_payload(
    payload: dict[str, object],
    *,
    settings: Settings,
    env: Mapping[str, str] | None = None,
    http_timeout: float = DEFAULT_HTTP_TIMEOUT,
) -> tuple[dict[str, object], bool]:
    """Process a hook stdin payload, optionally send a Telegram alert, and return (stdout_json, sent)."""
    stdout_obj = build_hook_stdout(payload)
    active_env = os.environ if env is None else env
    allowed, _ = should_notify(payload, active_env, settings)
    if not allowed:
        return stdout_obj, False

    conv_id = str(payload.get("conversationId") or "").strip()
    try:
        chat_id, thread_id = resolve_target_chat_and_thread(settings, payload)
    except ValueError:
        return stdout_obj, False

    active_lang = resolve_topic_language(
        _lookup_topic_language(settings, chat_id, thread_id),
        settings.BOT_LANGUAGE,
    )
    surface = detect_surface(
        str(payload.get("transcriptPath") or "") if payload.get("transcriptPath") else None
    )
    title = fetch_conversation_title(conv_id, active_env)
    quota_summary = fetch_quota_summary(settings)
    text = format_notification_text(
        payload,
        surface=surface,
        title=title,
        machine_name=socket.gethostname(),
        quota_summary=quota_summary,
        lang=active_lang,
    )
    web_url = build_notification_url(surface, conv_id, settings)

    sent = send_telegram_notification(
        settings,
        chat_id=chat_id,
        thread_id=thread_id,
        text=text,
        web_url=web_url,
        timeout=http_timeout,
        lang=active_lang,
    )
    return stdout_obj, sent


def default_global_hooks_path() -> Path:
    """Return the default global Antigravity hooks.json path (~/.gemini/config/hooks.json)."""
    return Path.home() / ".gemini" / "config" / "hooks.json"


def default_workspace_hooks_path(project_root: Path | None = None) -> Path:
    """Return the workspace Antigravity hooks.json path (.agents/hooks.json)."""
    root = (project_root or PROJECT_ROOT).resolve()
    return root / ".agents" / "hooks.json"


def build_hooks_entry(
    python_executable: Path | str | None = None,
    project_root: Path | None = None,
) -> dict[str, object]:
    """Build the `pantheonmesh-notify` hooks.json section for Stop and ask_question."""
    root = (project_root or PROJECT_ROOT).resolve()
    if python_executable is None:
        venv_python = root / ".venv" / "Scripts" / "python.exe"
        py_path = venv_python if venv_python.exists() else Path(sys.executable)
    else:
        py_path = Path(python_executable)

    script_path = (root / "pantheonmesh" / "notify_hook.py").resolve()
    command = f'"{py_path}" "{script_path}" --hook'
    return {
        "Stop": [
            {
                "type": "command",
                "command": command,
                "timeout": 15,
            }
        ],
        "PreToolUse": [
            {
                "matcher": "ask_question",
                "hooks": [
                    {
                        "type": "command",
                        "command": command,
                        "timeout": 15,
                    }
                ],
            }
        ],
    }


def _read_hooks_json(target_path: Path) -> dict[str, object]:
    if not target_path.exists():
        return {}
    raw = target_path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Очікується JSON-об'єкт у {target_path}")
    return data


def install_hooks(
    target_path: Path,
    *,
    python_executable: Path | str | None = None,
    project_root: Path | None = None,
) -> Path:
    """Safely merge `pantheonmesh-notify` into an existing hooks.json file."""
    data = _read_hooks_json(target_path)
    data[HOOK_NAME] = build_hooks_entry(
        python_executable=python_executable,
        project_root=project_root,
    )
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target_path


def uninstall_hooks(target_path: Path) -> bool:
    """Remove `pantheonmesh-notify` from hooks.json while preserving other hooks."""
    if not target_path.exists():
        return False
    data = _read_hooks_json(target_path)
    if HOOK_NAME not in data:
        return False
    del data[HOOK_NAME]
    target_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True


def create_notify_topic(
    settings: Settings,
    name: str | None = None,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
) -> int:
    """Create a dedicated Telegram supergroup forum topic for lifecycle notifications."""
    lang = settings.BOT_LANGUAGE
    if not settings.BOT_TOKEN or settings.ALLOWED_CHAT_ID is None:
        raise ValueError(t("notify.create_topic_missing_env", lang))
    clean_name = (name or "").strip() or t("notify.default_topic_name", lang)
    endpoint = f"{TELEGRAM_API_BASE}/bot{settings.BOT_TOKEN}/createForumTopic"
    req = urllib.request.Request(
        endpoint,
        data=json.dumps({"chat_id": settings.ALLOWED_CHAT_ID, "name": clean_name[:128]}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
    except (OSError, urllib.error.URLError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError(t("notify.create_topic_http_err", lang, err_type=type(exc).__name__)) from exc

    if not isinstance(parsed, dict) or not parsed.get("ok"):
        desc = (
            parsed.get("description")
            if isinstance(parsed, dict) and parsed.get("description")
            else t("notify.create_topic_unknown_err", lang)
        )
        raise RuntimeError(t("notify.create_topic_api_err", lang, desc=desc))

    result = parsed.get("result")
    thread_id = result.get("message_thread_id") if isinstance(result, dict) else None
    if not isinstance(thread_id, int):
        raise RuntimeError(t("notify.create_topic_no_thread", lang))
    return thread_id


def ensure_notify_hook_installed(
    settings: Settings,
    *,
    target_path: Path | None = None,
    python_executable: Path | str | None = None,
    project_root: Path | None = None,
) -> Path | None:
    """Idempotently ensure `pantheonmesh-notify` is installed in hooks.json for `agy` backend."""
    if settings.AGENT_BACKEND.strip().lower() != "agy" or not settings.NOTIFY_ENABLED:
        return None
    hook_path = target_path or default_global_hooks_path()
    expected_entry = build_hooks_entry(
        python_executable=python_executable,
        project_root=project_root,
    )
    try:
        existing = _read_hooks_json(hook_path)
    except (OSError, ValueError, json.JSONDecodeError):
        existing = {}
    if existing.get(HOOK_NAME) == expected_entry:
        return hook_path
    return install_hooks(
        hook_path,
        python_executable=python_executable,
        project_root=project_root,
    )


def _run_hook_from_stdin() -> int:
    payload: dict[str, object] | None = None
    try:
        raw = sys.stdin.read()
        if raw.strip():
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed:
                payload = parsed
    except (OSError, ValueError, json.JSONDecodeError):
        payload = None

    if payload is None:
        sys.stdout.write("{}")
        sys.stdout.flush()
        return 0

    stdout_obj = build_hook_stdout(payload)
    try:
        settings = load_settings()
        stdout_obj, _ = handle_hook_payload(payload, settings=settings, env=os.environ)
    except Exception:
        pass

    sys.stdout.write(json.dumps(stdout_obj))
    sys.stdout.flush()
    return 0


def _run_test_notify() -> int:
    settings = load_settings()
    lang = settings.BOT_LANGUAGE
    if not settings.BOT_TOKEN or (settings.ALLOWED_CHAT_ID is None and settings.OWNER_USER_ID is None):
        sys.stderr.write(t("notify.test_missing_env", lang))
        return 1

    conv_id = os.getenv("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    title = fetch_conversation_title(conv_id, os.environ) if conv_id else ""
    sample_payload: dict[str, object] = {
        "hookEventName": "Stop",
        "conversationId": conv_id,
        "transcriptPath": str(Path.home() / ".gemini" / "antigravity" / "brain" / "test" / "transcript.jsonl"),
        "cwd": str(PROJECT_ROOT),
        "modelName": settings.DEFAULT_MODEL,
        "lastUserInput": t("notify.test_sample_input", lang),
        "terminationReason": "NO_TOOL_CALL",
        "fullyIdle": True,
    }
    chat_id, thread_id = resolve_target_chat_and_thread(settings, sample_payload)
    active_lang = resolve_topic_language(_lookup_topic_language(settings, chat_id, thread_id), lang)
    surface = detect_surface(str(sample_payload["transcriptPath"]))
    quota_summary = fetch_quota_summary(settings)
    text = format_notification_text(
        sample_payload,
        surface=surface,
        title=title,
        machine_name=socket.gethostname(),
        quota_summary=quota_summary,
        lang=active_lang,
    )
    web_url = build_notification_url(surface, conv_id, settings)
    ok = send_telegram_notification(
        settings,
        chat_id=chat_id,
        thread_id=thread_id,
        text=text,
        web_url=web_url,
        lang=active_lang,
    )
    if not ok:
        sys.stderr.write(t("notify.test_send_failed", active_lang))
        return 1
    sys.stdout.write(t("notify.test_sent_ok", active_lang, chat_id=chat_id, thread_id=thread_id))
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for hook execution, safe hooks.json installation, and test notifications."""
    parser = argparse.ArgumentParser(description="PantheonMesh Antigravity lifecycle notify hook")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--hook", action="store_true", help="Read Antigravity hook JSON from stdin and notify Telegram.")
    mode.add_argument("--install-global", action="store_true", help="Install hook into ~/.gemini/config/hooks.json.")
    mode.add_argument(
        "--install-workspace",
        nargs="?",
        const=str(PROJECT_ROOT),
        default=None,
        metavar="PATH",
        help="Install hook into <PATH>/.agents/hooks.json (defaults to PantheonMesh root).",
    )
    mode.add_argument("--uninstall", action="store_true", help="Alias for --uninstall-global.")
    mode.add_argument("--uninstall-global", action="store_true", help="Remove hook from ~/.gemini/config/hooks.json.")
    mode.add_argument(
        "--uninstall-workspace",
        nargs="?",
        const=str(PROJECT_ROOT),
        default=None,
        metavar="PATH",
        help="Remove hook from <PATH>/.agents/hooks.json.",
    )
    mode.add_argument(
        "--create-topic",
        nargs="?",
        const="",
        default=None,
        metavar="NAME",
        help="Create a Telegram supergroup forum topic for notifications and print NOTIFY_THREAD_ID.",
    )
    mode.add_argument("--test-notify", action="store_true", help="Send a test notification to Telegram.")

    args = parser.parse_args(argv)
    cli_lang = DEFAULT_LANGUAGE
    if args.install_global:
        target = install_hooks(default_global_hooks_path())
        sys.stdout.write(t("notify.cli_installed", cli_lang, hook_name=HOOK_NAME, target=target))
        return 0
    if args.install_workspace is not None:
        target = install_hooks(default_workspace_hooks_path(Path(args.install_workspace)))
        sys.stdout.write(t("notify.cli_installed", cli_lang, hook_name=HOOK_NAME, target=target))
        return 0
    if args.uninstall or args.uninstall_global:
        target = default_global_hooks_path()
        removed = uninstall_hooks(target)
        key = "notify.cli_removed" if removed else "notify.cli_not_found"
        sys.stdout.write(t(key, cli_lang, hook_name=HOOK_NAME, target=target))
        return 0
    if args.uninstall_workspace is not None:
        target = default_workspace_hooks_path(Path(args.uninstall_workspace))
        removed = uninstall_hooks(target)
        key = "notify.cli_removed" if removed else "notify.cli_not_found"
        sys.stdout.write(t(key, cli_lang, hook_name=HOOK_NAME, target=target))
        return 0
    if args.create_topic is not None:
        settings = load_settings()
        topic_name = args.create_topic.strip() or t("notify.default_topic_name", settings.BOT_LANGUAGE)
        try:
            thread_id = create_notify_topic(settings, name=topic_name)
        except (ValueError, RuntimeError) as exc:
            sys.stderr.write(t("notify.cli_error", settings.BOT_LANGUAGE, exc=exc))
            return 1
        sys.stdout.write(t("notify.cli_topic_created", settings.BOT_LANGUAGE, name=topic_name, thread_id=thread_id))
        return 0
    if args.test_notify:
        return _run_test_notify()
    return _run_hook_from_stdin()


if __name__ == "__main__":
    raise SystemExit(main())
