#!/usr/bin/env python3
"""Claude Code UserPromptSubmit hook: record trusted raw prompts so governance can latch the first explicit workspace-authorization intent."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
IMPLEMENTATION = HERE.parent.parent / "kimi" / "shared-workspace-governance" / "governance.py"
SPEC = importlib.util.spec_from_file_location("worktree_claude_prompt_hook", IMPLEMENTATION)
if SPEC is None or SPEC.loader is None:
    print("ArborRelay prompt hook unavailable; workspace authorization remains denied.", file=sys.stderr)
    raise SystemExit(0)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

try:
    payload = json.loads(sys.stdin.read() or "{}")
    if payload.get("hook_event_name") != "UserPromptSubmit":
        raise ValueError("Unexpected hook event")
    session_id = str(payload.get("session_id") or "").strip()
    prompt = payload.get("prompt")
    cwd = Path(str(payload.get("cwd") or Path.cwd())).resolve()
    if not session_id or not isinstance(prompt, str):
        raise ValueError("Missing host session_id or raw prompt")
    root = MODULE.discover_root(cwd)
    MODULE.Governance(root).record_user_prompt(session_id, prompt)
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": ""
        }
    }, ensure_ascii=False))
except Exception as error:
    print(f"ArborRelay trusted-prompt recording failed closed: {type(error).__name__}", file=sys.stderr)
    raise SystemExit(0)
