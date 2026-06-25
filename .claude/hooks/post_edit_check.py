#!/usr/bin/env python
"""PostToolUse quality hook for Deedy Watcher.

Runs lightweight, fast, side-effect-free checks on a just-edited Python file:
  1. byte-compile (syntax check)
  2. ruff lint (scoped to the single file)

Design notes (intentionally conservative):
- Only acts on project ``.py`` files (``deedy_monitor/`` or ``tests/``); ignores
  everything else (Markdown, JSON, config, files outside the repo).
- Never runs the full test suite or anything with side effects — that would be
  too heavy for an after-every-edit hook.
- Always exits 0 (non-blocking). Findings are printed for visibility but never
  block the edit, so the hook can run "where safe" without derailing work.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
WATCHED_DIRS = ("deedy_monitor", "tests")


def _edited_file() -> Path | None:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return None
    raw = (payload.get("tool_input") or {}).get("file_path")
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = REPO / path
    return path


def _is_watched(path: Path) -> bool:
    if path.suffix != ".py" or not path.exists():
        return False
    try:
        rel = path.resolve().relative_to(REPO)
    except ValueError:
        return False  # outside the repo
    return rel.parts and rel.parts[0] in WATCHED_DIRS


def _run(label: str, cmd: list[str]) -> None:
    try:
        result = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"[quality-hook] {label}: skipped ({exc})")
        return
    if result.returncode != 0:
        out = (result.stdout + result.stderr).strip()
        print(f"[quality-hook] {label}: issues found\n{out}")
    else:
        print(f"[quality-hook] {label}: ok")


def main() -> int:
    path = _edited_file()
    if path is None or not _is_watched(path):
        return 0  # nothing to check
    rel = path.resolve().relative_to(REPO).as_posix()
    print(f"[quality-hook] checking {rel}")
    _run("py_compile", [sys.executable, "-m", "py_compile", str(path)])
    _run("ruff", [sys.executable, "-m", "ruff", "check", str(path)])
    return 0  # non-blocking by design


if __name__ == "__main__":
    sys.exit(main())
