#!/usr/bin/env python3
"""工作树 PreToolUse 钩子：只在受治理目录内强制校验；0 允许，2 阻止；异常按拒绝处理。

与原版单工作区守卫的差别：本钩子面向“一个或多个指定项目文件夹”。
- cwd 不在任何受治理根内、且工具路径也不落在任何受治理根内 → 放行（return 0）。
- 任一受治理根管辖本次调用 → 用该根的治理核心做完整判定，任一拒绝即阻止。
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import guard_support  # noqa: E402


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            raise ValueError("钩子输入不是 JSON 对象")
        start = Path(str(payload.get("cwd") or Path.cwd())).resolve()
        module, roots = guard_support.governed_roots(start)
        selected = guard_support.select_roots(module, roots, payload)
        if not selected:
            return 0
        for root in selected:
            governance = module.Governance(root)
            allowed, reason = module.decide_tool(governance, payload)
            if not allowed:
                print(f"工作树工作区守卫已阻止：{reason}", file=sys.stderr)
                return 2
        return 0
    except SystemExit:
        raise
    except Exception as error:
        print(f"工作树工作区守卫异常，按失败关闭原则阻止：{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
