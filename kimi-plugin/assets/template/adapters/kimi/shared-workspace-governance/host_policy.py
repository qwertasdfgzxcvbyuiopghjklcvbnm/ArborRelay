"""Host-specific tool and command policy.

This module deliberately contains no host-session or identity implementation.
Adapters provide an authenticated Governance instance and this policy evaluates
the operation against that shared governance API.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import urllib.parse
from pathlib import Path, PurePath, PurePosixPath
from typing import Any

CORE_DEPENDENCIES = ["GovernanceError","CU_FORBIDDEN_RE","BROWSER_READ_ACTIONS","DELETE_TOOLS","MOVE_TOOLS","MUTATING_TOOL_WORDS","READ_TOOLS","READ_TOOL_PREFIXES","SAFE_GOVERNANCE_COMMANDS","SAFE_SHELL_COMMANDS","SHELL_TOOLS","WRITE_TOOLS","inside"]

def bind(core_globals: dict[str, Any]) -> None:
    missing = [name for name in CORE_DEPENDENCIES if name not in core_globals]
    if missing:
        raise RuntimeError("Host policy core dependencies missing: " + ", ".join(missing))
    globals().update({name: core_globals[name] for name in CORE_DEPENDENCIES})

EXPORTED_FUNCTIONS = ["discover_root","_tool_basename","_patch_paths","_path_values","_looks_like_local_path","_unclassified_path_values","_canonical_tool_path","_all_path_like_values","_local_file_target_values","_governance_parts","_gh_destination","_gh_repository_destination","_environment_roots","_write_roots","_inside_any","_effective_command_base","_reparse_in_roots","decide_git","decide_elan","decide_lake","decide_script_command","decide_cd","decide_gh","decide_curl","decide_shell","decide_cu","_qoder_host","_qoder_urls","_qoder_path_values","_qoder_embedded_paths","_qoder_document_paths","_qoder_required_suffixes","_qoder_mcp_parts","_qoder_grant","_qoder_upload_intent","_browser_submit_intent","decide_qoder_node","decide_github_mcp","decide_qoder_target","decide_qoder_tool","decide_tool"]

def _registered_workspace_roots() -> list[Path]:
    """Return only user-registered roots; never infer trust from a caller-controlled cwd."""
    candidates: list[str] = []
    raw = os.environ.get("ARBORRELAY_PROJECTS", "")
    candidates.extend(item for item in raw.split(os.pathsep) if item.strip())
    registry = Path.home() / ".arborrelay" / "projects.json"
    if registry.is_file():
        try:
            data = json.loads(registry.read_text(encoding="utf-8"))
            items = data.get("projects", []) if isinstance(data, dict) else data
            if isinstance(items, list):
                candidates.extend(item for item in items if isinstance(item, str) and item.strip())
        except (OSError, json.JSONDecodeError):
            pass

    roots: list[Path] = []
    for item in candidates:
        try:
            candidate = Path(item).expanduser()
            if not candidate.is_absolute():
                continue
            root = candidate.resolve(strict=True)
            if (root / ".governance" / "config.json").is_file() and root not in roots:
                roots.append(root)
        except (OSError, RuntimeError):
            continue
    return roots


def discover_root(start: Path | None = None) -> Path:
    """Resolve a governance root from an explicit host setting or user registration.

    The supplied start/cwd is only a selector inside registered roots. A nested
    .governance/config.json created in an Agent-writable directory is never a trust root.
    """
    explicit = os.environ.get("WORKSPACE_ROOT", "").strip()
    if explicit:
        configured = Path(explicit).expanduser()
        if not configured.is_absolute():
            raise GovernanceError("WORKSPACE_ROOT 必须是绝对路径")
        root = configured.resolve(strict=True)
        if not (root / ".governance" / "config.json").is_file():
            raise GovernanceError("WORKSPACE_ROOT 未包含有效的 .governance/config.json")
        return root

    current = (start or Path.cwd()).resolve()
    matches = [
        root for root in _registered_workspace_roots()
        if current == root or root in current.parents
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise GovernanceError("当前目录同时位于多个已登记工作区内；请明确设置 WORKSPACE_ROOT")
    raise GovernanceError("找不到已登记的主工作区；请设置 WORKSPACE_ROOT 或登记到 ~/.arborrelay/projects.json")


def _tool_basename(name: str) -> str:
    return name.rsplit("__", 1)[-1].rsplit("/", 1)[-1].casefold()


def _patch_paths(text: str) -> list[str]:
    """Extract explicit file targets from common patch and unified-diff formats."""
    paths: list[str] = []
    patch_prefixes = (
        "*** Update File:", "*** Add File:", "*** Delete File:",
        "*** Move to:", "*** Copy to:",
    )
    for line in text.splitlines():
        stripped = line.strip()
        matched = False
        for prefix in patch_prefixes:
            if stripped.startswith(prefix):
                candidate = stripped[len(prefix):].strip().strip('"').strip("'")
                if candidate:
                    paths.append(candidate)
                matched = True
                break
        if matched:
            continue
        if stripped.startswith("--- ") or stripped.startswith("+++ "):
            candidate = stripped[4:].split("\t", 1)[0].strip()
            if candidate and candidate != "/dev/null":
                if candidate.startswith(("a/", "b/")):
                    candidate = candidate[2:]
                paths.append(candidate)
    return paths


def _path_values(value: Any) -> list[str]:
    """Extract scalar, collection and patch path arguments from nested payloads."""
    paths: list[str] = []
    scalar_keys = {
        "path", "file", "file_path", "filepath", "destination", "destination_path",
        "target", "target_path", "source", "source_path", "old_path", "new_path",
        "from_path", "to_path", "src_path", "dst_path", "directory", "folder",
        "cwd", "working_directory", "workdir", "source_dir", "target_dir",
        "filename", "file_name", "document_path", "resource_path", "local_path",
        "input_path", "output_path", "absolute_path", "relative_path", "notebook_path",
        "script_path", "config_path", "manifest_path", "attachment_path", "file_uri",
    }
    collection_keys = {
        "paths", "files", "file_paths", "directories", "folders",
        "filenames", "file_names", "resource_paths", "attachment_paths",
    }
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = re.sub(r"(?<!^)(?=[A-Z])", "_", str(key)).casefold()
            if normalized in scalar_keys and isinstance(item, str):
                paths.append(item)
            elif normalized in {"patch", "diff", "patch_text", "patch_content", "diff_text"} and isinstance(item, str):
                paths.extend(_patch_paths(item))
            elif normalized in collection_keys:
                if isinstance(item, str):
                    paths.append(item)
                elif isinstance(item, list):
                    for entry in item:
                        if isinstance(entry, str):
                            paths.append(entry)
                        elif isinstance(entry, (dict, list)):
                            paths.extend(_path_values(entry))
                elif isinstance(item, dict):
                    paths.extend(_path_values(item))
            elif isinstance(item, (dict, list)):
                paths.extend(_path_values(item))
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, (dict, list)):
                paths.extend(_path_values(item))
    return paths


_PATHISH_ARGUMENT_KEYS = {
    "resource", "resource_uri", "uri", "document", "document_name",
    "name", "attachment", "attachment_name", "local_file", "local_resource",
    "file_ref", "file_reference", "resources", "documents", "attachments", "uris", "url",
}


def _looks_like_local_path(value: str) -> bool:
    raw = value.strip().strip("\"'")
    if not raw or raw.casefold().startswith(("http://", "https://", "ftp://")):
        return False
    if raw.casefold().startswith("file://"):
        return True
    if raw.startswith(("/", "\\\\", "~", "./", "../", ".\\", "..\\")):
        return True
    if re.match(r"^[A-Za-z]:[\\/]", raw) or "/" in raw or "\\" in raw:
        return True
    parts = [part.casefold() for part in re.split(r"[\\/]+", raw) if part]
    sensitive_names = {
        ".governance", ".workspace", ".env", "accounts", "account",
        "credentials", "credential", "secrets", "secret", "tokens", "token",
        "passwords", "password", "api_key", "api_token", "access_token",
        "refresh_token", "secret_key", "client_secret", "id_token",
        "private_key", "id_rsa", "id_ed25519", "cookie", "cookies", "session",
        "sessions", ".ssh", ".aws", "账号密码", "账号", "密码", "私钥", "密钥",
    }
    if any(part in sensitive_names for part in parts):
        return True
    return bool(re.search(
        r"(?i)(?:accounts[.]json|credential-policy[.]json|[.]env(?:[.][a-z0-9_-]+)?|"
        r"[.](?:pem|key|p12|pfx)|[.](?:json|ya?ml|toml|ini|txt|md|py|js|ts|lean|csv|log|db|sqlite|pdf|docx|xlsx|pptx))$",
        raw,
    ))


def _unclassified_path_values(value: Any) -> list[str]:
    """Catch path-like values carried under adapter-specific, unrecognized keys."""
    paths: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = re.sub(r"(?<!^)(?=[A-Z])", "_", str(key)).casefold()
            if normalized in _PATHISH_ARGUMENT_KEYS:
                if isinstance(item, str) and _looks_like_local_path(item):
                    paths.append(item)
                elif isinstance(item, list):
                    paths.extend(entry for entry in item if isinstance(entry, str) and _looks_like_local_path(entry))
            if isinstance(item, (dict, list)):
                paths.extend(_unclassified_path_values(item))
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str) and _looks_like_local_path(item):
                paths.append(item)
            elif isinstance(item, (dict, list)):
                paths.extend(_unclassified_path_values(item))
    return paths


def _canonical_tool_path(governance: Governance, raw_path: str, base: Path) -> Path:
    """Normalize file:// URIs before applying shared path and credential guards."""
    value = str(raw_path).strip().strip("\"'")
    if not value.casefold().startswith("file:"):
        return governance._canonical(value, base)
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme.casefold() != "file" or parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise GovernanceError("拒绝含歧义信息的本地 file URI")
    decoded = urllib.parse.unquote(parsed.path)
    if parsed.netloc and re.fullmatch(r"[A-Za-z]:", parsed.netloc):
        decoded = parsed.netloc + decoded
    elif parsed.netloc and parsed.netloc.casefold() != "localhost":
        decoded = "//" + parsed.netloc + decoded
    if os.name == "nt" and re.match(r"^/[A-Za-z]:[\\/]", decoded):
        decoded = decoded[1:]
    if not decoded:
        raise GovernanceError("本地 file URI 缺少文件路径")
    return governance._canonical(decoded, base)


def _all_path_like_values(value: Any) -> list[str]:
    """Find local path-like strings in read-oriented adapter payloads."""
    paths: list[str] = []
    if isinstance(value, dict):
        normalized_items = {
            re.sub(r"(?<!^)(?=[A-Z])", "_", str(key)).casefold(): item
            for key, item in value.items()
        }
        has_explicit_scope = any(
            isinstance(normalized_items.get(key), str) and normalized_items[key].strip()
            for key in ("path", "file_path", "filepath", "directory", "folder", "cwd", "working_directory", "workdir")
        )
        for key, item in value.items():
            normalized = re.sub(r"(?<!^)(?=[A-Z])", "_", str(key)).casefold()
            # A wildcard glob/search pattern is not itself a filesystem path
            # when the caller has supplied an explicit directory scope. Keep
            # literal filename patterns (for example ".env") path-checked.
            if (
                has_explicit_scope
                and normalized in {"pattern", "glob", "regex", "search_pattern", "file_pattern"}
                and isinstance(item, str)
                and any(character in item for character in "*?[]")
            ):
                continue
            if isinstance(item, str) and _looks_like_local_path(item):
                paths.append(item)
            elif isinstance(item, (dict, list)):
                paths.extend(_all_path_like_values(item))
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str) and _looks_like_local_path(item):
                paths.append(item)
            elif isinstance(item, (dict, list)):
                paths.extend(_all_path_like_values(item))
    return paths


def _local_file_target_values(value: Any) -> list[str]:
    """Find local paths supplied as browser or resource URLs."""
    paths: list[str] = []
    url_keys = {"url", "uri", "file_uri", "resource_uri"}
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = re.sub(r"(?<!^)(?=[A-Z])", "_", str(key)).casefold()
            if normalized in url_keys and isinstance(item, str) and _looks_like_local_path(item):
                paths.append(item)
            if isinstance(item, (dict, list)):
                paths.extend(_local_file_target_values(item))
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, (dict, list)):
                paths.extend(_local_file_target_values(item))
    return paths


def _split_command(command: str, windows: bool | None = None) -> list[str]:
    """Split a host command without treating Windows path separators as escapes."""
    use_windows = os.name == "nt" if windows is None else windows
    if not use_windows:
        return shlex.split(command, posix=True)
    lexer = shlex.shlex(command, posix=False)
    lexer.whitespace_split = True
    lexer.commenters = ""
    tokens = list(lexer)
    normalized: list[str] = []
    for token in tokens:
        if len(token) >= 2 and token[0] == token[-1] and token[0] in {"'", '"'}:
            token = token[1:-1]
        normalized.append(token)
    return normalized


def _governance_parts(command: str, governance: Governance, cwd: str | None) -> list[str] | None:
    """Recognize only the canonical, non-reparse governance CLI entry point.

    A matching basename is not proof that a script is trusted. Return an empty
    list for any attempted but invalid governance.py invocation so callers fail closed.
    """
    try:
        tokens = _split_command(command)
    except ValueError:
        return None
    if not any(PurePath(token).name.casefold() == "governance.py" for token in tokens):
        return None
    if not tokens:
        return []

    executable = PurePath(tokens[0]).name.casefold()
    interpreters = {"python", "python3", "py", "python.exe", "python3.exe", "py.exe"}
    if executable not in interpreters:
        return []

    index = 1
    allowed_interpreter_flags = {"-B", "-O", "-u", "-E", "-s"}
    while index < len(tokens) and tokens[index] in allowed_interpreter_flags:
        index += 1
    if index >= len(tokens) or PurePath(tokens[index]).name.casefold() != "governance.py":
        return []

    base = Path(cwd).resolve() if cwd else governance.root
    supplied = Path(tokens[index])
    candidate = supplied if supplied.is_absolute() else base / supplied
    expected = governance.root / ".governance" / "governance.py"
    candidate_key = os.path.normcase(os.path.abspath(os.fspath(candidate)))
    expected_key = os.path.normcase(os.path.abspath(os.fspath(expected)))
    if candidate_key != expected_key or not expected.is_file():
        return []
    try:
        if governance._has_reparse(expected, governance.root):
            return []
    except (OSError, RuntimeError):
        return []
    return tokens[index + 1:]


def _gh_destination(governance: Governance, agent_id: str, tokens: list[str], start: int,
                    base: Path, destination: str | None = None) -> tuple[bool, str]:
    destination = destination if destination is not None else next((token for token in tokens[start:] if not token.startswith("-")), os.fspath(base))
    target = destination if Path(destination).is_absolute() else os.fspath(base / destination)
    ok, reason, _ = governance.check(agent_id, target, "write", base=base)
    if not ok:
        return False, "GitHub 本地写入目录越权：" + reason
    return True, "GitHub 本地写入目录通过"


def _gh_repository_destination(governance: Governance, agent_id: str, tokens: list[str], start: int,
                               base: Path) -> tuple[bool, str]:
    operands = [token for token in tokens[start:] if not token.startswith("-")]
    repository_index = next((index for index, token in enumerate(operands) if "/" in token or ":" in token or token.endswith(".git")), 0)
    destination = operands[repository_index + 1] if repository_index + 1 < len(operands) else os.fspath(base)
    return _gh_destination(governance, agent_id, tokens, start, base, destination=destination)


def _environment_roots(governance: Governance, agent_id: str, include_read: bool = True) -> list[Path]:
    policy = governance.qoder_tool_policy(agent_id) or {}
    raw_roots = [policy.get("scope")]
    if include_read:
        raw_roots.extend(policy.get("additionalReadRoots", []))
    raw_roots.extend(policy.get("additionalWriteRoots", []))
    roots: list[Path] = []
    for raw_root in raw_roots:
        if raw_root:
            root = governance._canonical(raw_root)
            if root not in roots:
                roots.append(root)
    return roots


def _write_roots(governance: Governance, agent_id: str) -> list[Path]:
    return _environment_roots(governance, agent_id, include_read=False)


def _inside_any(roots: list[Path], path: Path) -> bool:
    return any(inside(root, path) for root in roots)


def _effective_command_base(governance: Governance, agent_id: str, tokens: list[str],
                            cwd: str | None) -> tuple[Path, list[str], str | None]:
    base = Path(cwd).resolve() if cwd else governance.root
    args = list(tokens[1:])
    for flag in ("-C", "--dir", "--directory"):
        while flag in args:
            index = args.index(flag)
            if index + 1 >= len(args):
                return base, args, f"{flag} 缺少路径"
            raw_path = args[index + 1]
            candidate = Path(raw_path).resolve() if Path(raw_path).is_absolute() else (base / raw_path).resolve()
            if not _inside_any(_environment_roots(governance, agent_id), candidate):
                return base, args, f"{flag} 路径越权：{raw_path}"
            base = candidate
            args = args[:index] + args[index + 2:]
    for prefix in ("-d=", "--dir=", "--directory="):
        for token in list(args):
            if token.startswith(prefix):
                raw_path = token.split("=", 1)[1]
                candidate = Path(raw_path).resolve() if Path(raw_path).is_absolute() else (base / raw_path).resolve()
                if not _inside_any(_environment_roots(governance, agent_id), candidate):
                    return base, args, f"{prefix} 路径越权：{raw_path}"
                base = candidate
                args.remove(token)
    return base, args, None


def _reparse_in_roots(governance: Governance, roots: list[Path], path: Path) -> bool:
    return any(inside(root, path) and governance._has_reparse(path, root) for root in roots)


def decide_git(governance: Governance, agent_id: str, tokens: list[str], cwd: str | None,
               session_id: str) -> tuple[bool, str]:
    problem = governance.outbound_problem(tokens)
    if problem:
        return False, problem
    base, args, problem = _effective_command_base(governance, agent_id, tokens, cwd)
    if problem:
        return False, problem
    if not args or args[0] in {"help", "--help", "--version", "version"}:
        return True, "Git 基本信息允许"
    write_roots = _write_roots(governance, agent_id)
    command = " ".join(tokens)
    subcommand = args[0].casefold()
    def git_read_only(command_name: str, tail: list[str]) -> bool:
        # Reject options that can write files or execute external helpers even on nominally read commands.
        blocked = {"--output", "--ext-diff", "--textconv", "--open-files-in-pager", "--exec-path"}
        if any(token in blocked or token.startswith("--output=") for token in tail):
            return False
        if command_name in {"status", "diff", "log", "show", "rev-parse", "ls-files", "ls-remote",
                            "grep", "describe", "blame", "shortlog", "count-objects", "verify-pack", "cat-file"}:
            return True
        if command_name == "remote":
            return not tail or all(token in {"-v", "--verbose"} for token in tail) or (
                tail[0] in {"show", "get-url"} and not any(token in {"add", "remove", "rename", "set-url"} for token in tail)
            )
        if command_name == "branch":
            allowed = {"-a", "-r", "-v", "-vv", "--all", "--remotes", "--verbose", "--list", "-l",
                       "--show-current", "--contains", "--merged", "--no-merged", "--points-at",
                       "--format", "--column", "--no-column", "--color", "--no-color"}
            return not tail or all(token in allowed or token.startswith(("--format=", "--color=")) for token in tail)
        if command_name == "tag":
            allowed = {"-l", "--list", "--contains", "--no-contains", "--merged", "--no-merged",
                       "--points-at", "--sort", "--format", "--column", "--no-column", "--color", "--no-color"}
            return not tail or all(token in allowed or token.startswith(("--sort=", "--format=", "--color=")) for token in tail)
        if command_name == "config":
            read_flags = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l",
                          "--name-only", "--show-origin", "--show-scope", "--includes", "--null"}
            return bool(tail) and not any(token in {"--global", "--system", "--worktree", "--edit", "--unset",
                                                      "--unset-all", "--add", "--replace-all", "--remove-section",
                                                      "--rename-section"} for token in tail) and any(
                token in read_flags for token in tail
            )
        return False

    if subcommand == "config" and any(
        token in {"--global", "--system", "--worktree", "--file", "-f"} or token.startswith("--file=")
        for token in args[1:]
    ):
        return False, "Git config 不允许修改用户级、系统级或仓库外配置"
    read_subcommands = {"status", "diff", "log", "show", "rev-parse", "ls-files", "ls-remote", "grep",
                        "describe", "blame", "shortlog", "count-objects", "verify-pack", "cat-file",
                        "remote", "branch", "tag", "config"}
    local_write_subcommands = {
        "clone", "fetch", "pull", "checkout", "switch", "restore", "add", "commit", "merge", "rebase", "cherry-pick",
        "submodule", "init", "remote", "branch", "tag", "stash", "config",
    }
    if subcommand in read_subcommands and git_read_only(subcommand, args[1:]):
        return True, "Git 精确只读形式允许"
    if subcommand == "clone":
        operands = [token for token in args[1:] if not token.startswith("-")]
        repository_index = next((index for index, token in enumerate(operands) if "/" in token or ":" in token or token.endswith(".git")), 0)
        destination = operands[repository_index + 1] if repository_index + 1 < len(operands) else os.fspath(base)
        target = Path(destination).resolve() if Path(destination).is_absolute() else (base / destination).resolve()
        if not _inside_any(write_roots, target):
            return False, "Git clone 目标只能位于授权环境目录"
        if _reparse_in_roots(governance, write_roots, target):
            return False, "Git clone 目标含链接或重解析点，已拒绝"
        return True, "Git clone 目标位于授权环境目录"
    if subcommand in local_write_subcommands and _inside_any(write_roots, base):
        if subcommand == "clean" and "-n" not in args and "--dry-run" not in args:
            return governance.consume_prompt_action(agent_id, session_id, "local-command", {"command": command, "cwd": os.fspath(base)})
        return True, "Git 本地写入子命令位于授权环境目录"
    if subcommand == "push" and _inside_any(write_roots, base):
        return governance.consume_prompt_action(agent_id, session_id, "github-command", {"command": command, "cwd": os.fspath(base)})
    if subcommand in {"reset", "clean", "apply", "am"} and _inside_any(write_roots, base):
        return governance.consume_prompt_action(agent_id, session_id, "local-command", {"command": command, "cwd": os.fspath(base)})
    return False, f"未适配的 Git 子命令：{subcommand}"


def decide_elan(governance: Governance, agent_id: str, tokens: list[str], cwd: str | None,
                session_id: str) -> tuple[bool, str]:
    problem = governance.outbound_problem(tokens)
    if problem:
        return False, problem
    if len(tokens) == 1 or tokens[1] in {"help", "--help", "--version", "version", "show", "which"}:
        return True, "Lean 工具链只读信息允许"
    if len(tokens) > 2 and tokens[1] == "toolchain" and tokens[2] in {"list", "link", "unlink", "install", "uninstall"}:
        if tokens[2] == "list":
            return True, "Lean 工具链只读列表允许"
    return governance.consume_prompt_action(agent_id, session_id, "local-command", {"command": " ".join(tokens), "cwd": os.fspath(Path(cwd).resolve() if cwd else governance.root)})


def decide_lake(governance: Governance, agent_id: str, tokens: list[str], cwd: str | None) -> tuple[bool, str]:
    problem = governance.outbound_problem(tokens)
    if problem:
        return False, problem
    base, args, problem = _effective_command_base(governance, agent_id, tokens, cwd)
    if problem:
        return False, problem
    if not args or args[0] in {"help", "--help", "--version", "version"}:
        return True, "Lake 基本信息允许"
    if args[0] == "exe" and args[1:3] == ["cache", "get"] and _inside_any(_write_roots(governance, agent_id), base):
        return True, "Lake 缓存下载位于授权环境目录"
    if args[0] in {"build", "update", "env"} and _inside_any(_write_roots(governance, agent_id), base):
        return True, "Lake 构建位于授权环境目录"
    return False, f"未适配的 Lake 子命令：{args[0] if args else ''}"


def decide_script_command(governance: Governance, agent_id: str, tokens: list[str], cwd: str | None,
                          session_id: str, interpreter: str) -> tuple[bool, str]:
    problem = governance.outbound_problem(tokens)
    if problem:
        return False, problem
    forbidden = {"-c", "-m", "-i", "--interactive", "-", "/c", "/k"}
    if any(token in forbidden for token in tokens[1:]) or any(token.startswith("--") for token in tokens[1:]):
        return False, "脚本解释器不接受 -c、-m、交互模式或长选项"
    allowed_flags = {"-B", "-O", "-u", "-E", "-s", "-e", "-x", "-v"} if interpreter in {"python", "python3", "py"} else {"-e", "-u", "-x", "-v"}
    if any(token.startswith("-") and token not in allowed_flags for token in tokens[1:]):
        return False, "脚本解释器包含未审查选项"
    operands = [token for token in tokens[1:] if not token.startswith("-")]
    if not operands:
        return False, "脚本命令缺少脚本文件"
    base = Path(cwd).resolve() if cwd else governance.root
    write_roots = _write_roots(governance, agent_id)
    script = Path(operands[0]).resolve() if Path(operands[0]).is_absolute() else (base / operands[0]).resolve()
    if governance._is_credential_hardlink_alias(script):
        return False, "脚本文件与受保护凭据存在硬链接别名，拒绝执行"
    if not _inside_any(write_roots, script):
        return False, "脚本文件只能位于授权环境目录"
    if not _inside_any(write_roots, base):
        return False, "脚本工作目录只能位于授权环境目录；请为该 Bash 调用设置环境目录"
    command = " ".join(tokens)
    # Bind the user approval to the exact canonical script bytes. This detects
    # post-registration edits; it does not sandbox the executed process.
    return governance.consume_prompt_action(
        agent_id, session_id, "local-command",
        {"command": command, "cwd": os.fspath(base), "path": os.fspath(script)},
    )


def decide_cd(governance: Governance, agent_id: str, tokens: list[str] | str, cwd: str | None) -> tuple[bool, str]:
    raw_path = ""
    if isinstance(tokens, str):
        match = re.match(r"^\s*cd\s+(.+?)\s*$", tokens, re.IGNORECASE | re.DOTALL)
        if not match:
            return False, "cd 缺少目标目录"
        raw_path = match.group(1).strip().strip("\"'")
    else:
        if len(tokens) != 2 or tokens[1].startswith("-"):
            return False, "cd 只允许切换到明确的授权目录，不接受选项或链式命令"
        raw_path = tokens[1]
    if not raw_path or raw_path.startswith("-"):
        return False, "cd 缺少有效目标目录"
    base = Path(cwd).resolve() if cwd else governance.root
    target = Path(raw_path).resolve() if Path(raw_path).is_absolute() else (base / raw_path).resolve()
    roots = [governance.root, *_environment_roots(governance, agent_id)]
    if not _inside_any(roots, target) or _reparse_in_roots(governance, roots, target):
        return False, "cd 目标目录越权或含链接"
    return True, "cd 目标位于授权目录"


def decide_gh(governance: Governance, agent_id: str, tokens: list[str], cwd: str | None, session_id: str = "") -> tuple[bool, str]:
    problem = governance.outbound_problem(tokens)
    if problem:
        return False, problem
    base = Path(cwd).resolve() if cwd else governance.root
    if len(tokens) == 1 or tokens[1] in {"help", "--help", "--version", "version"}:
        return True, "GitHub CLI 基本信息允许"
    if tokens[1] == "auth":
        return False, "GitHub 登录和令牌只能由凭据守卫处理"
    command = " ".join(tokens)
    if tokens[1] == "api":
        method = "GET"
        for index, token in enumerate(tokens):
            if token in {"-X", "--method"} and index + 1 < len(tokens):
                method = tokens[index + 1].upper()
        has_payload = any(token in {"-f", "-F", "--field", "--raw-field", "--input"} for token in tokens)
        if method == "GET" and not has_payload:
            return True, "GitHub API 只读请求允许"
        return governance.consume_prompt_action(agent_id, session_id, "github-command", {"command": command, "cwd": os.fspath(base)})
    read_commands = {
        "view", "list", "diff", "checks", "status", "search", "browse", "download", "show", "inspect", "preview",
    }
    if tokens[1] in {"search", "browse"} or (len(tokens) > 2 and tokens[2] in read_commands):
        if tokens[1] in {"release", "run"} and tokens[2] == "download":
            return _gh_destination(governance, agent_id, tokens, 3, base)
        return True, "GitHub 只读子命令允许"
    if tokens[1] == "repo" and len(tokens) > 2 and tokens[2] == "clone":
        return _gh_repository_destination(governance, agent_id, tokens, 3, base)
    if tokens[1] == "pr" and len(tokens) > 2 and tokens[2] == "checkout":
        return _gh_destination(governance, agent_id, tokens, 2, base)
    external_writes = {
        "create", "fork", "comment", "edit", "close", "reopen", "delete", "merge", "review", "ready", "lock", "unlock",
        "publish", "rerun", "cancel", "run", "enable", "disable", "rename", "transfer", "archive", "unarchive", "set-default",
        "pin", "unpin", "approve", "request-changes", "add", "remove", "sync", "set", "unset", "link", "unlink",
    }
    if len(tokens) > 2 and tokens[2] in external_writes:
        if tokens[1] == "repo" and tokens[2] == "fork" and "--clone" in tokens:
            allowed, reason = _gh_repository_destination(governance, agent_id, tokens, 3, base)
            if not allowed:
                return False, reason
        return governance.consume_prompt_action(agent_id, session_id, "github-command", {"command": command, "cwd": os.fspath(base)})
    return False, f"未适配的 GitHub 子命令：{tokens[1] if len(tokens) > 1 else ''} {tokens[2] if len(tokens) > 2 else ''}"


def _curl_restricted_options(tokens: list[str]) -> str | None:
    """Reject curl options that can source secrets, add request bodies, or load config."""
    body_options = (
        "--data", "--data-raw", "--data-binary", "--data-urlencode", "--data-ascii",
        "--form", "--form-string", "--upload-file", "--json",
    )
    secret_options = (
        "--cookie", "--cookie-jar", "--user", "--proxy-user", "--proxy-header", "--netrc",
        "--netrc-file", "--oauth2-bearer", "--cert", "--key", "--pass",
        "--proxy-cert", "--proxy-key", "--proxy-pass",
    )
    for index, token in enumerate(tokens[1:], start=1):
        folded = token.casefold()
        if token in {"--config", "-K"} or folded.startswith("--config=") or token.startswith("-K") and len(token) > 2:
            return "curl 不得读取外部配置文件或标准输入"
        if token in {"-k", "--insecure"}:
            return "curl 不得关闭 TLS 证书校验"
        if any(folded == option or folded.startswith(option + "=") for option in secret_options):
            return "curl 不得读取或发送 Cookie、账号、令牌或客户端凭据"
        if token in {"-b", "-c", "-u", "-U", "-E"} or any(
            token.startswith(option) and len(token) > len(option)
            for option in ("-b", "-c", "-u", "-U", "-E")
        ):
            return "curl 不得读取或发送 Cookie、账号或凭据文件"
        if any(folded == option or folded.startswith(option + "=") for option in body_options):
            return "curl 不得携带请求体、表单或上传文件"
        if any(token == option or (token.startswith(option) and len(token) > len(option)) for option in ("-d", "-F", "-T")):
            return "curl 不得携带请求体、表单或上传文件"
        if token in {"-H", "--header", "--proxy-header"} and index + 1 < len(tokens) and tokens[index + 1].startswith("@"):
            return "curl 不得从文件或标准输入加载请求头"
        if folded.startswith("--header=") and token.split("=", 1)[1].startswith("@"):
            return "curl 不得从文件或标准输入加载请求头"
        if folded.startswith("--proxy-header=") and token.split("=", 1)[1].startswith("@"):
            return "curl 不得从文件或标准输入加载请求头"
        if token.startswith("-H") and len(token) > 2 and token[2:].startswith("@"):
            return "curl 不得从文件或标准输入加载请求头"
    return None


def decide_curl(governance: Governance, agent_id: str, tokens: list[str], cwd: str | None) -> tuple[bool, str]:
    problem = governance.outbound_problem(tokens)
    if problem:
        return False, problem
    if len(tokens) == 1 or tokens[1] in {"help", "--help", "--version", "-V"}:
        return True, "curl 基本信息允许"
    if any(re.search(r"(?i)(?:authorization|proxy-authorization|cookie|x-api-key|token)\\s*:", token) for token in tokens[1:]):
        return False, "curl 不得携带授权、Cookie、令牌或密钥头"
    restricted = _curl_restricted_options(tokens)
    if restricted:
        return False, restricted
    urls = _qoder_urls(tokens)
    if not urls or any(not _qoder_host(url) for url in urls):
        return False, "curl 网址无效或含账号密码"
    method = "GET"
    for index, token in enumerate(tokens):
        if token in {"-X", "--request"} and index + 1 < len(tokens):
            method = tokens[index + 1].upper()
        elif token.startswith("--request="):
            method = token.split("=", 1)[1].upper()
        elif token.startswith("-X") and len(token) > 2:
            method = token[2:].upper()
    if method not in {"GET", "HEAD"}:
        return False, "curl 只开放 GET/HEAD；提交、上传或修改须另行明确授权"
    base = Path(cwd).resolve() if cwd else governance.root
    output = next((tokens[index + 1] for index, token in enumerate(tokens) if token in {"-o", "--output"} and index + 1 < len(tokens)), None)
    output = next((token.split("=", 1)[1] for token in tokens if token.startswith("--output=")), output)
    if output is None and any(token in {"-O", "--remote-name"} for token in tokens):
        if not _inside_any(_write_roots(governance, agent_id), base):
            return False, "curl --remote-name 的工作目录必须位于授权环境目录"
        return True, "curl 远程命名下载位于授权环境目录"
    if output is not None:
        target = Path(output).resolve() if Path(output).is_absolute() else (base / output).resolve()
        ok, reason, _ = governance.check(agent_id, target, "write", base=base)
        if not ok:
            return False, "curl 输出路径越权：" + reason
    return True, "curl GET/HEAD 只读或授权目录下载允许"


def decide_shell(governance: Governance, agent_id: str, command: str, cwd: str | None,
                 main: bool = False, prompt: str = "", session_id: str = "") -> tuple[bool, str]:
    base = governance._canonical(cwd or governance.root)
    cwd_allowed, cwd_reason, _ = governance.check(agent_id, base, "read", main, base)
    if not cwd_allowed:
        return False, cwd_reason
    if re.search(r"(?i)(?:\.governance[\\/]+(?:state(?:[\\/]|$)|config\.json)|user_prompt_submit\.py)", command):
        return False, "治理内部状态与工作区授权意图提示词钩子不得通过 Shell 读取或直接调用"
    if re.search(r"(?:\.governance[\\/]+accounts[\\/]+accounts\.json|账号密码)", command, re.IGNORECASE):
        return False, "禁止通过 Shell 读取账号密码文件，请使用凭据守卫"
    if not any(c in command for c in ";&|><`\n\r") and "$" not in command and governance.is_onboarding_shell(command, cwd):
        return True, "外平台普通 Agent 允许读取三份入门文档"
    licensed, license_reason = governance.license_check("shell", {"command": command}, prompt, agent_id)
    if not licensed:
        return False, license_reason
    if not command.strip() or any(c in command for c in ";&|><`\n\r") or "$" in command:
        return False, "Shell 严格模式：禁止链式命令、重定向、命令替换和变量展开"
    parts = _governance_parts(command, governance, cwd)
    if parts is not None:
        if not parts or parts[0] not in SAFE_GOVERNANCE_COMMANDS:
            return False, "普通 Agent 只能调用受限治理子命令"
        if parts[0] in {"status", "verify"} and not main:
            return False, "完整治理状态仅可信主 Agent 管理员可读取"
        try:
            tokens = _split_command(command)
            if tokens.count("--agent-id") != 1:
                return False, "治理命令必须且只能出现一个 --agent-id"
            supplied = tokens[tokens.index("--agent-id") + 1]
        except (ValueError, IndexError):
            return False, "--agent-id 缺失或无法解析"
        if supplied != agent_id or "--main" in tokens:
            return False, "禁止冒用其他 Agent 或主 Agent 身份"
        return True, "受限治理命令允许"
    if re.match(r"(?i)^\s*cd\s+", command):
        return decide_cd(governance, agent_id, command, cwd)
    try:
        tokens = _split_command(command)
    except ValueError as error:
        return False, f"命令无法安全解析：{error}"
    if not tokens:
        return False, "空命令"
    program = PurePath(tokens[0]).name.casefold()
    if program in {"git", "git.exe"}:
        return decide_git(governance, agent_id, tokens, cwd, session_id)
    if program in {"elan", "elan.exe"}:
        return decide_elan(governance, agent_id, tokens, cwd, session_id)
    if program in {"lake", "lake.exe"}:
        return decide_lake(governance, agent_id, tokens, cwd)
    if program in {"bash", "sh", "python", "python3", "py", "python.exe", "python3.exe", "py.exe"}:
        return decide_script_command(governance, agent_id, tokens, cwd, session_id, program.split(".")[0])
    if program == "cd":
        return decide_cd(governance, agent_id, tokens, cwd)
    if program in {"gh", "gh.exe"}:
        return decide_gh(governance, agent_id, tokens, cwd, session_id)
    if program in {"curl", "curl.exe"}:
        return decide_curl(governance, agent_id, tokens, cwd)
    if program in {"node", "node.exe"}:
        return (len(tokens) == 3 and tokens[1] == "--check", "只允许 node --check") if len(tokens) != 3 or tokens[1] != "--check" else (True, "只读语法检查")
    if program not in SAFE_SHELL_COMMANDS:
        return False, f"Shell 白名单拒绝：{program}"
    if any(token in {"-delete", "-exec", "-execdir", "-ok", "-okdir"} for token in tokens):
        return False, "只读命令不得删除或执行子命令"
    if program == "rg" and any(token.startswith(("--pre", "--hostname-bin")) for token in tokens):
        return False, "禁止调用外部预处理器"
    if program == "wc" and any(token.startswith("-") and not re.fullmatch(r"-[lwmcL]+", token) for token in tokens[1:]):
        return False, "wc 只允许 -l、-w、-m、-c、-L 统计选项"
    base = Path(cwd).resolve() if cwd else governance.root
    for token in tokens[1:]:
        if token.startswith("-"):
            continue
        possible = token if Path(token).is_absolute() else os.fspath(base / token)
        if any(sep in token for sep in ("/", "\\")) or (base / token).exists():
            ok, reason, _ = governance.check(agent_id, possible, "read", main, base)
            if not ok:
                return False, reason
    return True, "只读 Shell 命令允许"


def decide_cu(governance: Governance, agent_id: str, data: dict[str, Any], base: Path) -> tuple[bool, str]:
    code = str(data.get("code") or data.get("javascript") or "")
    if not code.strip():
        return False, "电脑接管缺少可审查 JavaScript"
    if CU_FORBIDDEN_RE.search(code):
        return False, "电脑接管不得调用文件、进程、网络、动态求值或额外模块"
    if re.search(r"(?m)^\s*import\s+", code):
        return False, "电脑接管只允许动态导入 @kimi/cu，不接受静态 import"
    imports = re.findall(r"import\s*\(\s*['\"]([^'\"]+)['\"]\s*\)", code)
    if any(module != "@kimi/cu" for module in imports):
        return False, "电脑接管只允许导入 @kimi/cu"
    if re.search(r"\bimport\s*\(", code) and not imports:
        return False, "电脑接管包含无法识别的动态导入"
    problem = governance.outbound_problem(code)
    if problem:
        return False, problem
    for quoted in re.findall(r"['\"]([^'\"]+)['\"]", code):
        operation = "write"
        candidate = quoted
        if quoted.startswith("file:///"):
            candidate = quoted[7:]
            if re.match(r"^/[A-Za-z]:", candidate):
                candidate = candidate[1:]
            operation = "read"
        if re.match(r"^[A-Za-z]:[\\/]", candidate) or candidate.startswith("\\\\") or candidate.startswith("/"):
            ok, reason, _ = governance.check(agent_id, candidate, operation, base=base)
            if not ok:
                return False, "电脑接管中的路径越权：" + reason
    if re.search(r"(?i)(?:delete_file|remove_item|erase_file|unlink\s*\(|rmdir\s*\(|rm\s+-rf)", code):
        return False, "彻底删除须走治理命令并取得相应授权"
    return True, "电脑接管脚本通过静态安全检查；仍须按任务授权操作"


QODER_DOCUMENT_SUFFIXES = {
    ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".md", ".txt", ".pdf",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".emf", ".wmf",
}
QODER_PRESENTATION_WRITE_ACTIONS = {"begin_deck", "put_page", "put_image", "execute_slide_script", "render_deck", "export_deck"}
QODER_BROWSER_CONTROLS = {"click", "double_click", "type", "fill", "press", "select", "hover", "drag", "key", "keyboard"}


def _qoder_host(url: str) -> str:
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(str(url))
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None or parts.password is not None:
        return ""
    return parts.hostname.casefold()


def _qoder_urls(value: Any) -> list[str]:
    if isinstance(value, str):
        return re.findall(r"https?://[^\s\"'<>\\]+", value)
    if isinstance(value, dict):
        return [url for item in value.values() for url in _qoder_urls(item)]
    if isinstance(value, list):
        return [url for item in value for url in _qoder_urls(item)]
    return []


def _qoder_path_values(value: Any) -> list[str]:
    keys = {
        "path", "paths", "file", "filename", "file_path", "filepath", "document", "document_path",
        "source", "source_path", "target", "target_path", "destination", "destination_path",
        "output", "output_path", "outputpath",
    }
    paths: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = re.sub(r"(?<!^)(?=[A-Z])", "_", key).casefold().replace("-", "_")
            if normalized in keys and isinstance(item, str):
                paths.append(item)
            elif normalized in keys and isinstance(item, list) and all(isinstance(entry, str) for entry in item):
                paths.extend(item)
            elif isinstance(item, (dict, list)):
                paths.extend(_qoder_path_values(item))
    elif isinstance(value, list):
        for item in value:
            paths.extend(_qoder_path_values(item))
    return paths


def _qoder_embedded_paths(value: Any) -> list[str]:
    if isinstance(value, str):
        stripped = value.lstrip()
        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, (dict, list)):
                return _qoder_embedded_paths(parsed)
        return [item.rstrip("),;") for item in re.findall(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\"'\r\n<>]*", value)]
    if isinstance(value, dict):
        return [path for item in value.values() for path in _qoder_embedded_paths(item)]
    if isinstance(value, list):
        return [path for item in value for path in _qoder_embedded_paths(item)]
    return []


def _qoder_document_paths(value: Any) -> list[str]:
    return list(dict.fromkeys(_qoder_path_values(value) + _qoder_embedded_paths(value)))


def _qoder_required_suffixes(action: str, data: dict[str, Any]) -> set[str]:
    if "docx" in action:
        return {".docx"}
    if any(marker in action for marker in ("deck", "slide", "ppt")):
        return {".pptx"}
    if any(PurePath(path).suffix.casefold() == ".pptx" for path in _qoder_document_paths(data)):
        return {".pptx"}
    return {".docx"}


def _qoder_mcp_parts(data: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    target_keys = ("toolName", "tool_name", "targetTool", "target_tool", "name")
    targets = [data[key].strip() for key in target_keys if isinstance(data.get(key), str) and data[key].strip()]
    if len(set(targets)) != 1 or not targets:
        return None
    argument_keys = ("args", "arguments", "input", "params", "tool_input", "toolInput")
    supplied = [data[key] for key in argument_keys if key in data]
    if len(supplied) > 1:
        return None
    arguments: Any = supplied[0] if supplied else {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return None
    if not isinstance(arguments, dict):
        return None
    return targets[0], arguments


def _qoder_grant(value: Any) -> str:
    if isinstance(value, dict):
        for key, item in value.items():
            if key.casefold().replace("-", "_") in {"workspaceuploadgrant", "workspace_upload_grant", "grantid", "grant_id"} and isinstance(item, str):
                return item
            found = _qoder_grant(item)
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = _qoder_grant(item)
            if found:
                return found
    elif isinstance(value, str):
        match = re.search(r"WORKSPACE_UPLOAD\s*:\s*([a-f0-9]{32})", value)
        return match.group(1) if match else ""
    return ""


def _qoder_upload_intent(value: str) -> bool:
    return bool(re.search(r"(?i)(?:(?:^|[^a-z0-9])(?:upload|submit|send)(?:_file|_document)?(?:$|[^a-z0-9])|[\"'](?:上传|提交|发送)[\"'])", value))

def _browser_submit_intent(action: str, data: dict[str, Any], labels: str) -> bool:
    """Block explicit submit controls and Enter/Return actions that can submit active forms."""
    if _qoder_upload_intent(action + " " + labels):
        return True
    if action in {"press", "key", "keyboard"}:
        key_payload = json.dumps(
            {key: data[key] for key in ("key", "keys", "value") if key in data},
            ensure_ascii=False,
        )
        return bool(re.search(r"(?i)\b(?:enter|return)\b", key_payload))
    return False


def decide_qoder_node(governance: Governance, agent_id: str, data: dict[str, Any],
                      policy: dict[str, Any], session_id: str) -> tuple[bool, str]:
    if not policy.get("allowComputerUse"):
        return False, "当前 Qoder Agent 未获电脑接管权限"
    code = str(data.get("code") or data.get("javascript") or "")
    if not code.strip():
        return False, "Qoder node_repl 缺少可审查 JavaScript"
    if CU_FORBIDDEN_RE.search(code):
        return False, "Qoder node_repl 不得调用任意文件、进程、网络、动态求值或额外模块"
    if re.search(r"(?m)^\s*import\s+", code):
        return False, "Qoder node_repl 不接受静态 import"
    imports = re.findall(r"import\s*\(\s*['\"]([^'\"]+)['\"]\s*\)", code)
    if not imports or set(imports) != {"@qoder-space/computer-use"}:
        return False, "Qoder node_repl 只允许动态导入 @qoder-space/computer-use"
    if re.search(r"\bimport\s*\(", code) and not imports:
        return False, "Qoder node_repl 包含无法识别的动态导入"
    problem = governance.outbound_problem(code)
    if problem:
        return False, problem
    if re.search(r"(?i)(?:delete_file|remove_item|erase_file|unlink\s*\(|rmdir\s*\(|rm\s+-rf)", code):
        return False, "彻底删除仍须走治理命令并取得相应授权"
    urls = _qoder_urls(code)
    if any(not _qoder_host(url) for url in urls):
        return False, "网址无效或含账号密码"
    document_paths = []
    for quoted in re.findall(r"['\"]([^'\"]+)['\"]", code):
        if quoted.startswith(("http://", "https://")):
            continue
        if re.match(r"^[A-Za-z]:[\\/]", quoted) or quoted.startswith("\\\\") or PurePath(quoted).suffix.casefold() in QODER_DOCUMENT_SUFFIXES:
            document_paths.append(quoted)
    if any(re.match(r"^[A-Za-z]:[\\/]", item) or item.startswith("\\\\") for item in document_paths if PurePath(item).suffix.casefold() not in QODER_DOCUMENT_SUFFIXES):
        return False, "Qoder 电脑接管包含非文档绝对路径"
    if document_paths:
        operation = "write" if re.search(r"(?i)(?:type|write|save|create|export|print)", code) else "read"
        allowed, reason = governance.qoder_document_check(
            agent_id, policy, {"operations": [{"path": item} for item in document_paths]}, operation,
        )
        if not allowed:
            return False, reason
    if _qoder_upload_intent(code):
        return governance.consume_qoder_upload(agent_id, session_id, _qoder_grant(code), document_paths, urls)
    return True, "Qoder 电脑接管脚本通过模块、路径、网址和删除静态检查"


def decide_github_mcp(governance: Governance, agent_id: str, target: str,
                      data: dict[str, Any], session_id: str) -> tuple[bool, str]:
    action = _tool_basename(target)
    read_actions = {
        "get_me", "get_commit", "get_file_contents", "get_label", "get_latest_release", "get_release_by_tag",
        "get_tag", "get_team_members", "get_teams", "issue_read", "pull_request_read", "ui_get", "run_secret_scanning",
    }
    if action.startswith(("get_", "list_", "search_")) or action in read_actions:
        return True, "GitHub MCP 只读工具允许"
    write_actions = {
        "fork_repository", "create_repository", "create_branch", "create_or_update_file", "create_pull_request",
        "add_comment_to_pending_review", "add_issue_comment", "add_reply_to_pull_request_comment", "delete_file",
        "merge_pull_request", "push_files", "request_copilot_review", "issue_write", "sub_issue_write",
        "pull_request_review_write", "update_issue_comment", "update_pull_request", "update_pull_request_branch",
    }
    if action in write_actions:
        command = target + " " + json.dumps(data, ensure_ascii=False, sort_keys=True)
        return governance.consume_prompt_action(agent_id, session_id, "github-command", {"command": command, "cwd": ""})
    return False, f"未适配的 GitHub MCP 工具：{action}"


def decide_qoder_target(governance: Governance, agent_id: str, target: str, data: dict[str, Any],
                        policy: dict[str, Any], session_id: str) -> tuple[bool, str]:
    folded = target.casefold()
    action = _tool_basename(target)
    if action == "node_repl":
        return decide_qoder_node(governance, agent_id, data, policy, session_id)
    if action in {"node_repl_wait", "node_repl_cancel", "node_repl_reset"}:
        if action == "node_repl_reset":
            if set(data) - {"reason"} or ("reason" in data and (not isinstance(data["reason"], str) or len(data["reason"]) > 200)):
                return False, "node_repl_reset 只接受可选的简短 reason，不接受代码、路径或其他参数"
            return True, "允许重置失效的 Qoder REPL 控制会话；不修改工作区文件"
        if set(data) - {"cell_id", "cellId", "timeout_ms", "yield_time_ms", "reason"}:
            return False, "REPL 恢复操作包含未审查参数"
        cell_id = data.get("cell_id") or data.get("cellId")
        if not isinstance(cell_id, str) or not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", cell_id):
            return False, "REPL wait/cancel 必须提供合法 cell_id"
        for key in ("timeout_ms", "yield_time_ms"):
            if key in data and (not isinstance(data[key], int) or isinstance(data[key], bool) or not 1 <= data[key] <= 600000):
                return False, f"REPL {key} 必须为 1–600000 的整数"
        return True, "允许取回或取消已完成的 Qoder REPL 控制单元"
    control_labels = {key: data[key] for key in ("action", "text", "name", "label", "selector", "target", "button") if key in data}
    action_text = action + " " + json.dumps(control_labels, ensure_ascii=False)
    if _qoder_upload_intent(action_text):
        urls = _qoder_urls(data)
        if not urls or any(not _qoder_host(url) for url in urls):
            return False, "上传必须明确给出有效网址，且不得夹带账号密码"
        allowed, reason = governance.qoder_document_check(agent_id, policy, data, "read")
        if not allowed:
            return False, reason
        paths = _qoder_path_values(data)
        allowed, reason = governance.consume_qoder_upload(agent_id, session_id, _qoder_grant(data), paths, urls)
        if allowed:
            return True, reason
        target_host = next((_qoder_host(url) for url in urls if _qoder_host(url)), "")
        target = {"path": paths[0] if paths else "", "host": target_host}
        return governance.consume_prompt_action(agent_id, session_id, "upload", target)
    if folded.startswith("mcp__plugin-github_github__"):
        return decide_github_mcp(governance, agent_id, target, data, session_id)
    if any(marker in folded for marker in ("docx", "office", "word")):
        if re.search(r"(?:^|_)(?:delete|remove|erase)(?:_|$)", action):
            return False, "Office 适配不开放删除；请使用既有回收站规则"
        if action == "load_guide":
            return True, "Office 操作指南只读加载允许，不涉及文件或外部写入"
        required = _qoder_required_suffixes(action, data)
        if action in QODER_PRESENTATION_WRITE_ACTIONS:
            return governance.qoder_document_check(agent_id, policy, data, "write", required)
        if action == "apply_ops":
            return governance.qoder_document_check(agent_id, policy, data, "write", required)
        if re.search(r"(?:^|_)(?:read|get|inspect|check|validate|audit|search|preview|extract|stat)(?:_|$)", action):
            return governance.qoder_document_check(agent_id, policy, data, "read", required)
        if re.search(r"(?:^|_)(?:create|write|edit|update|replace|insert|add|set|save|convert|generate)(?:_|$)", action):
            return governance.qoder_document_check(agent_id, policy, data, "write", required)
        return False, f"未知 Office 文档动作默认拒绝：{action}"
    if "browser" in folded or "computer" in folded:
        urls = _qoder_urls(data)
        if any(not _qoder_host(url) for url in urls):
            return False, "网址无效或含账号密码"
        if action in BROWSER_READ_ACTIONS or re.search(r"(?:^|_)(?:read|get|list|snapshot|screenshot|inspect)(?:_|$)", action):
            return True, "Qoder 网页与软件只读操作允许，包括打开邮箱等门户页面"
        if action in QODER_BROWSER_CONTROLS:
            return True, "Qoder 网页与软件受检控制允许；提交、发送或上传仍需一次性确认"
    return False, f"Qoder mcp_call 目标未获适配：{target or '缺失'}"


def decide_qoder_tool(governance: Governance, agent_id: str, name: str, data: dict[str, Any],
                      session_id: str) -> tuple[bool, str] | None:
    policy = governance.qoder_tool_policy(agent_id)
    if not policy:
        return None
    tool = _tool_basename(name)
    repl_tools = {"node_repl", "node_repl_wait", "node_repl_cancel", "node_repl_reset"}
    if tool not in {"mcp_list", "mcp_get", "mcp_call", *repl_tools} and not name.casefold().startswith("mcp__"):
        return None
    problem = governance.outbound_problem(data)
    if problem:
        return False, problem
    if tool == "mcp_list":
        keyword = str(data.get("keyword") or "")
        if not re.search(r"(?i)(?:node|office|docx|ppt|deck|computer|browser|github|git)", keyword):
            return False, "Qoder 工具发现须限定 node、Office、DOCX、PPT、computer、browser 或 GitHub"
        return True, "Qoder 最小范围 MCP 工具发现允许"
    if tool == "mcp_get":
        parts = _qoder_mcp_parts(data)
        if not parts:
            return False, "mcp_get 必须提供唯一目标工具名"
        target = parts[0].casefold()
        if target in {"mcp__node-repl__node_repl", "mcp__node-repl__node_repl_wait", "mcp__node-repl__node_repl_cancel", "mcp__node-repl__node_repl_reset"} or any(marker in target for marker in ("docx", "office", "word", "browser", "computer", "github")):
            return True, "仅允许读取已适配目标的工具 schema"
        return False, "mcp_get 目标不在最小适配范围"
    if tool == "mcp_call":
        parts = _qoder_mcp_parts(data)
        if not parts:
            return False, "mcp_call 必须解出唯一目标及结构化参数"
        target, arguments = parts
        return decide_qoder_target(governance, agent_id, target, arguments, policy, session_id)
    if tool == "node_repl" or name.casefold().startswith("mcp__"):
        return decide_qoder_target(governance, agent_id, name, data, policy, session_id)
    return None


def decide_tool(governance: Governance, payload: dict[str, Any]) -> tuple[bool, str]:
    name = str(payload.get("tool_name", ""))
    tool = _tool_basename(name)
    data = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    # Agent identity must come from a host-injected environment value or an
    # immutable session binding. Never trust agent_id, agent_name or main_agent
    # fields in the tool-event payload: they are not authentication credentials.
    agent_id = governance.valid_agent(governance.resolve_identity(payload))
    host_agent = str(os.environ.get("WORKSPACE_AGENT_ID") or "").strip()
    main_requested = bool(
        host_agent
        and governance.valid_agent(host_agent) == agent_id
        and os.environ.get("WORKSPACE_MAIN_AGENT") == "1"
    )
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    base = governance._canonical(cwd or governance.root)
    read_intent = tool in READ_TOOLS or bool(re.search(r"(?i)(?:read|open|cat|grep|fetch|get|download)", name))
    candidate_paths = _path_values(data) + _unclassified_path_values(data)
    if read_intent:
        candidate_paths.extend(_all_path_like_values(data))
    # cwd is a resolution base, not a read target, when the tool already names
    # an explicit path. Checking a broad project-root cwd as if it were the
    # target would incorrectly deny safe scoped reads (for example glob(path)).
    if cwd and (not read_intent or not candidate_paths):
        candidate_paths.append(cwd)
    candidate_paths = list(dict.fromkeys(candidate_paths))
    if len(candidate_paths) > 256:
        return False, "工具一次传入过多路径，拒绝执行以避免绕过路径审查"
    for raw_path in candidate_paths:
        try:
            resolved_path = _canonical_tool_path(governance, raw_path, base)
        except (GovernanceError, OSError, ValueError):
            return False, "工具路径无法安全规范化，已拒绝"
        if governance.is_governance_private_path(resolved_path):
            return False, "治理配置、内部状态与隐私凭据只能通过受控治理接口访问"
        if governance.is_architecture_path(resolved_path):
            return False, "ArborRelay 基础架构、核心规则与商业限制属于开发者保护对象，Agent 不得读取或修改"
        if inside(governance.root, resolved_path) and governance._has_reparse(resolved_path, governance.root):
            return False, "工具路径包含符号链接或重解析点，已拒绝"
        if governance.is_credential_file(resolved_path):
            return False, "账号密码文件只能由用户或凭据守卫访问"
    read_paths = candidate_paths if read_intent else _local_file_target_values(data)
    for raw_path in read_paths:
        try:
            resolved_path = _canonical_tool_path(governance, raw_path, base)
        except (GovernanceError, OSError, ValueError):
            return False, "读取路径无法安全规范化，已拒绝"
        allowed, reason, _ = governance.check(agent_id, resolved_path, "read", main_requested, base)
        if not allowed:
            return False, reason
    prompt = governance.prompt_from_payload(payload)
    if governance.is_onboarding_read(name, data, base):
        return True, "外平台普通 Agent 允许读取三份入门文档"
    licensed, license_reason = governance.license_check(name, data, prompt, agent_id)
    if not licensed:
        governance._audit("license_deny", agent_id, tool=name, reason=license_reason)
        return False, license_reason
    session_id = str(os.environ.get("WORKSPACE_HOST_SESSION_ID") or os.environ.get("WORKSPACE_SESSION_ID") or "")
    qoder_decision = decide_qoder_tool(governance, agent_id, name, data, session_id)
    if qoder_decision is not None:
        allowed, reason = qoder_decision
        if not allowed:
            governance._audit("tool_deny", agent_id, tool=name, reason=reason)
        return allowed, reason
    local_tools = SHELL_TOOLS | WRITE_TOOLS | DELETE_TOOLS | MOVE_TOOLS | READ_TOOLS | {"agent"}
    network_tool = (
        tool in {"websearch", "fetchurl", "webfetch"} or "download" in tool or "webbridge" in name.casefold()
        or "inappbrowser" in tool or "kimi-cu" in name.casefold()
        or any(word in tool for word in ("upload", "request", "send", "publish", "authenticate"))
        or tool not in local_tools
    )
    if network_tool:
        problem = governance.outbound_problem(data)
        if problem:
            allowed, reason = False, problem
            governance._audit("tool_deny", agent_id, tool=name, reason=reason)
            return allowed, reason
    if tool in SHELL_TOOLS:
        allowed, reason = decide_shell(governance, agent_id, str(data.get("command", "")), cwd, main_requested, prompt, session_id)
    elif tool in DELETE_TOOLS:
        allowed, reason = False, "彻底删除只能由 clean 处理允许清理的文件，其他删除须用户授权或移入 Agent bin"
    elif tool in WRITE_TOOLS or tool in MOVE_TOOLS or "download" in tool:
        paths = _path_values(data)
        if not paths:
            allowed, reason = False, "写入或移动缺少可校验路径"
        else:
            allowed, reason = True, "路径校验通过"
            operation = "download" if "download" in tool else ("move" if tool in MOVE_TOOLS else "write")
            for raw in paths:
                ok, why, _ = governance.check(agent_id, raw, operation, main_requested, base)
                if not ok:
                    allowed, reason = False, why
                    break
    elif "kimi-cu" in name.casefold():
        allowed, reason = decide_cu(governance, agent_id, data, base) if tool == "js" else (tool == "js_reset", "仅允许重置电脑接管会话或受检 JavaScript")
    elif "inappbrowser" in tool or "webbridge" in name.casefold():
        action = str(data.get("action", "")).casefold()
        labels = json.dumps({key: data[key] for key in ("text", "name", "label", "selector", "target", "button") if key in data}, ensure_ascii=False)
        if action in BROWSER_READ_ACTIONS or action in QODER_BROWSER_CONTROLS:
            if action in QODER_BROWSER_CONTROLS and _browser_submit_intent(action, data, labels):
                allowed, reason = False, "提交、发送、上传或可能提交表单的 Enter 操作仍须取得对应的用户确认"
            else:
                allowed, reason = True, "网页与软件读取或普通控制允许"
        elif _qoder_upload_intent(action + " " + labels) or re.search(r"(?:^|_)(?:delete|remove|erase|reset)(?:_|$)", action):
            allowed, reason = False, "外部提交、发送、上传或删除仍须遵循对应的明确授权"
        else:
            allowed, reason = False, "未知浏览器动作默认拒绝"
    elif tool in READ_TOOLS:
        allowed, reason = True, "只读工具允许"
        for raw in _path_values(data):
            ok, why, _ = governance.check(agent_id, raw, "read", main_requested, base)
            if not ok:
                allowed, reason = False, why
                break
        if tool == "generativeui" and str(data.get("action", "")).casefold() == "set":
            allowed, reason = False, "普通 Agent 不得修改全局设置"
    elif tool == "agent":
        allowed, reason = False, "普通 Agent 不得自行派生新的运行时 Agent"
    else:
        mutating = any(re.search(rf"(?:^|[_-]){word}(?:$|[_-])", tool) for word in MUTATING_TOOL_WORDS)
        allowed = tool.startswith(READ_TOOL_PREFIXES) and not mutating
        reason = "只读插件工具允许" if allowed else f"未列入只读白名单的工具默认拒绝：{name or '未命名工具'}"
    if not allowed:
        governance._audit("tool_deny", agent_id, tool=name, reason=reason)
    return allowed, reason


