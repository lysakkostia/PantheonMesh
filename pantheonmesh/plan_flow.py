"""Two-phase interactive plan approval and typed execution hooks for PantheonMesh."""

from __future__ import annotations

import inspect
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from pantheonmesh.agy_runner import AgyResult
from pantheonmesh.config import Settings
from pantheonmesh.remote_control import build_remote_url

PLAN_STATUS_APPROVAL = "awaiting_approval"
PLAN_STATUS_REVISION = "awaiting_revision"

CALLBACK_EXEC_PREFIX = "p:exec:"
CALLBACK_REV_PREFIX = "p:rev:"
CALLBACK_CANCEL_PREFIX = "p:cancel:"


@dataclass(frozen=True)
class HookContext:
    """Context passed to plan lifecycle hooks."""

    chat_id: int
    thread_id: int
    project_path: str
    model: str
    mode: str
    prompt: str
    phase: str
    plan_id: str = ""
    conversation_id: str = ""


@dataclass(frozen=True)
class HookDecision:
    """Outcome of a pre-execution or pre-plan hook check."""

    allow: bool = True
    reason: str = ""
    extra_prompt: str = ""


BeforeHook = Callable[[HookContext], Awaitable[HookDecision | None] | HookDecision | None]
AfterExecuteHook = Callable[[HookContext, AgyResult], Awaitable[str | None] | str | None]
CancelHook = Callable[[HookContext], Awaitable[None] | None]


async def _maybe_await(result: object) -> object:
    if inspect.isawaitable(result):
        return await result
    return result


class PlanHookRegistry:
    """Typed registry of async/sync lifecycle hooks for two-phase plan execution."""

    def __init__(self) -> None:
        self._before_plan: list[BeforeHook] = []
        self._before_execute: list[BeforeHook] = []
        self._after_execute: list[AfterExecuteHook] = []
        self._on_cancel: list[CancelHook] = []

    def add_before_plan(self, hook: BeforeHook) -> None:
        """Register a hook invoked before Phase 1 planning."""
        self._before_plan.append(hook)

    def add_before_execute(self, hook: BeforeHook) -> None:
        """Register a hook invoked before Phase 2 execution."""
        self._before_execute.append(hook)

    def add_after_execute(self, hook: AfterExecuteHook) -> None:
        """Register a hook invoked after successful Phase 2 execution."""
        self._after_execute.append(hook)

    def add_on_cancel(self, hook: CancelHook) -> None:
        """Register a hook invoked when a pending plan is cancelled."""
        self._on_cancel.append(hook)

    async def _run_before_hooks(self, hooks: list[BeforeHook], ctx: HookContext) -> HookDecision:
        extras: list[str] = []
        for hook in hooks:
            outcome = await _maybe_await(hook(ctx))
            if outcome is None:
                continue
            if not isinstance(outcome, HookDecision):
                raise TypeError(f"Hook повернув {type(outcome).__name__} замість HookDecision")
            if outcome.extra_prompt.strip():
                extras.append(outcome.extra_prompt.strip())
            if not outcome.allow:
                return HookDecision(
                    allow=False,
                    reason=outcome.reason.strip() or "Виконання заблоковано hook-перевіркою.",
                    extra_prompt="\n".join(extras),
                )
        return HookDecision(allow=True, reason="", extra_prompt="\n".join(extras))

    async def run_before_plan(self, ctx: HookContext) -> HookDecision:
        """Run all registered `before_plan` hooks in order."""
        return await self._run_before_hooks(self._before_plan, ctx)

    async def run_before_execute(self, ctx: HookContext) -> HookDecision:
        """Run all registered `before_execute` hooks in order."""
        return await self._run_before_hooks(self._before_execute, ctx)

    async def run_after_execute(self, ctx: HookContext, result: AgyResult) -> list[str]:
        """Run all registered `after_execute` hooks and collect non-empty notes."""
        notes: list[str] = []
        for hook in self._after_execute:
            note = await _maybe_await(hook(ctx, result))
            if isinstance(note, str) and note.strip():
                notes.append(note.strip())
        return notes

    async def run_on_cancel(self, ctx: HookContext) -> None:
        """Run all registered `on_cancel` hooks."""
        for hook in self._on_cancel:
            await _maybe_await(hook(ctx))


def build_default_hook_registry(settings: Settings) -> PlanHookRegistry:
    """Create a PlanHookRegistry with default workspace safety checks."""
    registry = PlanHookRegistry()
    resolved_roots = tuple(root.resolve() for root in settings.ALLOWED_ROOTS)

    def _verify_workspace_safety(ctx: HookContext) -> HookDecision:
        try:
            project_dir = Path(ctx.project_path).resolve()
        except OSError as exc:
            return HookDecision(allow=False, reason=f"Некоректний шлях робочої папки: {exc}")

        if not project_dir.exists() or not project_dir.is_dir():
            return HookDecision(allow=False, reason=f"Робоча папка не існує: {project_dir}")

        if not any(project_dir.is_relative_to(root) for root in resolved_roots):
            return HookDecision(
                allow=False,
                reason=f"Папка {project_dir} знаходиться поза межами ALLOWED_ROOTS.",
            )
        return HookDecision(allow=True)

    registry.add_before_execute(_verify_workspace_safety)
    return registry


def generate_plan_id() -> str:
    """Generate a compact URL/callback-safe plan identifier."""
    return secrets.token_hex(4)


def resolve_execute_mode(topic_mode: str, settings: Settings) -> str:
    """Pick the Phase 2 execution mode from topic state or settings default."""
    cleaned = topic_mode.strip().lower()
    if cleaned in {"accept-edits", "auto"}:
        return cleaned
    return settings.PLAN_EXECUTE_MODE


def build_plan_approval_markup(
    plan_id: str,
    conversation_id: str | None = None,
    instance_id: str = "",
) -> InlineKeyboardMarkup:
    """Build inline buttons for approving, revising, or cancelling a pending plan."""
    row_actions = [
        InlineKeyboardButton(text="✅ Виконати", callback_data=f"{CALLBACK_EXEC_PREFIX}{plan_id}"),
        InlineKeyboardButton(text="✏️ Правки", callback_data=f"{CALLBACK_REV_PREFIX}{plan_id}"),
    ]
    row_secondary: list[InlineKeyboardButton] = [
        InlineKeyboardButton(text="❌ Скасувати", callback_data=f"{CALLBACK_CANCEL_PREFIX}{plan_id}"),
    ]
    if conversation_id:
        row_secondary.append(
            InlineKeyboardButton(
                text="🌐 Відкрити в Web",
                url=build_remote_url(conversation_id, instance_id),
            )
        )
    return InlineKeyboardMarkup(inline_keyboard=[row_actions, row_secondary])


def build_plan_prompt(user_prompt: str, extra_instructions: str = "") -> str:
    """Format a Phase 1 planning prompt with optional hook instructions."""
    base = (
        f"{user_prompt.strip()}\n\n"
        "[Фаза планування: підготуй чіткий покроковий план змін без внесення правок у файли. "
        "Опиши файли, кроки та перевірки — після цього користувач підтвердить виконання.]"
    )
    if extra_instructions.strip():
        return f"{base}\n\n{extra_instructions.strip()}"
    return base


def build_revision_prompt(
    original_prompt: str,
    revision_feedback: str,
    extra_instructions: str = "",
) -> str:
    """Format a Phase 1 plan revision prompt preserving the original task."""
    base = (
        f"Початкова задача:\n{original_prompt.strip()}\n\n"
        f"Правки до плану від користувача:\n{revision_feedback.strip()}\n\n"
        "[Онови покроковий план відповідно до правок без редагування файлів і чекай на підтвердження.]"
    )
    if extra_instructions.strip():
        return f"{base}\n\n{extra_instructions.strip()}"
    return base


def build_execution_prompt(original_prompt: str, extra_instructions: str = "") -> str:
    """Format a Phase 2 execution prompt after the user approves the plan."""
    base = (
        "План затверджено користувачем. Виконай затверджений план крок за кроком, "
        "проведи необхідні перевірки та коротко прозвітуй про результат.\n\n"
        f"Задача: {original_prompt.strip()}"
    )
    if extra_instructions.strip():
        return f"{base}\n\n{extra_instructions.strip()}"
    return base
