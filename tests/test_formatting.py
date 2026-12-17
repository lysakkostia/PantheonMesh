"""Unit tests for REQ-FR-19 Markdown-to-Telegram HTML formatting and plain-text fallback."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BufferedInputFile

from pantheonmesh.agy_runner import AgyResult
from pantheonmesh.config import Settings
from pantheonmesh.formatting import (
    TELEGRAM_MAX_HTML_CHARS,
    markdown_to_telegram_html,
    safe_answer_text,
    safe_edit_text,
)
from pantheonmesh.handlers import create_router
from pantheonmesh.storage import init_db


def _make_settings(data_dir: Path, allowed_root: Path) -> Settings:
    return Settings(
        BOT_TOKEN="",
        OWNER_USER_ID=100,
        ALLOWED_CHAT_ID=-100500,
        AGY_PATH=Path("agy.exe"),
        DEFAULT_MODEL="gemini-4-hydrogen-medium",
        DEFAULT_MODE="",
        AGY_TIMEOUT="15m",
        MAX_PARALLEL=2,
        DATA_DIR=data_dir,
        ALLOWED_ROOTS=(allowed_root.resolve(), (data_dir / "topics").resolve()),
        ALLOWED_FILE_ROOTS=((data_dir / "topics").resolve(),),
    )


def _get_message_handler(router: object, name: str):
    for handler in router.message.handlers:  # type: ignore[attr-defined]
        if handler.callback.__name__ == name:
            return handler.callback
    raise KeyError(f"Message handler {name} not found")


def _fake_message(text: str, chat_id: int = -100500, thread_id: int | None = 77) -> MagicMock:
    status_msg = MagicMock()
    status_msg.edit_text = AsyncMock()

    msg = MagicMock()
    msg.text = text
    msg.from_user = SimpleNamespace(id=100)
    msg.chat = SimpleNamespace(id=chat_id, type="supergroup")
    msg.message_thread_id = thread_id
    msg.reply_to_message = None
    msg.answer = AsyncMock(return_value=status_msg)
    msg.answer_document = AsyncMock()
    msg.answer_photo = AsyncMock()
    return msg


class TestMarkdownToTelegramHtml(unittest.TestCase):
    """Verify Markdown-to-Telegram HTML conversion, escaping, and edge-case protection."""

    def test_blocks_headings_emphasis_lists_and_quotes(self) -> None:
        md = (
            "# Title One\n"
            "## **Wrapped Heading**\n"
            "### Sub *italic* Heading\n"
            "Text with **bold**, __double__, *italic*, _under_, ***both***, and ~~old~~.\n"
            "---\n"
            "- first item\n"
            "* second *item*\n"
            "  + nested item\n"
            "> quote line 1\n"
            "> quote **line 2**"
        )
        rendered = markdown_to_telegram_html(md)
        self.assertIn("<b>Title One</b>", rendered)
        self.assertIn("<b>Wrapped Heading</b>", rendered)
        self.assertNotIn("<b><b>", rendered)
        self.assertIn("<b>Sub <i>italic</i> Heading</b>", rendered)
        self.assertIn("<b>bold</b>", rendered)
        self.assertIn("<b>double</b>", rendered)
        self.assertIn("<i>italic</i>", rendered)
        self.assertIn("<i>under</i>", rendered)
        self.assertIn("<b><i>both</i></b>", rendered)
        self.assertIn("<s>old</s>", rendered)
        self.assertIn("———", rendered)
        self.assertIn("• first item", rendered)
        self.assertIn("• second <i>item</i>", rendered)
        self.assertIn("  • nested item", rendered)
        self.assertIn("<blockquote>quote line 1\nquote <b>line 2</b></blockquote>", rendered)

    def test_code_blocks_inline_code_and_html_escaping(self) -> None:
        md = (
            "Check `a < b & c > d` and `**not_bold**`.\n\n"
            "```python\n"
            "### not heading\n"
            "if x < 10 and y > 0:\n"
            "    print('**literal**')\n"
            "```\n\n"
            "```\n"
            "<raw> & tag\n"
            "```\n\n"
            "Outside: <script>alert(1)</script>, List[str], a < b & c > d."
        )
        rendered = markdown_to_telegram_html(md)
        self.assertIn("<code>a &lt; b &amp; c &gt; d</code>", rendered)
        self.assertIn("<code>**not_bold**</code>", rendered)
        self.assertIn('<pre><code class="language-python">', rendered)
        self.assertIn("### not heading\nif x &lt; 10 and y &gt; 0:\n    print('**literal**')", rendered)
        self.assertIn("<pre><code>&lt;raw&gt; &amp; tag</code></pre>", rendered)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)
        self.assertIn("List[str], a &lt; b &amp; c &gt; d.", rendered)

    def test_snake_case_math_and_links_vs_file_uris(self) -> None:
        md = (
            "Keep my_var_name, foo__bar, `__init__`, and 2 * 3 * 4 intact.\n"
            "Visit [My Docs](https://example.com/a_b?x=1&y=2) and "
            "open [notes.md](file:///s:/repo/notes.md#L10) or file:///C:/tmp/pic.png."
        )
        rendered = markdown_to_telegram_html(md)
        self.assertIn("my_var_name, foo__bar, <code>__init__</code>, and 2 * 3 * 4", rendered)
        self.assertIn('<a href="https://example.com/a_b?x=1&amp;y=2">My Docs</a>', rendered)
        self.assertNotIn("file:///", rendered)
        self.assertIn("notes.md", rendered)
        self.assertIn("pic.png", rendered)


class TestSafeTelegramDelivery(unittest.IsolatedAsyncioTestCase):
    """Verify safe_edit_text, safe_answer_text, fallback on TelegramBadRequest, and handlers integration."""

    async def test_safe_edit_and_answer_html_and_fallbacks(self) -> None:
        msg = MagicMock()
        msg.edit_text = AsyncMock()
        msg.answer = AsyncMock(return_value=MagicMock())

        # Happy path: sends HTML
        await safe_edit_text(msg, html_text="<b>Hi</b>", plain_text="Hi")
        msg.edit_text.assert_awaited_once_with("<b>Hi</b>", parse_mode="HTML", reply_markup=None)

        # TelegramBadRequest fallback -> plain text
        bad_req = TelegramBadRequest(method=MagicMock(), message="Bad Request: can't parse entities")
        msg.edit_text = AsyncMock(side_effect=[bad_req, None])
        await safe_edit_text(msg, html_text="<b>Broken", plain_text="Plain fallback")
        self.assertEqual(msg.edit_text.await_count, 2)
        self.assertEqual(msg.edit_text.call_args_list[1].args[0], "Plain fallback")
        self.assertIsNone(msg.edit_text.call_args_list[1].kwargs["parse_mode"])

        # "message is not modified" -> returns cleanly without retrying
        not_mod = TelegramBadRequest(method=MagicMock(), message="Bad Request: message is not modified")
        msg.edit_text = AsyncMock(side_effect=not_mod)
        await safe_edit_text(msg, html_text="<b>Same</b>", plain_text="Same")
        self.assertEqual(msg.edit_text.await_count, 1)

        # Overflow (> 4096 HTML chars) -> skips HTML directly without slicing tags
        too_long_html = "<b>" + ("a" * TELEGRAM_MAX_HTML_CHARS) + "</b>"
        msg.edit_text = AsyncMock()
        await safe_edit_text(msg, html_text=too_long_html, plain_text="Plain bounded")
        msg.edit_text.assert_awaited_once_with("Plain bounded", parse_mode=None, reply_markup=None)

        # safe_answer_text happy path + fallback
        await safe_answer_text(msg, html_text="<b>Reply</b>", plain_text="Reply")
        msg.answer.assert_awaited_once_with("<b>Reply</b>", parse_mode="HTML", reply_markup=None)

        msg.answer = AsyncMock(side_effect=[bad_req, MagicMock()])
        await safe_answer_text(msg, html_text="<b>Bad", plain_text="Plain answer")
        self.assertEqual(msg.answer.await_count, 2)
        self.assertEqual(msg.answer.call_args_list[1].args[0], "Plain answer")
        self.assertIsNone(msg.answer.call_args_list[1].kwargs["parse_mode"])

    async def test_handler_renders_html_falls_back_and_guards_4096_expansion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            allowed_root = tmp_path / "projects"
            allowed_root.mkdir()
            settings = _make_settings(tmp_path / "data", allowed_root)
            await init_db(settings)
            router = create_router(settings)

            # 1) Normal Markdown reply -> parse_mode="HTML"
            md_res = AgyResult(
                ok=True,
                text="### Result\n**Done** with `my_var`:\n```python\nx = 1 < 2\n```",
                conversation_id="conv-html",
                duration=1.0,
                tokens=80,
                raw_error="",
            )
            msg_md = _fake_message("format test", thread_id=77)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=md_res)):
                await _get_message_handler(router, "handle_prompt")(msg_md)

            status_msg = msg_md.answer.return_value
            status_msg.edit_text.assert_awaited_once()
            sent_html = status_msg.edit_text.call_args.args[0]
            self.assertEqual(status_msg.edit_text.call_args.kwargs["parse_mode"], "HTML")
            self.assertIn("<b>Result</b>", sent_html)
            self.assertIn("<b>Done</b>", sent_html)
            self.assertIn("<code>my_var</code>", sent_html)
            self.assertIn('<pre><code class="language-python">x = 1 &lt; 2</code></pre>', sent_html)

            # 2) TelegramBadRequest fallback inside handler
            msg_fb = _fake_message("fallback test", thread_id=78)
            bad_req = TelegramBadRequest(method=MagicMock(), message="Bad Request: can't parse entities")
            msg_fb.answer.return_value.edit_text = AsyncMock(side_effect=[bad_req, None])
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=md_res)):
                await _get_message_handler(router, "handle_prompt")(msg_fb)

            fb_edit = msg_fb.answer.return_value.edit_text
            self.assertEqual(fb_edit.await_count, 2)
            self.assertEqual(fb_edit.call_args_list[0].kwargs["parse_mode"], "HTML")
            self.assertIsNone(fb_edit.call_args_list[1].kwargs["parse_mode"])
            self.assertIn("### Result", fb_edit.call_args_list[1].args[0])

            # 3) HTML expansion > 4096 chars when plain text <= 3500 chars -> exports answer.md
            expanding_text = "<" * 1500
            exp_res = AgyResult(
                ok=True,
                text=expanding_text,
                conversation_id="conv-exp",
                duration=1.0,
                tokens=90,
                raw_error="",
            )
            msg_exp = _fake_message("expand test", thread_id=79)
            with patch("pantheonmesh.handlers.run_prompt", new=AsyncMock(return_value=exp_res)):
                await _get_message_handler(router, "handle_prompt")(msg_exp)

            exp_edit = msg_exp.answer.return_value.edit_text
            exp_edit.assert_awaited_once()
            self.assertIn("answer.md", exp_edit.call_args.args[0])
            msg_exp.answer_document.assert_awaited_once()
            doc = msg_exp.answer_document.call_args.args[0]
            self.assertIsInstance(doc, BufferedInputFile)
            self.assertEqual(doc.filename, "answer.md")


if __name__ == "__main__":
    unittest.main()
