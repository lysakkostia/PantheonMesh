"""Safe Markdown-to-Telegram HTML conversion and plain-text fallback delivery (REQ-FR-19)."""

from __future__ import annotations

import html
import logging
import re

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup, Message

from pantheonmesh.context_hooks import sanitize_agent_output

TELEGRAM_MAX_HTML_CHARS = 4096
TELEGRAM_MAX_PLAIN_CHARS = 4000

_logger = logging.getLogger(__name__)

_FENCED_CODE_RE = re.compile(r"```([^\n`]*)\n(.*?)```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"(?<!`)`(?!`)([^`\n]+?)(?<!`)`(?!`)")
_HTTP_LINK_RE = re.compile(r"\[([^\[\]\n]+)\]\((https?://[^\s)]+)\)")
_LANG_TAG_RE = re.compile(r"^[A-Za-z0-9_+#.-]+$")

_HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")
_HR_RE = re.compile(r"^(?:---+|\*\*\*+|___+)\s*$")
_BULLET_RE = re.compile(r"^([ \t]*)[-*+]\s+(.*)$")
_QUOTE_RE = re.compile(r"^&gt;\s?(.*)$")

_BOLD_ITALIC_RE = re.compile(r"\*\*\*([^\s*][^*\n]*?[^\s*]|\S)\*\*\*")
_BOLD_STAR_RE = re.compile(r"\*\*([^\s*][^*\n]*?[^\s*]|\S)\*\*")
_BOLD_UNDER_RE = re.compile(r"(?<!\w)__([^\s_][^_\n]*?[^\s_]|\S)__(?!\w)")
_STRIKE_RE = re.compile(r"~~([^\s~][^~\n]*?[^\s~]|\S)~~")
_ITALIC_STAR_RE = re.compile(r"(?<!\*)\*(?!\s)([^*\n]+?)(?<!\s)\*(?!\*)")
_ITALIC_UNDER_RE = re.compile(r"(?<!\w)_(?!\s)([^_\n]+?)(?<!\s)_(?!\w)")

_HEADING_BLOCK_RE = re.compile(r"\x00PMH_OPEN\x00(.*?)\x00PMH_CLOSE\x00")
_TOKEN_RE = re.compile(r"\x00PMTOK(\d+)\x00")


def markdown_to_telegram_html(text: str) -> str:
    """Convert standard LLM Markdown to safely escaped Telegram HTML (`parse_mode='HTML'`)."""
    if not text:
        return ""

    normalized = sanitize_agent_output(text.replace("\r\n", "\n"))
    tokens: list[str] = []

    def _stash(html_snippet: str) -> str:
        idx = len(tokens)
        tokens.append(html_snippet)
        return f"\x00PMTOK{idx}\x00"

    def _replace_fenced(match: re.Match[str]) -> str:
        lang_raw = match.group(1).strip()
        code_body = html.escape(match.group(2).rstrip("\n"), quote=False)
        if lang_raw and _LANG_TAG_RE.match(lang_raw):
            lang_attr = html.escape(lang_raw, quote=True)
            return _stash(f'<pre><code class="language-{lang_attr}">{code_body}</code></pre>')
        return _stash(f"<pre><code>{code_body}</code></pre>")

    def _replace_inline_code(match: re.Match[str]) -> str:
        code_body = html.escape(match.group(1), quote=False)
        return _stash(f"<code>{code_body}</code>")

    def _replace_http_link(match: re.Match[str]) -> str:
        label = html.escape(match.group(1), quote=False)
        href = html.escape(match.group(2), quote=True)
        return _stash(f'<a href="{href}">{label}</a>')

    protected = _FENCED_CODE_RE.sub(_replace_fenced, normalized)
    protected = _INLINE_CODE_RE.sub(_replace_inline_code, protected)
    protected = _HTTP_LINK_RE.sub(_replace_http_link, protected)

    escaped = html.escape(protected, quote=False)

    rendered_lines: list[str] = []
    quote_buffer: list[str] = []

    def _flush_quote() -> None:
        if quote_buffer:
            rendered_lines.append("<blockquote>" + "\n".join(quote_buffer) + "</blockquote>")
            quote_buffer.clear()

    for line in escaped.split("\n"):
        quote_match = _QUOTE_RE.match(line)
        if quote_match:
            quote_buffer.append(quote_match.group(1))
            continue
        _flush_quote()

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            title = heading_match.group(1).strip()
            rendered_lines.append(f"\x00PMH_OPEN\x00{title}\x00PMH_CLOSE\x00")
            continue

        if _HR_RE.match(line):
            rendered_lines.append("———")
            continue

        bullet_match = _BULLET_RE.match(line)
        if bullet_match:
            indent, item = bullet_match.group(1), bullet_match.group(2)
            rendered_lines.append(f"{indent}• {item}")
            continue

        rendered_lines.append(line)

    _flush_quote()
    result = "\n".join(rendered_lines)

    result = _BOLD_ITALIC_RE.sub(r"<b><i>\1</i></b>", result)
    result = _BOLD_STAR_RE.sub(r"<b>\1</b>", result)
    result = _BOLD_UNDER_RE.sub(r"<b>\1</b>", result)
    result = _STRIKE_RE.sub(r"<s>\1</s>", result)
    result = _ITALIC_STAR_RE.sub(r"<i>\1</i>", result)
    result = _ITALIC_UNDER_RE.sub(r"<i>\1</i>", result)

    def _finalize_heading(match: re.Match[str]) -> str:
        inner = match.group(1).replace("<b>", "").replace("</b>", "")
        return f"<b>{inner}</b>"

    result = _HEADING_BLOCK_RE.sub(_finalize_heading, result)
    return _TOKEN_RE.sub(lambda m: tokens[int(m.group(1))], result)


async def safe_edit_text(
    msg: Message,
    *,
    html_text: str,
    plain_text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    """Edit a Telegram message as HTML with automatic plain-text fallback on `TelegramBadRequest`."""
    if len(html_text) <= TELEGRAM_MAX_HTML_CHARS:
        try:
            await msg.edit_text(html_text, parse_mode="HTML", reply_markup=reply_markup)
            return
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return
            _logger.warning("HTML edit_text failed (%s); falling back to plain text", exc)

    await msg.edit_text(plain_text[:TELEGRAM_MAX_PLAIN_CHARS], parse_mode=None, reply_markup=reply_markup)


async def safe_answer_text(
    msg: Message,
    *,
    html_text: str,
    plain_text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    **kwargs: object,
) -> Message:
    """Send a Telegram reply as HTML with automatic plain-text fallback on `TelegramBadRequest`."""
    if len(html_text) <= TELEGRAM_MAX_HTML_CHARS:
        try:
            return await msg.answer(html_text, parse_mode="HTML", reply_markup=reply_markup, **kwargs)
        except TelegramBadRequest as exc:
            _logger.warning("HTML answer failed (%s); falling back to plain text", exc)

    return await msg.answer(
        plain_text[:TELEGRAM_MAX_PLAIN_CHARS],
        parse_mode=None,
        reply_markup=reply_markup,
        **kwargs,
    )
