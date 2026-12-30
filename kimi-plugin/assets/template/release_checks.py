#!/usr/bin/env python3
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
PERSONAL_PATTERNS = [
    r"(?i)github_pat_[A-Za-z0-9_]{20,}", r"(?i)gh[pousr]_[A-Za-z0-9]{20,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"[A-Za-z]:\\Users\\",
]
REMOVED_FEATURE_PATTERNS = [
    r"开机自启", r"自迭代", r"互评", r"权限申请", r"autoStart", r"auto_start",
    r"peerReview", r"peer_review", r"permission_request", r"boot_autostart",
]
REQUIRED = [
    "memory/memory_index.py", "memory/README.md", "skills/memory-recall/SKILL.md", "skills/proton-mail/SKILL.md",
    "AGENTS.md", "宪法.md", ".governance/config.json", ".governance/governance.py",
    ".governance/accounts/accounts.json", ".governance/accounts/credential-policy.json",
    ".governance/lcs", ".governance/lcs.md",
    ".governance/state/registry.json", "adapters/kimi/shared-workspace-governance/kimi.plugin.json",
    "adapters/kimi-code/DRIVER.md",
    "adapters/kimi/shared-workspace-governance/governance.py", "adapters/kimi/shared-workspace-governance/host_policy.py", "adapters/kimi/shared-workspace-governance/filesystem_ops.py", "adapters/kimi/shared-workspace-governance/authorization.py", "adapters/kimi/shared-workspace-governance/context_ops.py", "adapters/kimi/shared-workspace-governance/identity.py", "adapters/kimi/shared-workspace-governance/workspace_graph.py", "adapters/kimi/shared-workspace-governance/visualization.py",
    "adapters/deepseek-harness/package.json",
    "adapters/deepseek-harness/index.js", "adapters/deepseek-harness/deepseek_harness_bridge.py", "adapters/deepseek-harness/selftest.mjs", "adapters/deepseek-harness/README.md", "adapters/chatgpt/mcp_server.py", "adapters/chatgpt/remote_mcp_server.py", "adapters/chatgpt/README.md", "adapters/chatgpt/INSTALL_PROMPT.md", "adapters/chatgpt/remote/Dockerfile",
    "adapters/kimi-chat/README.md", "adapters/kimi-chat/INSTALL_PROMPT.md",
    "adapters/claude/WEB_MOBILE.md", "adapters/claude/INSTALL_PROMPT.md",
    "adapters/grok/WEB_MOBILE.md", "adapters/grok/INSTALL_PROMPT.md",
    "adapters/doubao/WEB_MOBILE.md", "adapters/doubao/INSTALL_PROMPT.md",
    "adapters/gemini/README.md", "adapters/gemini/INSTALL_PROMPT.md", "adapters/common/INSTALL_PROMPT.md", "LICENSE", ".qoder/settings.json",
    ".workbuddy-plugin/plugin.json", ".codex-plugin/plugin.json", "hooks/hooks.json", "mcp.json", ".mcp.json",
    "adapters/macos/settings.json", "adapters/harmony/settings.json",
    "adapters/claude/.claude-plugin/plugin.json", "adapters/claude/hooks/hooks.json", "adapters/claude/mcp.json",
    "adapters/gemini/gemini-extension.json", "adapters/gemini/hooks/hooks.json", "adapters/gemini/mcp.json",
    "adapters/grok/mcp.json", "adapters/zhipu/mcp.json", "adapters/doubao/mcp.json",
    "packaging/windows.json", "packaging/macos.json", "packaging/harmony.json", "packaging/linux.json",
    "adapters/linux/settings.json", "adapters/linux/mcp.json", "adapters/linux/DRIVER.md",
    "adapters/windows/settings.json", "adapters/windows/mcp.json", "adapters/windows/DRIVER.md",
]


def main() -> int:
    errors = []
    for relative in REQUIRED:
        if not (ROOT / relative).is_file():
            errors.append(f"缺少入口：{relative}")
    for path in ROOT.rglob("*"):
        if path.is_symlink() or (os_name_nt() and path.is_junction()):
            errors.append(f"发布目录不得包含链接：{path.relative_to(ROOT)}")
        if not path.is_file():
            continue
        if path.resolve() == Path(__file__).resolve():
            continue  # 检测词表本身不属于发布运行内容。
        if path.suffix.casefold() == ".json":
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except Exception as error:
                errors.append(f"JSON 无效：{path.relative_to(ROOT)}：{error}")
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for pattern in PERSONAL_PATTERNS + REMOVED_FEATURE_PATTERNS:
            if re.search(pattern, text.replace(r'C:\Users\Alice\private.txt', '<synthetic-path>') if path.name == 'CredentialBroker.cs' else text, re.IGNORECASE):
                errors.append(f"禁用内容 {pattern}：{path.relative_to(ROOT)}")
        if re.search(r'"(?:version|schema)"\s*:', text, re.IGNORECASE) and path.parent.name != "packaging" and path.name not in {"kimi.plugin.json", "remote_mcp_server.py"}:
            errors.append(f"当前草稿不得记录版本字段：{path.relative_to(ROOT)}")
    manifest = json.loads((ROOT / "release-manifest.json").read_text(encoding="utf-8"))
    dsh = manifest.get("platforms", {}).get("deepseek-harness", {})
    for relative in [
        "adapters/deepseek-harness/index.js",
        "adapters/deepseek-harness/deepseek_harness_bridge.py",
        "adapters/deepseek-harness/selftest.mjs",
        "adapters/deepseek-harness/README.md",
    ]:
        if not (ROOT / relative).is_file():
            errors.append(f"DSH adapter 缺少发布文件：{relative}")
    package = json.loads((ROOT / "adapters/deepseek-harness/package.json").read_text(encoding="utf-8"))
    packaged = set(package.get("files", []))
    for required in ["index.js", "deepseek_harness_bridge.py", "selftest.mjs", "README.md"]:
        if required not in packaged:
            errors.append(f"DSH npm bundle 未包含：{required}")
    if dsh.get("adapterVerified") and not (ROOT.parents[2] / "tests" / "test_deepseek_harness_adapter.py").is_file():
        errors.append("DSH adapterVerified 缺少进程级回归测试")
    registry = json.loads((ROOT / ".governance/state/registry.json").read_text(encoding="utf-8"))
    if registry.get("agents") != {} or registry.get("nodes") != {}:
        errors.append("登记簿不是空白")
    for relative in [".governance/agent-bins", ".governance/shared-context"]:
        if any((ROOT / relative).rglob("*")):
            errors.append(f"空白目录存在内容：{relative}")
    accounts_root = ROOT / ".governance/accounts"
    allowed_account_files = {"accounts.json", "credential-policy.json", "README.md"}
    for path in accounts_root.rglob("*"):
        if path.is_file() and path.name not in allowed_account_files:
            errors.append(f"账号目录含未允许文件：{path.relative_to(ROOT)}")
        if path.is_file() and path.name == "accounts.json":
            template = json.loads(path.read_text(encoding="utf-8"))
            for account in template.get("accounts", []):
                for field in ["username", "secret"]:
                    value = str(account.get(field, ""))
                    if value and not value.startswith("替换为"):
                        errors.append(f"账号模板含非占位秘密：{account.get('id', 'unknown')}/{field}")
    work_files = [path for path in (ROOT / "主工作区").rglob("*") if path.is_file() and path.name != ".gitkeep"]
    if work_files:
        errors.append("主工作区存在真实工作文件")
    result = {"ok": not errors, "errors": errors, "files": sum(1 for path in ROOT.rglob("*") if path.is_file())}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


def os_name_nt() -> bool:
    import os
    return os.name == "nt"


if __name__ == "__main__":
    raise SystemExit(main())
