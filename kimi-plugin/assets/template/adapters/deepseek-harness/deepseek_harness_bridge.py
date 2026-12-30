#!/usr/bin/env python3
"""DeepSeek Harness bridge for ArborRelay shared-workspace governance.

The DSH Cordis plugin (``adapters/deepseek-harness/index.js``) listens to the
host's ``tools/pre-execute`` and ``tools/execute`` events and forwards one
normalized JSON payload per tool call to this bridge over stdin. The bridge:

* maps DSH tool names and argument shapes onto the canonical governance
  contract understood by ``decide_tool``;
* derives the calling Agent from the governance session binding
  (``.governance/state/identity-bindings.json``) instead of trusting any
  model-controllable payload field;
* injects the trusted main-Agent environment only when the *bound* identity is
  listed in ``mainAgentIds``, so a DSH session cannot promote itself;
* keeps the policy decision inside the single shared governance kernel instead
  of re-implementing authorization here.

Contract (stdin JSON, one object)::

    {
      "hook_event_name": "PreToolUse" | "Stop",
      "session_id": "<DSH session id (exec.agent.id)>",
      "workspace_root": "<governed product root>",
      "host_cwd": "<validated local cwd, or null for unbound pass-through>",
      "non_local_environment": false,
      "tool_name": "<exec.name>",
      "tool_input": { ... exec.arguments ... },
      "config": {"unboundSessionPolicy": "deny" | "pass-through"}
    }

stdout: one JSON object, always exit code 0::

    {"decision": "allow" | "deny", "reason": "...", "source": "..."}

Any malformed input, missing governance root or unexpected exception yields a
``deny`` decision (fail-closed). Unbound sessions are denied by default.
A ArborRelay-bound session must use a validated local cwd; a non-local
environment is denied. An operator may explicitly set
``unboundSessionPolicy=pass-through`` only when intentionally installing
the adapter in a mixed, non-dedicated profile; those unbound sessions are
outside ArborRelay governance and may pass through without a local cwd.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import sys
from typing import Any

CORE_RELATIVE = Path("adapters") / "kimi" / "shared-workspace-governance" / "governance.py"

# DSH tool name -> canonical governance tool name. Unknown tools stay unknown
# and are denied unless the shared kernel independently classifies them as
# read-only. Main-Agent administration does not bypass unknown-tool, credential,
# architecture, private-state or outbound-secret guards.
DSH_TOOL_ALIASES = {
    "read": "read",
    "read_image": "read",
    "read_file": "read",
    "write": "write",
    "write_file": "write",
    "edit": "edit",
    "multi_edit": "edit",
    "apply_patch": "apply_patch",
    "glob": "glob",
    "grep": "grep",
    "web_fetch": "webfetch",
    "web_search": "websearch",
    "skill": "skill",
    "todo_write": "todolist",
    "ask_user_question": "askuserquestion",
    "present": "generativeui",
}

# DSH tools whose argument names carry path information under a non-standard key.
DSH_PATH_KEYS = (
    "file_path", "filepath", "file", "filename", "directory", "folder",
    "workdir", "cwd", "path", "domain_path", "source_path", "target_path",
)


def _load_core(root: Path) -> Any:
    implementation = root / CORE_RELATIVE
    if not implementation.is_file():
        raise RuntimeError(f"governance core not found under {root}")
    spec = importlib.util.spec_from_file_location("worktree_dsh_governance", implementation)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load governance core: {implementation}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _bound_agent(root: Path, session_id: str) -> str:
    if not session_id:
        return ""
    bindings = _read_json(root / ".governance" / "state" / "identity-bindings.json")
    entry = bindings.get(session_id)
    if not isinstance(entry, dict):
        return ""
    return str(entry.get("agent_id") or "").strip()


def _main_agent_ids(root: Path) -> set[str]:
    config = _read_json(root / ".governance" / "config.json")
    values = config.get("mainAgentIds") or ["main"]
    return {str(value) for value in values if isinstance(value, str)}


def _normalize_tool(tool_name: str, tool_input: Any) -> tuple[str, dict[str, Any]]:
    raw_name = str(tool_name or "")
    data = dict(tool_input) if isinstance(tool_input, dict) else {}
    folded = raw_name.casefold()
    if folded == "working_directory":
        # Only Host operations may move a Session's working directory.
        return "working_directory", data
    if folded == "apply_patch" and "patch" not in data and isinstance(data.get("input"), str):
        # DSH's native apply_patch schema calls the patch body "input".
        data["patch"] = data["input"]
    canonical = DSH_TOOL_ALIASES.get(folded, raw_name)
    if not canonical:
        return "", data
    # Fill the canonical path key expected by the guard when the host used only
    # an alternate key (kept for forward compatibility with DSH schema renames).
    if "path" not in data:
        for key in DSH_PATH_KEYS:
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                data["path"] = value
                break
    return canonical, data


def _deny(reason: str, **extra: Any) -> dict[str, Any]:
    return {"decision": "deny", "reason": reason, "source": "arborrelay-governance", **extra}


def _is_unsafe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return True
    raw = value.strip()
    if raw.casefold().startswith("file://"):
        return True
    windows = PureWindowsPath(raw)
    if windows.drive and not windows.is_absolute():
        return True
    # A single-rooted Windows path (for example \\folder\\file) is relative
    # to the current drive, not to the authenticated Session cwd.
    if windows.root and not windows.is_absolute() and not Path(raw).is_absolute():
        return True
    return False


def _allow(reason: str, **extra: Any) -> dict[str, Any]:
    return {"decision": "allow", "reason": reason, "source": "arborrelay-governance", **extra}


def handle_payload(payload: dict[str, Any], core_module: Any | None = None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return _deny("DeepSeek Harness 桥接输入不是 JSON 对象")
    event_value = payload.get("hook_event_name") or payload.get("hookEventName")
    if not isinstance(event_value, str) or not event_value:
        return _deny("DeepSeek Harness 桥接缺少明确事件类型，按失败关闭原则阻止")
    event = event_value
    if event not in {"PreToolUse", "Stop"}:
        return _deny(
            "DeepSeek Harness 收到未验证或不支持的宿主事件；"
            "用户提示来源未获证明，普通 Agent 自助认领/创建保持禁用"
        )
    root_text = str(payload.get("workspace_root") or "").strip()
    if not root_text:
        return _deny("DeepSeek Harness 桥接缺少治理根路径，按失败关闭原则阻止")
    root = Path(root_text).expanduser().resolve()
    if not (root / ".governance" / "config.json").is_file():
        return _deny(f"未找到 ArborRelay 治理根：{root}")
    core = core_module or _load_core(root)
    governance = core.Governance(root)

    session_id = str(payload.get("session_id") or "").strip()
    if not session_id or session_id == "unknown":
        return _deny("DSH 会话编号缺失，按失败关闭原则阻止")
    if event == "Stop":
        return _allow("Stop 事件无需工作区守卫决策", session_id=session_id)

    bound_agent = _bound_agent(root, session_id)
    if not bound_agent:
        policy = str((payload.get("config") or {}).get("unboundSessionPolicy") or "deny")
        if policy != "pass-through":
            return _deny("会话未绑定到 ArborRelay Agent，默认 fail closed")
        return {
            "decision": "allow",
            "reason": "运维配置显式启用 pass-through；该会话不受 ArborRelay 治理",
            "source": "pass-through",
            "session_bound": False,
        }

    if payload.get("non_local_environment"):
        return _deny("ArborRelay-bound DSH Session selected a non-local execution environment")

    # The adapter obtains this value from the Host-owned
    # workingDirectory.ensure(exec.agent, exec.signal) service. Never fall back
    # to process.cwd(), the immutable Session header cwd, or model arguments.
    host_cwd_text = str(payload.get("host_cwd") or "").strip()
    if not host_cwd_text:
        return _deny("DSH 宿主未提供经 workingDirectory.ensure 验证的 Session cwd")
    host_cwd = Path(host_cwd_text).expanduser()
    if not host_cwd.is_absolute():
        return _deny("DSH 宿主 Session cwd 必须是绝对路径")
    host_cwd = Path(os.path.abspath(os.fspath(host_cwd)))
    try:
        host_cwd.relative_to(root)
    except ValueError:
        return _deny("DSH 宿主 Session cwd 位于 ArborRelay 治理根之外")
    if not host_cwd.is_dir() or governance._has_reparse(host_cwd, root):
        return _deny("DSH 宿主 Session cwd 不存在、不是目录或包含链接/重解析点")

    # The bound identity is trusted governance state; the host payload cannot
    # override it. Inject the environment the shared kernel expects so that the
    # main-Agent check inside `decide_tool` uses the bound identity only.
    os.environ["WORKSPACE_ROOT"] = str(root)
    os.environ["WORKSPACE_AGENT_ID"] = bound_agent
    os.environ["WORKSPACE_HOST_SESSION_ID"] = session_id
    if bound_agent in _main_agent_ids(root):
        os.environ["WORKSPACE_MAIN_AGENT"] = "1"
    else:
        os.environ.pop("WORKSPACE_MAIN_AGENT", None)

    tool_name, tool_input = _normalize_tool(payload.get("tool_name"), payload.get("tool_input"))
    raw_tool_name = str(payload.get("tool_name") or "").casefold()
    if raw_tool_name in {"pwsh", "bash", "powershell", "powershell_core", "cmd", "sh", "zsh", "shell", "terminal", "run_command", "execute_command"}:
        return _deny("DSH Shell remains disabled; a trusted cwd alone does not replace command-policy review")
    if raw_tool_name == "working_directory":
        return _deny("DSH working_directory is Host-owned; model-controlled directory changes are denied")
    if tool_name in {"read", "glob", "grep", "write", "edit", "apply_patch"}:
        if tool_name == "apply_patch":
            patch_text = tool_input.get("patch")
            if not isinstance(patch_text, str) or not patch_text.strip():
                return _deny("apply_patch 缺少有效补丁文本")
        else:
            path_value = tool_input.get("path")
            if isinstance(path_value, list):
                tool_input["paths"] = path_value
                tool_input.pop("path", None)
        # Reuse the shared kernel's path/patch extractor so nested multi-edit
        # payloads and every apply_patch target are checked, not just one key.
        path_values = core._POLICY_MODULE._path_values(tool_input)
        if not path_values:
            return _deny("文件读写/搜索/补丁必须提供明确目标路径")
        if any(_is_unsafe_relative_path(value) for value in path_values):
            return _deny("拒绝驱动器相对、根相对或 file URI 路径；相对路径必须相对于 Host Session cwd")
    normalized = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool_name,
        "tool_input": tool_input,
        "cwd": str(host_cwd),
        "session_id": session_id,
    }
    allowed, reason = core.decide_tool(governance, normalized)
    return {
        "decision": "allow" if allowed else "deny",
        "reason": reason,
        "agent_id": bound_agent,
        "session_bound": True,
        "source": "arborrelay-governance",
    }


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            raise ValueError("hook input must be a JSON object")
        result = handle_payload(payload)
    except Exception as error:  # noqa: BLE001 - fail closed on any bridge failure
        result = _deny(f"DeepSeek Harness 工作区守卫异常，按失败关闭原则阻止：{error}")
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
