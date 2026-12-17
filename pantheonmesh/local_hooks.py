"""Reusable Antigravity SessionStart/PreInvocation context hooks and local CLI toolkit (REQ-FR-16)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from pantheonmesh.config import PROJECT_ROOT, Settings, load_settings  # noqa: E402
from pantheonmesh.context_hooks import (  # noqa: E402
    apply_list_shortcut,
    build_workspace_snapshot,
    collect_recent_files,
    format_recent_files_index,
    get_git_diff_summary,
    get_git_status_summary,
    sanitize_agent_output,
)

HOOK_NAME = "pantheonmesh-context"
ORIGIN_ENV_VAR = "PANTHEONMESH_ORIGIN"
STATE_FILENAME = ".pantheon_context_hook.json"


def default_global_hooks_path() -> Path:
    """Return the default global Antigravity hooks.json path (~/.gemini/config/hooks.json)."""
    return Path.home() / ".gemini" / "config" / "hooks.json"


def default_workspace_hooks_path(project_root: Path | None = None) -> Path:
    """Return the workspace Antigravity hooks.json path (<project_root>/.agents/hooks.json)."""
    root = (project_root or PROJECT_ROOT).resolve()
    return root / ".agents" / "hooks.json"


def build_local_hooks_entry(
    python_executable: Path | str | None = None,
    project_root: Path | None = None,
) -> dict[str, object]:
    """Build the `pantheonmesh-context` hooks.json section for SessionStart and PreInvocation."""
    root = (project_root or PROJECT_ROOT).resolve()
    if python_executable is None:
        venv_python = root / ".venv" / "Scripts" / "python.exe"
        py_path = venv_python if venv_python.exists() else Path(sys.executable)
    else:
        py_path = Path(python_executable)

    script_path = (root / "pantheonmesh" / "local_hooks.py").resolve()
    command = f'"{py_path}" "{script_path}" --hook'
    return {
        "SessionStart": [
            {
                "type": "command",
                "command": command,
                "timeout": 10,
            }
        ],
        "PreInvocation": [
            {
                "type": "command",
                "command": command,
                "timeout": 10,
            }
        ],
    }


def _read_hooks_json(target_path: Path) -> dict[str, object]:
    if not target_path.exists():
        return {}
    raw = target_path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Очікується JSON-об'єкт у {target_path}")
    return data


def install_local_hooks(
    target_path: Path,
    *,
    python_executable: Path | str | None = None,
    project_root: Path | None = None,
) -> Path:
    """Safely merge `pantheonmesh-context` into an existing hooks.json file."""
    data = _read_hooks_json(target_path)
    data[HOOK_NAME] = build_local_hooks_entry(
        python_executable=python_executable,
        project_root=project_root,
    )
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target_path


def uninstall_local_hooks(target_path: Path) -> bool:
    """Remove `pantheonmesh-context` from hooks.json while preserving sibling hooks."""
    if not target_path.exists():
        return False
    data = _read_hooks_json(target_path)
    if HOOK_NAME not in data:
        return False
    del data[HOOK_NAME]
    target_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True


def ensure_local_hooks_installed(
    settings: Settings,
    *,
    target_path: Path | None = None,
    python_executable: Path | str | None = None,
    project_root: Path | None = None,
) -> Path | None:
    """Idempotently ensure `pantheonmesh-context` is installed in hooks.json for `agy` backend."""
    if settings.AGENT_BACKEND.strip().lower() != "agy" or not settings.LOCAL_HOOKS_ENABLED:
        return None
    hook_path = target_path or default_global_hooks_path()
    expected = build_local_hooks_entry(
        python_executable=python_executable,
        project_root=project_root,
    )
    try:
        existing = _read_hooks_json(hook_path)
    except (OSError, ValueError, json.JSONDecodeError):
        existing = {}
    if existing.get(HOOK_NAME) == expected:
        return hook_path
    return install_local_hooks(
        hook_path,
        python_executable=python_executable,
        project_root=project_root,
    )


def _resolve_hook_workspace(payload: dict[str, object]) -> Path | None:
    candidates: list[str] = []
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        candidates.append(cwd.strip())
    workspace_paths = payload.get("workspacePaths")
    if isinstance(workspace_paths, list):
        for item in workspace_paths:
            if isinstance(item, str) and item.strip():
                candidates.append(item.strip())
    for raw in candidates:
        try:
            path = Path(raw).resolve()
        except OSError:
            continue
        if path.exists() and path.is_dir():
            return path
    return None


def _state_file_path(payload: dict[str, object]) -> Path | None:
    raw_dir = payload.get("artifactDirectoryPath")
    if not isinstance(raw_dir, str) or not raw_dir.strip():
        return None
    try:
        return Path(raw_dir.strip()).resolve() / "scratch" / STATE_FILENAME
    except OSError:
        return None


def _read_debounce_state(state_path: Path | None) -> dict[str, int]:
    if state_path is None or not state_path.exists():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): int(v) for k, v in data.items() if isinstance(v, int)}
    except (OSError, ValueError, json.JSONDecodeError):
        return {}
    return {}


def _write_debounce_state(state_path: Path | None, state: dict[str, int]) -> None:
    if state_path is None:
        return
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except OSError:
        pass


def handle_local_hook_payload(
    payload: dict[str, object],
    *,
    settings: Settings,
    env: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Process SessionStart and PreInvocation hook payloads cleanly and fail-open."""
    active_env = os.environ if env is None else env
    if not settings.LOCAL_HOOKS_ENABLED:
        return {}
    if str(active_env.get(ORIGIN_ENV_VAR, "")).strip().lower() == "telegram":
        return {}

    conv_id = str(payload.get("conversationId") or "").strip() or "default"
    root_conv_id = str(active_env.get("ANTIGRAVITY_ROOT_CONVERSATION_ID") or "").strip()
    if root_conv_id and conv_id != "default" and root_conv_id != conv_id:
        return {}

    event_name = str(payload.get("hookEventName") or "").strip()
    if event_name == "SessionStart":
        workspace = _resolve_hook_workspace(payload)
        if workspace is None:
            return {}
        snapshot = build_workspace_snapshot(workspace, max_files=8, max_chars=1400)
        if not snapshot:
            return {}
        system_msg = f"[PantheonMesh SessionStart Context]\n{snapshot}"
        if (workspace / ".agents" / "handover.md").exists():
            system_msg += (
                "\nHandover rule: read .agents/handover.md at session start and automatically update it "
                "at the end of every prompt that changes files, config, git state, or uncovers pitfalls "
                "(without waiting to be asked)."
            )
        return {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": system_msg,
                    }
                }
            ]
        }

    if event_name == "PreInvocation":
        invocation_num = payload.get("invocationNum")
        initial_steps = payload.get("initialNumSteps")
        threshold = settings.LOCAL_CONTEXT_BUDGET_STEPS
        if (
            invocation_num != 0
            or threshold <= 0
            or not isinstance(initial_steps, int)
            or isinstance(initial_steps, bool)
            or initial_steps < threshold
        ):
            return {}

        bucket = initial_steps // threshold
        state_path = _state_file_path(payload)
        state = _read_debounce_state(state_path)
        if state.get(conv_id, 0) >= bucket:
            return {}

        state[conv_id] = bucket
        _write_debounce_state(state_path, state)

        notice = (
            f"[PantheonMesh Context Budget] Trajectory reached {initial_steps} steps "
            f"(threshold {threshold}). Keep file reads targeted; consider updating `.agents/handover.md` "
            "(if used) and recommending `/compact` or a fresh chat after this milestone."
        )
        user_md = (
            f"> [!TIP]\n> Сесія досягла **{initial_steps} кроків** (поріг `{threshold}`). "
            "Після завершення задачі варто оновити `.agents/handover.md` і використати `/compact` або новий чат."
        )
        return {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": notice,
                        "metadata": {"user_markdown": user_md},
                    }
                }
            ],
            "terminationBehavior": "",
        }

    return {}


def _run_hook_from_stdin() -> int:
    payload: dict[str, object] | None = None
    try:
        raw = sys.stdin.read()
        if raw.strip():
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed:
                payload = parsed
    except (OSError, ValueError, json.JSONDecodeError):
        payload = None

    if payload is None:
        sys.stdout.write("{}")
        sys.stdout.flush()
        return 0

    result: dict[str, object] = {}
    try:
        settings = load_settings()
        result = handle_local_hook_payload(payload, settings=settings, env=os.environ)
    except Exception:
        result = {}

    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    sys.stdout.flush()
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PantheonMesh reusable local context hooks & CLI toolkit")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--hook", action="store_true", help="Read Antigravity hook JSON from stdin.")
    mode.add_argument("--install-global", action="store_true", help="Install context hook into ~/.gemini/config/hooks.json.")
    mode.add_argument(
        "--install-workspace",
        nargs="?",
        const=str(PROJECT_ROOT),
        default=None,
        metavar="PATH",
        help="Install context hook into <PATH>/.agents/hooks.json.",
    )
    mode.add_argument("--uninstall", action="store_true", help="Alias for --uninstall-global.")
    mode.add_argument("--uninstall-global", action="store_true", help="Remove context hook from ~/.gemini/config/hooks.json.")
    mode.add_argument(
        "--uninstall-workspace",
        nargs="?",
        const=str(PROJECT_ROOT),
        default=None,
        metavar="PATH",
        help="Remove context hook from <PATH>/.agents/hooks.json.",
    )

    sub = parser.add_subparsers(dest="subcommand")
    p_snap = sub.add_parser("snapshot", help="Print compact workspace snapshot (zero tokens).")
    p_snap.add_argument("path", nargs="?", default=".", help="Target workspace path.")
    p_snap.add_argument("--max-files", type=int, default=8, help="Max recent files to include.")

    p_recent = sub.add_parser("recent", help="List recent files in a workspace.")
    p_recent.add_argument("path", nargs="?", default=".", help="Target directory.")
    p_recent.add_argument("--limit", type=int, default=10, help="Max files.")
    p_recent.add_argument("--query", default="", help="Optional substring filter.")

    p_gs = sub.add_parser("git-status", help="Show compact git status summary.")
    p_gs.add_argument("path", nargs="?", default=".", help="Target repo path.")

    p_diff = sub.add_parser("diff", help="Show git diff or --stat summary.")
    p_diff.add_argument("path", nargs="?", default=".", help="Target repo path.")
    p_diff.add_argument("--stat", action="store_true", help="Show diff --stat only.")

    p_list = sub.add_parser("list", help="View or update a Markdown checklist file.")
    p_list.add_argument("file", help="Target Markdown file path.")
    p_list.add_argument("action", nargs="?", default="show", choices=["show", "add", "done", "rm"])
    p_list.add_argument("text", nargs="*", help="Item text for add/done/rm.")

    p_san = sub.add_parser("sanitize", help="Strip raw file:/// Markdown links from stdin or file.")
    p_san.add_argument("--file", default="", help="Optional path to input text file.")
    return parser


def _handle_subcommand(args: argparse.Namespace) -> int:
    if args.subcommand == "snapshot":
        out = build_workspace_snapshot(Path(args.path), max_files=args.max_files)
        sys.stdout.write((out or "Workspace not found.") + "\n")
        return 0
    if args.subcommand == "recent":
        entries = collect_recent_files((Path(args.path),), limit=args.limit, query=args.query)
        sys.stdout.write(format_recent_files_index(entries) + "\n")
        return 0
    if args.subcommand == "git-status":
        info = get_git_status_summary(Path(args.path))
        text = info.raw_output or info.summary_line
        sys.stdout.write(text + "\n")
        return 0
    if args.subcommand == "diff":
        sys.stdout.write(get_git_diff_summary(Path(args.path), stat_only=args.stat) + "\n")
        return 0
    if args.subcommand == "list":
        target = Path(args.file).resolve()
        ok, output = apply_list_shortcut(
            target.parent,
            filename=target.name,
            action=args.action,
            item_text=" ".join(args.text),
        )
        stream = sys.stdout if ok else sys.stderr
        stream.write(output + "\n")
        return 0 if ok else 1
    if args.subcommand == "sanitize":
        raw = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
        sys.stdout.write(sanitize_agent_output(raw))
        return 0
    return _run_hook_from_stdin()


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for local Antigravity context hooks and reusable project utilities."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.install_global:
        target = install_local_hooks(default_global_hooks_path())
        sys.stdout.write(f"Хук `{HOOK_NAME}` встановлено у {target}\n")
        return 0
    if args.install_workspace is not None:
        target = install_local_hooks(default_workspace_hooks_path(Path(args.install_workspace)))
        sys.stdout.write(f"Хук `{HOOK_NAME}` встановлено у {target}\n")
        return 0
    if args.uninstall or args.uninstall_global:
        target = default_global_hooks_path()
        removed = uninstall_local_hooks(target)
        msg = f"Хук `{HOOK_NAME}` видалено з {target}\n" if removed else f"Хук `{HOOK_NAME}` не знайдено у {target}\n"
        sys.stdout.write(msg)
        return 0
    if args.uninstall_workspace is not None:
        target = default_workspace_hooks_path(Path(args.uninstall_workspace))
        removed = uninstall_local_hooks(target)
        msg = f"Хук `{HOOK_NAME}` видалено з {target}\n" if removed else f"Хук `{HOOK_NAME}` не знайдено у {target}\n"
        sys.stdout.write(msg)
        return 0
    if args.subcommand:
        return _handle_subcommand(args)
    return _run_hook_from_stdin()


if __name__ == "__main__":
    raise SystemExit(main())
