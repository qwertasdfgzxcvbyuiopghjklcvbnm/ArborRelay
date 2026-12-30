#!/usr/bin/env python3
"""多级分工作区、共管、Agent 回收站、电脑接管与共享压缩上下文。

所有写入都收敛到授权分工作区；根目录内默认可读，账号密码等明确禁止项除外。
治理元数据只能由本模块修改。本模块是宿主工具调用的防误操作边界，不是独立操作系统沙箱。
"""
from __future__ import annotations

import argparse
import base64
import copy
import importlib.util
import datetime as dt
import hashlib
import http.client
import ipaddress
import json
import os
import re
import shlex
import socket
import ssl
import shutil
import sys
import time
import uuid
import urllib.request
from pathlib import Path, PurePath, PurePosixPath
from typing import Any

AGENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
PLATFORM_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
ENTRY_RE = re.compile(r"^[0-9T.Z-]+-[0-9a-f]{12}$")
INVALID_SEGMENT = set('<>:\u0022/\\|?*')
SHELL_TOOLS = {"bash", "shell", "powershell", "pwsh"}
READ_TOOLS = {
    "read", "readfile", "readmediafile", "grep", "glob", "websearch", "fetchurl", "webfetch",
    "todolist", "taskcreate", "taskupdate", "taskget", "askuserquestion", "skill", "tasklist", "taskoutput", "systemlist", "generativeui",
}
WRITE_TOOLS = {
    "write", "edit", "apply_patch", "writefile", "strreplacefile", "multiedit", "notebookedit", "create_file",
}
DELETE_TOOLS = {"delete", "delete_file", "remove_file", "erase_file"}
MOVE_TOOLS = {"move_file", "rename_file"}
VISUALIZATION_FILES = {"可视化.html", "可视化服务.js", "package.json", "启动可视化.cmd", "启动可视化.sh"}

ARCHITECTURE_ROOTS = {
    "adapters", "hooks", "tools", "packaging", ".github", "installer",
    "installers", "scripts", "subscriptions", "billing", "commercial",
    "commercialization", "docs", "kimi-plugin", "tests",
    ".qoder", ".workbuddy-plugin", ".codex-plugin",
}
ARCHITECTURE_ROOT_FILES = {
    "agents.md", "宪法.md", "法典.md", "authorization_model.md",
    "security_policy.md", "commercialization.md", "subscription_policy.md",
    "release-manifest.json", "release_checks.py", "license", "license.md",
    "privacy_policy_draft.md", "terms_of_service_draft.md",
    "governance_architecture.md", "security_review_25.md",
    "remediation_report.md", "platform_support.md", "remote_mcp_quickstart.md",
    "account_and_lifetime_edition.md", "business_edition.md",
    "business_go_to_market.md",
}
ARCHITECTURE_FILENAMES = {"agents.md", "宪法.md", "法典.md"}
SAFE_SHELL_COMMANDS = {"pwd", "ls", "cat", "head", "tail", "grep", "rg", "find", "which", "wc"}
SAFE_GOVERNANCE_COMMANDS = {
    "status", "verify", "check", "claim", "release", "create-workspace", "move-node", "move-path", "regroup", "delete-workspace", "uninstall-workspace",
    "recycle", "restore", "clean", "clean-auto", "download", "context-save", "context-load", "context-status",
}
BROWSER_READ_ACTIONS = {
    "navigate", "list_tabs", "find_tab", "snapshot", "read_page", "wait", "screenshot",
    "network", "back", "forward", "reload", "scroll",
}
MUTATING_TOOL_WORDS = {
    "create", "update", "delete", "remove", "move", "rename", "send", "submit", "publish",
    "set", "add", "install", "authenticate", "write", "edit", "run",
}
READ_TOOL_PREFIXES = ("search", "get", "list", "query", "read", "lookup", "resolve", "verify", "inspect", "preview")
ONE_TIME_DIRS = {".tmp", "tmp", ".one-shot", "one-shot", "一次性工作文件"}
LOG_DIRS = {"logs", ".logs", "log"}
CLEAN_EXCLUDED_DIRS = {"node_modules", ".git", ".svn", ".hg", "__pycache__"}
CLEAN_ACTIVE_FILES = {"wire.jsonl", "session-state.json", "kimi-code.log", ".projects-write-lock"}
SECRET_KEY_RE = re.compile(
    r"(?i)(password|passwd|pwd|secret|token|refresh[ _-]?token|access[ _-]?token|"
    r"auth[ _-]?token|cookie|authorization|credential|bearer|api[ _-]?key|"
    r"private[ _-]?key|client[ _-]?secret|access[ _-]?key|密码|口令|令牌|密钥)"
)
SECRET_VALUE_RE = re.compile(
    r"(?i)(?:"
    r"\bsk-[a-z0-9_-]{8,}"
    r"|\bsk_(?:live|test)_[a-z0-9]{16,}"
    r"|\bgh[pousr]_[a-z0-9_]{20,}"
    r"|\bgithub_pat_[a-z0-9_]{20,}"
    r"|\bxox[baprs]-[a-z0-9-]{10,}"
    r"|\bAIza[0-9a-z_-]{30,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\beyJ[a-z0-9_-]{10,}\.[a-z0-9_-]{10,}\.[a-z0-9_-]{10,}\b"
    r"|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
    r"|(?:password|passwd|pwd|secret|token|refresh[ _-]?token|access[ _-]?token|auth[ _-]?token|cookie|authorization|credential|bearer|api[ _-]?key|private[ _-]?key|client[ _-]?secret|access[ _-]?key|密码|口令|令牌|密钥)\s*[:=]\s*[^\s,;]+)"
)
MAX_OUTBOUND_SCAN_CHARS = 2 * 1024 * 1024
MAX_BASE64_SCAN_FRAGMENTS = 4096
MAX_BASE64_DECODED_BYTES = 2 * 1024 * 1024
CU_FORBIDDEN_RE = re.compile(
    r"(?i)(?:\brequire\s*\(|import\.meta|\bprocess\b|\bglobalThis\b|\bmodule\b|\bexports\b|"
    r"\bchild_process\b|\bnode:|\bfs\b|\bfetch\s*\(|\bXMLHttpRequest\b|\bWebSocket\b|"
    r"\bFormData\b|\bsendBeacon\b|\beval\s*\(|\bFunction\s*\(|js_add_node_module_dir)"
)


class GovernanceError(Exception):
    pass


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


CONTEXT_SECTIONS = ("当前任务", "用户最新要求", "已完成", "验证与证据", "已知问题与未验证项", "关键路径", "下一步")


def normalize_context_summary(summary: str) -> str:
    """把旧式简表恢复成接近系统压缩记录的固定结构，未知内容绝不补猜。"""
    if all(re.search(rf"(?m)^##\s+{re.escape(section)}\s*$", summary) for section in CONTEXT_SECTIONS):
        return summary
    return (
        "## 当前任务\n旧式摘要未单独记录；先依据已完成内容恢复，并向用户确认。\n\n"
        "## 用户最新要求\n旧式摘要未记录，不得猜测。\n\n"
        f"## 已完成\n{summary}\n\n"
        "## 验证与证据\n旧式摘要未提供证据；“已完成”不等于“已验证”。\n\n"
        "## 已知问题与未验证项\n旧式摘要未记录，继续工作前必须核实。\n\n"
        "## 关键路径\n旧式摘要未记录。\n\n"
        "## 下一步\n读取当前文件状态并向用户确认，不得凭旧摘要假定。"
    )


def inside(parent: Path, child: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _clear_overwrite_attributes(path: Path) -> int | None:
    if os.name != "nt" or not path.exists():
        return None
    import ctypes
    attributes = ctypes.windll.kernel32.GetFileAttributesW(str(path))
    if attributes == 0xFFFFFFFF:
        return None
    if attributes & 0x3 and not ctypes.windll.kernel32.SetFileAttributesW(str(path), attributes & ~0x3):
        raise GovernanceError(f"无法解除目标文件的隐藏或只读属性：{path}")
    return attributes


def _restore_overwrite_attributes(path: Path, attributes: int | None) -> None:
    if attributes is None:
        return
    import ctypes
    try:
        ctypes.windll.kernel32.SetFileAttributesW(str(path), attributes)
    except OSError:
        pass


def atomic_json(path: Path, value: Any) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    previous_attributes = _clear_overwrite_attributes(path)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        temp.write_text(text, encoding="utf-8")
        last_error: OSError | None = None
        for _ in range(5):
            try:
                os.replace(temp, path)
                last_error = None
                break
            except PermissionError as error:
                last_error = error
                time.sleep(0.1)
        if last_error is not None:
            raise last_error
    finally:
        temp.unlink(missing_ok=True)
        _restore_overwrite_attributes(path, previous_attributes)


def rename_with_retry(source: Path, target: Path) -> None:
    """处理 Windows 对新建目录的短暂占用；其他错误和最终失败照常抛出。"""
    for attempt in range(6):
        try:
            source.rename(target)
            return
        except PermissionError:
            if os.name != "nt" or attempt == 5:
                raise
            time.sleep(0.1 * (attempt + 1))


# Load filesystem lifecycle operations before defining Governance so the
# public facade can compose the service as a mixin without changing its API.
_FILESYSTEM_OPS_PATH = Path(__file__).with_name("filesystem_ops.py")
_FILESYSTEM_OPS_NAME = "_worktree_filesystem_ops_" + hashlib.sha256(str(_FILESYSTEM_OPS_PATH.resolve()).encode("utf-8")).hexdigest()[:12]
_FILESYSTEM_OPS_SPEC = importlib.util.spec_from_file_location(_FILESYSTEM_OPS_NAME, _FILESYSTEM_OPS_PATH)
if _FILESYSTEM_OPS_SPEC is None or _FILESYSTEM_OPS_SPEC.loader is None:
    raise RuntimeError("Cannot load ArborRelay filesystem operations")
_FILESYSTEM_OPS_MODULE = importlib.util.module_from_spec(_FILESYSTEM_OPS_SPEC)
sys.modules[_FILESYSTEM_OPS_NAME] = _FILESYSTEM_OPS_MODULE
_FILESYSTEM_OPS_SPEC.loader.exec_module(_FILESYSTEM_OPS_MODULE)
_FILESYSTEM_OPS_MODULE.bind(globals())
FilesystemOperationsMixin = _FILESYSTEM_OPS_MODULE.FilesystemOperationsMixin

_AUTHORIZATION_PATH = Path(__file__).with_name("authorization.py")
_AUTHORIZATION_NAME = "_worktree_authorization_" + hashlib.sha256(str(_AUTHORIZATION_PATH.resolve()).encode("utf-8")).hexdigest()[:12]
_AUTHORIZATION_SPEC = importlib.util.spec_from_file_location(_AUTHORIZATION_NAME, _AUTHORIZATION_PATH)
if _AUTHORIZATION_SPEC is None or _AUTHORIZATION_SPEC.loader is None:
    raise RuntimeError("Cannot load ArborRelay authorization module")
_AUTHORIZATION_MODULE = importlib.util.module_from_spec(_AUTHORIZATION_SPEC)
sys.modules[_AUTHORIZATION_NAME] = _AUTHORIZATION_MODULE
_AUTHORIZATION_SPEC.loader.exec_module(_AUTHORIZATION_MODULE)
_AUTHORIZATION_MODULE.bind(globals())
AuthorizationMixin = _AUTHORIZATION_MODULE.AuthorizationMixin


_CONTEXT_OPS_PATH = Path(__file__).with_name("context_ops.py")
_CONTEXT_OPS_NAME = "_worktree_context_ops_" + hashlib.sha256(str(_CONTEXT_OPS_PATH.resolve()).encode("utf-8")).hexdigest()[:12]
_CONTEXT_OPS_SPEC = importlib.util.spec_from_file_location(_CONTEXT_OPS_NAME, _CONTEXT_OPS_PATH)
if _CONTEXT_OPS_SPEC is None or _CONTEXT_OPS_SPEC.loader is None:
    raise RuntimeError("Cannot load ArborRelay context operations")
_CONTEXT_OPS_MODULE = importlib.util.module_from_spec(_CONTEXT_OPS_SPEC)
sys.modules[_CONTEXT_OPS_NAME] = _CONTEXT_OPS_MODULE
_CONTEXT_OPS_SPEC.loader.exec_module(_CONTEXT_OPS_MODULE)
_CONTEXT_OPS_MODULE.bind(globals())
ContextOperationsMixin = _CONTEXT_OPS_MODULE.ContextOperationsMixin


_IDENTITY_PATH = Path(__file__).with_name("identity.py")
_IDENTITY_NAME = "_worktree_identity_" + hashlib.sha256(str(_IDENTITY_PATH.resolve()).encode("utf-8")).hexdigest()[:12]
_IDENTITY_SPEC = importlib.util.spec_from_file_location(_IDENTITY_NAME, _IDENTITY_PATH)
if _IDENTITY_SPEC is None or _IDENTITY_SPEC.loader is None:
    raise RuntimeError("Cannot load ArborRelay identity module")
_IDENTITY_MODULE = importlib.util.module_from_spec(_IDENTITY_SPEC)
sys.modules[_IDENTITY_NAME] = _IDENTITY_MODULE
_IDENTITY_SPEC.loader.exec_module(_IDENTITY_MODULE)
_IDENTITY_MODULE.bind(globals())
IdentityMixin = _IDENTITY_MODULE.IdentityMixin


_WORKSPACE_GRAPH_PATH = Path(__file__).with_name("workspace_graph.py")
_WORKSPACE_GRAPH_NAME = "_worktree_workspace_graph_" + hashlib.sha256(str(_WORKSPACE_GRAPH_PATH.resolve()).encode("utf-8")).hexdigest()[:12]
_WORKSPACE_GRAPH_SPEC = importlib.util.spec_from_file_location(_WORKSPACE_GRAPH_NAME, _WORKSPACE_GRAPH_PATH)
if _WORKSPACE_GRAPH_SPEC is None or _WORKSPACE_GRAPH_SPEC.loader is None:
    raise RuntimeError("Cannot load ArborRelay workspace graph module")
_WORKSPACE_GRAPH_MODULE = importlib.util.module_from_spec(_WORKSPACE_GRAPH_SPEC)
sys.modules[_WORKSPACE_GRAPH_NAME] = _WORKSPACE_GRAPH_MODULE
_WORKSPACE_GRAPH_SPEC.loader.exec_module(_WORKSPACE_GRAPH_MODULE)
_WORKSPACE_GRAPH_MODULE.bind(globals())
WorkspaceGraphMixin = _WORKSPACE_GRAPH_MODULE.WorkspaceGraphMixin


class Governance(FilesystemOperationsMixin, AuthorizationMixin, ContextOperationsMixin, IdentityMixin, WorkspaceGraphMixin):
    def __init__(self, root: Path | str):
        self.root = Path(root).resolve()
        self.gov = self.root / ".governance"
        self.state = self.gov / "state"
        self.registry_file = self.state / "registry.json"
        self.identity_file = self.state / "identity-bindings.json"
        self.audit_file = self.state / "audit.jsonl"
        self.config_file = self.gov / "config.json"
        self.config = self._load_config()
        self.work_root = self.root / self.config.get("workspaceFolder", "主工作区")
        self.bins_root = self.gov / "agent-bins"
        self.context_root = self.gov / "shared-context"
        self.main_ids = set(self.config.get("mainAgentIds", ["main"]))
        # Populated only by adapters after authenticating a trusted principal (for example, a bearer-token map).
        self.trusted_main_ids: set[str] = set()

    def _load_config(self) -> dict[str, Any]:
        if not self.config_file.exists():
            return {}
        value = json.loads(self.config_file.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise GovernanceError("config.json 必须是对象")
        return value

    @staticmethod
    def _empty_registry() -> dict[str, Any]:
        return {"agents": {}, "nodes": {}}

    def _load_registry(self) -> dict[str, Any]:
        if not self.registry_file.exists() and not self.registry_file.is_symlink():
            return self._empty_registry()
        if self._has_reparse(self.registry_file, self.root) or not self.registry_file.is_file():
            raise GovernanceError("registry.json 包含链接或不是普通文件，已停止读取")
        try:
            registry_stat = self.registry_file.stat(follow_symlinks=False)
        except OSError as error:
            raise GovernanceError("registry.json 元数据不可读取，已停止读取") from error
        if registry_stat.st_nlink > 1:
            raise GovernanceError("registry.json 存在硬链接别名，已停止读取")
        value = json.loads(self.registry_file.read_text(encoding="utf-8"))
        if not isinstance(value.get("agents"), dict) or not isinstance(value.get("nodes"), dict):
            raise GovernanceError("registry.json 结构损坏，已停止写入")
        self._validate_registry(value)
        return value

    def _lock(self, target: Path | None = None):
        governance = self

        class Lock:
            def __enter__(self):
                governance.state.mkdir(parents=True, exist_ok=True)
                if target is None:
                    lock_path = governance.state / "registry.lock"
                else:
                    lock_key = hashlib.sha256(os.path.abspath(os.fspath(target)).encode("utf-8")).hexdigest()
                    lock_path = governance.state / f"state-{lock_key}.lock"
                self.handle = lock_path.open("a+b")
                self.handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
                # Initialize the lock byte only after acquiring the OS lock.
                # Writing it before locking races when concurrent Windows threads
                # create the same per-state lock file for the first time.
                if os.fstat(self.handle.fileno()).st_size == 0:
                    self.handle.seek(0)
                    self.handle.write(b"\0")
                    self.handle.flush()
                self.handle.seek(0)
                return self

            def __exit__(self, *_):
                self.handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
                self.handle.close()

        return Lock()

    def _audit(self, event: str, agent_id: str, **fields: Any) -> None:
        if event in {"claim", "register_agent", "assign", "create_workspace", "release", "move_node", "regroup", "delete_workspace"}:
            self._sync_visualizers()
        self.state.mkdir(parents=True, exist_ok=True)
        record = {"at": utcnow(), "event": event, "agent_id": agent_id, **fields}
        with self._lock(self.audit_file):
            fd = os.open(self.audit_file, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
            try:
                os.write(fd, (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
            finally:
                os.close(fd)

    @staticmethod
    def valid_agent(agent_id: str) -> str:
        if not AGENT_RE.fullmatch(agent_id or ""):
            raise GovernanceError("Agent 编号须为 1–64 位字母、数字、点、下划线或连字符")
        return agent_id

    @staticmethod
    def valid_platform(platform: str) -> str:
        if not PLATFORM_RE.fullmatch(platform or ""):
            raise GovernanceError("平台标识无效")
        return platform

    @staticmethod
    def valid_segment(name: str) -> str:
        value = (name or "").strip()
        if not value or value in {".", ".."} or len(value) > 80:
            raise GovernanceError("分工作区名称无效")
        if any(ord(c) < 32 or c in INVALID_SEGMENT for c in value) or value.endswith((" ", ".")):
            raise GovernanceError("分工作区名称含非法字符")
        return value

    def valid_node_id(self, node_id: str) -> str:
        normalized = (node_id or "").replace("\\", "/").strip("/")
        if not normalized or normalized.startswith("../") or "/../" in normalized:
            raise GovernanceError("节点路径无效")
        parts = normalized.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise GovernanceError("节点路径无效")
        return "/".join(self.valid_segment(part) for part in parts)

    def _canonical(self, raw: Path | str, base: Path | None = None) -> Path:
        path = Path(raw)
        if not path.is_absolute():
            path = (base or self.root) / path
        return Path(os.path.abspath(os.fspath(path)))

    def _has_reparse(self, path: Path, root: Path | None = None) -> bool:
        path = Path(os.path.abspath(os.fspath(path)))
        # ArborRelay paths are bounded by the project root. Main-Agent paths outside
        # the project must still reject symlink/junction ancestors, otherwise a
        # harmless-looking alias can expose a credential or redirect a write.
        boundary = root or (self.root if inside(self.root, path) else Path(path.anchor))
        current = path
        while inside(boundary, current):
            try:
                if current.is_symlink() or (os.name == "nt" and current.is_junction()):
                    return True
                if os.name == "nt" and current.lstat().st_file_attributes & 0x400:
                    return True
            except (FileNotFoundError, AttributeError):
                pass
            if current == boundary:
                break
            current = current.parent
        return False

    def is_architecture_path(self, path: Path | str) -> bool:
        """Protect ArborRelay enforcement and policy files from every runtime Agent."""
        lexical = self._canonical(path)
        try:
            candidates = (lexical, lexical.resolve(strict=False))
            for candidate in candidates:
                try:
                    relative = candidate.relative_to(self.root)
                except ValueError:
                    continue
                parts = tuple(part.casefold() for part in relative.parts)
                if not parts:
                    continue
                if parts[0] in ARCHITECTURE_ROOTS:
                    return True
                if parts[-1] in ARCHITECTURE_FILENAMES:
                    return True
                if len(parts) == 1 and parts[0] in ARCHITECTURE_ROOT_FILES:
                    return True
            return self._is_architecture_hardlink_alias(candidates[-1])
        except (OSError, RuntimeError, ValueError):
            return True

    def _is_architecture_hardlink_alias(self, path: Path) -> bool:
        try:
            candidate_stat = path.stat(follow_symlinks=False)
        except OSError:
            return False
        if candidate_stat.st_nlink <= 1 or not path.is_file():
            return False
        visited = 0
        def raise_walk_error(error: OSError) -> None:
            raise error

        for root_name in ARCHITECTURE_ROOTS:
            root = self.root / root_name
            try:
                root.lstat()
            except FileNotFoundError:
                continue
            except OSError:
                return True
            if self._has_reparse(root, self.root) or not root.is_dir():
                return True
            try:
                for parent, directories, files in os.walk(root, followlinks=False, onerror=raise_walk_error):
                    parent_path = Path(parent)
                    directories[:] = [
                        name for name in directories
                        if not (parent_path / name).is_symlink()
                        and not self._has_reparse(parent_path / name, root)
                    ]
                    for name in files:
                        visited += 1
                        if visited > 100000:
                            return True
                        protected = parent_path / name
                        if protected.is_symlink() or self._has_reparse(protected, root):
                            continue
                        try:
                            protected_stat = protected.stat(follow_symlinks=False)
                        except OSError:
                            return True
                        if (protected.is_file() and protected_stat.st_nlink > 1
                                and os.path.samestat(candidate_stat, protected_stat)):
                            return True
            except OSError:
                return True
        try:
            top_level_entries = list(self.root.iterdir())
        except OSError:
            return True
        for protected in top_level_entries:
            if protected.name.casefold() not in ARCHITECTURE_ROOT_FILES:
                continue
            try:
                protected_stat = protected.stat(follow_symlinks=False)
                if (protected.is_file() and protected_stat.st_nlink > 1
                        and os.path.samestat(candidate_stat, protected_stat)):
                    return True
            except OSError:
                return True
        return False

    def _is_credential_hardlink_alias(self, path: Path) -> bool:
        """Fail closed when a readable-looking file aliases a protected credential."""
        try:
            candidate_stat = path.stat(follow_symlinks=False)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        if candidate_stat.st_nlink <= 1 or not path.is_file():
            return False

        visited = 0

        def raise_walk_error(error: OSError) -> None:
            raise error

        for secret_root in self._secret_roots():
            try:
                secret_root.lstat()
            except FileNotFoundError:
                continue
            except OSError:
                return True
            if self._has_reparse(secret_root) or not secret_root.is_dir():
                return True
            try:
                for parent, directories, files in os.walk(
                    secret_root, followlinks=False, onerror=raise_walk_error
                ):
                    parent_path = Path(parent)
                    for directory in list(directories):
                        visited += 1
                        protected_dir = parent_path / directory
                        if visited > 100000:
                            return True
                        if protected_dir.is_symlink() or self._has_reparse(protected_dir, secret_root):
                            return True
                    for name in files:
                        visited += 1
                        protected = parent_path / name
                        if visited > 100000:
                            return True
                        if protected.is_symlink() or self._has_reparse(protected, secret_root):
                            return True
                        try:
                            protected_stat = protected.stat(follow_symlinks=False)
                        except OSError:
                            return True
                        if (
                            protected.is_file()
                            and protected_stat.st_nlink > 1
                            and os.path.samestat(candidate_stat, protected_stat)
                        ):
                            return True
            except OSError:
                return True
        return False

    def is_credential_file(self, path: Path) -> bool:
        """Identify private files under in-root and external credential locations.

        Configured roots may be absolute (for example, a user-managed secret
        directory outside the project). Symlink/reparse rejection is performed
        separately by _has_reparse before any access.
        """
        path = Path(os.path.abspath(os.fspath(path)))
        safe_metadata = {
            "readme.md", "credential-policy.json", "credential-policy.example.json",
            ".env.example", ".env.sample", ".env.template",
            "credentials.example.json", "secrets.example.json", "token.example.json",
        }
        private_directories = {
            "账号密码", "account", "accounts", "credentials", "secrets", "private",
            "private-credentials", "token", "tokens", "auth", "authentication",
            ".ssh", ".aws", ".azure", ".gcloud", ".docker", ".kube", ".terraform", "ssh", "gcloud",
        }
        private_names = {
            ".netrc", ".git-credentials", ".npmrc", "credentials.json", "secrets.json",
            "token.json", "cookies.txt", "client_secret.json", "service-account.json",
            "service-account-key.json", "oauth_client.json", "client_secrets.json",
            "private_key.pem", "private-key.pem", "id_rsa", "id_rsa.pem", "id_ed25519",
            "id_ed25519.pem", "id_ecdsa", "id_ecdsa.pem", "id_dsa",
        }

        # Explicitly configured roots get only the narrow, one-level metadata
        # exception. A README inside .ssh or an unconfigured credentials folder
        # remains private; the exception must not mask the parent directory.
        configured = ["accounts", ".governance/accounts", "账号密码"]
        configured_raw = self.config.get("credentialDirectories", [])
        if isinstance(configured_raw, list):
            configured.extend(item for item in configured_raw if isinstance(item, str) and item.strip())
        for raw_root in dict.fromkeys(configured):
            secret_root = Path(raw_root).expanduser()
            if not secret_root.is_absolute():
                secret_root = self.root / secret_root
            secret_root = Path(os.path.abspath(os.fspath(secret_root)))
            try:
                under = path.relative_to(secret_root)
            except ValueError:
                continue
            if not under.parts:
                return True
            if len(under.parts) == 1 and under.name.casefold() in safe_metadata:
                # Safe documentation names are not an exemption for hard-linked
                # secret contents under a harmless filename.
                return self._is_credential_hardlink_alias(path)
            return True

        name = path.name.casefold()
        parts = {part.casefold() for part in path.parts}
        if name in private_names or parts.intersection(private_directories):
            return True
        if name.startswith(".env") and name not in {".env.example", ".env.sample", ".env.template"}:
            return True
        if Path(name).suffix in {".p12", ".pfx", ".key", ".p8", ".jks", ".keystore"}:
            return True

        try:
            relative = path.relative_to(self.root)
        except ValueError:
            relative = None
        if relative is not None and relative.as_posix() == ".governance/accounts/accounts.json":
            return True
        return self._is_credential_hardlink_alias(path)

    def _is_governance_hardlink_alias(self, path: Path) -> bool:
        """Detect aliases to files in the protected governance directory."""
        try:
            candidate_stat = path.stat(follow_symlinks=False)
        except FileNotFoundError:
            return False
        except OSError:
            return True
        if candidate_stat.st_nlink <= 1 or not path.is_file():
            return False

        protected_root = self.gov
        try:
            protected_root.lstat()
        except FileNotFoundError:
            return False
        except OSError:
            return True
        if self._has_reparse(protected_root, self.root) or not protected_root.is_dir():
            return True

        visited = 0

        def raise_walk_error(error: OSError) -> None:
            raise error

        try:
            for parent, directories, files in os.walk(
                protected_root, followlinks=False, onerror=raise_walk_error
            ):
                parent_path = Path(parent)
                for directory in list(directories):
                    visited += 1
                    protected_dir = parent_path / directory
                    if visited > 100000:
                        return True
                    if protected_dir.is_symlink() or self._has_reparse(protected_dir, protected_root):
                        return True
                for name in files:
                    visited += 1
                    protected = parent_path / name
                    if visited > 100000:
                        return True
                    if protected.is_symlink() or self._has_reparse(protected, protected_root):
                        return True
                    try:
                        protected_stat = protected.stat(follow_symlinks=False)
                    except OSError:
                        return True
                    if (
                        protected.is_file()
                        and protected_stat.st_nlink > 1
                        and os.path.samestat(candidate_stat, protected_stat)
                    ):
                        return True
        except OSError:
            return True
        return False

    def is_governance_private_path(self, raw_path: Path | str, base: Path | None = None) -> bool:
        """Return whether a path exposes internal governance configuration or state."""
        path = self._canonical(raw_path, base)
        if path == self.config_file or inside(self.state, path):
            return True
        try:
            resolved = path.resolve(strict=False)
            resolved_config = self.config_file.resolve(strict=False)
            resolved_state = self.state.resolve(strict=False)
        except (OSError, RuntimeError):
            return True
        if resolved == resolved_config or inside(resolved_state, resolved):
            return True
        return self._is_governance_hardlink_alias(resolved)

    def check(self, agent_id: str, raw_path: Path | str, operation: str = "write",
              main: bool = False, base: Path | None = None) -> tuple[bool, str, Path]:
        self.valid_agent(agent_id)
        path = self._canonical(raw_path, base)
        if operation == "read":
            if self.is_credential_file(path):
                return False, "账号密码及明确配置的凭据文件只能由用户或凭据守卫读取", path
            # Raw governance state includes immutable first authorization-intent prompts, identity bindings,
            # authorization approvals and audit records. Expose supported summaries
            # through governance APIs instead of generic file tools.
            if self.is_governance_private_path(path):
                return False, "治理配置与内部状态只能通过受控治理接口访问", path
            if self.is_architecture_path(path):
                return False, "ArborRelay 基础架构、核心规则与商业限制属于开发者保护对象，Agent 不得读取", path
            if self._has_reparse(path):
                return False, "读取路径包含符号链接或重解析点，已拒绝", path
            boundary = self._workspace_read_boundary(agent_id, path)
            if boundary:
                return False, boundary, path
            if self.is_main(agent_id, main):
                return True, "主 Agent 只读豁免", path
            if not inside(self.root, path):
                policy = self.qoder_tool_policy(agent_id)
                for raw_root in (policy or {}).get("additionalReadRoots", []):
                    root = self._canonical(raw_root)
                    if inside(root, path):
                        if self._has_reparse(path, root):
                            return False, "附加只读目录含链接或重解析点，已拒绝", path
                        return True, f"附加只读目录 {root} 内允许", path
                return False, f"普通 Agent 只能读取 {self.root.name} 目录内的内容；目录外读取拒绝", path
            return True, f"{self.root.name} 目录内默认可读；认领与分支仅限制写入", path
        # Credentials remain protected from writes, overwrites, moves and downloads.
        # Otherwise a denied secret could be renamed into an ordinary readable path.
        if self.is_credential_file(path):
            return False, "凭据文件只能由用户或凭据守卫管理，禁止写入、覆盖、移动或下载", path
        if self.is_architecture_path(path):
            return False, "ArborRelay 基础架构、核心规则与商业限制只能由开发者通过受控维护流程修改", path
        # No Agent, including the main administrator, may mutate governance
        # configuration/state through generic filesystem tools. This also blocks
        # hard-link aliases outside .governance, not only lexical paths under it.
        if self.is_governance_private_path(path):
            return False, "治理配置与内部状态只能通过受控治理接口修改", path
        if self._has_reparse(path):
            return False, "写入路径包含符号链接或重解析点，已拒绝", path
        if self.is_main(agent_id, main):
            return True, "主 Agent 豁免", path
        if operation not in {"write", "download", "move"}:
            return False, "未知操作", path
        registry = self._load_registry()
        if len(self._agent_worktree_nodes(registry, agent_id)) > 1:
            return False, "Agent 存在多个直接负责工作区，须由主 Agent 清理登记簿后才能写入", path
        if not inside(self.root, path):
            policy = self.qoder_tool_policy(agent_id)
            for raw_root in (policy or {}).get("additionalWriteRoots", []):
                root = self._canonical(raw_root)
                if inside(root, path):
                    relative = path.relative_to(root)
                    if ".governance" in relative.parts or path.name in VISUALIZATION_FILES:
                        return False, "附加写入目录中的治理文件不可写", path
                    if self._has_reparse(path, root):
                        return False, "附加写入目录含链接或重解析点，已拒绝", path
                    return True, f"附加写入目录 {root} 内允许", path
            return False, "普通 Agent 只能写入、下载或移动到授权分工作区", path
        if not inside(self.work_root, path) or path == self.work_root:
            return False, "管理区、主工作区根目录和其他位置不可写", path
        if ".workspace" in path.relative_to(self.work_root).parts:
            return False, "节点元数据只能由治理命令修改", path
        node_id = self._nearest_node(registry, path)
        if not node_id:
            return False, "目标不在已登记分工作区内", path
        role = self._role(registry, agent_id, node_id)
        if role is None:
            return False, "不能写入上级、旁支或未认领分工作区", path
        if path.name == "法典.md" and role != "worktree":
            return False, "只有节点管理者或其上级可以修改法典", path
        if path.name in VISUALIZATION_FILES:
            return False, "可视化程序只能由治理核心自动生成和刷新", path
        if self._has_reparse(path):
            return False, "路径含链接或重解析点，已拒绝", path
        return True, f"允许以 {role} 身份写入 {node_id}", path

    def require_write(self, agent_id: str, path: Path | str, operation: str = "write") -> Path:
        ok, reason, resolved = self.check(agent_id, path, operation)
        if not ok:
            self._audit("deny", agent_id, operation=operation, path=os.fspath(resolved), reason=reason)
            raise GovernanceError(reason)
        return resolved

    def change_workspace_read_policy(
        self, actor: str, session_id: str, node_id: str, change: dict[str, Any],
    ) -> dict[str, Any]:
        """Apply one content-specific directive from the genuine bound host session."""
        node_id = self.valid_node_id(node_id)
        delegation = set(change) == {"member", "enabled"}
        if delegation:
            member = self.valid_agent(change["member"])
            if type(change["enabled"]) is not bool:
                raise GovernanceError("委托开关必须是布尔值")
        elif set(change) != {"inbound", "outbound"} or any(type(value) is not bool for value in change.values()):
            raise GovernanceError("只接受自治读取边界的两个布尔值")

        with self._lock():
            if not session_id or self._identity_bindings().get(session_id, {}).get("agent_id") != actor:
                raise GovernanceError("修改自治读取策略需要已绑定的真实宿主会话")
            registry = self._load_registry()
            actual = self._node_key(registry, node_id)
            if not actual:
                raise GovernanceError("目标工作区未登记")
            path = self._node_path(actual)
            if not path.is_dir() or self._has_reparse(path):
                raise GovernanceError("目标工作区必须是原始物理目录")
            node = registry["nodes"][actual]
            owners = {owner for owner, role in node["members"].items() if role == "worktree"}
            own = self._agent_worktree_nodes(registry, actor)
            if self.is_main(actor):
                # A main Agent's role never grants edits to its own workspace policy.
                subordinates = self._subordinates(registry, actor)
                if actual.casefold() in own or not owners.intersection(subordinates):
                    raise GovernanceError("主 Agent 只能更改已明确绑定为下级的工作区策略")
                if delegation and (member not in subordinates or member not in owners):
                    raise GovernanceError("只能委托该下级节点的现任负责人")
            else:
                if delegation or len(own) != 1:
                    raise GovernanceError("只有可信主 Agent 可委托；普通 Agent 必须负责一个工作区")
                home = self._node_key(registry, next(iter(own)))
                if (not home or actor not in registry["nodes"][home].get("read_policy_delegates", [])
                        or not inside(self._node_path(home), path)):
                    raise GovernanceError("普通 Agent 缺少所属工作区与下级范围的自治策略委托")

            before = node.get("read_policy_nonce") or node.get("created_at")
            payload = json.dumps([actor, session_id, actual, before, change], ensure_ascii=False, sort_keys=True)
            proof = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            description = json.dumps(change, ensure_ascii=False, sort_keys=True)
            phrase = f"确认自治守卫 {json.dumps(actual, ensure_ascii=False)} {description} {proof}"
            if self.host_prompt(session_id).strip() != phrase:
                return {"applied": False, "workspace": actual, "requested": change, "confirmation": phrase}

            if delegation:
                delegates = set(node.get("read_policy_delegates", []))
                if change["enabled"]:
                    delegates.add(member)
                else:
                    delegates.discard(member)
                node["read_policy_delegates"] = sorted(delegates)
            else:
                node["read_policy"] = dict(change)
            node["read_policy_nonce"] = uuid.uuid4().hex
            self._validate_registry(registry)
            atomic_json(self.registry_file, registry)
        self._audit("workspace_read_policy_changed", actor, node=actual, delegation=delegation)
        return {"applied": True, "workspace": actual}

    def write_text_guarded(self, agent_id: str, raw_path: Path | str, content: str,
                           operation: str = "write", max_bytes: int | None = None) -> dict[str, Any]:
        """Authorize and atomically replace a text file under the registry lock.

        Holding the registry lock across the permission check and replacement prevents
        a concurrent reassignment/release from revoking authority between those steps.
        This is still an application-level guard, not an OS sandbox or protection from
        a hostile local process racing filesystem components.
        """
        if not isinstance(content, str):
            raise GovernanceError("写入内容必须是 UTF-8 文本")
        encoded = content.encode("utf-8")
        if max_bytes is not None and len(encoded) > max_bytes:
            raise GovernanceError(f"文本内容超过 {max_bytes} 字节限制")
        resolved = self._canonical(raw_path)
        with self._lock():
            ok, reason, resolved = self.check(agent_id, resolved, operation)
            if not ok:
                self._audit("deny", agent_id, operation=operation, path=os.fspath(resolved), reason=reason)
                raise GovernanceError(reason)
            if self._has_reparse(resolved):
                raise GovernanceError("写入路径包含符号链接或重解析点，已拒绝")
            if resolved.exists() and resolved.is_dir():
                raise GovernanceError("目标路径是目录")
            resolved.parent.mkdir(parents=True, exist_ok=True)
            if self._has_reparse(resolved):
                raise GovernanceError("写入路径在创建父目录后出现链接或重解析点，已拒绝")
            atomic_text(resolved, content)
        self._audit("guarded_write", agent_id, operation=operation,
                    path=os.fspath(resolved), bytes=len(encoded))
        return {"written": True, "path": os.fspath(resolved), "bytes": len(encoded)}

    def _agent_bin(self, agent_id: str) -> Path:
        return self.bins_root / agent_id / "bin"

    def _ensure_agent(self, registry: dict[str, Any], agent_id: str, function_id: str | None = None,
                      platform: str = "unknown", worktree_id: str | None = None) -> dict[str, Any]:
        self.valid_agent(agent_id)
        self.valid_platform(platform)
        function_id = function_id or agent_id
        self.valid_agent(function_id)
        record = registry["agents"].get(agent_id)
        if record:
            return record
        record = {
            "function_id": function_id, "platform": platform, "worktree_id": worktree_id,
            "created_at": utcnow(),
        }
        registry["agents"][agent_id] = record
        self._agent_bin(agent_id).mkdir(parents=True, exist_ok=True)
        return record

    def _marker(self, node_id: str, node: dict[str, Any]) -> dict[str, Any]:
        return {"id": node_id, "parent": self._parent_id(node_id), "members": node["members"], "updated_at": utcnow()}

    def _write_marker(self, node_id: str, node: dict[str, Any]) -> None:
        # 兼容既有调用：节点元数据只存中央登记簿，不再创建 .workspace。
        return None

    def _archive_legacy_workspace(self, node_id: str) -> None:
        legacy = self._node_path(node_id) / ".workspace"
        if not legacy.exists():
            return
        target = self.state / "legacy-workspace-markers" / node_id.replace("/", "__")
        if target.exists():
            target = target.with_name(target.name + "-" + uuid.uuid4().hex[:8])
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(os.fspath(legacy), os.fspath(target))

    def _sync_visualizers(self, registry: dict[str, Any] | None = None) -> None:
        registry = registry or self._load_registry()
        for node_id in registry["nodes"]:
            self._archive_legacy_workspace(node_id)
        candidates = (
            Path(__file__).with_name("visualization.py"),
            self.root / ".governance" / "plugin-sources" / "personal" / "study-workspace-governance" / "visualization.py",
            self.root / "adapters" / "kimi" / "shared-workspace-governance" / "visualization.py",
        )
        module_path = next((path for path in candidates if path.is_file()), None)
        if module_path is None:
            raise GovernanceError("无法找到可视化生成器")
        spec = importlib.util.spec_from_file_location("workspace_visualization", module_path)
        if spec is None or spec.loader is None:
            raise GovernanceError("无法加载可视化生成器")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.sync_visualizers(self, registry)

    def _create_node(self, registry: dict[str, Any], node_id: str, members: dict[str, str]) -> None:
        if self._node_key(registry, node_id):
            raise GovernanceError("同名节点已存在")
        parent = self._parent_id(node_id)
        if parent and not self._node_key(registry, parent):
            raise GovernanceError("父节点不存在")
        path = self._node_path(node_id)
        if path.exists() and (not path.is_dir() or self._has_reparse(path)):
            raise GovernanceError("节点位置不是普通目录")
        path.mkdir(parents=True, exist_ok=True)
        node = {"members": members, "created_at": utcnow()}
        registry["nodes"][node_id] = node
        self._write_marker(node_id, node)

    def claim(self, agent_id: str, name: str, platform: str = "unknown", session_id: str | None = None) -> dict[str, Any]:
        admin = self.is_main(agent_id, True)
        if agent_id in self.main_ids and not admin:
            raise GovernanceError("普通 Agent 绝对禁止认领主 Agent；主身份只能由可信宿主确认")
        requested_name = self.valid_node_id(name)
        session_id = session_id or os.environ.get("WORKSPACE_HOST_SESSION_ID") or os.environ.get("WORKSPACE_SESSION_ID")
        if not session_id and not admin:
            raise GovernanceError("认领或创建工作区必须有宿主提供的真实会话编号")
        bound = self._identity_bindings().get(session_id, {}).get("agent_id") if session_id else None
        if bound and bound != agent_id:
            raise GovernanceError(f"会话 {session_id} 已绑定 {bound}，禁止改换身份为 {agent_id}")
        snapshot = self._load_registry()
        existing_snapshot = self._resolve_claim_node(snapshot, requested_name)
        # Capture a stable identity for the existing node, not just its name.
        # If it is deleted/recreated while a trusted user-prompt grant is being checked,
        # a co-management grant must not silently attach to the replacement node.
        snapshot_node = snapshot["nodes"].get(existing_snapshot) if existing_snapshot else None
        snapshot_node_version = (
            str(snapshot_node.get("created_at") or json.dumps(snapshot_node, ensure_ascii=False, sort_keys=True))
            if snapshot_node is not None else None
        )
        authorization_action = "co_manage" if existing_snapshot else "create"
        if not admin and not self.host_prompts_authorize_workspace(
            session_id, requested_name.rsplit("/", 1)[-1], authorization_action
        ):
            raise GovernanceError("同一可信宿主会话中的任意一条用户提示必须明确授权对应操作并点名目标工作区；创建授权不能代替已有工作区共管授权")
        # Bind ordinary authenticated sessions before granting membership. Main Agent
        # may act as the user and does not need a user-prompt workspace grant.
        identity = self.bind_identity(agent_id, session_id) if session_id else {
            "agent_id": agent_id, "session_id": None, "unchanged": True
        }
        with self._lock():
            registry = self._load_registry()
            existing = self._resolve_claim_node(registry, requested_name)
            current_node = registry["nodes"].get(existing) if existing else None
            current_node_version = (
                str(current_node.get("created_at") or json.dumps(current_node, ensure_ascii=False, sort_keys=True))
                if current_node is not None else None
            )
            if existing != existing_snapshot or current_node_version != snapshot_node_version:
                raise GovernanceError("工作区状态在授权检查期间发生变化，请用户重新确认后重试")
            candidate = copy.deepcopy(registry)
            if existing:
                node_id = existing
                assigned_nodes = self._agent_worktree_nodes(candidate, agent_id)
                if assigned_nodes - {node_id.casefold()}:
                    raise GovernanceError("一个 Agent 只能负责一个工作区；上级对下级工作区的管理权不构成共管成员关系")
                root_id = node_id.split("/", 1)[0]
                if not admin:
                    self._assert_single_related_root(candidate, agent_id, root_id)
                self._ensure_agent(candidate, agent_id, platform=platform)
                node = candidate["nodes"][node_id]
                if agent_id not in node["members"]:
                    node["members"][agent_id] = "worktree"
            else:
                if "/" in requested_name:
                    raise GovernanceError("claim 只能创建新的顶级工作区；建立下级空间请使用 create-workspace")
                node_id = requested_name
                if self._agent_worktree_nodes(candidate, agent_id):
                    raise GovernanceError("一个 Agent 只能负责一个工作区；请通过主 Agent 管理接口重新分配")
                if not admin:
                    self._assert_single_related_root(candidate, agent_id, node_id)
                self._ensure_agent(candidate, agent_id, platform=platform)
                self._create_node(candidate, node_id, {agent_id: "worktree"})
            atomic_json(self.registry_file, candidate)
            result = self._marker(node_id, candidate["nodes"][node_id])
        result["identity"] = identity
        self._audit("claim", agent_id, node=node_id, co_managed=bool(existing))
        attachment = self.lcs_on_agent_registered(agent_id, self.host_prompt(session_id))
        result["lcs"] = attachment
        return result

    def register_agent(self, actor_id: str, agent_id: str, function_id: str, platform: str,
                       worktree_id: str | None = None, main: bool = False,
                       user_prompt: str | None = None) -> dict[str, Any]:
        if not self.is_main(actor_id, main):
            raise GovernanceError("登记跨平台 Agent 须由主 Agent 在用户授权后执行")
        with self._lock():
            registry = self._load_registry()
            if worktree_id:
                self.valid_agent(worktree_id)
                if worktree_id not in registry["agents"]:
                    raise GovernanceError("上级 Agent 尚未登记")
            previous = registry["agents"].get(agent_id)
            if previous and worktree_id and previous.get("worktree_id") != worktree_id:
                raise GovernanceError("既有 Agent 的上级只能通过正式收编流程调整")
            record = self._ensure_agent(registry, agent_id, function_id, platform, worktree_id)
            if len(self._related_roots(registry, agent_id)) > 1:
                raise GovernanceError("上下级关系不得横跨多个顶级分支")
            atomic_json(self.registry_file, registry)
        self._audit("register_agent", actor_id, registered=agent_id, platform=platform, function_id=function_id)
        attachment = self.lcs_on_agent_registered(agent_id, user_prompt or os.environ.get("WORKSPACE_USER_PROMPT", ""))
        result = dict(record)
        result["lcs"] = attachment
        return result

    def assign(self, actor_id: str, agent_id: str, node_id: str, role: str = "editor", main: bool = False) -> dict[str, Any]:
        if not self.is_main(actor_id, main):
            raise GovernanceError("新增共管者须由主 Agent 在用户授权后执行")
        if role not in {"worktree", "editor"}:
            raise GovernanceError("共管角色只能是 worktree 或 editor")
        node_id = self.valid_node_id(node_id)
        with self._lock():
            registry = self._load_registry()
            actual = self._node_key(registry, node_id)
            if not actual or agent_id not in registry["agents"]:
                raise GovernanceError("节点或 Agent 未登记")
            new_root = actual.split("/", 1)[0].casefold()
            is_main = self.is_main(actor_id, main)
            if is_main:
                # Main Agent may reassign an Agent across top-level branches. Detach
                # old memberships and update its reporting parent to preserve the
                # single-root invariant for the Agent and its descendants.
                target_members = registry["nodes"][actual]["members"]
                if target_members.get(agent_id) == "worktree" and role != "worktree":
                    remaining_managers = [
                        member for member, member_role in target_members.items()
                        if member != agent_id and member_role == "worktree"
                    ]
                    if not remaining_managers:
                        raise GovernanceError("不能把工作区最后一个负责 Agent 降为 editor，不能留下无负责人的工作区")
                if role == "worktree":
                    # Remove the old responsibility before resolving the target's
                    # parent manager. This allows reassignment from a parent node
                    # to its child when another parent co-manager remains.
                    for previous_id, previous_node in registry["nodes"].items():
                        if previous_id.casefold() != actual.casefold() and previous_node["members"].get(agent_id) == "worktree":
                            remaining_managers = [
                                member for member, member_role in previous_node["members"].items()
                                if member != agent_id and member_role == "worktree"
                            ]
                            if not remaining_managers:
                                raise GovernanceError("重新分配前必须先为原工作区指定其他负责 Agent，不能留下无负责人的工作区")
                            previous_node["members"].pop(agent_id, None)
                            self._write_marker(previous_id, previous_node)
                target_parent = self._parent_id(actual)
                target_manager = self._primary_worktree(registry, target_parent)
                if target_parent and target_manager is None:
                    raise GovernanceError("目标父工作区没有负责 Agent，不能分配下级 Agent")
                if target_manager == agent_id or target_manager in self._subordinates(registry, agent_id):
                    raise GovernanceError("不能把 Agent 分配到自身或其下级管理的工作区")
                related_agents = {agent_id, *self._subordinates(registry, agent_id)}
                # Check every responsibility that the reassignment would detach,
                # including descendant workspaces. Never leave a node ownerless.
                for previous_id, previous_node in registry["nodes"].items():
                    if previous_id.split("/", 1)[0].casefold() != new_root:
                        for related_agent in related_agents:
                            if previous_node["members"].get(related_agent) == "worktree":
                                remaining_managers = [
                                    member for member, member_role in previous_node["members"].items()
                                    if member != related_agent and member_role == "worktree"
                                ]
                                if not remaining_managers:
                                    raise GovernanceError(
                                        "重新分配会使原工作区没有负责 Agent，不能留下无负责人的工作区"
                                    )
                for previous_id, previous_node in registry["nodes"].items():
                    if previous_id.split("/", 1)[0].casefold() != new_root:
                        for related_agent in related_agents:
                            if related_agent in previous_node["members"]:
                                previous_node["members"].pop(related_agent, None)
                                self._write_marker(previous_id, previous_node)
                record = registry["agents"].get(agent_id)
                if record is not None:
                    record["worktree_id"] = target_manager
            else:
                self._assert_single_related_root(registry, agent_id, new_root)
            registry["nodes"][actual]["members"][agent_id] = role
            self._write_marker(actual, registry["nodes"][actual])
            atomic_json(self.registry_file, registry)
            result = self._marker(actual, registry["nodes"][actual])
        self._audit("assign", actor_id, member=agent_id, node=actual, role=role)
        return result

    def create_workspace(self, agent_id: str, parent_id: str, name: str,
                         session_id: str | None = None) -> dict[str, Any]:
        admin = self.is_main(agent_id, True)
        parent_id, name = self.valid_node_id(parent_id), self.valid_segment(name)
        session_id = session_id or os.environ.get("WORKSPACE_HOST_SESSION_ID") or os.environ.get("WORKSPACE_SESSION_ID")
        if not session_id and not admin:
            raise GovernanceError("创建工作区必须有宿主提供的真实会话编号")
        bound = self._identity_bindings().get(session_id, {}).get("agent_id") if session_id else None
        if bound and bound != agent_id:
            raise GovernanceError(f"会话 {session_id} 已绑定 {bound}，禁止改换身份为 {agent_id}")
        if not admin:
            if not self.host_prompts_authorize_workspace(session_id, name, "create"):
                raise GovernanceError("同一可信宿主会话中的任意一条用户提示必须明确授权创建并点名准确的新工作区名称；Agent 自报内容不能补授权")
        identity = self.bind_identity(agent_id, session_id) if session_id else {
            "agent_id": agent_id, "session_id": None, "unchanged": True
        }
        with self._lock():
            registry = self._load_registry()
            parent = self._node_key(registry, parent_id)
            if not parent or (not admin and self._role(registry, agent_id, parent) != "worktree"):
                raise GovernanceError("只有父节点管理者或上级可以建立下级分工作区")
            if not admin:
                self._assert_single_related_root(registry, agent_id, parent.split("/", 1)[0])
            elif agent_id not in registry["agents"]:
                self._ensure_agent(registry, agent_id, platform="main")
            node_id = f"{parent}/{name}"
            # The parent Agent creates and supervises the child workspace, but
            # does not become its responsible Agent. A distinct Agent is assigned
            # later through the authenticated main-Agent administration path.
            self._create_node(registry, node_id, {})
            atomic_json(self.registry_file, registry)
            result = self._marker(node_id, registry["nodes"][node_id])
        result["identity"] = identity
        self._audit("create_workspace", agent_id, node=node_id)
        return result

    def release(self, actor_id: str, member_id: str, main: bool = False) -> dict[str, Any]:
        actor_id = self.valid_agent(actor_id)
        member_id = self.valid_agent(member_id)
        if not self.is_main(actor_id, main):
            raise GovernanceError("只有经过可信身份验证的主 Agent 才能解除 Agent 工作区成员关系")
        with self._lock():
            registry = self._load_registry()
            affected = [
                (node_id, node) for node_id, node in registry["nodes"].items()
                if member_id in node.get("members", {})
            ]
            if not affected:
                raise GovernanceError("该 Agent 没有分工作区成员关系")
            orphaned = [
                node_id for node_id, node in affected
                if node["members"].get(member_id) == "worktree"
                and not any(
                    other_id != member_id and role == "worktree"
                    for other_id, role in node["members"].items()
                )
            ]
            if orphaned:
                raise GovernanceError(
                    "不能解除工作区的最后一个负责 Agent；请先分配其他共管 Agent：" + "、".join(orphaned)
                )
            changed = []
            for node_id, node in affected:
                node["members"].pop(member_id, None)
                self._write_marker(node_id, node)
                changed.append(node_id)
            atomic_json(self.registry_file, registry)
        self._audit("release", actor_id, member_id=member_id, nodes=changed)
        return {"released": changed}

    def _rewrite_subtree(self, registry: dict[str, Any], old_root: str, new_root: str) -> None:
        affected = [key for key in registry["nodes"] if key == old_root or key.startswith(old_root + "/")]
        for old in sorted(affected, key=len):
            suffix = old[len(old_root):]
            new = new_root + suffix
            node = registry["nodes"].pop(old)
            registry["nodes"][new] = node
        for agent_id in registry["agents"]:
            if len(self._related_roots(registry, agent_id)) > 1:
                raise GovernanceError("移动会使上下级关系网进入第二个顶级分支，已取消")

    def move_node(self, agent_id: str, old_root: str, new_parent: str | None, new_name: str,
                  main: bool = False) -> dict[str, Any]:
        old_root, new_name = self.valid_node_id(old_root), self.valid_segment(new_name)
        with self._lock():
            registry = self._load_registry()
            old = self._node_key(registry, old_root)
            if not old:
                raise GovernanceError("待移动节点不存在")
            is_main = self.is_main(agent_id, main)
            if not is_main and self._role(registry, agent_id, old) != "worktree":
                raise GovernanceError("只有节点管理者或上级可以移动节点")
            actual_parent = None
            if new_parent:
                new_parent = self.valid_node_id(new_parent)
                actual_parent = self._node_key(registry, new_parent)
                if not actual_parent:
                    raise GovernanceError("目标父节点不存在")
                if actual_parent == old or actual_parent.startswith(old + "/"):
                    raise GovernanceError("不能把节点移动到自身或下级")
                if not is_main and self._role(registry, agent_id, actual_parent) != "worktree":
                    raise GovernanceError("不能移动到未授权上级或旁支")
                new_root = f"{actual_parent}/{new_name}"
            else:
                if "/" in old:
                    raise GovernanceError("不允许成为顶级工作区")
                new_root = new_name
            if self._node_key(registry, new_root) or self._node_path(new_root).exists():
                raise GovernanceError("目标节点名称已存在")
            old_primary = self._primary_worktree(registry, self._parent_id(old))
            new_primary = self._primary_worktree(registry, actual_parent)
            simulated = copy.deepcopy(registry)
            self._rewrite_subtree(simulated, old, new_root)
            parent_updates = {}
            for member in simulated["nodes"][new_root]["members"]:
                record = simulated["agents"].get(member)
                if record and record.get("worktree_id") == old_primary and old_primary != new_primary:
                    record["worktree_id"] = new_primary
                    parent_updates[member] = new_primary
            for related_agent in simulated["agents"]:
                if related_agent in self._subordinates(simulated, related_agent):
                    raise GovernanceError("移动后的 Agent 上下级关系形成循环")
            source = self._node_path(old)
            target = self._node_path(new_root)
            target.parent.mkdir(parents=True, exist_ok=True)
            rename_with_retry(source, target)
            try:
                for node_id, node in simulated["nodes"].items():
                    if node_id == new_root or node_id.startswith(new_root + "/"):
                        self._node_path(node_id).mkdir(parents=True, exist_ok=True)
                        self._write_marker(node_id, node)
                atomic_json(self.registry_file, simulated)
            except Exception:
                target.rename(source)
                raise
        self._audit("move_node", agent_id, old=old, new=new_root, parent_updates=parent_updates)
        return {"old": old, "new": new_root, "parent_updates": parent_updates}

    def delete_workspace(self, actor_id: str, node_id: str, confirm: bool = False,
                         main: bool = False, mode: str = "single-move-files") -> dict[str, Any]:
        """删除整棵子树，或仅摘除节点并选择工作文件去留。"""
        if not confirm:
            raise GovernanceError("删除工作区必须显式确认")
        raw = str(node_id).strip()
        if Path(raw).is_absolute() and self._canonical(raw) in {self.root, self.work_root}:
            raise GovernanceError("不允许删根节点")
        normalized = raw.replace("\\", "/").strip("/")
        if normalized in {"", ".", "主工作区", self.root.name, self.work_root.name}:
            raise GovernanceError("不允许删根节点")
        if mode not in {"single-move-files", "single-delete-files", "recursive"}:
            raise GovernanceError("未知删除模式")
        node_id = self.valid_node_id(normalized)
        with self._lock():
            registry = self._load_registry()
            actual = self._node_key(registry, node_id)
            if not actual:
                raise GovernanceError("待删除工作区不存在")
            if not self.is_main(actor_id, main) and self._role(registry, actor_id, actual) != "worktree":
                raise GovernanceError("只有该工作区管理者或上级可以删除工作区")
            parent = self._parent_id(actual)
            primary = self._primary_worktree(registry, actual)
            released_parent = registry["agents"].get(primary, {}).get("worktree_id") if primary else None
            source = self._node_path(actual)
            children = sorted(node for node in registry["nodes"] if self._parent_id(node) == actual)
            moves = []
            if mode != "recursive":
                for child in children:
                    name = child.rsplit("/", 1)[-1]
                    new_root = f"{parent}/{name}" if parent else name
                    if self._node_key(registry, new_root) or self._node_path(new_root).exists():
                        raise GovernanceError(f"提升后的目标已存在：{new_root}")
                    moves.append((child, new_root))
            work_moves = []
            if mode == "single-move-files":
                destination = self._node_path(parent) if parent else self.work_root
                child_sources = {self._node_path(child) for child, _ in moves}
                for item in source.iterdir():
                    if item in child_sources or item.name == ".workspace" or item.name in VISUALIZATION_FILES:
                        continue
                    target = destination / item.name
                    if target.exists():
                        raise GovernanceError(f"保留工作文件的目标已存在：{target}")
                    work_moves.append((item, target))
            simulated = copy.deepcopy(registry)
            if mode == "recursive":
                for current in list(simulated["nodes"]):
                    if current == actual or current.startswith(actual + "/"):
                        simulated["nodes"].pop(current)
            else:
                deleted_members = set(simulated["nodes"][actual]["members"])
                simulated["nodes"].pop(actual)
                if parent is None:
                    for remaining in simulated["nodes"].values():
                        for member in deleted_members:
                            remaining["members"].pop(member, None)
                for child, _ in moves:
                    for member in simulated["nodes"][child]["members"]:
                        record = simulated["agents"].get(member)
                        if record and record.get("worktree_id") == primary:
                            record["worktree_id"] = released_parent
                for old_root, new_root in moves:
                    self._rewrite_subtree(simulated, old_root, new_root)
            for agent_id in simulated["agents"]:
                if agent_id in self._subordinates(simulated, agent_id):
                    raise GovernanceError("删除后的 Agent 上下级关系形成循环")
            staging = self.state / "delete-staging" / uuid.uuid4().hex
            staged_source = staging / "item"
            moved_paths = []
            moved_work = []
            try:
                for old_root, new_root in moves:
                    child_source, child_target = self._node_path(old_root), self._node_path(new_root)
                    child_target.parent.mkdir(parents=True, exist_ok=True)
                    rename_with_retry(child_source, child_target)
                    moved_paths.append((child_source, child_target))
                for work_source, work_target in work_moves:
                    work_target.parent.mkdir(parents=True, exist_ok=True)
                    rename_with_retry(work_source, work_target)
                    moved_work.append((work_source, work_target))
                staging.mkdir(parents=True, exist_ok=False)
                if source.exists():
                    rename_with_retry(source, staged_source)
                for current_id, node in simulated["nodes"].items():
                    path = self._node_path(current_id)
                    self._write_marker(current_id, node)
                atomic_json(self.registry_file, simulated)
                shutil.rmtree(staging)
            except Exception:
                if staged_source.exists() and not source.exists():
                    rename_with_retry(staged_source, source)
                for work_source, work_target in reversed(moved_work):
                    if work_target.exists() and not work_source.exists():
                        rename_with_retry(work_target, work_source)
                for child_source, child_target in reversed(moved_paths):
                    if child_target.exists() and not child_source.exists():
                        child_target.rename(child_source)
                if staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)
                raise
        self._audit("delete_workspace", actor_id, node=actual, mode=mode, promoted=moves, work_files=len(work_moves))
        return {
            "deleted": actual, "mode": mode, "promoted": moves,
            "work_files": [os.fspath(target) for _, target in work_moves],
            "released_parent": released_parent,
        }

    def uninstall_workspace(self, actor_id: str, confirm: bool = False) -> dict[str, Any]:
        """仅在显式允许且外部确认时执行系统卸载；外部路径不拼接进 Shell。"""
        if not confirm:
            raise GovernanceError("整体卸载必须确认")
        if not self.config.get("allowUninstall", False):
            raise GovernanceError("当前工作区禁止整体卸载，只能在用户明确授权的虚拟机中执行")
        if os.environ.get("WORKSPACE_UNINSTALL_CONFIRM") != "1":
            raise GovernanceError("整体卸载还需要外部环境确认 WORKSPACE_UNINSTALL_CONFIRM=1")
        artifacts = [
            os.fspath(path) for path in self.root.rglob("*")
            if path.is_file() and ".git" not in path.parts and "delete-staging" not in path.parts
        ]
        registered = self.config.get("registeredInstallations", [])
        if not isinstance(registered, list) or any(not isinstance(item, str) for item in registered):
            raise GovernanceError("注册安装清单格式无效")
        normalized_registered = []
        for item in registered:
            candidate = Path(item).expanduser()
            if not candidate.is_absolute():
                raise GovernanceError("注册安装路径必须是绝对路径")
            candidate = Path(os.path.abspath(os.fspath(candidate)))
            if candidate == self.root or inside(candidate, self.root) or inside(self.root, candidate):
                raise GovernanceError("注册安装路径不得与当前工作区重叠")
            normalized_registered.append(os.fspath(candidate))
        plan = {
            "targetRoot": os.fspath(self.root),
            "artifacts": artifacts,
            "registeredInstallations": normalized_registered,
            "actor": actor_id,
        }
        guard = self.root / "UNINSTALL_GUARD.json"
        manifest = self.root / "UNINSTALL_FILES.txt"
        plan_file = self.root / ".governance" / "state" / "uninstall-plan.json"
        atomic_json(guard, {"product": "工作树", "targetRoot": plan["targetRoot"]})
        manifest.write_text("\n".join(artifacts) + ("\n" if artifacts else ""), encoding="utf-8")
        atomic_json(plan_file, plan)
        if os.environ.get("WORKSPACE_UNINSTALL_DRY_RUN") == "1":
            return {"dryRun": True, "plan": os.fspath(plan_file), "fileCount": len(artifacts),
                    "registeredInstallations": normalized_registered}

        import subprocess
        import tempfile
        helper_source = r'''import json, os, shutil, sys
from pathlib import Path

plan_path = Path(sys.argv[1])
plan = json.loads(plan_path.read_text(encoding="utf-8"))
root = Path(plan["targetRoot"]).resolve()
if root.name not in {"工作树", "学习资料"} or not (root / "UNINSTALL_GUARD.json").is_file():
    raise SystemExit("uninstall guard validation failed")

for raw in plan.get("registeredInstallations", []):
    candidate = Path(raw)
    if not candidate.is_absolute():
        raise SystemExit("registered installation path must be absolute")
    candidate = Path(os.path.abspath(str(candidate)))
    if candidate == root or candidate in root.parents or root in candidate.parents:
        raise SystemExit("registered installation overlaps the target root")
    current = Path(candidate.anchor)
    for part in candidate.parts[1:]:
        current = current / part
        if current.exists() and current.is_symlink():
            raise SystemExit("registered installation path contains a symlink")
    if candidate.is_symlink():
        candidate.unlink()
    elif candidate.is_dir():
        shutil.rmtree(candidate)
    elif candidate.exists():
        candidate.unlink()

shutil.rmtree(root)
print(json.dumps({"ok": True, "removed": str(root)}, ensure_ascii=False))
'''
        helper_path = None
        old_cwd = Path.cwd()
        temporary_root = Path(tempfile.gettempdir())
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".py", prefix="worktree-uninstall-", encoding="utf-8",
                                             delete=False, dir=temporary_root) as helper:
                helper.write(helper_source)
                helper_path = Path(helper.name)
            if inside(self.root, old_cwd):
                os.chdir(temporary_root)
            completed = subprocess.run(
                [sys.executable, os.fspath(helper_path), os.fspath(plan_file)],
                cwd=temporary_root, capture_output=True, text=True, timeout=120, check=False,
            )
            if completed.returncode != 0:
                raise GovernanceError(f"外部卸载命令失败：{completed.stdout}{completed.stderr}")
            return {"dryRun": False, "plan": os.fspath(plan_file), "output": completed.stdout}
        finally:
            if helper_path and helper_path.exists():
                helper_path.unlink(missing_ok=True)
            if self.root.exists() and inside(self.root, old_cwd):
                os.chdir(old_cwd)

    def regroup(self, actor_id: str, parent_id: str, plan: dict[str, Any], main: bool = False) -> dict[str, Any]:
        """在既有树下新增或复用中间管理者，并批量迁移成员的完整子树。"""
        parent_id = self.valid_node_id(parent_id)
        groups = plan.get("groups") if isinstance(plan, dict) else None
        if not isinstance(groups, list) or not groups:
            raise GovernanceError("收编计划必须包含非空 groups 数组")
        with self._lock():
            registry = self._load_registry()
            parent = self._node_key(registry, parent_id)
            if not parent:
                raise GovernanceError("收编上级节点不存在")
            if not self.is_main(actor_id, main) and self._role(registry, actor_id, parent) != "worktree":
                raise GovernanceError("只有上级节点管理者可以收编下级")
            simulated = copy.deepcopy(registry)
            moves: list[tuple[str, str]] = []
            group_results = []
            for group in groups:
                if not isinstance(group, dict):
                    raise GovernanceError("每个收编组必须是对象")
                worktree = self.valid_agent(str(group.get("worktree", "")))
                workspace = self.valid_segment(str(group.get("workspace") or worktree))
                members = list(dict.fromkeys(group.get("members") or []))
                if not members or worktree in members:
                    raise GovernanceError("收编成员无效或包含新上级自身")
                for member in members:
                    self.valid_agent(member)
                if actor_id in self._subordinates(simulated, worktree) and simulated["agents"].get(worktree, {}).get("worktree_id") != actor_id:
                    raise GovernanceError("收编会形成上下级循环")
                if worktree not in simulated["agents"]:
                    self._ensure_agent(
                        simulated, worktree, str(group.get("function_id") or worktree),
                        str(group.get("platform") or "unknown"), actor_id,
                    )
                else:
                    previous_worktree = simulated["agents"][worktree].get("worktree_id")
                    if previous_worktree not in {None, actor_id}:
                        raise GovernanceError(f"{worktree} 已属于其他上级，不能重复收编")
                    simulated["agents"][worktree]["worktree_id"] = actor_id
                worktree_node = f"{parent}/{workspace}"
                actual_worktree_node = self._node_key(simulated, worktree_node)
                if actual_worktree_node:
                    worktree_node = actual_worktree_node
                    simulated["nodes"][worktree_node]["members"][worktree] = "worktree"
                else:
                    if self._node_path(worktree_node).exists():
                        raise GovernanceError(f"新上级节点路径已存在但未登记：{worktree_node}")
                    simulated["nodes"][worktree_node] = {"members": {worktree: "worktree"}, "created_at": utcnow()}
                branch_moves: dict[str, str] = {}
                for member in members:
                    if member not in simulated["agents"]:
                        raise GovernanceError(f"成员 Agent 未登记：{member}")
                    if worktree in self._subordinates(simulated, member):
                        raise GovernanceError("收编会形成上下级循环")
                    branches = set()
                    for node_id, node in simulated["nodes"].items():
                        if member not in node["members"]:
                            continue
                        if node_id == parent:
                            branches.add("")
                        elif node_id.startswith(parent + "/"):
                            branches.add(node_id[len(parent) + 1:].split("/", 1)[0])
                    if len(branches) != 1 or "" in branches:
                        raise GovernanceError(f"{member} 在 {parent} 下没有唯一可迁移分支")
                    branch = next(iter(branches))
                    old_root = f"{parent}/{branch}"
                    new_root = f"{worktree_node}/{branch}"
                    if old_root == new_root:
                        raise GovernanceError(f"{member} 已位于目标上级下")
                    if old_root == worktree_node or worktree_node.startswith(old_root + "/"):
                        raise GovernanceError("不能把分支移动到其自身或后代中")
                    branch_moves[old_root] = new_root
                    simulated["agents"][member]["worktree_id"] = worktree
                for old_root, new_root in branch_moves.items():
                    if self._node_key(simulated, new_root) or self._node_path(new_root).exists():
                        raise GovernanceError(f"收编目标重名：{new_root}")
                for old_root, new_root in branch_moves.items():
                    self._rewrite_subtree(simulated, old_root, new_root)
                    moves.append((old_root, new_root))
                group_results.append({"worktree": worktree, "node": worktree_node, "members": members})
            for agent_id in simulated["agents"]:
                if len(self._related_roots(simulated, agent_id)) > 1:
                    raise GovernanceError("收编后的上下级关系网不能横跨多个顶级分支")
                if agent_id in self._subordinates(simulated, agent_id):
                    raise GovernanceError("收编形成上下级循环")
            moved_paths = []
            try:
                for old_root, new_root in moves:
                    source, target = self._node_path(old_root), self._node_path(new_root)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    rename_with_retry(source, target)
                    moved_paths.append((source, target))
                for node_id, node in simulated["nodes"].items():
                    path = self._node_path(node_id)
                    self._write_marker(node_id, node)
                atomic_json(self.registry_file, simulated)
            except Exception:
                for source, target in reversed(moved_paths):
                    if target.exists() and not source.exists():
                        target.rename(source)
                raise
        self._audit("regroup", actor_id, parent=parent, groups=group_results)
        return {"parent": parent, "groups": group_results, "moves": moves}

    def license_root(self) -> Path:
        return self.root / self.config.get("licenseDirectory", ".governance/licenses")

    def load_licenses(self) -> list[dict[str, Any]]:
        root = self.license_root()
        if not root.is_dir():
            return []
        licenses = []
        for path in sorted(root.glob("*.lcs")):
            data: dict[str, Any] = {"type": "", "name": "", "triggers": [], "aliases": [], "urls": [], "entries": [], "path": path}
            lines = [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip() and not line.strip().startswith(("#", ";"))]
            if not lines:
                raise GovernanceError(f"授权文件为空：{path.name}")
            first = lines[0]
            if first.startswith("软件："):
                data["type"] = "software"
                data["name"] = first.removeprefix("软件：").strip()
            elif first.startswith("网址："):
                data["type"] = "url"
                data["name"] = first.removeprefix("网址：").strip()
                data["urls"] = [item.strip() for item in data["name"].split("|") if item.strip()]
            else:
                raise GovernanceError(f"授权文件第一行必须是“软件：…”或“网址：…”：{path.name}")
            in_authorization = False
            seen_authorization = False
            for line in lines[1:]:
                if line.startswith("触发："):
                    value = line.removeprefix("触发：").strip()
                    data["triggers"] = [item.strip() for item in value.split("|") if item.strip()]
                elif line.startswith("别名："):
                    value = line.removeprefix("别名：").strip()
                    data["aliases"] = [item.strip() for item in value.split("|") if item.strip()]
                elif line == "授权：":
                    in_authorization = True
                    seen_authorization = True
                elif in_authorization:
                    data["entries"].append(line)
                else:
                    raise GovernanceError(f"无法识别的授权行：{path.name}：{line}")
            if not data["name"] or not seen_authorization:
                raise GovernanceError(f"授权文件缺少名称或“授权：”行：{path.name}")
            licenses.append(data)
        return licenses

    def _legacy_license_check(self, tool_name: str, data: dict[str, Any], prompt: str = "") -> tuple[bool, str]:
        text = json.dumps(data, ensure_ascii=False)
        combined = text + "\n" + prompt
        folded_text = text.casefold()
        folded_prompt = prompt.casefold()
        markers = ("群聊", "公众号", "聊天", "会话", "chatroom", "chats")
        empty_entries = {"nan", "n/a", "none", "null", "undefined", "placeholder", "unrestricted", "无限制", "占位符"}
        identifiers = set(re.findall(r"(?i)(?:[a-z0-9_]+@chatroom|gh_[a-z0-9]+|" + "wx" + r"id_[a-z0-9]+)", text))
        tool = _tool_basename(tool_name)
        tool_text = tool_name.casefold()
        read_scope = (
            tool in READ_TOOLS or tool in SHELL_TOOLS or "inappbrowser" in tool_text or "webbridge" in tool_text
            or "kimi-cu" in tool_text or tool.startswith(READ_TOOL_PREFIXES)
        )
        for license_data in self.load_licenses():
            entries = license_data["entries"]
            if len(entries) == 1 and entries[0].casefold() in empty_entries:
                continue
            terms = [license_data["name"], *license_data["aliases"], *license_data["urls"]]
            target_hit = any(term and term.casefold() in folded_text for term in terms)
            trigger_hit = any(trigger.casefold() in combined.casefold() for trigger in license_data["triggers"])
            authorized_ids = set(entries)
            id_hit = any(identifier in authorized_ids for identifier in identifiers)
            chat_hit = any(marker.casefold() in folded_text for marker in markers)
            if not ((target_hit and (trigger_hit or chat_hit)) or (identifiers and (trigger_hit or chat_hit))):
                continue
            if not entries:
                return False, f"LICENSE {license_data['path'].name} 没有任何授权词条，拒绝读取"
            if not prompt.strip():
                return False, f"LICENSE {license_data['path'].name} 需要当前用户提示词，宿主未提供时拒绝授权"
            if not any(trigger.casefold() in folded_prompt for trigger in license_data["triggers"]):
                return False, f"LICENSE {license_data['path'].name} 要求当前提示词明确包含主题触发词"
            if license_data["type"] == "software":
                prompt_target = license_data["name"].casefold() in folded_prompt
            else:
                prompt_target = any(url.casefold() in folded_prompt for url in license_data["urls"])
            if not prompt_target:
                return False, f"LICENSE {license_data['path'].name} 要求当前提示词同时明确包含目标软件或网址"
            if not read_scope:
                return False, f"LICENSE {license_data['path'].name} 仅授权只读，当前工具不属于只读范围"
            unauthorized = sorted(identifier for identifier in identifiers if identifier not in authorized_ids)
            if unauthorized:
                return False, f"LICENSE {license_data['path'].name} 未授权精确账号或内容标识：{unauthorized[0]}"
        return True, "LICENSE 授权检查通过"

    def onboarding_paths(self) -> set[Path]:
        return {self._canonical(self.root / name) for name in ("宪法.md", "AGENTS.md", "README.md")}

    def is_onboarding_read(self, tool_name: str, data: dict[str, Any], base: Path) -> bool:
        if _tool_basename(tool_name) not in {"read", "readfile", "grep"}:
            return False
        paths = _path_values(data)
        return bool(paths) and all(self._canonical(path, base) in self.onboarding_paths() for path in paths)

    def is_onboarding_shell(self, command: str, cwd: str | None) -> bool:
        try:
            tokens = shlex.split(command, posix=True)
        except ValueError:
            return False
        if not tokens:
            return False
        program = PurePath(tokens[0]).name.casefold()
        base = Path(cwd).resolve() if cwd else self.root
        candidates = []
        if program in {"cat", "head", "tail"}:
            candidates = [token for token in tokens[1:] if not token.startswith("-")]
        elif program in {"grep", "rg"} and len(tokens) == 3:
            candidates = [tokens[-1]]
        return bool(candidates) and all(self._canonical(token, base) in self.onboarding_paths() for token in candidates)

    def license_file(self) -> Path:
        return self.root / self.config.get("licenseFile", ".governance/lcs")

    def lcs_rows(self, text: str) -> list[dict[str, Any]]:
        rows = []
        for index, raw in enumerate(text.splitlines()):
            if not raw.strip() or raw.strip().startswith(("#", ";")):
                continue
            prefix = raw[: len(raw) - len(raw.lstrip(" \t"))]
            indent = len(prefix.expandtabs(1))
            rows.append({"line": index, "indent": indent, "content": raw.strip()})
        unit = min((row["indent"] for row in rows if row["indent"] > 0), default=1)
        for row in rows:
            if row["indent"] % unit:
                raise GovernanceError(f"LCS 缩进不是统一单位的倍数：第 {row['line'] + 1} 行")
            row["level"] = row["indent"] // unit
        return rows

    def parse_lcs_targets(self, content: str) -> list[dict[str, str]]:
        targets = []
        current_type = ""
        for token in re.split(r"[\s|]+", content.strip()):
            if not token:
                continue
            if token.startswith("软件："):
                current_type = "software"
                value = token.removeprefix("软件：").strip()
            elif token.startswith("网址："):
                current_type = "url"
                value = token.removeprefix("网址：").strip()
            else:
                value = token
            if value and current_type:
                targets.append({"type": current_type, "name": value})
        return targets

    def compile_lcs(self, text: str) -> dict[str, Any]:
        roots = []
        stack = []
        for row in self.lcs_rows(text):
            level = row["level"]
            if level > len(stack):
                raise GovernanceError(f"LCS 第 {row['line'] + 1} 行缩进越级")
            node = {"agents": [], "triggers": [], "targets": [], "allow": [], "children": [], "line": row["line"]}
            content = row["content"]
            if content.startswith("Agent："):
                node["agents"] = [item for item in re.split(r"[\s|]+", content.removeprefix("Agent：").strip()) if item]
            elif "软件：" in content or "网址：" in content:
                node["targets"] = self.parse_lcs_targets(content)
            else:
                words = [item for item in re.split(r"[\s|]+", content) if item]
                if level == 0 or not stack[level - 1]["targets"]:
                    node["triggers"] = words
                else:
                    node["allow"] = words
            if level == 0:
                roots.append(node)
                stack = [node]
            else:
                stack = stack[:level]
                stack[-1]["children"].append(node)
                stack.append(node)

        def compile_rules(nodes, inherited):
            rules = []
            for node in nodes:
                triggers = inherited + node["triggers"]
                if node["targets"]:
                    allowed = list(node["allow"])
                    for child in node["children"]:
                        allowed.extend(child["allow"])
                    rules.append({
                        "triggers": triggers,
                        "targets": [{**target, "allow": list(allowed)} for target in node["targets"]],
                    })
                rules.extend(compile_rules(node["children"], triggers))
            return rules

        model = {"sourceHash": hashlib.sha256(text.encode("utf-8")).hexdigest(), "agents": {}, "globals": [], "targets": [], "registrationBranches": []}
        for root in roots:
            if root["agents"]:
                rules = compile_rules(root["children"], [])
                branch_triggers = [trigger for child in root["children"] for trigger in child["triggers"]]
                model["registrationBranches"].append({"line": root["line"], "agents": list(root["agents"]), "triggers": branch_triggers, "exempt": not root["children"]})
                for agent_id in root["agents"]:
                    entry = model["agents"].setdefault(agent_id, {"exempt": False, "rules": []})
                    if not root["children"]:
                        entry["exempt"] = True
                    entry["rules"].extend(rules)
            else:
                model["globals"].extend(compile_rules([root], []))
        seen = set()
        for rule in [rule for entry in model["agents"].values() for rule in entry["rules"]] + model["globals"]:
            for target in rule["targets"]:
                key = (target["type"], target["name"])
                if key not in seen:
                    seen.add(key)
                    model["targets"].append({"type": target["type"], "name": target["name"]})
        return model

    def lcs_front(self, text: str) -> str:
        return text.split("# ===== LCS-BACKEND-BEGIN =====", 1)[0].rstrip() + "\n"

    def render_lcs(self, front: str, model: dict[str, Any]) -> str:
        backend = json.dumps(model, ensure_ascii=False, indent=2, sort_keys=True)
        return front.rstrip() + "\n\n# ===== LCS-BACKEND-BEGIN =====\n" + backend + "\n# ===== LCS-BACKEND-END =====\n"

    def load_lcs_model(self) -> dict[str, Any]:
        path = self.license_file()
        if not path.is_file():
            return {"sourceHash": "", "agents": {}, "globals": [], "targets": [], "registrationBranches": []}
        current = path.read_text(encoding="utf-8-sig")
        front = self.lcs_front(current)
        model = self.compile_lcs(front)
        rendered = self.render_lcs(front, model)
        if current != rendered:
            atomic_text(path, rendered)
        return model

    def lcs_on_agent_registered(self, agent_id: str, prompt: str = "") -> dict[str, Any]:
        if not self.config.get("lcsEnabled", True):
            return {"attached": [], "paused": True}
        model = self.load_lcs_model()
        if model["agents"].get(agent_id, {}).get("exempt"):
            return {"attached": []}
        path = self.license_file()
        if not path.is_file() or not prompt.strip():
            return {"attached": []}
        front = self.lcs_front(path.read_text(encoding="utf-8-sig"))
        lines = front.splitlines()
        attached = []
        for branch in model["registrationBranches"]:
            if branch["exempt"] or agent_id in branch["agents"]:
                continue
            if any(trigger.casefold() in prompt.casefold() for trigger in branch["triggers"]):
                lines[branch["line"]] = lines[branch["line"]].rstrip() + " " + agent_id
                attached.append(branch["line"] + 1)
        if attached:
            updated = "\n".join(lines) + "\n"
            updated_model = self.compile_lcs(updated)
            atomic_text(path, self.render_lcs(updated, updated_model))
            self._audit("lcs_agent_attached", agent_id, lines=attached)
        return {"attached": attached}

    def license_check(self, tool_name: str, data: dict[str, Any], prompt: str = "", agent_id: str = "main") -> tuple[bool, str]:
        if _tool_basename(tool_name) in {"read", "readfile", "readmediafile", "grep", "glob"}:
            paths = [self._canonical(raw) for raw in _path_values(data)]
            if paths and all(inside(self.root, path) for path in paths):
                if any(self.is_credential_file(path) for path in paths):
                    return False, "账号密码文件只能由用户或凭据守卫读取"
                return True, "根目录内本地只读不适用 LCS；认领与分支仅限制写入"
        if not self.config.get("lcsEnabled", True):
            return True, "LCS 已暂停（本机）"
        model = self.load_lcs_model()
        entry = model["agents"].get(agent_id)
        if entry and entry.get("exempt"):
            if agent_id in self.main_ids and not self.is_main(agent_id, True) and not self.identity_is_bound(agent_id):
                return False, "主 Agent 的 LCS 豁免需要明确主授权或已绑定的主身份"
            return True, "Agent 在 LCS 中声明为豁免"
        if not entry:
            for raw in _path_values(data):
                if self._canonical(raw) == self.license_file():
                    return False, "LCS 未声明此 Agent，禁止读取授权文件"
            command = data.get("command")
            if isinstance(command, str):
                try:
                    if any(self._canonical(token) == self.license_file() for token in shlex.split(command, posix=True) if not token.startswith("-")):
                        return False, "LCS 未声明此 Agent，禁止读取授权文件"
                except ValueError:
                    return False, "无法安全解析读取授权文件的命令"
        text = json.dumps(data, ensure_ascii=False)
        folded_text = text.casefold()
        folded_prompt = prompt.casefold()
        identifiers = set(re.findall(r"(?i)(?:[a-z0-9_]+@chatroom|gh_[a-z0-9]+|" + "wx" + r"id_[a-z0-9]+)", text))
        if identifiers and not entry:
            return False, "LCS 未声明此 Agent，禁止读取任何已登记的软件或网址"
        mentioned = [target for target in model["targets"] if target["name"].casefold() in folded_text]
        if identifiers and entry:
            for rule in entry["rules"]:
                if any(target["allow"] for target in rule["targets"]):
                    mentioned.extend(rule["targets"])
        if not mentioned:
            return True, "工具载荷未触及 LCS 登记的软件或网址"
        if not entry:
            return False, "LCS 未声明此 Agent，禁止读取任何已登记的软件或网址"
        tool = _tool_basename(tool_name)
        tool_text = tool_name.casefold()
        read_scope = (
            tool in READ_TOOLS or tool in SHELL_TOOLS or "inappbrowser" in tool_text or "webbridge" in tool_text
            or "kimi-cu" in tool_text or tool.startswith(READ_TOOL_PREFIXES)
        )
        empty_entries = {"nan", "n/a", "none", "null", "undefined", "placeholder", "unrestricted", "无限制", "占位符"}
        for target in mentioned:
            allowed = False
            for rule in entry["rules"] + model["globals"]:
                target_names = [item["name"] for item in rule["targets"]]
                if target["name"] not in target_names:
                    continue
                triggers = rule["triggers"]
                if triggers:
                    if not prompt.strip():
                        return False, "LCS 受限授权需要当前用户提示词，宿主未提供时拒绝"
                    if not any(trigger.casefold() in folded_prompt for trigger in triggers):
                        continue
                    if not any(name.casefold() in folded_prompt for name in target_names):
                        continue
                target_rule = next(item for item in rule["targets"] if item["name"] == target["name"])
                allow = target_rule["allow"]
                if allow and not (len(allow) == 1 and allow[0].casefold() in empty_entries):
                    unauthorized = sorted(identifier for identifier in identifiers if identifier not in set(allow))
                    if unauthorized:
                        return False, "LCS 未授权精确账号或内容标识：" + unauthorized[0]
                if not read_scope:
                    return False, "LCS 仅授权读取，当前工具不属于只读范围"
                allowed = True
                break
            if not allowed:
                return False, f"LCS 未授权 Agent {agent_id} 读取 {target['name']}"
        return True, "LCS 层级授权检查通过"

    def qoder_tool_policy(self, agent_id: str) -> dict[str, Any] | None:
        registry = self._load_registry()
        record = registry["agents"].get(agent_id)
        if not record or record.get("platform") != "qoder":
            return None
        configured = self.config.get("qoderToolAdapters", {})
        configured_policy = configured.get(agent_id) if isinstance(configured, dict) else None
        if configured_policy is not None and not isinstance(configured_policy, dict):
            return None
        policy = dict(configured_policy) if configured_policy is not None else {
            "allowDocx": True, "allowComputerUse": True, "uploadHosts": [],
        }
        if not policy.get("node"):
            direct_nodes = [node_id for node_id, node in registry["nodes"].items() if agent_id in node["members"]]
            deepest = max((node_id.count("/") for node_id in direct_nodes), default=-1)
            candidates = [node_id for node_id in direct_nodes if node_id.count("/") == deepest]
            if len(candidates) != 1:
                return None
            policy["node"] = candidates[0]
        try:
            node_id = self.valid_node_id(str(policy.get("node") or ""))
        except GovernanceError:
            return None
        if self._role(registry, agent_id, node_id) is None:
            return None
        policy["node"] = node_id
        policy["scope"] = self._node_path(node_id)
        return policy

    def qoder_document_check(self, agent_id: str, policy: dict[str, Any], data: dict[str, Any],
                             operation: str, required_suffixes: set[str] | None = None) -> tuple[bool, str]:
        if not policy.get("allowDocx") or operation not in {"read", "write"}:
            return False, "当前 Qoder Agent 未获此文档操作权限"
        required = required_suffixes or {".docx"}
        paths = _qoder_document_paths(data)
        if not paths:
            return False, "Office 文档操作缺少可校验路径"
        scope = policy["scope"]
        has_required = False
        for raw in paths:
            path = self._canonical(raw, scope)
            suffix = path.suffix.casefold()
            if suffix in required:
                has_required = True
            if suffix not in QODER_DOCUMENT_SUFFIXES:
                return False, "Qoder 文档适配只允许 Office 文档及其文本、PDF 或图片资料"
            if not inside(scope, path) or self.is_credential_file(path) or self._has_reparse(path):
                return False, "Qoder 文档操作只能位于当前授权分支，且不得读取凭据或跟随链接"
            ok, reason, _ = self.check(agent_id, path, operation, base=scope)
            if not ok:
                return False, reason
        if not has_required:
            return False, "Qoder 文档操作必须明确涉及 " + "／".join(sorted(required)) + " 文件"
        return True, "当前分支内 Office 文档及关联资源操作允许"

    def confirm_qoder_upload(self, actor_id: str, agent_id: str, raw_path: str, url: str,
                             session_id: str, main: bool = False) -> dict[str, Any]:
        if not self.is_main(actor_id, main):
            raise GovernanceError("上传确认只能由主 Agent 在用户现场确认后登记")
        policy = self.qoder_tool_policy(agent_id)
        if not policy:
            raise GovernanceError("目标 Qoder Agent 或文档范围未登记")
        allowed, reason = self.qoder_document_check(agent_id, policy, {"path": raw_path}, "read")
        if not allowed:
            raise GovernanceError(reason)
        path = self._canonical(raw_path, policy["scope"])
        if not path.is_file():
            raise GovernanceError("待上传 DOCX 尚不存在")
        bound = self._identity_bindings().get(session_id, {}).get("agent_id")
        if bound != agent_id:
            raise GovernanceError("上传确认必须绑定目标 Agent 的当前真实会话")
        host = _qoder_host(url)
        if host not in {str(item).casefold() for item in policy.get("uploadHosts", [])}:
            raise GovernanceError("该网站不在此 Agent 的上传确认范围")
        grant_id = uuid.uuid4().hex
        record = {
            "grant_id": grant_id, "agent_id": agent_id, "session_id": session_id,
            "path": path.relative_to(self.root).as_posix(), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "host": host, "created_at": utcnow(),
            "expires_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=15)).isoformat().replace("+00:00", "Z"),
            "used": False,
        }
        grants_path = self.state / "qoder-upload-grants.json"
        with self._lock(grants_path):
            grants = json.loads(grants_path.read_text(encoding="utf-8")) if grants_path.exists() else {}
            grants[grant_id] = record
            atomic_json(grants_path, grants)
        self._audit("qoder_upload_confirmed", actor_id, member=agent_id, session_id=session_id, host=host, path=record["path"])
        return {"grantId": grant_id, "agentId": agent_id, "sessionId": session_id, "path": record["path"], "host": host, "expiresAt": record["expires_at"]}

    def consume_qoder_upload(self, agent_id: str, session_id: str, grant_id: str,
                             raw_paths: list[str], urls: list[str]) -> tuple[bool, str]:
        policy = self.qoder_tool_policy(agent_id)
        if not policy or not re.fullmatch(r"[a-f0-9]{32}", grant_id):
            return False, "上传缺少有效的一次性现场确认"
        grants_path = self.state / "qoder-upload-grants.json"
        with self._lock(grants_path):
            grants = json.loads(grants_path.read_text(encoding="utf-8")) if grants_path.exists() else {}
            record = grants.get(grant_id)
            if not isinstance(record, dict) or record.get("used"):
                return False, "上传确认不存在或已经使用"
            if record.get("agent_id") != agent_id or record.get("session_id") != session_id:
                return False, "上传确认不能转交给其他 Agent 或会话"
            try:
                expires = dt.datetime.fromisoformat(str(record.get("expires_at")).replace("Z", "+00:00"))
            except ValueError:
                return False, "上传确认时间无效"
            if expires <= dt.datetime.now(dt.timezone.utc):
                return False, "上传确认已过期"
            path = self._canonical(record.get("path", ""))
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != record.get("sha256"):
                return False, "待上传 DOCX 在确认后已变化，须重新确认"
            approved = {self._canonical(raw, policy["scope"]) for raw in raw_paths}
            hosts = {_qoder_host(url) for url in urls}
            if path not in approved or record.get("host") not in hosts:
                return False, "实际上传文件或网站与现场确认不一致"
            record["used"] = True
            record["used_at"] = utcnow()
            grants[grant_id] = record
            atomic_json(grants_path, grants)
        self._audit("qoder_upload_grant_consumed", agent_id, session_id=session_id, host=record["host"], path=record["path"])
        return True, "一次性上传确认已核验并消费"

    def _secret_roots(self) -> list[Path]:
        # These built-in roots remain protected even if a user empties or edits the optional config list.
        configured = ["accounts", ".governance/accounts", "账号密码"]
        configured_raw = self.config.get("credentialDirectories", [])
        if isinstance(configured_raw, list):
            configured.extend(item for item in configured_raw if isinstance(item, str) and item.strip())
        roots: list[Path] = []
        for raw in dict.fromkeys(configured):
            candidate = Path(raw).expanduser()
            if not candidate.is_absolute():
                candidate = self.root / candidate
            candidate = Path(os.path.abspath(os.fspath(candidate)))
            if candidate not in roots:
                roots.append(candidate)
        return roots

    def _secret_values(self) -> set[str]:
        values: set[str] = set()
        for root in self._secret_roots():
            if root.is_symlink() or not root.is_dir():
                continue
            for path in root.rglob("*"):
                if path.is_symlink() or self._has_reparse(path, root):
                    continue
                try:
                    if not path.is_file() or path.stat(follow_symlinks=False).st_size > 1024 * 1024:
                        continue
                except OSError:
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    continue
                for line in text.splitlines():
                    stripped = line.strip().strip("\"',")
                    match = re.match(r"^([^:=]{1,80})\s*[:=]\s*(.+)$", stripped)
                    if match:
                        key = match.group(1).strip(" \"'")
                        metadata_key = re.search(r"(?i)(?:type|kind|policy|label|name|description|notes|类型|说明)$", key)
                        if SECRET_KEY_RE.search(key) and not metadata_key:
                            candidate = match.group(2).strip().strip("\"'")
                            if len(candidate) >= 4:
                                values.add(candidate)
                    elif path.suffix.casefold() not in {".json", ".jsonl"} and stripped and not stripped.startswith("#") and len(stripped) >= 6:
                        # 仅纯文本的无键整行可能是含空格口令；JSON 的网址、软件名和用户名不是秘密。
                        values.add(stripped)
        return values

    def outbound_problem(self, payload: Any) -> str | None:
        from urllib.parse import quote, quote_plus, unquote, unquote_plus

        text = json.dumps(payload, ensure_ascii=False) if not isinstance(payload, str) else payload
        if len(text) > MAX_OUTBOUND_SCAN_CHARS:
            return "外发内容超过秘密扫描上限，已拒绝"
        decoded = [text]
        for candidate in (unquote(text), unquote_plus(text)):
            if candidate not in decoded:
                decoded.append(candidate)

        fragment_count = 0
        decoded_bytes = 0
        for match in re.finditer(
            r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/])",
            text,
        ):
            fragment_count += 1
            if fragment_count > MAX_BASE64_SCAN_FRAGMENTS:
                return "外发内容包含过多编码片段，无法安全完成秘密扫描，已拒绝"
            candidate = match.group(0)
            try:
                raw = base64.b64decode(
                    candidate + "=" * (-len(candidate) % 4), validate=True
                )
            except (ValueError, base64.binascii.Error):
                continue
            decoded_bytes += len(raw)
            if decoded_bytes > MAX_BASE64_DECODED_BYTES:
                return "外发内容解码扫描超过安全上限，已拒绝"
            decoded_text = raw.decode("utf-8", errors="ignore")
            if decoded_text and decoded_text not in decoded:
                decoded.append(decoded_text)

        for candidate in decoded:
            if SECRET_VALUE_RE.search(candidate):
                return "外发内容疑似包含密码、Cookie、令牌或密钥"

        for secret in self._secret_values():
            if secret in text:
                return "外发内容包含本地账号密码目录中的秘密值"
            if len(secret) > 4096:
                # Avoid unbounded encoding work for unusually large secret values.
                continue
            variants = {
                secret,
                quote(secret, safe=""),
                quote_plus(secret),
                base64.b64encode(secret.encode("utf-8")).decode("ascii"),
            }
            if any(
                variant and any(variant in candidate for candidate in decoded)
                for variant in variants
            ):
                return "外发内容包含本地账号密码目录中的秘密值"
        return None

    @staticmethod
    def _validate_public_download_url(url: str) -> str:
        from urllib.parse import urlsplit
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None or parts.password is not None:
            raise GovernanceError("下载 URL 无效或含账号密码")
        host = parts.hostname.rstrip(".").casefold()
        if host in {"localhost", "metadata.google.internal"} or host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
            raise GovernanceError("下载目标属于本机或内部网络，已拒绝")
        try:
            addresses = sorted({
                item[4][0] for item in socket.getaddrinfo(
                    host, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM
                )
            })
        except OSError as error:
            raise GovernanceError("下载域名解析失败") from error
        if not addresses:
            raise GovernanceError("下载域名没有可用地址")
        for address in addresses:
            try:
                parsed = ipaddress.ip_address(address.split("%", 1)[0])
            except ValueError as error:
                raise GovernanceError("下载目标解析出无效 IP 地址") from error
            if not parsed.is_global:
                raise GovernanceError(f"下载目标解析到非公网地址 {address}，已拒绝")
        # Return a resolved public IP and connect directly to it below. This pins the
        # checked DNS result and prevents a second lookup from being rebound to a
        # private address between validation and connection.
        return addresses[0]

    def download(self, agent_id: str, url: str, raw_path: str) -> dict[str, Any]:
        from urllib.parse import urljoin, urlsplit, urlunsplit

        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None or parts.password is not None:
            raise GovernanceError("下载 URL 无效或含账号密码")
        problem = self.outbound_problem(url)
        if problem:
            raise GovernanceError(problem)
        target = self.require_write(agent_id, raw_path, "download")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.is_dir():
            raise GovernanceError("下载目标是目录")
        maximum = int(self.config.get("downloadMaxBytes", 512 * 1024 * 1024))
        current_url = url
        part: Path | None = None
        try:
            for redirect_count in range(6):
                current = urlsplit(current_url)
                pinned_ip = self._validate_public_download_url(current_url)
                host = current.hostname
                port = current.port or (443 if current.scheme == "https" else 80)
                if current.scheme == "https":
                    tls_context = ssl.create_default_context()
                    connection = http.client.HTTPSConnection(host, port, timeout=30, context=tls_context)
                    raw_socket = socket.create_connection((pinned_ip, port), timeout=30)
                    connection.sock = tls_context.wrap_socket(raw_socket, server_hostname=host)
                else:
                    connection = http.client.HTTPConnection(host, port, timeout=30)
                    connection.sock = socket.create_connection((pinned_ip, port), timeout=30)
                request_path = current.path or "/"
                if current.query:
                    request_path += "?" + current.query
                try:
                    connection.request("GET", request_path, headers={
                        "Host": current.netloc,
                        "User-Agent": "ArborRelay-Downloader/1",
                        "Connection": "close",
                    })
                    response = connection.getresponse()
                    if response.status in {301, 302, 303, 307, 308}:
                        location = response.getheader("Location")
                        response.read()
                        connection.close()
                        if not location or redirect_count == 5:
                            raise GovernanceError("下载重定向无效或超过上限")
                        current_url = urljoin(current_url, location)
                        continue
                    if response.status < 200 or response.status >= 300:
                        raise GovernanceError(f"下载服务器返回 HTTP {response.status}")
                    try:
                        length = int(response.getheader("Content-Length", "0") or 0)
                    except ValueError as error:
                        raise GovernanceError("下载服务器 Content-Length 无效") from error
                    if length > maximum:
                        raise GovernanceError("下载超过大小上限")
                    import tempfile
                    with tempfile.NamedTemporaryFile(
                        mode="wb", prefix="." + target.name + ".", suffix=".part",
                        dir=target.parent, delete=False
                    ) as output:
                        part = Path(output.name)
                        total = 0
                        while True:
                            chunk = response.read(1024 * 1024)
                            if not chunk:
                                break
                            total += len(chunk)
                            if total > maximum:
                                raise GovernanceError("下载超过大小上限")
                            output.write(chunk)
                    break
                finally:
                    connection.close()
            else:
                raise GovernanceError("下载重定向超过上限")
            # Recheck the destination after network I/O. The temporary file is an
            # exclusive same-directory file, never a predictable .part symlink.
            target = self.require_write(agent_id, raw_path, "download")
            if target.exists() and target.is_dir():
                raise GovernanceError("下载目标在下载期间变成目录")
            if part is None or self._has_reparse(part, self.root):
                raise GovernanceError("下载临时文件路径异常")
            os.replace(part, target)
        finally:
            if part is not None:
                part.unlink(missing_ok=True)
        safe_url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        self._audit("download", agent_id, url=safe_url, path=os.fspath(target.relative_to(self.root)))
        return {"url": safe_url, "path": os.fspath(target)}




# Load the host-policy module by file path so this core remains compatible with
# adapters that load governance.py through importlib.util.spec_from_file_location.
_POLICY_PATH = Path(__file__).with_name("host_policy.py")
_POLICY_NAME = "_worktree_host_policy_" + hashlib.sha256(str(_POLICY_PATH.resolve()).encode("utf-8")).hexdigest()[:12]
_POLICY_SPEC = importlib.util.spec_from_file_location(_POLICY_NAME, _POLICY_PATH)
if _POLICY_SPEC is None or _POLICY_SPEC.loader is None:
    raise RuntimeError("Cannot load ArborRelay host policy module")
_POLICY_MODULE = importlib.util.module_from_spec(_POLICY_SPEC)
sys.modules[_POLICY_NAME] = _POLICY_MODULE
_POLICY_SPEC.loader.exec_module(_POLICY_MODULE)
_POLICY_MODULE.bind(globals())
for _policy_name in _POLICY_MODULE.EXPORTED_FUNCTIONS:
    globals()[_policy_name] = getattr(_POLICY_MODULE, _policy_name)

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="多级分工作区治理")
    parser.add_argument("--root", help="主工作区绝对路径")
    sub = parser.add_subparsers(dest="command", required=True)

    def agent_command(name: str, actor: str = "--agent-id"):
        item = sub.add_parser(name)
        item.add_argument(actor, required=True)
        item.add_argument("--main", action="store_true")
        return item

    claim = agent_command("claim")
    claim.add_argument("--name", required=True)
    claim.add_argument("--platform", default="unknown")
    claim.add_argument("--session-id")
    release = agent_command("release")
    release.add_argument("--member", required=True)
    register = agent_command("register-agent")
    register.add_argument("--new-agent", required=True)
    register.add_argument("--function-id", required=True)
    register.add_argument("--platform", required=True)
    register.add_argument("--worktree-id")
    register.add_argument("--user-prompt")
    assign = agent_command("assign")
    assign.add_argument("--member", required=True)
    assign.add_argument("--node", required=True)
    assign.add_argument("--role", choices=["worktree", "editor"], default="editor")
    create = agent_command("create-workspace")
    create.add_argument("--parent", required=True)
    create.add_argument("--name", required=True)
    move_node = agent_command("move-node")
    move_node.add_argument("--old", required=True)
    move_node.add_argument("--new-parent")
    move_node.add_argument("--new-name", required=True)
    regroup = agent_command("regroup")
    regroup.add_argument("--parent", required=True)
    regroup.add_argument("--plan", required=True, help="主工作区内的收编计划 JSON 文件")
    delete_workspace = agent_command("delete-workspace")
    delete_workspace.add_argument("--node", required=True)
    delete_workspace.add_argument("--confirm", action="store_true")
    delete_workspace.add_argument("--mode", choices=["single-move-files", "single-delete-files", "recursive"], default="single-move-files")
    uninstall_workspace = agent_command("uninstall-workspace")
    uninstall_workspace.add_argument("--confirm", action="store_true")
    move_path = agent_command("move-path")
    move_path.add_argument("--source", required=True)
    move_path.add_argument("--target", required=True)
    check = agent_command("check")
    check.add_argument("--path", required=True)
    check.add_argument("--operation", choices=["read", "write", "download", "move"], default="write")
    recycle = agent_command("recycle")
    recycle.add_argument("--path", required=True)
    restore = agent_command("restore")
    restore.add_argument("--entry-id", required=True)
    clean = agent_command("clean")
    clean.add_argument("--path", required=True)
    clean_auto = agent_command("clean-auto")
    clean_auto.add_argument("--execute", action="store_true")
    download = agent_command("download")
    download.add_argument("--url", required=True)
    download.add_argument("--path", required=True)
    save = agent_command("context-save")
    save.add_argument("--session-id", required=True)
    save.add_argument("--summary", required=True)
    load = agent_command("context-load")
    load.add_argument("--function-id")
    context_status = agent_command("context-status")
    context_status.add_argument("--session-id", required=True)
    confirm_upload = agent_command("confirm-qoder-upload")
    confirm_upload.add_argument("--member", required=True)
    confirm_upload.add_argument("--path", required=True)
    confirm_upload.add_argument("--url", required=True)
    confirm_upload.add_argument("--session-id", required=True)
    quota = agent_command("quota-apply")
    quota.add_argument("--session-id", required=True)
    quota.add_argument("--note", default="")
    for read_only_command in ("status", "verify"):
        item = sub.add_parser(read_only_command)
        item.add_argument("--agent-id")
        item.add_argument("--main", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        governance = Governance(Path(args.root).resolve() if args.root else discover_root())
        command = args.command

        def require_main_status_access() -> None:
            caller = governance.resolve_identity({})
            if args.agent_id and args.agent_id != caller:
                raise GovernanceError("治理状态命令的 --agent-id 必须匹配可信宿主身份")
            if not governance.is_main(caller, True):
                raise GovernanceError("完整治理状态仅可信主 Agent 管理员可读取")

        if command == "status":
            require_main_status_access()
            result = governance.status()
        elif command == "verify":
            require_main_status_access()
            result = governance.status()
            if result["problems"]:
                raise GovernanceError("；".join(result["problems"]))
        elif command == "claim":
            result = governance.claim(args.agent_id, args.name, args.platform, os.environ.get("WORKSPACE_HOST_SESSION_ID") or os.environ.get("WORKSPACE_SESSION_ID"))
        elif command == "register-agent":
            result = governance.register_agent(args.agent_id, args.new_agent, args.function_id, args.platform, args.worktree_id, args.main, args.user_prompt)
        elif command == "assign":
            result = governance.assign(args.agent_id, args.member, args.node, args.role, args.main)
        elif command == "create-workspace":
            result = governance.create_workspace(args.agent_id, args.parent, args.name)
        elif command == "move-node":
            result = governance.move_node(args.agent_id, args.old, args.new_parent, args.new_name, args.main)
        elif command == "regroup":
            plan_path = governance._canonical(args.plan)
            if not inside(governance.root, plan_path):
                raise GovernanceError("收编计划必须位于主工作区内")
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            result = governance.regroup(args.agent_id, args.parent, plan, args.main)
        elif command == "delete-workspace":
            result = governance.delete_workspace(args.agent_id, args.node, args.confirm, args.main, args.mode)
        elif command == "uninstall-workspace":
            result = governance.uninstall_workspace(args.agent_id, args.confirm)
        elif command == "release":
            result = governance.release(args.agent_id, args.member, args.main)
        elif command == "move-path":
            result = governance.move_path(args.agent_id, args.source, args.target)
        elif command == "check":
            ok, reason, path = governance.check(args.agent_id, args.path, args.operation, args.main)
            result = {"allowed": ok, "reason": reason, "path": os.fspath(path)}
            if not ok:
                raise GovernanceError(reason)
        elif command == "recycle":
            result = governance.recycle(args.agent_id, args.path)
        elif command == "restore":
            result = governance.restore(args.agent_id, args.entry_id)
        elif command == "clean":
            result = governance.clean(args.agent_id, args.path)
        elif command == "clean-auto":
            result = governance.clean_auto(args.agent_id, args.execute)
            if result["errors"]:
                raise GovernanceError("自主清理未完全成功：" + "；".join(item["path"] for item in result["errors"]))
        elif command == "download":
            result = governance.download(args.agent_id, args.url, args.path)
        elif command == "context-save":
            result = governance.context_save(args.agent_id, args.session_id, args.summary)
        elif command == "context-load":
            result = governance.context_load(args.agent_id, args.function_id)
        elif command == "context-status":
            result = governance.context_status(args.agent_id, args.session_id)
        elif command == "quota-apply":
            result = governance.quota_apply(args.agent_id, args.session_id, args.note, args.main)
        elif command == "confirm-qoder-upload":
            result = governance.confirm_qoder_upload(args.agent_id, args.member, args.path, args.url, args.session_id, args.main)
        else:
            raise GovernanceError("未知命令")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (GovernanceError, OSError, ValueError, json.JSONDecodeError) as error:
        print(json.dumps({"allowed": False, "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
