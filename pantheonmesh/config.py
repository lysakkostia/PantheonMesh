"""Configuration loading for PantheonMesh."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from pantheonmesh.i18n import DEFAULT_LANGUAGE, VALID_LANGUAGES

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VALID_PLAN_EXECUTE_MODES = frozenset({"accept-edits", "auto"})
VALID_CONTEXT_POLICIES = frozenset({"ephemeral", "auto", "sticky"})


def _parse_optional_int(raw: str | None, name: str) -> int | None:
    if raw is None:
        return None
    stripped = raw.strip()
    if not stripped:
        return None
    try:
        return int(stripped)
    except ValueError as exc:
        raise ValueError(f"Змінна {name} має бути цілим числом, отримано: {raw!r}") from exc


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    val = raw.strip().lower()
    if val in {"1", "true", "yes", "on"}:
        return True
    if val in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Очікується булеве значення (true/false), отримано: {raw!r}")


def _parse_non_negative_int(raw: str | None, name: str, default: int) -> int:
    if raw is None or not raw.strip():
        return default
    val = _parse_optional_int(raw, name)
    assert val is not None
    if val < 0:
        raise ValueError(f"Змінна {name} має бути невід'ємним цілим числом, отримано: {val}")
    return val


def parse_duration_seconds(raw: str) -> float:
    """Parse Go-style duration strings like '15m', '60s', '1h30m' into seconds."""
    text = raw.strip().lower()
    if not text:
        return 900.0
    if text.isdigit():
        return float(text)
    pattern = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)")
    total = 0.0
    pos = 0
    for match in pattern.finditer(text):
        if match.start() != pos:
            return 900.0
        val = float(match.group(1))
        unit = match.group(2)
        if unit == "ms":
            total += val / 1000.0
        elif unit == "s":
            total += val
        elif unit == "m":
            total += val * 60.0
        elif unit == "h":
            total += val * 3600.0
        pos = match.end()
    if pos != len(text) or total <= 0:
        return 900.0
    return total


@dataclass(frozen=True)
class Settings:
    """Immutable application settings loaded from environment / .env."""

    BOT_TOKEN: str
    OWNER_USER_ID: int | None
    ALLOWED_CHAT_ID: int | None
    AGY_PATH: Path
    DEFAULT_MODEL: str
    DEFAULT_MODE: str
    AGY_TIMEOUT: str
    MAX_PARALLEL: int
    DATA_DIR: Path
    ALLOWED_ROOTS: tuple[Path, ...]
    ALLOWED_FILE_ROOTS: tuple[Path, ...] = ()
    AGENT_BACKEND: str = "agy"
    AUTO_START_REMOTE_CONTROL: bool = True
    REMOTE_CONTROL_INSTANCE_ID: str = ""
    REMOTE_CONTROL_NAME: str = ""
    REMOTE_CONTROL_APP_INSTANCE_ID: str = ""
    NOTIFY_ENABLED: bool = True
    NOTIFY_THREAD_ID: int | None = None
    NOTIFY_ROUTE_BY_PROJECT: bool = False
    NOTIFY_INCLUDE_USAGE: bool = True
    PLAN_EXECUTE_MODE: str = "accept-edits"
    AGY_SETTINGS: str = ""
    DEFAULT_CONTEXT_POLICY: str = "auto"
    CONTEXT_AUTO_IDLE_MINUTES: int = 120
    CONTEXT_AUTO_MAX_TOKENS: int = 120000
    LOCAL_CONTEXT_BUDGET_STEPS: int = 35
    LOCAL_HOOKS_ENABLED: bool = True
    POST_RUN_GIT_STATUS: bool = True
    BOT_LANGUAGE: str = DEFAULT_LANGUAGE
    PROMPT_LANGUAGE_HINT: bool = True

    @property
    def topics_dir(self) -> Path:
        return self.DATA_DIR / "topics"

    @property
    def db_path(self) -> Path:
        return self.DATA_DIR / "pantheon.db"


def load_settings(env_path: Path | None = None) -> Settings:
    """Load settings from .env (if present) and environment variables."""
    target_env = env_path or (PROJECT_ROOT / ".env")
    if target_env.exists():
        load_dotenv(dotenv_path=target_env, override=False)

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    owner_user_id = _parse_optional_int(os.getenv("OWNER_USER_ID"), "OWNER_USER_ID")
    allowed_chat_id = _parse_optional_int(os.getenv("ALLOWED_CHAT_ID"), "ALLOWED_CHAT_ID")

    raw_agy = os.getenv("AGY_PATH", "").strip()
    if raw_agy:
        agy_path = Path(os.path.expandvars(raw_agy)).expanduser()
    else:
        local_app_data = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        agy_path = Path(local_app_data) / "agy" / "bin" / "agy.exe"

    default_model = os.getenv("DEFAULT_MODEL", "").strip() or "gemini-4-hydrogen-medium"
    default_mode = os.getenv("DEFAULT_MODE", "").strip()
    agy_timeout = os.getenv("AGY_TIMEOUT", "").strip() or "15m"

    raw_parallel = os.getenv("MAX_PARALLEL", "").strip()
    max_parallel = max(1, int(raw_parallel)) if raw_parallel else 2

    raw_data_dir = os.getenv("DATA_DIR", "").strip()
    data_dir = (
        Path(os.path.expandvars(raw_data_dir)).expanduser().resolve()
        if raw_data_dir
        else (PROJECT_ROOT / "data").resolve()
    )

    raw_roots = os.getenv("ALLOWED_ROOTS", "").strip()
    root_entries = [item.strip() for item in raw_roots.split(";") if item.strip()] if raw_roots else ["S:\\programiren"]
    resolved_roots: list[Path] = []
    for entry in root_entries:
        p = Path(os.path.expandvars(entry)).expanduser().resolve()
        if p not in resolved_roots:
            resolved_roots.append(p)
    topics_root = (data_dir / "topics").resolve()
    if topics_root not in resolved_roots:
        resolved_roots.append(topics_root)

    raw_file_roots = os.getenv("ALLOWED_FILE_ROOTS", "").strip()
    if raw_file_roots:
        file_entries = [item.strip() for item in raw_file_roots.split(";") if item.strip()]
    else:
        home = Path.home()
        file_entries = [str(home / "Desktop"), str(home / "Downloads")]
    resolved_file_roots: list[Path] = []
    for entry in file_entries:
        p = Path(os.path.expandvars(entry)).expanduser().resolve()
        if p not in resolved_file_roots:
            resolved_file_roots.append(p)
    if topics_root not in resolved_file_roots:
        resolved_file_roots.append(topics_root)

    agent_backend = os.getenv("AGENT_BACKEND", "").strip().lower() or "agy"
    auto_start_rc = _parse_bool(os.getenv("AUTO_START_REMOTE_CONTROL"), True)
    remote_instance_id = os.getenv("REMOTE_CONTROL_INSTANCE_ID", "").strip()
    remote_name = os.getenv("REMOTE_CONTROL_NAME", "").strip()
    remote_app_instance_id = os.getenv("REMOTE_CONTROL_APP_INSTANCE_ID", "").strip()
    notify_enabled = _parse_bool(os.getenv("NOTIFY_ENABLED"), True)
    notify_thread_id = _parse_optional_int(os.getenv("NOTIFY_THREAD_ID"), "NOTIFY_THREAD_ID")
    notify_route_by_project = _parse_bool(os.getenv("NOTIFY_ROUTE_BY_PROJECT"), False)
    notify_include_usage = _parse_bool(os.getenv("NOTIFY_INCLUDE_USAGE"), True)
    plan_execute_mode = os.getenv("PLAN_EXECUTE_MODE", "").strip().lower() or "accept-edits"
    if plan_execute_mode not in VALID_PLAN_EXECUTE_MODES:
        raise ValueError(
            f"PLAN_EXECUTE_MODE має бути одним із {sorted(VALID_PLAN_EXECUTE_MODES)}, отримано: {plan_execute_mode!r}"
        )
    agy_settings = os.getenv("AGY_SETTINGS", "").strip()
    default_context_policy = os.getenv("DEFAULT_CONTEXT_POLICY", "").strip().lower() or "auto"
    if default_context_policy not in VALID_CONTEXT_POLICIES:
        raise ValueError(
            f"DEFAULT_CONTEXT_POLICY має бути одним із {sorted(VALID_CONTEXT_POLICIES)}, отримано: {default_context_policy!r}"
        )
    context_auto_idle_minutes = _parse_non_negative_int(
        os.getenv("CONTEXT_AUTO_IDLE_MINUTES"),
        "CONTEXT_AUTO_IDLE_MINUTES",
        120,
    )
    context_auto_max_tokens = _parse_non_negative_int(
        os.getenv("CONTEXT_AUTO_MAX_TOKENS"),
        "CONTEXT_AUTO_MAX_TOKENS",
        120000,
    )
    local_context_budget_steps = _parse_non_negative_int(
        os.getenv("LOCAL_CONTEXT_BUDGET_STEPS"),
        "LOCAL_CONTEXT_BUDGET_STEPS",
        35,
    )
    local_hooks_enabled = _parse_bool(os.getenv("LOCAL_HOOKS_ENABLED"), True)
    post_run_git_status = _parse_bool(os.getenv("POST_RUN_GIT_STATUS"), True)
    bot_language = os.getenv("BOT_LANGUAGE", "").strip().lower() or DEFAULT_LANGUAGE
    if bot_language not in VALID_LANGUAGES:
        raise ValueError(
            f"BOT_LANGUAGE має бути одним із {sorted(VALID_LANGUAGES)}, отримано: {bot_language!r}"
        )
    prompt_language_hint = _parse_bool(os.getenv("PROMPT_LANGUAGE_HINT"), True)

    return Settings(
        BOT_TOKEN=bot_token,
        OWNER_USER_ID=owner_user_id,
        ALLOWED_CHAT_ID=allowed_chat_id,
        AGY_PATH=agy_path,
        DEFAULT_MODEL=default_model,
        DEFAULT_MODE=default_mode,
        AGY_TIMEOUT=agy_timeout,
        MAX_PARALLEL=max_parallel,
        DATA_DIR=data_dir,
        ALLOWED_ROOTS=tuple(resolved_roots),
        ALLOWED_FILE_ROOTS=tuple(resolved_file_roots),
        AGENT_BACKEND=agent_backend,
        AUTO_START_REMOTE_CONTROL=auto_start_rc,
        REMOTE_CONTROL_INSTANCE_ID=remote_instance_id,
        REMOTE_CONTROL_NAME=remote_name,
        REMOTE_CONTROL_APP_INSTANCE_ID=remote_app_instance_id,
        NOTIFY_ENABLED=notify_enabled,
        NOTIFY_THREAD_ID=notify_thread_id,
        NOTIFY_ROUTE_BY_PROJECT=notify_route_by_project,
        NOTIFY_INCLUDE_USAGE=notify_include_usage,
        PLAN_EXECUTE_MODE=plan_execute_mode,
        AGY_SETTINGS=agy_settings,
        DEFAULT_CONTEXT_POLICY=default_context_policy,
        CONTEXT_AUTO_IDLE_MINUTES=context_auto_idle_minutes,
        CONTEXT_AUTO_MAX_TOKENS=context_auto_max_tokens,
        LOCAL_CONTEXT_BUDGET_STEPS=local_context_budget_steps,
        LOCAL_HOOKS_ENABLED=local_hooks_enabled,
        POST_RUN_GIT_STATUS=post_run_git_status,
        BOT_LANGUAGE=bot_language,
        PROMPT_LANGUAGE_HINT=prompt_language_hint,
    )
