#!/usr/bin/env python3
"""会话收尾硬约束：上下文未保存、身份未登记或清理失败均返回 2。"""


def main() -> int:
    try:
        import importlib.util
        import json
        import os
        from pathlib import Path
        import sys

        here = Path(__file__).resolve().parent
        implementation = here.parent / "governance.py"
        spec = importlib.util.spec_from_file_location("workspace_context_stop", implementation)
        if spec is None or spec.loader is None:
            raise RuntimeError("无法加载治理实现")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        payload = json.loads(sys.stdin.read() or "{}")
        if not isinstance(payload, dict):
            raise ValueError("钩子输入不是 JSON 对象")
        start = Path(str(payload.get("cwd") or here)).resolve()
        governance = module.Governance(module.discover_root(start))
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
                "七个二级标题写入授权工作区草稿，区分实现与验证并保留最新故障；再调用 governance.py context-save "
                "覆盖本功能身份的共享 latest.md。旧式简表会自动补齐未知栏目；不得写入秘密或完整对话。",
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
        import sys
        print(f"共享工作区收尾检查异常，按失败关闭原则阻止：{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
