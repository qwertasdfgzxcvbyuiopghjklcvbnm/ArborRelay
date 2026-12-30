#!/usr/bin/env python3
"""会话收尾检查：仅当会话位于受治理工作区内时，强制身份登记与压缩上下文保存。

- cwd（或 WORKSPACE_ROOT）能发现治理根 → 沿用原版硬约束：身份未登记、当前会话
  未保存压缩上下文或清理失败均返回 2。
- 不在任何受治理工作区内 → 不强制收尾，直接放行（return 0）。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys


def main() -> int:
    try:
        here = Path(__file__).resolve().parent
        sys.path.insert(0, str(here))
        import guard_support

        module = guard_support.load_implementation(here)

        payload = json.loads(sys.stdin.read() or "{}")
        if not isinstance(payload, dict):
            raise ValueError("钩子输入不是 JSON 对象")
        start = Path(str(payload.get("cwd") or Path.cwd())).resolve()
        try:
            root = module.discover_root(start)
        except Exception:
            return 0  # 不在受治理工作区内，不强制收尾
        governance = module.Governance(root)

        raw = str(os.environ.get("WORKSPACE_AGENT_ID") or payload.get("agent_id") or payload.get("agent_name") or "")
        registry = governance._load_registry()
        try:
            agent_id = governance.valid_agent(raw) if raw else ""
            agent_id = governance.resolve_identity(payload, agent_id)
            if not agent_id:
                raise module.GovernanceError("缺少身份且会话未绑定，不能验证压缩上下文")
            agent_id = governance.valid_agent(agent_id)
        except module.GovernanceError as error:
            raise module.GovernanceError("Agent 身份无效或试图改换身份，不能静默放行：" + str(error)) from error
        if agent_id not in registry["agents"]:
            raise module.GovernanceError(f"Agent 未登记（{agent_id}），必须先登记身份并保存压缩上下文，不能静默放行")

        session_id = str(payload.get("session_id") or "unknown")
        if not governance.context_status(agent_id, session_id)["saved"]:
            print(
                "结束前请按“当前任务、用户最新要求、已完成、验证与证据、已知问题与未验证项、关键路径、下一步”"
                "七个二级标题写入草稿，再调用 governance.py context-save 覆盖本功能身份的共享 latest.md。",
                file=sys.stderr,
            )
            return 2

        cleanup = governance.clean_auto(
            agent_id,
            execute=bool(governance.config.get("autoCleanOneTimeOnStop", True)),
        )
        if cleanup["errors"]:
            print("自主清理未完全成功，按失败关闭原则阻止结束：" + "；".join(item["path"] for item in cleanup["errors"]), file=sys.stderr)
            return 2
        return 0
    except Exception as error:
        print(f"工作树工作区收尾检查异常，按失败关闭原则阻止：{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
