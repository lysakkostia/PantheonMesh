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
from pantheonmesh.plan_flow import (
    PLAN_STATUS_APPROVAL,
    PLAN_STATUS_REVISION,
    HookContext,
    PlanHookRegistry,
    build_default_hook_registry,
    build_execution_prompt,
    build_plan_approval_markup,
    build_plan_prompt,
    build_revision_prompt,
    generate_plan_id,
    resolve_execute_mode,
)
from pantheonmesh.remote_control import build_web_button_markup, get_remote_control_status
from pantheonmesh.storage import (
    TopicState,
    clear_pending_plan,
    get_pending_plan,
    get_topic,
    normalize_thread_id,
    save_pending_plan,
    update_topic,
)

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
    "/plan <задача> — сформувати план із кнопками підтвердження\n"
    "/cancel — скасувати активний план у темі\n"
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


def create_router(settings: Settings, hook_registry: PlanHookRegistry | None = None) -> Router:
    """Build and configure the aiogram Router with access to Settings and plan hooks."""
    router = Router(name="pantheonmesh")
    hooks = hook_registry or build_default_hook_registry(settings)

    async def _deliver_agent_response(
        *,
        message: Message,
        status_msg: Message,
        result: object,
        model: str,
        allowed_roots: tuple[Path, ...],
        fallback_conv_id: str = "",
        header_prefix: str = "",
        extra_notes: list[str] | None = None,
        reply_markup_override: InlineKeyboardMarkup | None = None,
    ) -> None:
        cleaned_text, directives = extract_file_directives(result.text)  # type: ignore[attr-defined]
        attachment_errors: list[str] = []
        for kind, raw_target in directives[:MAX_DIRECTIVES_PER_REPLY]:
            validated, err = validate_outbound_file(raw_target, allowed_roots)
            if validated is None:
                if err:
                    attachment_errors.append(err)
                continue
            await _deliver_validated_file(message, validated, prefer_photo=(kind == "photo"))

        dur_part = f"{result.duration:.1f}s" if result.duration is not None else "?s"  # type: ignore[attr-defined]
        tok_part = f"{result.tokens} tok" if result.tokens is not None else "? tok"  # type: ignore[attr-defined]
        footer = f"— {model} · {dur_part} · {tok_part}"
        body = cleaned_text or ("📎 Файл надіслано." if directives and not attachment_errors else "(порожня відповідь)")
        if header_prefix:
            body = f"{header_prefix}{body}"
        if extra_notes:
            body = f"{body}\n\n" + "\n".join(extra_notes)
        if attachment_errors:
            warnings_block = "\n".join(f"⚠️ {w}" for w in attachment_errors)
            body = f"{body}\n\n{warnings_block}"
        full_text = f"{body}\n\n{footer}"

        active_conv_id = result.conversation_id or fallback_conv_id  # type: ignore[attr-defined]
        markup = (
            reply_markup_override
            if reply_markup_override is not None
            else (
                build_web_button_markup(active_conv_id, settings.REMOTE_CONTROL_INSTANCE_ID)
                if active_conv_id
                else None
            )
        )

        if len(full_text) <= 3500:
            await status_msg.edit_text(full_text, reply_markup=markup)
            return

        preview = body[:500].rstrip()
        summary = f"{preview}…\n\n📎 Повна відповідь у файлі answer.md\n\n{footer}"
        await status_msg.edit_text(summary[:4000], reply_markup=markup)

        doc = BufferedInputFile(body.encode("utf-8"), filename="answer.md")
        await message.answer_document(doc)

    async def _run_plan_phase(
        *,
        message: Message,
        chat_id: int,
        thread_id: int | None,
        norm_thread: int,
        topic: TopicState,
        original_prompt: str,
        revision_feedback: str | None = None,
        execute_mode_override: str | None = None,
    ) -> None:
        hook_ctx = HookContext(
            chat_id=chat_id,
            thread_id=norm_thread,
            project_path=topic.project_path,
            model=topic.model,
            mode="plan",
            prompt=revision_feedback or original_prompt,
            phase="plan",
            conversation_id=topic.conversation_id,
        )
        decision = await hooks.run_before_plan(hook_ctx)
        if not decision.allow:
            await _reply(message, f"⛔ Планування заблоковано: {decision.reason}")
            return

        if revision_feedback is not None:
            plan_prompt = build_revision_prompt(original_prompt, revision_feedback, decision.extra_prompt)
            status_label = "⏳ Оновлюю план…"
        else:
            plan_prompt = build_plan_prompt(original_prompt, decision.extra_prompt)
            status_label = "⏳ Складаю план…"

        status_msg = await _reply(message, f"{status_label} ({topic.model})")
        allowed_roots = _topic_allowed_file_roots(topic.project_path, settings)
        effective_prompt = plan_prompt + build_file_bridge_hint(allowed_roots)
        result = await run_prompt(
            settings=settings,
            prompt=effective_prompt,
            cwd=topic.project_path,
            model=topic.model,
            mode="plan",
            conversation_id=topic.conversation_id or None,
            add_dirs=settings.ALLOWED_FILE_ROOTS,
            settings_override=settings.AGY_SETTINGS,
        )

        if result.conversation_id and result.conversation_id != topic.conversation_id:
            await update_topic(settings, chat_id, thread_id, conversation_id=result.conversation_id)

        if not result.ok:
            await status_msg.edit_text(f"❌ {result.raw_error}"[:4000])
            return

        plan_id = generate_plan_id()
        exec_mode = execute_mode_override or resolve_execute_mode(topic.mode, settings)
        active_conv_id = result.conversation_id or topic.conversation_id
        cleaned_plan, _ = extract_file_directives(result.text)
        await save_pending_plan(
            settings,
            chat_id,
            thread_id,
            plan_id=plan_id,
            status=PLAN_STATUS_APPROVAL,
            original_prompt=original_prompt,
            plan_text=cleaned_plan or result.text,
            conversation_id=active_conv_id,
            execute_mode=exec_mode,
        )
        approval_markup = build_plan_approval_markup(
            plan_id,
            active_conv_id,
            settings.REMOTE_CONTROL_INSTANCE_ID,
        )
        await _deliver_agent_response(
            message=message,
            status_msg=status_msg,
            result=result,
            model=topic.model,
            allowed_roots=allowed_roots,
            fallback_conv_id=topic.conversation_id,
            header_prefix="📋 План дій:\n\n",
            reply_markup_override=approval_markup,
        )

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
        pending = await get_pending_plan(settings, chat_id, thread_id)

        lines = [
            f"Тема: {topic.title or topic.thread_id}",
            f"Папка: {topic.project_path}",
            f"Модель: {topic.model}",
            f"Режим: {mode_label}",
            f"Сесія: {conv_label}",
            f"Стан: {busy_label}",
        ]
        if pending is not None:
            plan_state = "очікує підтвердження" if pending.status == PLAN_STATUS_APPROVAL else "очікує правок"
            lines.append(f"План: {plan_state} ({pending.plan_id})")
        text = "\n".join(lines)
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

        await clear_pending_plan(settings, message.chat.id, message.message_thread_id)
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

    @router.message(Command("plan"))
    async def cmd_plan(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        norm_thread = normalize_thread_id(thread_id)
        parts = (message.text or "").split(maxsplit=1)

        if len(parts) < 2 or not parts[1].strip():
            pending = await get_pending_plan(settings, chat_id, thread_id)
            if pending is None:
                await _reply(
                    message,
                    "Використання: /plan <опис задачі>\n"
                    "Сформує план без змін у файлах і покаже кнопки [✅ Виконати], [✏️ Правки], [❌ Скасувати].",
                )
                return
            state_label = "очікує підтвердження" if pending.status == PLAN_STATUS_APPROVAL else "очікує правок"
            preview = pending.plan_text[:600].rstrip()
            if len(pending.plan_text) > 600:
                preview += "…"
            markup = (
                build_plan_approval_markup(
                    pending.plan_id,
                    pending.conversation_id,
                    settings.REMOTE_CONTROL_INSTANCE_ID,
                )
                if pending.status == PLAN_STATUS_APPROVAL
                else None
            )
            await _reply(
                message,
                f"📋 Активний план ({pending.plan_id}) — {state_label}:\n\n{preview}",
                reply_markup=markup,
            )
            return

        prompt = parts[1].strip()
        lock = get_topic_lock(chat_id, norm_thread)
        if lock.locked():
            await _reply(message, "⏳ У цій темі вже виконується задача")
            return

        async with lock:
            topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
            await _run_plan_phase(
                message=message,
                chat_id=chat_id,
                thread_id=thread_id,
                norm_thread=norm_thread,
                topic=topic,
                original_prompt=prompt,
            )

    @router.message(Command("cancel"))
    async def cmd_cancel(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        norm_thread = normalize_thread_id(thread_id)
        lock = get_topic_lock(chat_id, norm_thread)
        if lock.locked():
            await _reply(message, "⏳ У цій темі вже виконується задача")
            return

        async with lock:
            pending = await get_pending_plan(settings, chat_id, thread_id)
            if pending is None:
                await _reply(message, "Немає активного плану для скасування.")
                return
            topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
            await clear_pending_plan(settings, chat_id, thread_id)
            await hooks.run_on_cancel(
                HookContext(
                    chat_id=chat_id,
                    thread_id=norm_thread,
                    project_path=topic.project_path,
                    model=topic.model,
                    mode=topic.mode,
                    prompt=pending.original_prompt,
                    phase="cancel",
                    plan_id=pending.plan_id,
                    conversation_id=pending.conversation_id,
                )
            )
            await _reply(message, "❌ План скасовано.")

    @router.callback_query(F.data.startswith("p:"))
    async def cb_plan_action(callback: CallbackQuery) -> None:
        cb_msg = callback.message
        if cb_msg is None or callback.data is None:
            await callback.answer()
            return

        parts = callback.data.split(":", 2)
        if len(parts) != 3 or parts[0] != "p" or not parts[2]:
            await callback.answer("Некоректна дія плану.", show_alert=True)
            return

        action, plan_id = parts[1], parts[2]
        if action not in {"exec", "rev", "cancel"}:
            await callback.answer("Невідома дія плану.", show_alert=True)
            return

        chat_id = cb_msg.chat.id
        thread_id = cb_msg.message_thread_id
        norm_thread = normalize_thread_id(thread_id)
        lock = get_topic_lock(chat_id, norm_thread)
        if lock.locked():
            await callback.answer("⏳ У цій темі вже виконується задача", show_alert=True)
            return

        async with lock:
            pending = await get_pending_plan(settings, chat_id, thread_id)
            if pending is None or pending.plan_id != plan_id:
                try:
                    await cb_msg.edit_reply_markup(reply_markup=None)
                except Exception:
                    pass
                await callback.answer("Цей план уже неактивний або виконаний.", show_alert=True)
                return

            topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(cb_msg))

            if action == "cancel":
                await clear_pending_plan(settings, chat_id, thread_id)
                await hooks.run_on_cancel(
                    HookContext(
                        chat_id=chat_id,
                        thread_id=norm_thread,
                        project_path=topic.project_path,
                        model=topic.model,
                        mode=topic.mode,
                        prompt=pending.original_prompt,
                        phase="cancel",
                        plan_id=pending.plan_id,
                        conversation_id=pending.conversation_id,
                    )
                )
                try:
                    await cb_msg.edit_reply_markup(reply_markup=None)
                except Exception:
                    pass
                await _reply(cb_msg, "❌ План скасовано.")
                await callback.answer("План скасовано")
                return

            if action == "rev":
                await save_pending_plan(
                    settings,
                    chat_id,
                    thread_id,
                    plan_id=pending.plan_id,
                    status=PLAN_STATUS_REVISION,
                    original_prompt=pending.original_prompt,
                    plan_text=pending.plan_text,
                    conversation_id=pending.conversation_id,
                    execute_mode=pending.execute_mode,
                )
                try:
                    await cb_msg.edit_reply_markup(reply_markup=None)
                except Exception:
                    pass
                await _reply(cb_msg, "✏️ Напишіть правки до плану наступним повідомленням у цій темі.")
                await callback.answer("Очікую правки")
                return

            exec_ctx = HookContext(
                chat_id=chat_id,
                thread_id=norm_thread,
                project_path=topic.project_path,
                model=topic.model,
                mode=pending.execute_mode,
                prompt=pending.original_prompt,
                phase="execute",
                plan_id=pending.plan_id,
                conversation_id=pending.conversation_id or topic.conversation_id,
            )
            decision = await hooks.run_before_execute(exec_ctx)
            if not decision.allow:
                await _reply(cb_msg, f"⛔ Виконання заблоковано: {decision.reason}")
                await callback.answer("Виконання заблоковано", show_alert=True)
                return

            await clear_pending_plan(settings, chat_id, thread_id)
            try:
                await cb_msg.edit_reply_markup(reply_markup=None)
            except Exception:
                pass
            await callback.answer("Запускаю виконання…")

            status_msg = await _reply(
                cb_msg,
                f"⏳ Виконую затверджений план… ({topic.model}, режим: {pending.execute_mode})",
            )
            allowed_roots = _topic_allowed_file_roots(topic.project_path, settings)
            exec_prompt = build_execution_prompt(pending.original_prompt, decision.extra_prompt) + build_file_bridge_hint(allowed_roots)
            conv_to_resume = pending.conversation_id or topic.conversation_id or None
            result = await run_prompt(
                settings=settings,
                prompt=exec_prompt,
                cwd=topic.project_path,
                model=topic.model,
                mode=pending.execute_mode,
                conversation_id=conv_to_resume,
                add_dirs=settings.ALLOWED_FILE_ROOTS,
                settings_override=settings.AGY_SETTINGS,
            )

            if result.conversation_id and result.conversation_id != topic.conversation_id:
                await update_topic(settings, chat_id, thread_id, conversation_id=result.conversation_id)

            if not result.ok:
                await status_msg.edit_text(f"❌ {result.raw_error}"[:4000])
                return

            after_notes = await hooks.run_after_execute(exec_ctx, result)
            await _deliver_agent_response(
                message=cb_msg,
                status_msg=status_msg,
                result=result,
                model=topic.model,
                allowed_roots=allowed_roots,
                fallback_conv_id=conv_to_resume or "",
                extra_notes=after_notes,
            )

    @router.message(Command("new"))
    async def cmd_new(message: Message) -> None:
        await clear_pending_plan(settings, message.chat.id, message.message_thread_id)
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
            pending = await get_pending_plan(settings, chat_id, thread_id)
            if pending is not None and pending.status == PLAN_STATUS_REVISION:
                await _run_plan_phase(
                    message=message,
                    chat_id=chat_id,
                    thread_id=thread_id,
                    norm_thread=norm_thread,
                    topic=topic,
                    original_prompt=pending.original_prompt,
                    revision_feedback=prompt,
                    execute_mode_override=pending.execute_mode,
                )
                return

            if topic.mode == "plan":
                await _run_plan_phase(
                    message=message,
                    chat_id=chat_id,
                    thread_id=thread_id,
                    norm_thread=norm_thread,
                    topic=topic,
                    original_prompt=prompt,
                )
                return

            if pending is not None:
                await clear_pending_plan(settings, chat_id, thread_id)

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
                settings_override=settings.AGY_SETTINGS,
            )

            if result.conversation_id and result.conversation_id != topic.conversation_id:
                await update_topic(settings, chat_id, thread_id, conversation_id=result.conversation_id)

            if not result.ok:
                err_text = f"❌ {result.raw_error}"
                await status_msg.edit_text(err_text[:4000])
                return

            await _deliver_agent_response(
                message=message,
                status_msg=status_msg,
                result=result,
                model=topic.model,
                allowed_roots=allowed_roots,
                fallback_conv_id=topic.conversation_id,
            )

    return router
