"""Antigravity Remote Control status inspection, auto-start, and Web UI handoff URL helpers."""

from __future__ import annotations

import asyncio
import logging
import re
import socket
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from pantheonmesh.config import Settings
from pantheonmesh.i18n import DEFAULT_LANGUAGE, t

REMOTE_BASE_URL = "https://antigravity.google.com"
_PAREN_SUFFIX_RE = re.compile(r"\s*\(.*\)\s*$")
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RemoteControlStatus:
    """Parsed status from `agy remote-control status`."""

    registered: bool
    running: bool
    instance_name: str
    raw_output: str


def build_remote_url(conversation_id: str | None, instance_id: str = "") -> str:
    """Build a direct Antigravity Remote Control URL when instance_id and conversation_id exist."""
    clean_inst = instance_id.strip().strip("/")
    clean_conv = (conversation_id or "").strip()
    if clean_inst and clean_conv:
        return f"{REMOTE_BASE_URL}/r/{quote(clean_inst, safe='')}?p={quote(f'c/{clean_conv}', safe='')}"
    return REMOTE_BASE_URL


def build_web_button_markup(
    conversation_id: str | None,
    instance_id: str = "",
    *,
    lang: str = DEFAULT_LANGUAGE,
) -> InlineKeyboardMarkup:
    """Build a single-button inline keyboard opening Antigravity Web Remote Control."""
    url = build_remote_url(conversation_id, instance_id)
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t("btn.open_web", lang), url=url)]]
    )


async def _run_rc_command(
    agy_path: Path,
    *subargs: str,
    timeout: float = 15.0,
    lang: str = DEFAULT_LANGUAGE,
) -> tuple[int | None, str]:
    proc = await asyncio.create_subprocess_exec(
        str(agy_path),
        *subargs,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
        return None, t("rc.timeout", lang, subargs=" ".join(subargs))

    output = (stdout_b.decode("utf-8", errors="replace") + "\n" + stderr_b.decode("utf-8", errors="replace")).strip()
    return proc.returncode, output


async def _is_remote_control_serve_running() -> bool:
    """Detect a live `agy remote-control serve` background process (for `--session` mode)."""
    if sys.platform == "win32":
        cmd = (
            "if (Get-CimInstance Win32_Process -Filter \"Name like 'agy%'\" "
            "| Where-Object { $_.CommandLine -like '*remote-control serve*' }) { 'RUNNING' }"
        )
        proc = await asyncio.create_subprocess_exec(
            "powershell.exe",
            "-NoProfile",
            "-Command",
            cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    else:
        proc = await asyncio.create_subprocess_exec(
            "pgrep",
            "-f",
            "remote-control serve",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

    try:
        stdout_b, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
    except asyncio.TimeoutError:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
        return False

    if sys.platform == "win32":
        return "RUNNING" in stdout_b.decode("utf-8", errors="replace")
    return proc.returncode == 0


async def get_remote_control_status(settings: Settings, *, lang: str | None = None) -> RemoteControlStatus:
    """Run `agy remote-control status` and parse daemon state and instance name."""
    active_lang = lang or settings.BOT_LANGUAGE
    rc_code, output = await _run_rc_command(settings.AGY_PATH, "remote-control", "status", timeout=15.0, lang=active_lang)
    if rc_code is None:
        return RemoteControlStatus(registered=False, running=False, instance_name="", raw_output=output)

    status_val = ""
    instance_val = ""
    for line in output.splitlines():
        lowered = line.lower()
        if lowered.startswith("daemon status:"):
            status_val = line.split(":", 1)[1].strip()
        elif lowered.startswith("instance name:"):
            instance_val = line.split(":", 1)[1].strip()

    registered = bool(status_val) and "not registered" not in status_val.lower()
    running = "running" in status_val.lower() or "connected" in status_val.lower()
    if not running and await _is_remote_control_serve_running():
        running = True
        registered = True
    if instance_val.lower().startswith("not assigned"):
        instance_val = ""
    else:
        instance_val = _PAREN_SUFFIX_RE.sub("", instance_val).strip()

    return RemoteControlStatus(
        registered=registered,
        running=running,
        instance_name=instance_val,
        raw_output=output,
    )


async def ensure_remote_control_started(settings: Settings) -> RemoteControlStatus | None:
    """Start `agy remote-control` in session mode if enabled and using the `agy` backend."""
    if settings.AGENT_BACKEND.strip().lower() != "agy" or not settings.AUTO_START_REMOTE_CONTROL:
        return None
    if not settings.AGY_PATH.exists():
        return None

    status = await get_remote_control_status(settings)
    if status.running:
        return status

    name = settings.REMOTE_CONTROL_NAME.strip() or f"{socket.gethostname()}-cli"
    rc_code, output = await _run_rc_command(
        settings.AGY_PATH,
        "remote-control",
        "start",
        "--name",
        name,
        "--session",
        timeout=20.0,
    )
    if rc_code != 0:
        logger.warning("Не вдалося запустити agy remote-control (код %s): %s", rc_code, output)

    return await get_remote_control_status(settings)
