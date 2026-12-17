"""Telegram message and callback handlers for PantheonMesh."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)

from pantheonmesh.agy_runner import get_topic_lock, list_models, run_prompt
from pantheonmesh.config import Settings
from pantheonmesh.file_bridge import (
    MAX_DIRECTIVES_PER_REPLY,
    build_file_bridge_hint,
    extract_file_directives,
    find_matching_files,
    is_telegram_photo,
    validate_outbound_file,
)
from pantheonmesh.remote_control import build_web_button_markup, get_remote_control_status
from pantheonmesh.storage import get_topic, normalize_thread_id, update_topic

VALID_MODES = frozenset({"plan", "accept-edits", "auto", "default"})

HELP_TEXT = (
    "PantheonMesh — Telegram-інтерфейс для Antigravity CLI (agy)\n\n"
    "Команди:\n"
    "/id — показати user_id, chat_id і thread_id поточної теми\n"
    "/status — стан поточної теми (папка, модель, режим, сесія)\n"
    "/model [id] — вибрати модель для цієї теми\n"
    "/mode <plan|accept-edits|auto|default> — режим виконання agy\n"
    "/project <шлях> — прив'язати тему до папки проєкту\n"
    "/send <шлях|назва> — надіслати файл або фото з дозволених папок\n"
    "/web — статус Remote Control і посилання на сесію у браузері\n"
    "/new — скинути conversation_id і почати нову розмову\n"
    "/help — показати цю довідку\n\n"
    "Будь-яке звичайне текстове повідомлення у темі запускає agy у прив'язаній папці."
)


_VENDOR_PREFIX_RE = re.compile(r"^(?:Gemini(?:\s+\d+(?:\.\d+)?)?|Claude)\s+", re.IGNORECASE)
_ORCHESTRATOR_RE = re.compile(r"\bOrchestrator\s*\(", re.IGNORECASE)
_MEDIUM_RE = re.compile(r"\(Medium\)", re.IGNORECASE)


def format_model_button_label(display_name: str, is_selected: bool = False) -> str:
    """Compact model display name for 2-column mobile Telegram inline keyboards."""
    label = _VENDOR_PREFIX_RE.sub("", display_name.strip())
    label = _ORCHESTRATOR_RE.sub("Orch (", label)
    label = _MEDIUM_RE.sub("(Med)", label)
    return f"✓ {label}" if is_selected else label


def _extract_topic_title(message: Message) -> str | None:
    reply = message.reply_to_message
    if reply is not None and reply.forum_topic_created is not None:
        return reply.forum_topic_created.name
    return None


def _is_within_allowed_roots(target: Path, roots: tuple[Path, ...]) -> bool:
    for root in roots:
        if target.is_relative_to(root):
            return True
    return False


async def _reply(message: Message, text: str, **kwargs: object) -> Message:
    return await message.answer(text, **kwargs)


def _topic_allowed_file_roots(topic_path: str, settings: Settings) -> tuple[Path, ...]:
    roots: list[Path] = [Path(topic_path).resolve()]
    for root in settings.ALLOWED_FILE_ROOTS:
        resolved = root.resolve()
        if resolved not in roots:
            roots.append(resolved)
    return tuple(roots)


async def _deliver_validated_file(message: Message, file_path: Path, prefer_photo: bool = True) -> None:
    payload = FSInputFile(file_path)
    if prefer_photo and is_telegram_photo(file_path):
        await message.answer_photo(payload)
    else:
        await message.answer_document(payload)


def create_router(settings: Settings) -> Router:
    """Build and configure the aiogram Router with access to Settings."""
    router = Router(name="pantheonmesh")

    @router.message(Command("id"))
    async def cmd_id(message: Message) -> None:
        user_id = message.from_user.id if message.from_user else None
        chat_id = message.chat.id
        raw_thread = message.message_thread_id
        norm_thread = normalize_thread_id(raw_thread)
        topic_title = _extract_topic_title(message)

        lines = [
            f"user_id: {user_id}",
            f"chat_id: {chat_id}",
            f"thread_id: {norm_thread}" + (" (General / без теми)" if raw_thread is None else ""),
        ]
        if topic_title:
            lines.append(f"topic_title: {topic_title}")
        await _reply(message, "\n".join(lines))

    @router.message(Command("start", "help"))
    async def cmd_help(message: Message) -> None:
        await _reply(message, HELP_TEXT)

    @router.message(Command("status"))
    async def cmd_status(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
        lock = get_topic_lock(chat_id, topic.thread_id)
        busy_label = "виконується задача" if lock.locked() else "вільна"
        conv_label = topic.conversation_id or "нова"
        mode_label = topic.mode or "default"

        text = (
            f"Тема: {topic.title or topic.thread_id}\n"
            f"Папка: {topic.project_path}\n"
            f"Модель: {topic.model}\n"
            f"Режим: {mode_label}\n"
            f"Сесія: {conv_label}\n"
            f"Стан: {busy_label}"
        )
        markup = (
            build_web_button_markup(topic.conversation_id, settings.REMOTE_CONTROL_INSTANCE_ID)
            if topic.conversation_id
            else None
        )
        await _reply(message, text, reply_markup=markup)

    @router.message(Command("model"))
    async def cmd_model(message: Message) -> None:
        try:
            models = await list_models(settings)
        except Exception as exc:
            await _reply(message, f"❌ Не вдалося отримати список моделей: {exc}")
            return

        parts = (message.text or "").split(maxsplit=1)
        if len(parts) > 1 and parts[1].strip():
            requested = parts[1].strip()
            match = next(((mid, name) for mid, name in models if mid == requested), None)
            if match is None:
                available = ", ".join(mid for mid, _ in models)
                await _reply(message, f"❌ Невідома модель: {requested}\nДоступні: {available}")
                return
            await update_topic(settings, message.chat.id, message.message_thread_id, model=match[0])
            await _reply(message, f"✅ Модель: {match[1]} ({match[0]})")
            return

        topic = await get_topic(settings, message.chat.id, message.message_thread_id, title=_extract_topic_title(message))
        rows: list[list[InlineKeyboardButton]] = []
        current_row: list[InlineKeyboardButton] = []
        for model_id, display_name in models:
            current_row.append(
                InlineKeyboardButton(
                    text=format_model_button_label(display_name, is_selected=(model_id == topic.model)),
                    callback_data=f"m:{model_id}",
                )
            )
            if len(current_row) == 2:
                rows.append(current_row)
                current_row = []
        if current_row:
            rows.append(current_row)

        keyboard = InlineKeyboardMarkup(inline_keyboard=rows)
        await _reply(message, f"Поточна модель: {topic.model}\nОбери модель для цієї теми:", reply_markup=keyboard)

    @router.callback_query(F.data.startswith("m:"))
    async def cb_model(callback: CallbackQuery) -> None:
        if callback.message is None or callback.data is None:
            await callback.answer()
            return
        model_id = callback.data[2:]
        try:
            models = await list_models(settings)
        except Exception as exc:
            await callback.answer(f"Помилка: {exc}", show_alert=True)
            return

        match = next(((mid, name) for mid, name in models if mid == model_id), None)
        if match is None:
            await callback.answer("Модель не знайдена", show_alert=True)
            return

        chat_id = callback.message.chat.id
        thread_id = callback.message.message_thread_id
        await update_topic(settings, chat_id, thread_id, model=match[0])
        await callback.message.edit_text(f"✅ Модель: {match[1]} ({match[0]})")
        await callback.answer("Модель оновлено")

    @router.message(Command("mode"))
    async def cmd_mode(message: Message) -> None:
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await _reply(message, "Використання: /mode <plan|accept-edits|auto|default>")
            return
        requested = parts[1].strip().lower()
        if requested not in VALID_MODES:
            await _reply(message, "Неприпустимий режим. Доступні: plan, accept-edits, auto, default")
            return
        stored_mode = "" if requested == "default" else requested
        await update_topic(settings, message.chat.id, message.message_thread_id, mode=stored_mode)
        await _reply(message, f"✅ Режим для теми: {requested}")

    @router.message(Command("project"))
    async def cmd_project(message: Message) -> None:
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            roots_text = "\n".join(f"- {r}" for r in settings.ALLOWED_ROOTS)
            await _reply(message, f"Використання: /project <абсолютний_шлях>\nДозволені корені:\n{roots_text}")
            return

        raw_path = parts[1].strip().strip('"').strip("'")
        try:
            candidate = Path(raw_path).expanduser().resolve()
        except OSError as exc:
            await _reply(message, f"❌ Некоректний шлях: {exc}")
            return

        if not _is_within_allowed_roots(candidate, settings.ALLOWED_ROOTS):
            roots_text = ", ".join(str(r) for r in settings.ALLOWED_ROOTS)
            await _reply(message, f"❌ Шлях має бути всередині дозволених директорій: {roots_text}")
            return

        if not candidate.exists() or not candidate.is_dir():
            await _reply(message, f"❌ Папка не існує або не є директорією: {candidate}")
            return

        await update_topic(
            settings,
            message.chat.id,
            message.message_thread_id,
            project_path=str(candidate),
            conversation_id="",
        )
        await _reply(message, f"✅ Папку теми змінено на: {candidate}\nРозмову скинуто (нова сесія).")

    @router.message(Command("send"))
    async def cmd_send(message: Message) -> None:
        parts = (message.text or "").split(maxsplit=1)
        topic = await get_topic(settings, message.chat.id, message.message_thread_id, title=_extract_topic_title(message))
        allowed_roots = _topic_allowed_file_roots(topic.project_path, settings)

        if len(parts) < 2 or not parts[1].strip():
            roots_text = "\n".join(f"- {r}" for r in allowed_roots)
            await _reply(message, f"Використання: /send <шлях_або_назва_файлу>\nДозволені папки:\n{roots_text}")
            return

        query = parts[1].strip().strip('"').strip("'")
        looks_like_path = "\\" in query or "/" in query or (len(query) >= 2 and query[1] == ":")
        rel_candidate = Path(topic.project_path) / query
        if looks_like_path or rel_candidate.exists():
            raw_target = Path(query) if Path(query).is_absolute() or looks_like_path else rel_candidate
            validated, err = validate_outbound_file(raw_target, allowed_roots)
            if validated is None:
                await _reply(message, f"❌ {err}")
                return
            await _deliver_validated_file(message, validated, prefer_photo=True)
            return

        matches = await asyncio.to_thread(find_matching_files, query, allowed_roots)
        if not matches:
            await _reply(message, f"❌ Файл за запитом «{query}» не знайдено у дозволених папках.")
            return
        if len(matches) > 1:
            listing = "\n".join(f"- {m}" for m in matches)
            await _reply(message, f"Знайдено кілька файлів. Уточніть командою /send <шлях>:\n{listing}")
            return

        validated, err = validate_outbound_file(matches[0], allowed_roots)
        if validated is None:
            await _reply(message, f"❌ {err}")
            return
        await _deliver_validated_file(message, validated, prefer_photo=True)

    @router.message(Command("web"))
    async def cmd_web(message: Message) -> None:
        topic = await get_topic(settings, message.chat.id, message.message_thread_id, title=_extract_topic_title(message))
        rc = await get_remote_control_status(settings)
        daemon_state = "активний" if rc.running else ("зареєстрований (не активний)" if rc.registered else "не запущений")
        instance_label = rc.instance_name or settings.REMOTE_CONTROL_NAME or "не призначено"
        conv_label = topic.conversation_id or "нова (ще не створено)"

        lines = [
            f"Remote Control демон: {daemon_state}",
            f"Інстанс CLI: {instance_label}",
            f"Сесія теми (conversation_id): {conv_label}",
        ]
        if not rc.running:
            suggested_name = settings.REMOTE_CONTROL_NAME or "win-cli"
            lines.append(f'Для доступу з браузера запусти на ПК:\nagy remote-control start --name "{suggested_name}" --session')
        lines.append("Працюй по черзі (Telegram → Web → Telegram), щоб не писати в одну сесію одночасно.")
        markup = build_web_button_markup(topic.conversation_id, settings.REMOTE_CONTROL_INSTANCE_ID)
        await _reply(
            message,
            "\n".join(lines),
            reply_markup=markup,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )

    @router.message(Command("new"))
    async def cmd_new(message: Message) -> None:
        await update_topic(settings, message.chat.id, message.message_thread_id, conversation_id="")
        await _reply(message, "✅ Сесію розмови скинуто. Наступне повідомлення почне новий чат.")

    @router.message(F.text & ~F.text.startswith("/"))
    async def handle_prompt(message: Message) -> None:
        prompt = (message.text or "").strip()
        if not prompt:
            return

        chat_id = message.chat.id
        thread_id = message.message_thread_id
        norm_thread = normalize_thread_id(thread_id)
        lock = get_topic_lock(chat_id, norm_thread)

        if lock.locked():
            await _reply(message, "⏳ У цій темі вже виконується задача")
            return

        async with lock:
            topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
            allowed_roots = _topic_allowed_file_roots(topic.project_path, settings)
            status_msg = await _reply(message, f"⏳ Працюю… ({topic.model})")

            effective_prompt = prompt + build_file_bridge_hint(allowed_roots)
            result = await run_prompt(
                settings=settings,
                prompt=effective_prompt,
                cwd=topic.project_path,
                model=topic.model,
                mode=topic.mode,
                conversation_id=topic.conversation_id or None,
                add_dirs=settings.ALLOWED_FILE_ROOTS,
            )

            if result.conversation_id and result.conversation_id != topic.conversation_id:
                await update_topic(settings, chat_id, thread_id, conversation_id=result.conversation_id)

            if not result.ok:
                err_text = f"❌ {result.raw_error}"
                await status_msg.edit_text(err_text[:4000])
                return

            cleaned_text, directives = extract_file_directives(result.text)
            attachment_errors: list[str] = []
            for kind, raw_target in directives[:MAX_DIRECTIVES_PER_REPLY]:
                validated, err = validate_outbound_file(raw_target, allowed_roots)
                if validated is None:
                    if err:
                        attachment_errors.append(err)
                    continue
                await _deliver_validated_file(message, validated, prefer_photo=(kind == "photo"))

            dur_part = f"{result.duration:.1f}s" if result.duration is not None else "?s"
            tok_part = f"{result.tokens} tok" if result.tokens is not None else "? tok"
            footer = f"— {topic.model} · {dur_part} · {tok_part}"
            body = cleaned_text or ("📎 Файл надіслано." if directives and not attachment_errors else "(порожня відповідь)")
            if attachment_errors:
                warnings_block = "\n".join(f"⚠️ {w}" for w in attachment_errors)
                body = f"{body}\n\n{warnings_block}"
            full_text = f"{body}\n\n{footer}"

            active_conv_id = result.conversation_id or topic.conversation_id
            web_markup = (
                build_web_button_markup(active_conv_id, settings.REMOTE_CONTROL_INSTANCE_ID)
                if active_conv_id
                else None
            )

            if len(full_text) <= 3500:
                await status_msg.edit_text(full_text, reply_markup=web_markup)
                return

            preview = body[:500].rstrip()
            summary = f"{preview}…\n\n📎 Повна відповідь у файлі answer.md\n\n{footer}"
            await status_msg.edit_text(summary[:4000], reply_markup=web_markup)

            doc = BufferedInputFile(body.encode("utf-8"), filename="answer.md")
            await message.answer_document(doc)

    return router
