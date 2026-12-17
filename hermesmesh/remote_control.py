"""Antigravity Remote Control status inspection and Web UI handoff URL helpers."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from urllib.parse import quote

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from hermesmesh.config import Settings

REMOTE_BASE_URL = "https://antigravity.google.com"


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


def build_web_button_markup(conversation_id: str | None, instance_id: str = "") -> InlineKeyboardMarkup:
    """Build a single-button inline keyboard opening Antigravity Web Remote Control."""
    url = build_remote_url(conversation_id, instance_id)
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🌐 Відкрити в Web", url=url)]]
    )


async def get_remote_control_status(settings: Settings) -> RemoteControlStatus:
    """Run `agy remote-control status` and parse daemon state and instance name."""
    proc = await asyncio.create_subprocess_exec(
        str(settings.AGY_PATH),
        "remote-control",
        "status",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=15.0)
    except asyncio.TimeoutError:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
        return RemoteControlStatus(
            registered=False,
            running=False,
            instance_name="",
            raw_output="Таймаут перевірки `agy remote-control status`.",
        )

    output = (stdout_b.decode("utf-8", errors="replace") + "\n" + stderr_b.decode("utf-8", errors="replace")).strip()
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
    if instance_val.lower().startswith("not assigned"):
        instance_val = ""

    return RemoteControlStatus(
        registered=registered,
        running=running,
        instance_name=instance_val,
        raw_output=output,
    )
