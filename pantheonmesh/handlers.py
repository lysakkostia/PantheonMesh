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

from pantheonmesh.agy_runner import AgyResult, get_topic_lock, list_models, run_prompt
from pantheonmesh.config import Settings
from pantheonmesh.context_hooks import (
    CALLBACK_LS_PREFIX,
    CALLBACK_NEW_SESSION,
    CALLBACK_POLICY_PREFIX,
    VALID_CONTEXT_POLICIES,
    apply_list_shortcut,
    build_context_policy_markup,
    build_first_turn_enrichment,
    build_ls_markup,
    build_response_markup,
    collect_recent_files,
    evaluate_context_policy,
    format_recent_files_index,
    format_usage_footer,
    get_git_diff_summary,
    get_git_status_summary,
    sanitize_agent_output,
)
from pantheonmesh.file_bridge import (
    MAX_DIRECTIVES_PER_REPLY,
    build_file_bridge_hint,
    extract_file_directives,
    find_matching_files,
    is_telegram_photo,
    validate_outbound_file,
)
from pantheonmesh.formatting import (
    TELEGRAM_MAX_HTML_CHARS,
    markdown_to_telegram_html,
    safe_edit_text,
)
from pantheonmesh.i18n import (
    CALLBACK_LANG_PREFIX,
    DEFAULT_LANGUAGE,
    LANGUAGE_DISPLAY_NAMES,
    VALID_LANGUAGES,
    build_language_hint,
    build_language_markup,
    resolve_topic_language,
    t,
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
from pantheonmesh.security import TopicMuteMiddleware
from pantheonmesh.storage import (
    TopicState,
    clear_pending_plan,
    get_pending_plan,
    get_topic,
    get_topic_language,
    normalize_thread_id,
    save_pending_plan,
    update_topic,
)
from pantheonmesh.topic_profiles import (
    allowed_context_roots,
    build_context_files_prompt_block,
    format_preset_names,
    parse_topic_create_args,
    provision_topic_state_sync,
    resolve_context_file_path,
    resolve_topic_preset,
    validate_context_file_entry,
)

VALID_MODES = frozenset({"plan", "accept-edits", "auto", "default"})

HELP_TEXT = t("help.text", DEFAULT_LANGUAGE)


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


def _parse_list_command_args(raw_args: str) -> tuple[str, str, str]:
    tokens = raw_args.strip().split(maxsplit=1)
    if not tokens:
        return "shopping.md", "show", ""
    first = tokens[0]
    rest = tokens[1].strip() if len(tokens) > 1 else ""
    first_lower = first.lower()
    if first_lower in {"show", "add", "done", "rm"}:
        return "shopping.md", first_lower, rest
    if first_lower.endswith(".md") or "/" in first or "\\" in first:
        if not rest:
            return first, "show", ""
        sub = rest.split(maxsplit=1)
        action = sub[0].lower()
        if action in {"show", "add", "done", "rm"}:
            return first, action, sub[1].strip() if len(sub) > 1 else ""
        return first, action, rest
    return "shopping.md", first_lower, rest


def create_router(settings: Settings, hook_registry: PlanHookRegistry | None = None) -> Router:
    """Build and configure the aiogram Router with access to Settings and plan hooks."""
    router = Router(name="pantheonmesh")
    mute_mw = TopicMuteMiddleware(settings)
    router.message.outer_middleware(mute_mw)
    router.callback_query.outer_middleware(mute_mw)
    hooks = hook_registry or build_default_hook_registry(settings)
    recent_ls_cache: dict[tuple[int, int], list[Path]] = {}
    topic_lang_cache: dict[tuple[int, int], str] = {}

    def _topic_lang(topic: TopicState) -> str:
        resolved = resolve_topic_language(topic.language, settings.BOT_LANGUAGE)
        topic_lang_cache[(topic.chat_id, topic.thread_id)] = resolved
        return resolved

    async def _resolve_lang(chat_id: int, thread_id: int | None) -> str:
        key = (chat_id, normalize_thread_id(thread_id))
        cached = topic_lang_cache.get(key)
        if cached is not None:
            return cached
        raw_lang = await get_topic_language(settings, chat_id, thread_id)
        resolved = resolve_topic_language(raw_lang, settings.BOT_LANGUAGE)
        topic_lang_cache[key] = resolved
        return resolved

    async def _deliver_agent_response(
        *,
        message: Message,
        status_msg: Message,
        result: AgyResult,
        model: str,
        allowed_roots: tuple[Path, ...],
        fallback_conv_id: str = "",
        header_prefix: str = "",
        extra_notes: list[str] | None = None,
        reply_markup_override: InlineKeyboardMarkup | None = None,
        project_path: str = "",
        context_policy: str = "auto",
        lang: str = DEFAULT_LANGUAGE,
    ) -> None:
        cleaned_text, directives = extract_file_directives(result.text)
        cleaned_text = sanitize_agent_output(cleaned_text)
        attachment_errors: list[str] = []
        for kind, raw_target in directives[:MAX_DIRECTIVES_PER_REPLY]:
            validated, err = validate_outbound_file(raw_target, allowed_roots, lang=lang)
            if validated is None:
                if err:
                    attachment_errors.append(err)
                continue
            await _deliver_validated_file(message, validated, prefer_photo=(kind == "photo"))

        footer = format_usage_footer(model, result.duration, result)
        body = cleaned_text or (
            t("prompt.file_sent", lang) if directives and not attachment_errors else t("prompt.empty_reply", lang)
        )
        if header_prefix:
            body = f"{header_prefix}{body}"
        notes = list(extra_notes or [])
        if settings.POST_RUN_GIT_STATUS and project_path:
            try:
                is_default_topic_dir = Path(project_path).resolve().is_relative_to(settings.topics_dir.resolve())
            except OSError:
                is_default_topic_dir = False
            if not is_default_topic_dir:
                git_info = await asyncio.to_thread(get_git_status_summary, project_path, lang=lang)
                if git_info.is_repo and git_info.dirty_count > 0:
                    notes.append(f"📌 {git_info.summary_line}")
        if notes:
            body = f"{body}\n\n" + "\n".join(notes)
        if attachment_errors:
            warnings_block = "\n".join(f"⚠️ {w}" for w in attachment_errors)
            body = f"{body}\n\n{warnings_block}"
        full_text = f"{body}\n\n{footer}"

        active_conv_id = result.conversation_id or fallback_conv_id
        markup = (
            reply_markup_override
            if reply_markup_override is not None
            else build_response_markup(
                active_conv_id,
                settings.REMOTE_CONTROL_INSTANCE_ID,
                include_new_session=(context_policy == "sticky"),
                lang=lang,
            )
        )

        html_full = markdown_to_telegram_html(full_text)
        if len(full_text) <= 3500 and len(html_full) <= TELEGRAM_MAX_HTML_CHARS:
            await safe_edit_text(
                status_msg,
                html_text=html_full,
                plain_text=full_text,
                reply_markup=markup,
            )
            return

        preview = body[:500].rstrip()
        summary = t("prompt.long_answer_summary", lang, preview=preview, footer=footer)
        html_summary = markdown_to_telegram_html(summary)
        await safe_edit_text(
            status_msg,
            html_text=html_summary,
            plain_text=summary,
            reply_markup=markup,
        )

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
        lang = _topic_lang(topic)
        ctx_decision = evaluate_context_policy(topic, settings, lang=lang)
        effective_conv_id = ctx_decision.conversation_id or ""
        hook_ctx = HookContext(
            chat_id=chat_id,
            thread_id=norm_thread,
            project_path=topic.project_path,
            model=topic.model,
            mode="plan",
            prompt=revision_feedback or original_prompt,
            phase="plan",
            conversation_id=effective_conv_id,
            language=lang,
        )
        decision = await hooks.run_before_plan(hook_ctx)
        if not decision.allow:
            await _reply(message, t("plan.blocked", lang, reason=decision.reason))
            return

        if revision_feedback is not None:
            plan_prompt = build_revision_prompt(original_prompt, revision_feedback, decision.extra_prompt, lang=lang)
            status_text = t("plan.status_updating", lang, model=topic.model)
        else:
            plan_prompt = build_plan_prompt(original_prompt, decision.extra_prompt, lang=lang)
            status_text = t("plan.status_creating", lang, model=topic.model)

        status_msg = await _reply(message, status_text)
        allowed_roots = _topic_allowed_file_roots(topic.project_path, settings)
        effective_prompt = plan_prompt
        if topic.context_files:
            effective_prompt += build_context_files_prompt_block(
                topic.context_files,
                topic.project_path,
                allowed_context_roots(topic.project_path, settings),
                lang=lang,
            )
        if not effective_conv_id:
            effective_prompt += (
                build_file_bridge_hint(allowed_roots, lang=lang)
                + build_first_turn_enrichment(topic.project_path, allowed_roots, lang=lang)
                + (build_language_hint(lang) if settings.PROMPT_LANGUAGE_HINT else "")
            )
        result = await run_prompt(
            settings=settings,
            prompt=effective_prompt,
            cwd=topic.project_path,
            model=topic.model,
            mode="plan",
            conversation_id=effective_conv_id or None,
            add_dirs=settings.ALLOWED_FILE_ROOTS,
            settings_override=settings.AGY_SETTINGS,
            lang=lang,
        )

        new_tokens = result.tokens if result.tokens is not None else topic.last_tokens
        if topic.context_policy == "ephemeral":
            await update_topic(settings, chat_id, thread_id, conversation_id="", last_tokens=result.tokens or 0)
        else:
            saved_conv = result.conversation_id or effective_conv_id
            if saved_conv != topic.conversation_id or new_tokens != topic.last_tokens:
                await update_topic(
                    settings,
                    chat_id,
                    thread_id,
                    conversation_id=saved_conv,
                    last_tokens=new_tokens,
                )

        if not result.ok:
            await status_msg.edit_text(f"❌ {result.raw_error}"[:4000])
            return

        plan_id = generate_plan_id()
        exec_mode = execute_mode_override or resolve_execute_mode(topic.mode, settings)
        active_conv_id = result.conversation_id or effective_conv_id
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
            lang=lang,
        )
        await _deliver_agent_response(
            message=message,
            status_msg=status_msg,
            result=result,
            model=topic.model,
            allowed_roots=allowed_roots,
            fallback_conv_id=effective_conv_id,
            header_prefix=t("plan.header", lang),
            reply_markup_override=approval_markup,
            project_path=topic.project_path,
            context_policy=topic.context_policy,
            lang=lang,
        )

    @router.message(Command("id"))
    async def cmd_id(message: Message) -> None:
        user_id = message.from_user.id if message.from_user else None
        chat_id = message.chat.id
        raw_thread = message.message_thread_id
        norm_thread = normalize_thread_id(raw_thread)
        topic_title = _extract_topic_title(message)
        lang = await _resolve_lang(chat_id, raw_thread)

        lines = [
            f"user_id: {user_id}",
            f"chat_id: {chat_id}",
            f"thread_id: {norm_thread}" + (t("id.general_suffix", lang) if raw_thread is None else ""),
        ]
        if topic_title:
            lines.append(f"topic_title: {topic_title}")
        await _reply(message, "\n".join(lines))

    @router.message(Command("start", "help"))
    async def cmd_help(message: Message) -> None:
        lang = await _resolve_lang(message.chat.id, message.message_thread_id)
        await _reply(message, t("help.text", lang))

    @router.message(Command("status"))
    async def cmd_status(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
        lang = _topic_lang(topic)
        lock = get_topic_lock(chat_id, topic.thread_id)
        busy_label = t("status.busy", lang) if lock.locked() else t("status.idle", lang)
        conv_label = topic.conversation_id or t("status.new_session", lang)
        mode_label = topic.mode or "default"
        lang_name = LANGUAGE_DISPLAY_NAMES.get(lang, lang)
        lang_label = lang_name if topic.language else t("status.lang_inherited", lang, lang_name=lang_name)
        pending = await get_pending_plan(settings, chat_id, thread_id)

        lines = [
            t("status.topic", lang, title=topic.title or topic.thread_id),
            t("status.folder", lang, project_path=topic.project_path),
            t("status.model", lang, model=topic.model),
            t("status.mode", lang, mode=mode_label),
            t("status.context", lang, policy=topic.context_policy),
            t("status.language", lang, lang_label=lang_label),
            t("status.session", lang, conv_id=conv_label),
            t("status.state", lang, state=busy_label),
        ]
        if topic.last_tokens > 0:
            lines.append(t("status.last_tokens", lang, tokens=topic.last_tokens))
        if not topic.bot_enabled:
            lines.append(t("status.bot_muted", lang))
        if topic.context_files:
            lines.append(t("status.context_files", lang, files=", ".join(topic.context_files)))
        if pending is not None:
            plan_state = (
                t("status.plan_approval", lang)
                if pending.status == PLAN_STATUS_APPROVAL
                else t("status.plan_revision", lang)
            )
            lines.append(t("status.plan", lang, plan_state=plan_state, plan_id=pending.plan_id))
        text = "\n".join(lines)
        markup = build_response_markup(
            topic.conversation_id,
            settings.REMOTE_CONTROL_INSTANCE_ID,
            include_new_session=(topic.context_policy == "sticky"),
            lang=lang,
        )
        await _reply(message, text, reply_markup=markup)

    @router.message(Command("model"))
    async def cmd_model(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        lang = await _resolve_lang(chat_id, thread_id)
        try:
            models = await list_models(settings, lang=lang)
        except Exception as exc:
            await _reply(message, t("model.list_error", lang, exc=exc))
            return

        parts = (message.text or "").split(maxsplit=1)
        if len(parts) > 1 and parts[1].strip():
            requested = parts[1].strip()
            match = next(((mid, name) for mid, name in models if mid == requested), None)
            if match is None:
                available = ", ".join(mid for mid, _ in models)
                await _reply(message, t("model.unknown", lang, requested=requested, available=available))
                return
            topic = await update_topic(settings, chat_id, thread_id, model=match[0])
            lang = _topic_lang(topic)
            await _reply(message, t("model.selected", lang, name=match[1], model_id=match[0]))
            return

        topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
        lang = _topic_lang(topic)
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
        await _reply(message, t("model.prompt_choose", lang, model=topic.model), reply_markup=keyboard)

    @router.callback_query(F.data.startswith("m:"))
    async def cb_model(callback: CallbackQuery) -> None:
        if callback.message is None or callback.data is None:
            await callback.answer()
            return
        chat_id = callback.message.chat.id
        thread_id = callback.message.message_thread_id
        lang = await _resolve_lang(chat_id, thread_id)
        model_id = callback.data[2:]
        try:
            models = await list_models(settings, lang=lang)
        except Exception as exc:
            await callback.answer(t("model.cb_error", lang, exc=exc), show_alert=True)
            return

        match = next(((mid, name) for mid, name in models if mid == model_id), None)
        if match is None:
            await callback.answer(t("model.not_found", lang), show_alert=True)
            return

        topic = await update_topic(settings, chat_id, thread_id, model=match[0])
        lang = _topic_lang(topic)
        await callback.message.edit_text(t("model.selected", lang, name=match[1], model_id=match[0]))
        await callback.answer(t("model.updated_cb", lang))

    @router.message(Command("mode"))
    async def cmd_mode(message: Message) -> None:
        lang = await _resolve_lang(message.chat.id, message.message_thread_id)
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await _reply(message, t("mode.usage", lang))
            return
        requested = parts[1].strip().lower()
        if requested not in VALID_MODES:
            await _reply(message, t("mode.invalid", lang))
            return
        stored_mode = "" if requested == "default" else requested
        topic = await update_topic(settings, message.chat.id, message.message_thread_id, mode=stored_mode)
        lang = _topic_lang(topic)
        await _reply(message, t("mode.updated", lang, mode=requested))

    @router.message(Command("project"))
    async def cmd_project(message: Message) -> None:
        lang = await _resolve_lang(message.chat.id, message.message_thread_id)
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            roots_text = "\n".join(f"- {r}" for r in settings.ALLOWED_ROOTS)
            await _reply(message, t("project.usage", lang, roots=roots_text))
            return

        raw_path = parts[1].strip().strip('"').strip("'")
        try:
            candidate = Path(raw_path).expanduser().resolve()
        except OSError as exc:
            await _reply(message, t("project.invalid_path", lang, exc=exc))
            return

        if not _is_within_allowed_roots(candidate, settings.ALLOWED_ROOTS):
            roots_text = ", ".join(str(r) for r in settings.ALLOWED_ROOTS)
            await _reply(message, t("project.outside_roots", lang, roots=roots_text))
            return

        if not candidate.exists() or not candidate.is_dir():
            await _reply(message, t("project.not_dir", lang, path=candidate))
            return

        await clear_pending_plan(settings, message.chat.id, message.message_thread_id)
        topic = await update_topic(
            settings,
            message.chat.id,
            message.message_thread_id,
            project_path=str(candidate),
            conversation_id="",
            last_tokens=0,
        )
        lang = _topic_lang(topic)
        await _reply(message, t("project.updated", lang, path=candidate))

    @router.message(Command("topic"))
    async def cmd_topic(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        norm_thread = normalize_thread_id(thread_id)
        topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
        lang = _topic_lang(topic)
        presets_text = format_preset_names()

        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            bot_state = t("topic.bot_active", lang) if topic.bot_enabled else t("topic.bot_muted", lang)
            files_text = ", ".join(topic.context_files) if topic.context_files else t("topic.files_none", lang)
            await _reply(
                message,
                t(
                    "topic.overview",
                    lang,
                    title=topic.title or str(topic.thread_id),
                    thread_id=topic.thread_id,
                    bot_state=bot_state,
                    policy=topic.context_policy,
                    mode=topic.mode or "default",
                    files=files_text,
                    presets=presets_text,
                ),
            )
            return

        sub_parts = parts[1].strip().split(maxsplit=1)
        sub = sub_parts[0].lower()
        rest = sub_parts[1].strip() if len(sub_parts) > 1 else ""

        if sub == "create":
            if not rest:
                await _reply(message, t("topic.create_usage", lang, presets=presets_text))
                return
            try:
                parsed = parse_topic_create_args(rest)
            except ValueError as exc:
                await _reply(message, t("topic.invalid_args", lang, detail=exc))
                return

            preset_obj = None
            if parsed.preset:
                preset_obj = resolve_topic_preset(parsed.preset)
                if preset_obj is None:
                    await _reply(
                        message,
                        t("topic.invalid_preset", lang, preset=parsed.preset, presets=presets_text),
                    )
                    return

            project_dir: Path | None = None
            if parsed.project:
                try:
                    candidate = Path(parsed.project.strip().strip('"').strip("'")).expanduser().resolve()
                except OSError as exc:
                    await _reply(message, t("project.invalid_path", lang, exc=exc))
                    return
                if not _is_within_allowed_roots(candidate, settings.ALLOWED_ROOTS):
                    roots_text = ", ".join(str(r) for r in settings.ALLOWED_ROOTS)
                    await _reply(message, t("project.outside_roots", lang, roots=roots_text))
                    return
                if not candidate.exists() or not candidate.is_dir():
                    await _reply(message, t("project.not_dir", lang, path=candidate))
                    return
                project_dir = candidate

            base_dir = project_dir or settings.topics_dir
            ctx_roots = allowed_context_roots(base_dir, settings)
            validated_files: list[str] = []
            for raw_file in parsed.context_files:
                norm_entry, err = validate_context_file_entry(raw_file, base_dir, ctx_roots, lang=lang)
                if norm_entry is None:
                    await _reply(message, f"❌ {err}")
                    return
                if norm_entry not in validated_files:
                    validated_files.append(norm_entry)

            target_chat_id = settings.ALLOWED_CHAT_ID or chat_id
            bot = message.bot
            if bot is None:
                await _reply(message, t("topic.api_error", lang, detail="bot unavailable"))
                return
            try:
                created_forum = await bot.create_forum_topic(chat_id=target_chat_id, name=parsed.name)
            except Exception as exc:
                await _reply(message, t("topic.api_error", lang, detail=exc))
                return

            new_thread_id = created_forum.message_thread_id
            new_topic = await asyncio.to_thread(
                provision_topic_state_sync,
                settings,
                target_chat_id,
                new_thread_id,
                title=parsed.name,
                preset=preset_obj,
                silent=parsed.silent,
                project_path=project_dir,
                extra_context_files=tuple(validated_files),
            )
            bot_state = t("topic.bot_active", lang) if new_topic.bot_enabled else t("topic.bot_muted", lang)
            files_text = ", ".join(new_topic.context_files) if new_topic.context_files else t("topic.files_none", lang)
            await _reply(
                message,
                t(
                    "topic.created",
                    lang,
                    title=new_topic.title,
                    thread_id=new_topic.thread_id,
                    preset=preset_obj.name if preset_obj is not None else "default",
                    policy=new_topic.context_policy,
                    mode=new_topic.mode or "default",
                    bot_state=bot_state,
                    project_path=new_topic.project_path,
                    files=files_text,
                ),
            )
            return

        if sub == "rename":
            if norm_thread == 0:
                await _reply(message, t("topic.general_forbidden", lang))
                return
            new_name = rest.strip().strip('"').strip("'")
            if not new_name:
                await _reply(message, t("topic.rename_usage", lang))
                return
            bot = message.bot
            if bot is None:
                await _reply(message, t("topic.api_error", lang, detail="bot unavailable"))
                return
            try:
                await bot.edit_forum_topic(chat_id=chat_id, message_thread_id=norm_thread, name=new_name)
            except Exception as exc:
                await _reply(message, t("topic.api_error", lang, detail=exc))
                return
            await update_topic(settings, chat_id, thread_id, title=new_name)
            await _reply(message, t("topic.renamed", lang, title=new_name))
            return

        if sub in {"close", "reopen"}:
            if norm_thread == 0:
                await _reply(message, t("topic.general_forbidden", lang))
                return
            bot = message.bot
            if bot is None:
                await _reply(message, t("topic.api_error", lang, detail="bot unavailable"))
                return
            try:
                if sub == "close":
                    await bot.close_forum_topic(chat_id=chat_id, message_thread_id=norm_thread)
                else:
                    await bot.reopen_forum_topic(chat_id=chat_id, message_thread_id=norm_thread)
            except Exception as exc:
                await _reply(message, t("topic.api_error", lang, detail=exc))
                return
            await _reply(message, t("topic.closed" if sub == "close" else "topic.reopened", lang))
            return

        if sub == "preset":
            if not rest:
                await _reply(message, t("topic.preset_usage", lang, presets=presets_text))
                return
            preset_obj = resolve_topic_preset(rest)
            if preset_obj is None:
                await _reply(message, t("topic.invalid_preset", lang, preset=rest, presets=presets_text))
                return
            fields: dict[str, object] = {
                "context_policy": preset_obj.context_policy,
                "mode": preset_obj.mode,
                "bot_enabled": preset_obj.bot_enabled,
                "context_files": preset_obj.context_files,
            }
            if preset_obj.model:
                fields["model"] = preset_obj.model
            if preset_obj.context_policy == "ephemeral":
                fields["conversation_id"] = ""
                fields["last_tokens"] = 0
            updated = await update_topic(settings, chat_id, thread_id, **fields)
            bot_state = t("topic.bot_active", lang) if updated.bot_enabled else t("topic.bot_muted", lang)
            files_text = ", ".join(updated.context_files) if updated.context_files else t("topic.files_none", lang)
            await _reply(
                message,
                t(
                    "topic.preset_applied",
                    lang,
                    preset=preset_obj.name,
                    policy=updated.context_policy,
                    mode=updated.mode or "default",
                    bot_state=bot_state,
                    files=files_text,
                ),
            )
            return

        if sub == "files":
            if not topic.context_files:
                await _reply(message, t("topic.files_empty", lang))
                return
            ctx_roots = allowed_context_roots(topic.project_path, settings)
            listing_lines: list[str] = []
            for entry in topic.context_files:
                resolved, err = resolve_context_file_path(entry, topic.project_path, ctx_roots)
                exists = resolved is not None and err is None and resolved.exists() and resolved.is_file()
                badge = t("topic.file_present", lang) if exists else t("topic.file_missing", lang)
                listing_lines.append(f"• {entry} ({badge})")
            await _reply(message, t("topic.files_header", lang, listing="\n".join(listing_lines)))
            return

        if sub == "attach":
            if not rest:
                await _reply(message, t("topic.attach_usage", lang))
                return
            ctx_roots = allowed_context_roots(topic.project_path, settings)
            norm_entry, err = validate_context_file_entry(rest, topic.project_path, ctx_roots, lang=lang)
            if norm_entry is None:
                await _reply(message, f"❌ {err}")
                return
            updated_files = list(topic.context_files)
            if norm_entry not in updated_files:
                updated_files.append(norm_entry)
            updated = await update_topic(settings, chat_id, thread_id, context_files=tuple(updated_files))
            await _reply(
                message,
                t("topic.file_attached", lang, entry=norm_entry, count=len(updated.context_files)),
            )
            return

        if sub == "detach":
            if not rest:
                await _reply(message, t("topic.detach_usage", lang))
                return
            cleaned = rest.strip().strip('"').strip("'")
            ctx_roots = allowed_context_roots(topic.project_path, settings)
            norm_entry, _ = validate_context_file_entry(cleaned, topic.project_path, ctx_roots, lang=lang)
            targets = {cleaned}
            if norm_entry:
                targets.add(norm_entry)
            remaining = tuple(item for item in topic.context_files if item not in targets)
            if len(remaining) == len(topic.context_files):
                await _reply(message, t("topic.file_not_attached", lang, entry=cleaned))
                return
            await update_topic(settings, chat_id, thread_id, context_files=remaining)
            await _reply(message, t("topic.file_detached", lang, entry=norm_entry or cleaned))
            return

        if sub in {"clear-files", "clear_files"}:
            await update_topic(settings, chat_id, thread_id, context_files=())
            await _reply(message, t("topic.files_cleared", lang))
            return

        await _reply(message, t("topic.unknown_subcommand", lang, sub=sub))

    @router.message(Command("mute"))
    async def cmd_mute(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        await clear_pending_plan(settings, chat_id, thread_id)
        topic = await update_topic(settings, chat_id, thread_id, bot_enabled=False)
        lang = _topic_lang(topic)
        await _reply(message, t("mute.enabled", lang))

    @router.message(Command("unmute"))
    async def cmd_unmute(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        topic = await update_topic(settings, chat_id, thread_id, bot_enabled=True)
        lang = _topic_lang(topic)
        await _reply(message, t("unmute.enabled", lang))

    @router.message(Command("context"))
    async def cmd_context(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
        lang = _topic_lang(topic)
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            markup = build_context_policy_markup(topic.context_policy)
            await _reply(
                message,
                t(
                    "context.overview",
                    lang,
                    policy=topic.context_policy,
                    idle_minutes=settings.CONTEXT_AUTO_IDLE_MINUTES,
                    max_tokens=settings.CONTEXT_AUTO_MAX_TOKENS,
                ),
                reply_markup=markup,
            )
            return

        requested = parts[1].strip().lower()
        if requested not in VALID_CONTEXT_POLICIES:
            await _reply(message, t("context.invalid", lang))
            return

        fields: dict[str, object] = {"context_policy": requested}
        if requested == "ephemeral":
            fields["conversation_id"] = ""
            fields["last_tokens"] = 0
        await update_topic(settings, chat_id, thread_id, **fields)
        await _reply(message, t("context.updated", lang, policy=requested))

    @router.callback_query(F.data.startswith(CALLBACK_POLICY_PREFIX))
    async def cb_context_policy(callback: CallbackQuery) -> None:
        cb_msg = callback.message
        if cb_msg is None or callback.data is None:
            await callback.answer()
            return
        lang = await _resolve_lang(cb_msg.chat.id, cb_msg.message_thread_id)
        policy = callback.data[len(CALLBACK_POLICY_PREFIX) :].strip().lower()
        if policy not in VALID_CONTEXT_POLICIES:
            await callback.answer(t("context.unknown_cb", lang), show_alert=True)
            return

        fields: dict[str, object] = {"context_policy": policy}
        if policy == "ephemeral":
            fields["conversation_id"] = ""
            fields["last_tokens"] = 0
        topic = await update_topic(settings, cb_msg.chat.id, cb_msg.message_thread_id, **fields)
        lang = _topic_lang(topic)
        await cb_msg.edit_text(t("context.updated", lang, policy=policy))
        await callback.answer(t("context.updated_cb", lang))

    @router.callback_query(F.data == CALLBACK_NEW_SESSION)
    async def cb_new_session(callback: CallbackQuery) -> None:
        cb_msg = callback.message
        if cb_msg is None:
            await callback.answer()
            return
        chat_id = cb_msg.chat.id
        thread_id = cb_msg.message_thread_id
        await clear_pending_plan(settings, chat_id, thread_id)
        topic = await update_topic(settings, chat_id, thread_id, conversation_id="", last_tokens=0)
        lang = _topic_lang(topic)
        await callback.answer(t("context.new_session_cb", lang))
        await _reply(cb_msg, t("context.new_session_msg", lang))

    @router.message(Command("lang"))
    async def cmd_lang(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
            active_lang = _topic_lang(topic)
            lang_name = LANGUAGE_DISPLAY_NAMES.get(active_lang, active_lang)
            lang_label = (
                lang_name
                if topic.language
                else t("status.lang_inherited", active_lang, lang_name=lang_name)
            )
            await _reply(
                message,
                t("lang.overview", active_lang, lang_label=lang_label),
                reply_markup=build_language_markup(active_lang),
            )
            return

        requested = parts[1].strip().lower()
        if requested == "default":
            topic = await update_topic(settings, chat_id, thread_id, language="")
            active_lang = _topic_lang(topic)
            await _reply(
                message,
                t(
                    "lang.reset_default",
                    active_lang,
                    lang_name=LANGUAGE_DISPLAY_NAMES.get(active_lang, active_lang),
                    lang_code=active_lang,
                ),
            )
            return

        if requested not in VALID_LANGUAGES:
            active_lang = await _resolve_lang(chat_id, thread_id)
            await _reply(message, t("lang.invalid", active_lang))
            return

        topic = await update_topic(settings, chat_id, thread_id, language=requested)
        active_lang = _topic_lang(topic)
        await _reply(
            message,
            t(
                "lang.updated",
                active_lang,
                lang_name=LANGUAGE_DISPLAY_NAMES.get(active_lang, active_lang),
                lang_code=active_lang,
            ),
        )

    @router.callback_query(F.data.startswith(CALLBACK_LANG_PREFIX))
    async def cb_lang(callback: CallbackQuery) -> None:
        cb_msg = callback.message
        if cb_msg is None or callback.data is None:
            await callback.answer()
            return
        chat_id = cb_msg.chat.id
        thread_id = cb_msg.message_thread_id
        code = callback.data[len(CALLBACK_LANG_PREFIX) :].strip().lower()
        if code not in VALID_LANGUAGES:
            active_lang = await _resolve_lang(chat_id, thread_id)
            await callback.answer(t("lang.unknown_cb", active_lang), show_alert=True)
            return

        topic = await update_topic(settings, chat_id, thread_id, language=code)
        active_lang = _topic_lang(topic)
        lang_name = LANGUAGE_DISPLAY_NAMES.get(active_lang, active_lang)
        await cb_msg.edit_text(
            t("lang.updated", active_lang, lang_name=lang_name, lang_code=active_lang)
        )
        await callback.answer(t("lang.updated_cb", active_lang, lang_name=lang_name))

    @router.message(Command("ls"))
    async def cmd_ls(message: Message) -> None:
        chat_id = message.chat.id
        thread_id = message.message_thread_id
        norm_thread = normalize_thread_id(thread_id)
        topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
        lang = _topic_lang(topic)
        allowed_roots = _topic_allowed_file_roots(topic.project_path, settings)

        parts = (message.text or "").split(maxsplit=1)
        arg = parts[1].strip().strip('"').strip("'") if len(parts) > 1 else ""
        search_roots = allowed_roots
        query = ""
        if arg:
            candidate = Path(arg)
            if not candidate.is_absolute():
                candidate = Path(topic.project_path) / arg
            resolved: Path | None = None
            try:
                resolved = candidate.expanduser().resolve()
            except OSError:
                resolved = None
            if resolved is not None and resolved.exists() and resolved.is_dir() and _is_within_allowed_roots(resolved, allowed_roots):
                search_roots = (resolved,)
            else:
                query = arg

        entries = await asyncio.to_thread(collect_recent_files, search_roots, 8, 3, query)
        if not entries:
            await _reply(message, t("ls.empty", lang))
            return

        recent_ls_cache[(chat_id, norm_thread)] = [entry.path for entry in entries]
        index_text = format_recent_files_index(entries, max_chars=2800, lang=lang)
        markup = build_ls_markup(entries)
        await _reply(message, t("ls.header", lang, index_text=index_text), reply_markup=markup)

    @router.callback_query(F.data.startswith(CALLBACK_LS_PREFIX))
    async def cb_ls_send(callback: CallbackQuery) -> None:
        cb_msg = callback.message
        if cb_msg is None or callback.data is None:
            await callback.answer()
            return
        chat_id = cb_msg.chat.id
        thread_id = cb_msg.message_thread_id
        lang = await _resolve_lang(chat_id, thread_id)
        raw_idx = callback.data[len(CALLBACK_LS_PREFIX) :]
        try:
            idx = int(raw_idx)
        except ValueError:
            await callback.answer(t("ls.invalid_idx", lang), show_alert=True)
            return

        norm_thread = normalize_thread_id(thread_id)
        cached = recent_ls_cache.get((chat_id, norm_thread), [])
        if idx < 0 or idx >= len(cached):
            await callback.answer(t("ls.stale", lang), show_alert=True)
            return

        topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(cb_msg))
        lang = _topic_lang(topic)
        allowed_roots = _topic_allowed_file_roots(topic.project_path, settings)
        validated, err = validate_outbound_file(cached[idx], allowed_roots, lang=lang)
        if validated is None:
            await callback.answer(err or t("ls.unavailable", lang), show_alert=True)
            return

        await _deliver_validated_file(cb_msg, validated, prefer_photo=True)
        await callback.answer(t("ls.sent_cb", lang, filename=validated.name))

    @router.message(Command("git_status"))
    async def cmd_git_status(message: Message) -> None:
        topic = await get_topic(settings, message.chat.id, message.message_thread_id, title=_extract_topic_title(message))
        lang = _topic_lang(topic)
        info = await asyncio.to_thread(get_git_status_summary, topic.project_path, lang=lang)
        text = info.raw_output or info.summary_line
        await _reply(message, text[:3900])

    @router.message(Command("diff"))
    async def cmd_diff(message: Message) -> None:
        topic = await get_topic(settings, message.chat.id, message.message_thread_id, title=_extract_topic_title(message))
        lang = _topic_lang(topic)
        parts = (message.text or "").split(maxsplit=1)
        stat_only = len(parts) > 1 and parts[1].strip().lower() in {"stat", "--stat"}
        diff_text = await asyncio.to_thread(get_git_diff_summary, topic.project_path, stat_only, 12000, lang=lang)
        if len(diff_text) <= 3500:
            await _reply(message, diff_text)
            return
        preview = diff_text[:500].rstrip()
        await _reply(message, t("diff.attached_summary", lang, preview=preview))
        await message.answer_document(BufferedInputFile(diff_text.encode("utf-8"), filename="diff.patch"))

    @router.message(Command("list"))
    async def cmd_list(message: Message) -> None:
        topic = await get_topic(settings, message.chat.id, message.message_thread_id, title=_extract_topic_title(message))
        lang = _topic_lang(topic)
        parts = (message.text or "").split(maxsplit=1)
        raw_args = parts[1] if len(parts) > 1 else ""
        filename, action, item_text = _parse_list_command_args(raw_args)
        ok, output = await asyncio.to_thread(
            apply_list_shortcut,
            topic.project_path,
            filename=filename,
            action=action,
            item_text=item_text,
            lang=lang,
        )
        prefix = "" if ok else "❌ "
        await _reply(message, f"{prefix}{output}"[:3900])

    @router.message(Command("send"))
    async def cmd_send(message: Message) -> None:
        parts = (message.text or "").split(maxsplit=1)
        topic = await get_topic(settings, message.chat.id, message.message_thread_id, title=_extract_topic_title(message))
        lang = _topic_lang(topic)
        allowed_roots = _topic_allowed_file_roots(topic.project_path, settings)

        if len(parts) < 2 or not parts[1].strip():
            roots_text = "\n".join(f"- {r}" for r in allowed_roots)
            await _reply(message, t("send.usage", lang, roots=roots_text))
            return

        query = parts[1].strip().strip('"').strip("'")
        looks_like_path = "\\" in query or "/" in query or (len(query) >= 2 and query[1] == ":")
        rel_candidate = Path(topic.project_path) / query
        if looks_like_path or rel_candidate.exists():
            raw_target = Path(query) if Path(query).is_absolute() or looks_like_path else rel_candidate
            validated, err = validate_outbound_file(raw_target, allowed_roots, lang=lang)
            if validated is None:
                await _reply(message, t("send.error", lang, err=err))
                return
            await _deliver_validated_file(message, validated, prefer_photo=True)
            return

        matches = await asyncio.to_thread(find_matching_files, query, allowed_roots)
        if not matches:
            await _reply(message, t("send.not_found", lang, query=query))
            return
        if len(matches) > 1:
            listing = "\n".join(f"- {m}" for m in matches)
            await _reply(message, t("send.multiple", lang, listing=listing))
            return

        validated, err = validate_outbound_file(matches[0], allowed_roots, lang=lang)
        if validated is None:
            await _reply(message, t("send.error", lang, err=err))
            return
        await _deliver_validated_file(message, validated, prefer_photo=True)

    @router.message(Command("web"))
    async def cmd_web(message: Message) -> None:
        topic = await get_topic(settings, message.chat.id, message.message_thread_id, title=_extract_topic_title(message))
        lang = _topic_lang(topic)
        rc = await get_remote_control_status(settings, lang=lang)
        daemon_state = (
            t("web.running", lang)
            if rc.running
            else (t("web.registered", lang) if rc.registered else t("web.stopped", lang))
        )
        instance_label = rc.instance_name or settings.REMOTE_CONTROL_NAME or t("web.not_assigned", lang)
        conv_label = topic.conversation_id or t("web.conv_new", lang)

        lines = [
            t(
                "web.body",
                lang,
                daemon_state=daemon_state,
                instance_label=instance_label,
                conv_label=conv_label,
            )
        ]
        if not rc.running:
            suggested_name = settings.REMOTE_CONTROL_NAME or "win-cli"
            lines.append(t("web.start_hint", lang, suggested_name=suggested_name))
        lines.append(t("web.seq_hint", lang))
        markup = build_web_button_markup(topic.conversation_id, settings.REMOTE_CONTROL_INSTANCE_ID, lang=lang)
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
        lang = await _resolve_lang(chat_id, thread_id)

        if len(parts) < 2 or not parts[1].strip():
            pending = await get_pending_plan(settings, chat_id, thread_id)
            if pending is None:
                await _reply(message, t("plan.usage", lang))
                return
            state_label = (
                t("status.plan_approval", lang)
                if pending.status == PLAN_STATUS_APPROVAL
                else t("status.plan_revision", lang)
            )
            preview = pending.plan_text[:600].rstrip()
            if len(pending.plan_text) > 600:
                preview += "…"
            markup = (
                build_plan_approval_markup(
                    pending.plan_id,
                    pending.conversation_id,
                    settings.REMOTE_CONTROL_INSTANCE_ID,
                    lang=lang,
                )
                if pending.status == PLAN_STATUS_APPROVAL
                else None
            )
            await _reply(
                message,
                t("plan.active", lang, plan_id=pending.plan_id, state_label=state_label, preview=preview),
                reply_markup=markup,
            )
            return

        prompt = parts[1].strip()
        lock = get_topic_lock(chat_id, norm_thread)
        if lock.locked():
            await _reply(message, t("plan.busy", lang))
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
        lang = await _resolve_lang(chat_id, thread_id)
        lock = get_topic_lock(chat_id, norm_thread)
        if lock.locked():
            await _reply(message, t("plan.busy", lang))
            return

        async with lock:
            pending = await get_pending_plan(settings, chat_id, thread_id)
            if pending is None:
                await _reply(message, t("plan.none_to_cancel", lang))
                return
            topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
            lang = _topic_lang(topic)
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
                    language=lang,
                )
            )
            await _reply(message, t("plan.cancelled", lang))

    @router.callback_query(F.data.startswith("p:"))
    async def cb_plan_action(callback: CallbackQuery) -> None:
        cb_msg = callback.message
        if cb_msg is None or callback.data is None:
            await callback.answer()
            return

        chat_id = cb_msg.chat.id
        thread_id = cb_msg.message_thread_id
        norm_thread = normalize_thread_id(thread_id)
        lang = await _resolve_lang(chat_id, thread_id)

        parts = callback.data.split(":", 2)
        if len(parts) != 3 or parts[0] != "p" or not parts[2]:
            await callback.answer(t("plan.cb_invalid", lang), show_alert=True)
            return

        action, plan_id = parts[1], parts[2]
        if action not in {"exec", "rev", "cancel"}:
            await callback.answer(t("plan.cb_unknown", lang), show_alert=True)
            return

        lock = get_topic_lock(chat_id, norm_thread)
        if lock.locked():
            await callback.answer(t("plan.busy", lang), show_alert=True)
            return

        async with lock:
            pending = await get_pending_plan(settings, chat_id, thread_id)
            if pending is None or pending.plan_id != plan_id:
                try:
                    await cb_msg.edit_reply_markup(reply_markup=None)
                except Exception:
                    pass
                await callback.answer(t("plan.cb_stale", lang), show_alert=True)
                return

            topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(cb_msg))
            lang = _topic_lang(topic)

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
                        language=lang,
                    )
                )
                try:
                    await cb_msg.edit_reply_markup(reply_markup=None)
                except Exception:
                    pass
                await _reply(cb_msg, t("plan.cancelled", lang))
                await callback.answer(t("plan.cb_cancelled", lang))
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
                await _reply(cb_msg, t("plan.cb_rev_prompt", lang))
                await callback.answer(t("plan.cb_rev_answer", lang))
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
                language=lang,
            )
            decision = await hooks.run_before_execute(exec_ctx)
            if not decision.allow:
                await _reply(cb_msg, t("plan.cb_exec_blocked", lang, reason=decision.reason))
                await callback.answer(t("plan.cb_exec_blocked_cb", lang), show_alert=True)
                return

            await clear_pending_plan(settings, chat_id, thread_id)
            try:
                await cb_msg.edit_reply_markup(reply_markup=None)
            except Exception:
                pass
            await callback.answer(t("plan.cb_exec_starting", lang))

            status_msg = await _reply(
                cb_msg,
                t("plan.status_executing", lang, model=topic.model, execute_mode=pending.execute_mode),
            )
            allowed_roots = _topic_allowed_file_roots(topic.project_path, settings)
            exec_prompt = build_execution_prompt(pending.original_prompt, decision.extra_prompt, lang=lang)
            conv_to_resume = pending.conversation_id or topic.conversation_id or None
            if not conv_to_resume:
                exec_prompt += build_file_bridge_hint(allowed_roots, lang=lang)
                if settings.PROMPT_LANGUAGE_HINT:
                    exec_prompt += build_language_hint(lang)
            result = await run_prompt(
                settings=settings,
                prompt=exec_prompt,
                cwd=topic.project_path,
                model=topic.model,
                mode=pending.execute_mode,
                conversation_id=conv_to_resume,
                add_dirs=settings.ALLOWED_FILE_ROOTS,
                settings_override=settings.AGY_SETTINGS,
                lang=lang,
            )

            if topic.context_policy == "ephemeral":
                await update_topic(settings, chat_id, thread_id, conversation_id="", last_tokens=result.tokens or 0)
            else:
                new_conv = result.conversation_id or (conv_to_resume or "")
                new_tokens = result.tokens if result.tokens is not None else topic.last_tokens
                if new_conv != topic.conversation_id or new_tokens != topic.last_tokens:
                    await update_topic(
                        settings,
                        chat_id,
                        thread_id,
                        conversation_id=new_conv,
                        last_tokens=new_tokens,
                    )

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
                project_path=topic.project_path,
                context_policy=topic.context_policy,
                lang=lang,
            )

    @router.message(Command("new"))
    async def cmd_new(message: Message) -> None:
        await clear_pending_plan(settings, message.chat.id, message.message_thread_id)
        topic = await update_topic(
            settings,
            message.chat.id,
            message.message_thread_id,
            conversation_id="",
            last_tokens=0,
        )
        lang = _topic_lang(topic)
        await _reply(message, t("new.reset", lang))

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
            lang = await _resolve_lang(chat_id, thread_id)
            await _reply(message, t("prompt.busy", lang))
            return

        async with lock:
            topic = await get_topic(settings, chat_id, thread_id, title=_extract_topic_title(message))
            if not topic.bot_enabled:
                return
            lang = _topic_lang(topic)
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
            ctx_decision = evaluate_context_policy(topic, settings, lang=lang)
            effective_conv_id = ctx_decision.conversation_id or ""
            status_header = t("prompt.working", lang, model=topic.model)
            if ctx_decision.reset_reason and topic.conversation_id and topic.context_policy == "auto":
                status_header += t("prompt.auto_reset", lang, reason=ctx_decision.reset_reason)
            status_msg = await _reply(message, status_header)

            effective_prompt = prompt
            if topic.context_files:
                effective_prompt += build_context_files_prompt_block(
                    topic.context_files,
                    topic.project_path,
                    allowed_context_roots(topic.project_path, settings),
                    lang=lang,
                )
            if not effective_conv_id:
                effective_prompt += (
                    build_file_bridge_hint(allowed_roots, lang=lang)
                    + build_first_turn_enrichment(topic.project_path, allowed_roots, lang=lang)
                    + (build_language_hint(lang) if settings.PROMPT_LANGUAGE_HINT else "")
                )

            result = await run_prompt(
                settings=settings,
                prompt=effective_prompt,
                cwd=topic.project_path,
                model=topic.model,
                mode=topic.mode,
                conversation_id=effective_conv_id or None,
                add_dirs=settings.ALLOWED_FILE_ROOTS,
                settings_override=settings.AGY_SETTINGS,
                lang=lang,
            )

            if topic.context_policy == "ephemeral":
                await update_topic(
                    settings,
                    chat_id,
                    thread_id,
                    conversation_id="",
                    last_tokens=result.tokens or 0,
                )
            else:
                new_conv = result.conversation_id or effective_conv_id
                new_tokens = result.tokens if result.tokens is not None else (0 if ctx_decision.reset_reason else topic.last_tokens)
                if new_conv != topic.conversation_id or new_tokens != topic.last_tokens:
                    await update_topic(
                        settings,
                        chat_id,
                        thread_id,
                        conversation_id=new_conv,
                        last_tokens=new_tokens,
                    )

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
                fallback_conv_id=effective_conv_id,
                project_path=topic.project_path,
                context_policy=topic.context_policy,
                lang=lang,
            )

    return router
