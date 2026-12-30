#!/usr/bin/env python3
"""Kimi PreToolUse 钩子：0 允许，2 阻止；异常也按拒绝处理。"""
import importlib.util
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
IMPLEMENTATION = HERE.parent / "governance.py"
SPEC = importlib.util.spec_from_file_location("shared_workspace_guard", IMPLEMENTATION)
if SPEC is None or SPEC.loader is None:
    print("共享工作区守卫：无法加载治理实现，已阻止本次工具调用。", file=sys.stderr)
    raise SystemExit(2)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

try:
    raw = sys.stdin.read()
    payload = json.loads(raw) if raw.strip() else {}
    if not isinstance(payload, dict):
        raise ValueError("钩子输入不是 JSON 对象")
    start = Path(str(payload.get("cwd") or HERE)).resolve()
    root = MODULE.discover_root(start)
    governance = MODULE.Governance(root)
    allowed, reason = MODULE.decide_tool(governance, payload)
    if not allowed:
        print(f"共享工作区工作区守卫已阻止：{reason}", file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(0)
except SystemExit:
    raise
except Exception as error:
    # 官方钩子的其他非零退出码会 fail-open，因此所有异常必须显式转为 2。
    print(f"共享工作区工作区守卫异常，按失败关闭原则阻止：{error}", file=sys.stderr)
    raise SystemExit(2)
