"""Subprocess wrapper around Antigravity CLI (`agy`)."""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

from pantheonmesh.config import Settings, parse_duration_seconds
from pantheonmesh.i18n import t

_MODELS_CACHE_TTL = 600.0
_models_cache: tuple[str, float, list[tuple[str, str]]] | None = None

_semaphore_cache: dict[int, asyncio.Semaphore] = {}
_topic_locks: dict[tuple[int, int], asyncio.Lock] = {}

ORIGIN_ENV_VAR = "PANTHEONMESH_ORIGIN"
ORIGIN_TELEGRAM = "telegram"


@dataclass(frozen=True)
class AgyResult:
    """Outcome of a single `agy -p` execution."""

    ok: bool
    text: str
    conversation_id: str | None
    duration: float | None
    tokens: int | None
    raw_error: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None


def get_topic_lock(chat_id: int, thread_id: int) -> asyncio.Lock:
    """Return the per-topic asyncio lock."""
    key = (chat_id, thread_id)
    lock = _topic_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _topic_locks[key] = lock
    return lock


def _get_semaphore(max_parallel: int) -> asyncio.Semaphore:
    sem = _semaphore_cache.get(max_parallel)
    if sem is None:
        sem = asyncio.Semaphore(max_parallel)
        _semaphore_cache[max_parallel] = sem
    return sem


def _tail(text: str, limit: int = 1500) -> str:
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    return "…" + cleaned[-(limit - 1) :]


async def _terminate_process(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        proc.kill()
    except ProcessLookupError:
        return
    await proc.wait()


async def list_models(
    settings: Settings,
    force_refresh: bool = False,
    *,
    lang: str | None = None,
) -> list[tuple[str, str]]:
    """Return [(model_id, display_name), ...] from `agy models`, cached for 10 minutes."""
    global _models_cache
    active_lang = lang or settings.BOT_LANGUAGE
    agy_str = str(settings.AGY_PATH)
    now = time.monotonic()
    if (
        not force_refresh
        and _models_cache is not None
        and _models_cache[0] == agy_str
        and (now - _models_cache[1]) < _MODELS_CACHE_TTL
    ):
        return _models_cache[2]

    proc = await asyncio.create_subprocess_exec(
        agy_str,
        "models",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=30.0)
    except asyncio.TimeoutError as exc:
        await _terminate_process(proc)
        raise RuntimeError(t("agy.models_timeout", active_lang)) from exc

    stdout = stdout_b.decode("utf-8", errors="replace")
    stderr = stderr_b.decode("utf-8", errors="replace")

    if proc.returncode != 0:
        raise RuntimeError(
            t("agy.models_error", active_lang, returncode=proc.returncode, detail=_tail(stderr or stdout))
        )

    models: list[tuple[str, str]] = []
    for line in stdout.splitlines():
        if "\t" not in line:
            continue
        model_id, display_name = line.split("\t", 1)
        model_id = model_id.strip()
        display_name = display_name.strip()
        if model_id:
            models.append((model_id, display_name or model_id))

    if not models:
        raise RuntimeError(t("agy.models_parse_error", active_lang, detail=_tail(stdout)))

    _models_cache = (agy_str, now, models)
    return models


def _parse_usage_int(usage: dict[str, object], *keys: str) -> int | None:
    for key in keys:
        val = usage.get(key)
        if isinstance(val, int) and not isinstance(val, bool):
            return val
    return None


def _extract_last_json_line(stdout: str) -> dict | None:
    for line in reversed(stdout.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
    return None


async def run_prompt(
    settings: Settings,
    prompt: str,
    cwd: Path | str,
    model: str,
    mode: str = "",
    conversation_id: str | None = None,
    add_dirs: tuple[Path, ...] = (),
    settings_override: str = "",
    *,
    lang: str | None = None,
) -> AgyResult:
    """Execute a single non-interactive prompt via `agy -p`."""
    active_lang = lang or settings.BOT_LANGUAGE
    args: list[str] = [
        str(settings.AGY_PATH),
        "-p",
        prompt,
        "--output-format",
        "json",
        "--print-timeout",
        settings.AGY_TIMEOUT,
        "--disable-slash-commands",
        "--model",
        model,
    ]
    if mode:
        args.extend(["--mode", mode])
    if conversation_id:
        args.extend(["--conversation", conversation_id])
    if settings_override.strip():
        args.extend(["--settings", settings_override.strip()])
    resolved_cwd = Path(cwd).resolve()
    for extra_dir in add_dirs:
        try:
            resolved_extra = extra_dir.resolve()
        except OSError:
            continue
        if resolved_extra != resolved_cwd and resolved_extra.exists() and resolved_extra.is_dir():
            args.extend(["--add-dir", str(resolved_extra)])

    outer_timeout = parse_duration_seconds(settings.AGY_TIMEOUT) + 60.0
    semaphore = _get_semaphore(settings.MAX_PARALLEL)
    child_env = os.environ.copy()
    child_env[ORIGIN_ENV_VAR] = ORIGIN_TELEGRAM

    async with semaphore:
        proc = await asyncio.create_subprocess_exec(
            *args,
            cwd=str(cwd),
            env=child_env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=outer_timeout)
        except asyncio.TimeoutError:
            await _terminate_process(proc)
            return AgyResult(
                ok=False,
                text="",
                conversation_id=conversation_id,
                duration=None,
                tokens=None,
                raw_error=t("agy.prompt_timeout", active_lang, timeout=settings.AGY_TIMEOUT),
            )

    stdout = stdout_b.decode("utf-8", errors="replace")
    stderr = stderr_b.decode("utf-8", errors="replace")
    payload = _extract_last_json_line(stdout)

    if payload is None:
        err_msg = _tail(stderr or stdout) or t("agy.no_json_response", active_lang, returncode=proc.returncode)
        return AgyResult(
            ok=False,
            text="",
            conversation_id=conversation_id,
            duration=None,
            tokens=None,
            raw_error=err_msg,
        )

    status = payload.get("status")
    returned_conv_id = payload.get("conversation_id") or conversation_id
    duration = payload.get("duration_seconds")
    usage = payload.get("usage")
    tokens = _parse_usage_int(usage, "total_tokens") if isinstance(usage, dict) else None
    input_tokens = _parse_usage_int(usage, "input_tokens", "prompt_tokens") if isinstance(usage, dict) else None
    output_tokens = _parse_usage_int(usage, "output_tokens", "completion_tokens") if isinstance(usage, dict) else None
    cache_read_tokens = (
        _parse_usage_int(usage, "cache_read_tokens", "cached_tokens", "cache_read_input_tokens")
        if isinstance(usage, dict)
        else None
    )
    response_text = payload.get("response") or ""

    if proc.returncode != 0 or status != "SUCCESS":
        err_detail = payload.get("error") or payload.get("message") or _tail(stderr) or response_text
        if not err_detail:
            err_detail = f"status={status!r}, exit_code={proc.returncode}"
        return AgyResult(
            ok=False,
            text=str(response_text),
            conversation_id=returned_conv_id,
            duration=float(duration) if isinstance(duration, (int, float)) else None,
            tokens=tokens,
            raw_error=_tail(str(err_detail)),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
        )

    return AgyResult(
        ok=True,
        text=str(response_text),
        conversation_id=returned_conv_id,
        duration=float(duration) if isinstance(duration, (int, float)) else None,
        tokens=tokens,
        raw_error="",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
    )
