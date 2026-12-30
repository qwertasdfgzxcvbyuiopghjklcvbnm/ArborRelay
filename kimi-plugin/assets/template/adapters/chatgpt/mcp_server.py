#!/usr/bin/env python3
"""Dependency-free local MCP server for the shared workspace governance core."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import sys
from typing import Any

HERE = Path(__file__).resolve().parent
IMPLEMENTATION = HERE.parent / "kimi" / "shared-workspace-governance" / "governance.py"
SPEC = importlib.util.spec_from_file_location("shared_workspace_mcp", IMPLEMENTATION)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Cannot load governance core")
CORE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CORE)

TOOLS = [
    ("workspace_status", "仅可信主 Agent 管理员可读取完整 registry、Agent 名册与一致性状态。", {}, []),
    ("workspace_check", "检查当前宿主绑定 Agent 对路径的读写权限。", {"path": "string", "operation": "string"}, ["path"]),
    ("workspace_read_policy", "申请修改普通文件的对内/对外读取策略，用户在原宿主确认后重试。", {"node": "string", "inbound": "boolean", "outbound": "boolean"}, ["node", "inbound", "outbound"]),
    ("workspace_read_policy_delegation", "主 Agent 可经用户确认委托下级节点的负责人修改本节点及子节点的普通读取策略。", {"node": "string", "member": "string", "enabled": "boolean"}, ["node", "member", "enabled"]),
    ("workspace_claim", "只有会话中首个明确表达工作区授权意图的可信提示词（不一定是聊天首句）明确授权并点名时，才能创建顶级工作区或共管同一顶级分支内的已有工作区。", {"name": "string", "platform": "string"}, ["name"]),
    ("workspace_create", "普通 Agent 仅当会话中首个明确表达工作区授权意图的可信提示词明确授权并点名新工作区时，才能建立下级分工作区；主 Agent 管理员可直接创建。", {"parent": "string", "name": "string"}, ["parent", "name"]),
    ("workspace_assign", "仅主 Agent 管理员可以将工作区分配给 Agent，或跨顶级分支调整 Agent 的工作区归属。", {"member": "string", "node": "string", "role": "string"}, ["member", "node"]),
    ("workspace_move_path", "在授权范围内移动、重命名或覆盖普通文件。", {"source": "string", "target": "string"}, ["source", "target"]),
    ("workspace_recycle", "把文件移入当前 Agent 自己的 bin。", {"path": "string"}, ["path"]),
    ("workspace_restore", "从当前 Agent 自己的 bin 恢复条目。", {"entry_id": "string"}, ["entry_id"]),
    ("workspace_context_load", "读取本功能最新共享压缩上下文。", {"function_id": "string"}, []),
    ("workspace_context_save", "用授权工作区中的草稿文件覆盖本功能最新共享上下文。", {"session_id": "string", "summary_path": "string"}, ["session_id", "summary_path"]),
]


def governance() -> Any:
    root = os.environ.get("WORKSPACE_ROOT") or CORE.discover_root(Path.cwd())
    return CORE.Governance(root)


def resolve_agent_id(gov: Any) -> str:
    session_id = (os.environ.get("WORKSPACE_HOST_SESSION_ID") or os.environ.get("WORKSPACE_SESSION_ID", "")).strip()
    bound = gov._identity_bindings().get(session_id, {}).get("agent_id") if session_id else None
    host_agent = os.environ.get("WORKSPACE_AGENT_ID", "").strip()
    if bound and host_agent and bound != host_agent:
        raise CORE.GovernanceError("宿主身份与已绑定会话身份冲突")
    agent_id = bound or host_agent
    if not agent_id:
        raise CORE.GovernanceError("MCP 宿主未提供可信 WORKSPACE_AGENT_ID 或已绑定 WORKSPACE_SESSION_ID；拒绝接受模型自报身份")
    return CORE.Governance.valid_agent(agent_id)


def definitions() -> list[dict[str, Any]]:
    result = []
    for name, description, properties, required in TOOLS:
        result.append({
            "name": name,
            "description": description,
            "inputSchema": {
                "type": "object", "properties": {key: {"type": value} for key, value in properties.items()},
                "required": required, "additionalProperties": False,
            },
        })
    return result


def call_tool(name: str, args: dict[str, Any]) -> Any:
    if "agent_id" in args:
        raise CORE.GovernanceError("Agent identity is host-bound and must not be supplied as a tool argument")
    gov = governance()
    agent_id = resolve_agent_id(gov)
    # This local adapter trusts the host-bound identity plus the host-only main marker.
    if agent_id in gov.main_ids and os.environ.get("WORKSPACE_MAIN_AGENT") == "1":
        gov.trusted_main_ids.add(agent_id)
    main_admin = gov.is_main(agent_id, True)
    if name == "workspace_status":
        if not main_admin:
            raise CORE.GovernanceError("只有可信主 Agent 管理员可以读取完整治理状态")
        return gov.status()
    if name == "workspace_check":
        allowed, reason, path = gov.check(agent_id, args["path"], args.get("operation", "write"))
        return {"allowed": allowed, "reason": reason, "path": os.fspath(path)}
    if name in {"workspace_read_policy", "workspace_read_policy_delegation"}:
        keys = ("inbound", "outbound") if name == "workspace_read_policy" else ("member", "enabled")
        session = os.environ.get("WORKSPACE_HOST_SESSION_ID") or os.environ.get("WORKSPACE_SESSION_ID", "")
        return gov.change_workspace_read_policy(agent_id, session, args["node"], {key: args[key] for key in keys})
    if name == "workspace_claim":
        return gov.claim(agent_id, args["name"], args.get("platform", "chatgpt"),
                         session_id=os.environ.get("WORKSPACE_HOST_SESSION_ID") or os.environ.get("WORKSPACE_SESSION_ID"))
    if name == "workspace_create":
        return gov.create_workspace(agent_id, args["parent"], args["name"], session_id=os.environ.get("WORKSPACE_HOST_SESSION_ID") or os.environ.get("WORKSPACE_SESSION_ID"))
    if name == "workspace_assign":
        if not main_admin:
            raise CORE.GovernanceError("只有可信主 Agent 管理员可以分配或重新分配工作区")
        return gov.assign(agent_id, args["member"], args["node"], args.get("role", "editor"), main=True)
    if name == "workspace_move_path":
        return gov.move_path(agent_id, args["source"], args["target"])
    if name == "workspace_recycle":
        return gov.recycle(agent_id, args["path"])
    if name == "workspace_restore":
        return gov.restore(agent_id, args["entry_id"])
    if name == "workspace_context_load":
        return gov.context_load(agent_id, args.get("function_id"))
    if name == "workspace_context_save":
        return gov.context_save(agent_id, args["session_id"], args["summary_path"])
    raise CORE.GovernanceError("Unknown tool")


def response(request_id: Any, result: Any = None, error: dict[str, Any] | None = None) -> dict[str, Any]:
    value = {"jsonrpc": "2.0", "id": request_id}
    if error is not None:
        value["error"] = error
    else:
        value["result"] = result
    return value


def handle(message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    request_id = message.get("id")
    if method == "initialize":
        return response(request_id, {
            "protocolVersion": message.get("params", {}).get("protocolVersion", "2025-03-26"),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "shared-workspace-governance"},
        })
    if method == "tools/list":
        return response(request_id, {"tools": definitions()})
    if method == "tools/call":
        params = message.get("params", {})
        try:
            result = call_tool(str(params.get("name", "")), params.get("arguments") or {})
            return response(request_id, {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "isError": False})
        except Exception as error:
            return response(request_id, {"content": [{"type": "text", "text": str(error)}], "isError": True})
    if method == "ping":
        return response(request_id, {})
    if request_id is not None:
        return response(request_id, error={"code": -32601, "message": "Method not found"})
    return None


def messages():
    stream = sys.stdin.buffer
    while True:
        line = stream.readline()
        if not line:
            return
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            length = int(stripped.split(b":", 1)[1].strip())
            while True:
                header = stream.readline()
                if header in {b"\r\n", b"\n", b""}:
                    break
            body = stream.read(length)
            if not body:
                return
            yield json.loads(body)
        else:
            yield json.loads(stripped)


def main() -> int:
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    for message in messages():
        result = handle(message)
        if result is not None:
            sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
