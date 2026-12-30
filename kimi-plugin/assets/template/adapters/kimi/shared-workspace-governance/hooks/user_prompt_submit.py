#!/usr/bin/env python3
"""Qoder UserPromptSubmit：仅接受宿主原始提示词，不开放 Agent 代报。"""
import importlib.util
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
IMPLEMENTATION = HERE.parent / "governance.py"
SPEC = importlib.util.spec_from_file_location("shared_workspace_prompt_guard", IMPLEMENTATION)
if SPEC is None or SPEC.loader is None:
    print("宿主提示词守卫无法加载，外部授权保持拒绝。", file=sys.stderr)
    raise SystemExit(0)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

try:
    raw = sys.stdin.read()
    payload = json.loads(raw) if raw.strip() else {}
    if payload.get("hook_event_name") != "UserPromptSubmit":
        raise ValueError("事件类型不匹配")
    session_id = str(payload.get("session_id") or "")
    prompt = payload.get("prompt")
    if not session_id or not isinstance(prompt, str):
        raise ValueError("宿主提示词缺少 session_id 或 prompt")
    root = MODULE.discover_root(Path(str(payload.get("cwd") or HERE)).resolve())
    governance = MODULE.Governance(root)
    governance.record_user_prompt(session_id, prompt)
    print(json.dumps({
        "suppressOutput": True,
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": ""},
    }, ensure_ascii=False))
except Exception as error:
    # 记录失败时不生成任何授权；普通任务可继续，敏感动作仍按失败关闭处理。
    print(f"宿主提示词未登记，外部授权保持拒绝：{type(error).__name__}", file=sys.stderr)
    raise SystemExit(0)
