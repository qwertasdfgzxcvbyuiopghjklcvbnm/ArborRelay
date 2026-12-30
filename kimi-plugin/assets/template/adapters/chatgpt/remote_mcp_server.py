#!/usr/bin/env python3
"""Authenticated Streamable-HTTP MCP adapter for ChatGPT, Kimi Chat and Gemini Spark.

The local stdio adapter remains the preferred path for local coding agents.
This server operates only on ARBORRELAY_ROOT (normally a persistent mounted volume).
Each caller is authenticated by a per-Agent bearer token whose SHA-256 hash is
stored in ARBORRELAY_AGENT_TOKEN_HASHES; the model never supplies agent_id.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
from pathlib import Path
import secrets
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

HERE = Path(__file__).resolve().parent
CORE_DIR = HERE.parent / "kimi" / "shared-workspace-governance"
if not (CORE_DIR / "governance.py").is_file():
    CORE_DIR = HERE.parent / "kimi" / "shared-workspace-governance"
import importlib.util
SPEC = importlib.util.spec_from_file_location("worktree_governance", CORE_DIR / "governance.py")
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Cannot load ArborRelay governance core")
CORE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = CORE
SPEC.loader.exec_module(CORE)

MAX_BODY = 1_048_576
MAX_FILE = 2_097_152
PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18"}
REQUEST_READ_TIMEOUT_SECONDS = 15
MAX_RATE_LIMIT_KEYS = 10000
RATE_LIMIT_WINDOW_SECONDS = 60
MCP_REQUESTS_PER_MINUTE = 120
OAUTH_REQUESTS_PER_MINUTE = 10
SESSIONS: dict[str, str] = {}
SESSION_PROTOCOLS: dict[str, str] = {}
SESSIONS_LOCK = threading.Lock()
RATE_LIMITS: dict[str, tuple[float, int]] = {}
RATE_LIMITS_LOCK = threading.Lock()


def _negotiate_protocol_version(message: dict[str, Any]) -> str:
    params = message.get("params")
    if not isinstance(params, dict):
        return PROTOCOL_VERSION
    requested = params.get("protocolVersion", PROTOCOL_VERSION)
    return requested if requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION


def _register_session(
    session_id: str, agent_id: str, protocol_version: str = PROTOCOL_VERSION
) -> None:
    with SESSIONS_LOCK:
        SESSIONS[session_id] = agent_id
        SESSION_PROTOCOLS[session_id] = (
            protocol_version if protocol_version in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
        )


def _session_agent(session_id: str) -> str | None:
    with SESSIONS_LOCK:
        return SESSIONS.get(session_id)


def _session_protocol_version(session_id: str) -> str:
    with SESSIONS_LOCK:
        return SESSION_PROTOCOLS.get(session_id, PROTOCOL_VERSION)


def _protocol_version_matches(session_id: str, request_version: str | None) -> bool:
    # Missing headers remain compatible with older clients; explicit changes do not.
    return not request_version or request_version == _session_protocol_version(session_id)


def _close_session(session_id: str, agent_id: str) -> bool:
    """Close a session only when the caller owns its authenticated Agent binding."""
    with SESSIONS_LOCK:
        if SESSIONS.get(session_id) != agent_id:
            return False
        del SESSIONS[session_id]
        SESSION_PROTOCOLS.pop(session_id, None)
        return True


def _rate_limited(key: str, limit: int) -> bool:
    now = time.monotonic()
    with RATE_LIMITS_LOCK:
        if key not in RATE_LIMITS and len(RATE_LIMITS) >= MAX_RATE_LIMIT_KEYS:
            stale = [
                item for item, (window, _) in RATE_LIMITS.items()
                if now - window >= RATE_LIMIT_WINDOW_SECONDS * 2
            ]
            for item in stale:
                RATE_LIMITS.pop(item, None)
            # Bound attacker-controlled unique client addresses. Unknown keys fail
            # closed when the bounded table is full; established MCP sessions remain.
            if len(RATE_LIMITS) >= MAX_RATE_LIMIT_KEYS:
                return True
        start, count = RATE_LIMITS.get(key, (now, 0))
        if now - start >= RATE_LIMIT_WINDOW_SECONDS:
            start, count = now, 0
        if count >= limit:
            RATE_LIMITS[key] = (start, count)
            return True
        RATE_LIMITS[key] = (start, count + 1)
        return False


def _redact_log_text(value: str) -> str:
    value = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]+", r"\1[REDACTED]", value)
    value = re.sub(
        r"""(?i)(["']?(?:password|passwd|pwd|secret|token|cookie|authorization|credential|api[ _-]?key|private[ _-]?key|client[ _-]?secret|密码|口令|令牌|密钥)["']?\s*[:=]\s*["']?(?:Bearer\s+)?)"""
        r"""[^\s,;&"']+""",
        r"\1[REDACTED]", value
    )
    value = re.sub(
        r"([?&](?:access_token|refresh_token|client[ _-]?secret|api[ _-]?key|private[ _-]?key|credential|token|password)=)[^&\s]+",
        r"\1[REDACTED]", value, flags=re.I
    )
    value = re.sub(r"(?i)\b[A-Z]:\\[^\s\"'<>]+", "[LOCAL_PATH]", value)
    value = re.sub(
        r"(?<![\w:])/(?:home|root|Users|tmp|var|etc|opt|srv|mnt|app|workspace)(?:/[^\s\"'<>]+)+",
        "[LOCAL_PATH]", value
    )
    return value


def _client_tool_error(error: Exception) -> str:
    error_id = secrets.token_hex(8)
    detail = _redact_log_text(str(error))
    sys.stderr.write(
        "ArborRelayMCP internal tool error " + error_id + " "
        + type(error).__name__ + ": " + detail + "\n"
    )
    if isinstance(error, CORE.GovernanceError):
        return detail[:1200]
    return "Internal ArborRelay error (" + error_id + "); diagnostic details were withheld."


def _host_allowed(host_header: str) -> bool:
    from urllib.parse import urlsplit

    configured = {
        item.strip().casefold() for item in os.environ.get("ARBORRELAY_ALLOWED_HOSTS", "").split(",")
        if item.strip()
    }
    if not configured:
        configured = {"localhost", "127.0.0.1", "::1"}
    try:
        parsed = urlsplit("//" + str(host_header))
        host = parsed.hostname
        _ = parsed.port
    except ValueError:
        return False
    if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        return False
    return bool(host and host.casefold() in configured)

TOOLS = [
    ("workspace_status", "Read the full ArborRelay registry, Agent roster and consistency status. Main-Agent administrator only.", {}, []),
    ("workspace_check", "Check read or write permission for a path. Reads are open across the workspace except explicitly private credential files; writes remain governed.", {
        "path": {"type": "string", "description": "Path relative to the ArborRelay root."},
        "operation": {"type": "string", "enum": ["read", "write", "download", "move"], "description": "Permission to check."}
    }, ["path"]),
    ("workspace_list", "List a directory. Private credential files and directories are omitted.", {
        "path": {"type": "string", "description": "Directory relative to the ArborRelay root; use . for root."}
    }, []),
    ("workspace_read_file", "Read a UTF-8 text file. Workspace files are readable across Agents except explicitly private credentials.", {
        "path": {"type": "string", "description": "File path relative to the ArborRelay root."}
    }, ["path"]),
    ("workspace_write_file", "Create or replace a UTF-8 text file only when the authenticated Agent has write permission for its path.", {
        "path": {"type": "string", "description": "Destination path relative to the ArborRelay root."},
        "content": {"type": "string", "description": "Complete UTF-8 text content; maximum 2 MiB."}
    }, ["path", "content"]),
    ("workspace_claim", "Ordinary Agents may create a new top-level workspace or co-manage an existing workspace only when the first trusted prompt expressing explicit workspace-authorization intent captured for the authenticated host session (not necessarily the first chat message) explicitly authorizes and names it. The authenticated main Agent administrator may create or claim without an ordinary workspace-authorization-intent grant.", {
        "name": {"type": "string", "description": "New top-level workspace name."},
        "platform": {"type": "string", "description": "Calling platform identifier."}
    }, ["name"]),
    ("workspace_create", "Create a child workspace within the authenticated Agent's write authority only when the first trusted host prompt expressing explicit workspace-authorization intent explicitly authorizes and names the new workspace. The authenticated main Agent administrator does not need an ordinary workspace-authorization-intent grant.", {
        "parent": {"type": "string", "description": "Parent node ID."},
        "name": {"type": "string", "description": "New child workspace name."}
    }, ["parent", "name"]),
    ("workspace_assign", "Assign an existing workspace to an Agent or change that Agent's workspace. Main-Agent administrator token only; reassigning across top-level branches detaches old memberships and preserves the subordinate tree.", {
        "member": {"type": "string", "description": "Registered Agent ID to assign."},
        "node": {"type": "string", "description": "Workspace node ID."},
        "role": {"type": "string", "enum": ["worktree", "editor"], "description": "worktree grants node-manager authority; editor grants edit authority."}
    }, ["member", "node"]),
    ("workspace_move_path", "Move or rename a file within the authenticated Agent's write authority.", {
        "source": {"type": "string", "description": "Source path relative to the ArborRelay root."},
        "target": {"type": "string", "description": "Destination path relative to the ArborRelay root."}
    }, ["source", "target"]),
    ("workspace_recycle", "Move a file into the authenticated Agent's own recycle bin.", {
        "path": {"type": "string", "description": "Path to recycle."}
    }, ["path"]),
    ("workspace_restore", "Restore an entry from the authenticated Agent's own recycle bin.", {
        "entry_id": {"type": "string", "description": "Recycle-bin entry identifier."}
    }, ["entry_id"]),
    ("workspace_download", "Download a public HTTP(S) resource into an authorized workspace path. Private, loopback and link-local destinations are blocked.", {
        "url": {"type": "string", "description": "Public HTTP or HTTPS URL."},
        "path": {"type": "string", "description": "Destination path relative to the ArborRelay root."}
    }, ["url", "path"]),
    ("workspace_context_load", "Read the latest shared context for a function. Context is readable across Agents.", {
        "function_id": {"type": "string", "description": "Optional shared function identifier."}
    }, []),
    ("workspace_context_save", "Save the latest shared context from a draft file inside the authorized workspace.", {
        "session_id": {"type": "string", "description": "Conversation/session identifier."},
        "summary_path": {"type": "string", "description": "Path to the prepared summary draft file."}
    }, ["session_id", "summary_path"]),
]


def _root() -> Path:
    raw = os.environ.get("ARBORRELAY_ROOT", "").strip()
    if not raw:
        raise RuntimeError("ARBORRELAY_ROOT must point to a persistent ArborRelay root")
    root = Path(raw).resolve()
    if not (root / ".governance" / "config.json").is_file():
        template = Path(os.environ.get("ARBORRELAY_TEMPLATE_DIR", "/app/template"))
        if not (template / ".governance" / "config.json").is_file():
            raise RuntimeError("ARBORRELAY_ROOT is not initialized and no valid ARBORRELAY_TEMPLATE_DIR is available")
        if root.exists() and any(root.iterdir()):
            raise RuntimeError(
                "ARBORRELAY_ROOT is non-empty but has no ArborRelay config. Refusing to overlay a template "
                "onto existing project files; install the template with the project's safe installer first."
            )
        root.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.copytree(template, root, dirs_exist_ok=True)
    return root


def _token_map() -> dict[str, str]:
    try:
        value = json.loads(os.environ.get("ARBORRELAY_AGENT_TOKEN_HASHES", "{}"))
    except json.JSONDecodeError as error:
        raise RuntimeError("ARBORRELAY_AGENT_TOKEN_HASHES must be valid JSON") from error
    if not isinstance(value, dict):
        raise RuntimeError("ARBORRELAY_AGENT_TOKEN_HASHES must be a JSON object")
    result: dict[str, str] = {}
    for digest, agent_id in value.items():
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest.lower()):
            raise RuntimeError("Token map keys must be 64-character SHA-256 hex digests")
        result[digest.lower()] = CORE.Governance.valid_agent(str(agent_id))
    return result


def _oauth_clients() -> dict[str, dict[str, str]]:
    try:
        value = json.loads(os.environ.get("ARBORRELAY_OAUTH_CLIENTS", "{}"))
    except json.JSONDecodeError as error:
        raise RuntimeError("ARBORRELAY_OAUTH_CLIENTS must be valid JSON") from error
    if not isinstance(value, dict):
        raise RuntimeError("ARBORRELAY_OAUTH_CLIENTS must be a JSON object")
    result: dict[str, dict[str, str]] = {}
    for client_id, record in value.items():
        if not isinstance(record, dict):
            raise RuntimeError("Each OAuth client entry must be an object")
        digest = str(record.get("secret_sha256", "")).lower()
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise RuntimeError("OAuth client secret_sha256 must be a 64-character SHA-256 digest")
        if digest == hashlib.sha256(b"").hexdigest():
            raise RuntimeError("OAuth client secrets must not be empty")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", str(client_id)):
            raise RuntimeError("OAuth client IDs must use 1-128 URL-safe characters")
        result[str(client_id)] = {
            "secret_sha256": digest,
            "agent_id": CORE.Governance.valid_agent(str(record.get("agent_id", "")))
        }
    return result


def _agent_for_token(authorization: str, token_map: dict[str, str]) -> str | None:
    scheme, _, token = authorization.partition(" ")
    if scheme.casefold() != "bearer" or not token:
        return None
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    found = None
    for expected, agent_id in token_map.items():
        if hmac.compare_digest(digest, expected):
            found = agent_id
    return found


def _definitions() -> list[dict[str, Any]]:
    return [
        {"name": name, "description": description,
         "inputSchema": {"type": "object", "properties": properties,
                         "required": required, "additionalProperties": False}}
        for name, description, properties, required in TOOLS
    ]


def _gov() -> Any:
    return CORE.Governance(_root())


def _inside_text_path(gov: Any, raw: str) -> Path:
    path = gov._canonical(raw)
    if not CORE.inside(gov.root, path):
        raise CORE.GovernanceError("Path escapes the configured ArborRelay root")
    return path


def _call_tool(name: str, args: dict[str, Any], agent_id: str, session_id: str) -> Any:
    if "agent_id" in args:
        raise CORE.GovernanceError("Agent identity is bound to the authenticated token and must not be supplied as a tool argument")
    gov = _gov()
    # agent_id is derived from the authenticated bearer token by _rpc; models cannot set it.
    # Only a token mapped to a configured main Agent ID receives this trusted adapter context.
    if agent_id in gov.main_ids:
        gov.trusted_main_ids.add(agent_id)
    main_admin = gov.is_main(agent_id, True)
    if name == "workspace_status":
        if not main_admin:
            raise CORE.GovernanceError("Only the authenticated main Agent administrator may read the full governance registry")
        return gov.status()
    if name == "workspace_check":
        allowed, reason, path = gov.check(agent_id, args["path"], args.get("operation", "write"))
        return {"allowed": allowed, "reason": reason, "path": str(path)}
    if name == "workspace_list":
        folder = _inside_text_path(gov, args.get("path", "."))
        allowed, reason, _ = gov.check(agent_id, folder, "read")
        if not allowed:
            raise CORE.GovernanceError(reason)
        if not folder.is_dir():
            raise CORE.GovernanceError("Path is not a directory")
        entries = []
        for child in sorted(folder.iterdir(), key=lambda item: item.name.casefold())[:500]:
            ok, why, _ = gov.check(agent_id, child, "read")
            if not ok:
                continue
            try:
                stat = child.stat(follow_symlinks=False)
                entries.append({"name": child.name, "path": child.relative_to(gov.root).as_posix(),
                                "type": "directory" if child.is_dir() else "file",
                                "size": stat.st_size if child.is_file() else None})
            except OSError:
                continue
        return {"path": folder.relative_to(gov.root).as_posix() or ".", "entries": entries}
    if name == "workspace_read_file":
        path = _inside_text_path(gov, args["path"])
        allowed, reason, _ = gov.check(agent_id, path, "read")
        if not allowed:
            raise CORE.GovernanceError(reason)
        if not path.is_file():
            raise CORE.GovernanceError("File does not exist")
        if path.stat().st_size > MAX_FILE:
            raise CORE.GovernanceError("File exceeds the 2 MiB read limit")
        return {"path": path.relative_to(gov.root).as_posix(), "content": path.read_text(encoding="utf-8")}
    if name == "workspace_write_file":
        path = _inside_text_path(gov, args["path"])
        result = gov.write_text_guarded(agent_id, path, args["content"], "write", max_bytes=MAX_FILE)
        target = Path(result["path"])
        gov._audit("remote_mcp_write_file", agent_id, path=target.relative_to(gov.root).as_posix(),
                   bytes=result["bytes"])
        return {"written": True, "path": target.relative_to(gov.root).as_posix(), "bytes": result["bytes"]}
    if name in {"workspace_claim", "workspace_create"}:
        # MCP transport sessions are not host prompt sessions. Never substitute one for the other.
        host_session_id = os.environ.get("WORKSPACE_HOST_SESSION_ID", "").strip()
        if not host_session_id and not main_admin:
            raise CORE.GovernanceError(
                "Ordinary Agent workspace creation/claim requires a trusted WORKSPACE_HOST_SESSION_ID "
                "matching the host UserPromptSubmit record; MCP transport session IDs are not accepted"
            )
        if name == "workspace_claim":
            return gov.claim(agent_id, args["name"], args.get("platform", "chatgpt"), session_id=host_session_id or None)
        return gov.create_workspace(agent_id, args["parent"], args["name"], session_id=host_session_id or None)
    if name == "workspace_assign":
        if not main_admin:
            raise CORE.GovernanceError("Only the authenticated main Agent administrator may assign or reassign workspaces")
        return gov.assign(agent_id, args["member"], args["node"], args.get("role", "editor"), main=True)
    if name == "workspace_move_path":
        return gov.move_path(agent_id, args["source"], args["target"])
    if name == "workspace_recycle":
        return gov.recycle(agent_id, args["path"])
    if name == "workspace_restore":
        return gov.restore(agent_id, args["entry_id"])
    if name == "workspace_download":
        return gov.download(agent_id, args["url"], args["path"])
    if name == "workspace_context_load":
        return gov.context_load(agent_id, args.get("function_id"))
    if name == "workspace_context_save":
        return gov.context_save(agent_id, args["session_id"], args["summary_path"])
    raise CORE.GovernanceError("Unknown tool")


def _rpc(message: dict[str, Any], agent_id: str, session_id: str) -> dict[str, Any] | None:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": message.get("id") if isinstance(message, dict) else None,
                "error": {"code": -32600, "message": "Invalid JSON-RPC request"}}
    method = message.get("method")
    request_id = message.get("id")
    if method == "initialize":
        protocol_version = _negotiate_protocol_version(message)
        return {"jsonrpc": "2.0", "id": request_id, "result": {
            "protocolVersion": protocol_version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "arborrelay-governance", "version": "1.0.0"},
            "instructions": (
                "ArborRelay policy: workspace content is readable across Agents except explicitly private credential files. "
                "All writes, moves, downloads, recycle and restore operations must be performed through these tools and "
                "the authenticated Agent's write permissions. Never infer write permission from read access. "
                "The server derives Agent identity from the bearer token; never ask the model to provide agent_id."
            )
        }}
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": _definitions()}}
    if method == "tools/call":
        params = message.get("params") or {}
        try:
            name = str(params.get("name", ""))
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                raise CORE.GovernanceError("Tool arguments must be an object")
            result = _call_tool(name, args, agent_id, session_id)
            text = json.dumps(result, ensure_ascii=False, default=str)
            return {"jsonrpc": "2.0", "id": request_id, "result": {
                "content": [{"type": "text", "text": text}], "isError": False
            }}
        except Exception as error:
            return {"jsonrpc": "2.0", "id": request_id, "result": {
                "content": [{"type": "text", "text": _client_tool_error(error)}], "isError": True
            }}
    if request_id is not None:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "Method not found"}}
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "ArborRelayMCP/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Request paths can contain query tokens; redact before writing diagnostics.
        message = _redact_log_text(fmt % args)
        sys.stderr.write("ArborRelayMCP " + message + "\n")

    def _rate_limit(self, bucket: str, limit: int) -> bool:
        address = self.client_address[0] if self.client_address else "unknown"
        return _rate_limited(bucket + ":" + address, limit)

    def _send(
        self,
        status: int,
        payload: dict[str, Any] | None = None,
        session_id: str | None = None,
        protocol_version: str = PROTOCOL_VERSION,
    ) -> None:
        if payload is not None and isinstance(payload.get("error"), str):
            payload = dict(payload)
            payload["error"] = _redact_log_text(payload["error"])
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        if session_id:
            self.send_header("Mcp-Session-Id", session_id)
        self.send_header("MCP-Protocol-Version", protocol_version)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _public_base(self) -> str:
        """Return the configured canonical HTTPS origin; never trust request headers."""
        from urllib.parse import urlsplit

        configured = os.environ.get("ARBORRELAY_PUBLIC_URL", "").strip()
        if not configured:
            raise RuntimeError("ARBORRELAY_PUBLIC_URL must be configured for OAuth discovery")
        try:
            parsed = urlsplit(configured)
            _ = parsed.port
        except ValueError as error:
            raise RuntimeError("ARBORRELAY_PUBLIC_URL must be a valid HTTPS origin") from error
        if (
            parsed.scheme.casefold() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise RuntimeError("ARBORRELAY_PUBLIC_URL must be an HTTPS origin without credentials, path, query or fragment")
        return f"https://{parsed.netloc}"

    def do_GET(self) -> None:
        if not _host_allowed(self.headers.get("Host", "")):
            self._send(403, {"error": "Host is not allowed"})
            return
        if self._rate_limit("discovery", 240):
            self._send(429, {"error": "Rate limit exceeded"})
            return
        if self.path == "/healthz":
            self._send(200, {"ok": True, "service": "worktree-mcp"})
            return
        if self.path == "/.well-known/oauth-authorization-server":
            base = self._public_base()
            self._send(200, {
                "issuer": base,
                "token_endpoint": base + "/oauth/token",
                "grant_types_supported": ["client_credentials"],
                "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
                "response_types_supported": [],
                "scopes_supported": ["worktree"]
            })
            return
        if self.path == "/.well-known/oauth-protected-resource":
            base = self._public_base()
            self._send(200, {
                "resource": base + "/mcp",
                "authorization_servers": [base],
                "bearer_methods_supported": ["header"],
                "scopes_supported": ["worktree"]
            })
            return
        if self.path == "/mcp":
            self.send_response(405)
            self.send_header("Allow", "POST, DELETE")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send(404, {"error": "not_found"})

    def _oauth_token(self) -> None:
        if self._rate_limit("oauth", OAUTH_REQUESTS_PER_MINUTE):
            self._send(429, {"error": "Rate limit exceeded"})
            return
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self._send(415, {"error": "Content-Type must be application/x-www-form-urlencoded"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send(400, {"error": "Invalid Content-Length"})
            return
        if length <= 0 or length > 16384:
            self._send(400, {"error": "Invalid token request size"})
            return
        from urllib.parse import parse_qs
        try:
            form = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True)
        except (UnicodeDecodeError, TimeoutError, OSError):
            self._send(400, {"error": "Invalid or timed-out token request"})
            return
        grant_type = (form.get("grant_type") or [""])[0]
        if grant_type != "client_credentials":
            self._send(400, {"error": "unsupported_grant_type"})
            return
        client_id = (form.get("client_id") or [""])[0]
        client_secret = (form.get("client_secret") or [""])[0]
        requested_scope = (form.get("scope") or ["worktree"])[0]
        if requested_scope not in {"", "worktree"}:
            self._send(400, {"error": "invalid_scope"})
            return
        authorization = self.headers.get("Authorization", "")
        if authorization.startswith("Basic "):
            try:
                decoded = base64.b64decode(authorization[6:], validate=True).decode("utf-8")
                client_id, client_secret = decoded.split(":", 1)
            except Exception:
                self._send(401, {"error": "invalid_client"})
                return
        client = self.server.oauth_clients.get(client_id)  # type: ignore[attr-defined]
        digest = hashlib.sha256(client_secret.encode("utf-8")).hexdigest()
        if not client or not hmac.compare_digest(digest, client["secret_sha256"]):
            self._send(401, {"error": "invalid_client"})
            return
        access_token = secrets.token_urlsafe(32)
        access_hash = hashlib.sha256(access_token.encode("utf-8")).hexdigest()
        with self.server.access_tokens_lock:  # type: ignore[attr-defined]
            now = time.time()
            expired = [key for key, value in self.server.access_tokens.items() if value[1] <= now]  # type: ignore[attr-defined]
            for key in expired:
                self.server.access_tokens.pop(key, None)  # type: ignore[attr-defined]
            while len(self.server.access_tokens) >= 10000:  # type: ignore[attr-defined]
                self.server.access_tokens.pop(next(iter(self.server.access_tokens)))  # type: ignore[attr-defined]
            self.server.access_tokens[access_hash] = (client["agent_id"], now + 3600)  # type: ignore[attr-defined]
        body = json.dumps({"access_token": access_token, "token_type": "Bearer",
                           "expires_in": 3600, "scope": "worktree"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if not _host_allowed(self.headers.get("Host", "")):
            self._send(403, {"error": "Host is not allowed"})
            return
        if self.path == "/oauth/token":
            self._oauth_token()
            return
        if self.path != "/mcp":
            self._send(404, {"error": "not_found"})
            return
        if self._rate_limit("mcp", MCP_REQUESTS_PER_MINUTE):
            self._send(429, {"error": "Rate limit exceeded"})
            return
        if self.headers.get_content_type() != "application/json":
            self._send(415, {"error": "Content-Type must be application/json"})
            return
        origin = self.headers.get("Origin")
        allowed_origins = {
            item.strip() for item in os.environ.get(
                "ARBORRELAY_ALLOWED_ORIGINS",
                "https://chatgpt.com,https://chat.openai.com,https://claude.ai,https://app.claude.ai,https://grok.com,https://www.doubao.com,https://doubao.com,https://www.kimi.com,https://kimi.com,https://gemini.google.com"
            ).split(",") if item.strip()
        }
        if origin and origin not in allowed_origins:
            self._send(403, {"error": "Origin is not allowed"})
            return
        token_map = self.server.token_map  # type: ignore[attr-defined]
        authorization = self.headers.get("Authorization", "")
        agent_id = _agent_for_token(authorization, token_map)
        if not agent_id and authorization.casefold().startswith("bearer "):
            raw_token = authorization.split(" ", 1)[1]
            token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            with self.server.access_tokens_lock:  # type: ignore[attr-defined]
                now = time.time()
                expired = [
                    key for key, value in self.server.access_tokens.items()
                    if value[1] <= now
                ]  # type: ignore[attr-defined]
                for key in expired:
                    self.server.access_tokens.pop(key, None)  # type: ignore[attr-defined]
                token_record = self.server.access_tokens.get(token_hash)  # type: ignore[attr-defined]
                if token_record and token_record[1] > now:
                    agent_id = token_record[0]
        if not agent_id:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Bearer realm="ArborRelay"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send(400, {"error": "Invalid Content-Length"})
            return
        if length <= 0 or length > MAX_BODY:
            self._send(413 if length > MAX_BODY else 400, {"error": "Invalid or oversized request body"})
            return
        try:
            message = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send(400, {"error": "Invalid JSON"})
            return
        except (TimeoutError, OSError):
            self._send(408, {"error": "Request body timed out"})
            return
        if not isinstance(message, dict):
            self._send(400, {"error": "Only single JSON-RPC requests are supported"})
            return
        method = message.get("method")
        if method == "initialize":
            session_id = secrets.token_urlsafe(24)
            protocol_version = _negotiate_protocol_version(message)
            try:
                _gov().bind_identity(agent_id, session_id)
            except Exception as error:
                self._send(403, {"error": _client_tool_error(error)})
                return
            _register_session(session_id, agent_id, protocol_version)
            result = _rpc(message, agent_id, session_id)
            self._send(200, result, session_id, protocol_version)
            return
        session_id = self.headers.get("Mcp-Session-Id", "")
        bound_agent = _session_agent(session_id)
        if not session_id or bound_agent != agent_id:
            self._send(400, {"error": "Unknown or mismatched MCP session; initialize again"})
            return
        protocol_version = _session_protocol_version(session_id)
        request_version = self.headers.get("MCP-Protocol-Version")
        if not _protocol_version_matches(session_id, request_version):
            self._send(
                400,
                {"error": "MCP protocol version does not match the initialized session"},
                session_id,
                protocol_version,
            )
            return
        result = _rpc(message, agent_id, session_id)
        if result is None:
            self._send(202, session_id=session_id, protocol_version=protocol_version)
        else:
            self._send(200, result, session_id, protocol_version)

    def do_DELETE(self) -> None:
        """Explicitly terminate one authenticated MCP transport session."""
        if not _host_allowed(self.headers.get("Host", "")):
            self._send(403, {"error": "Host is not allowed"})
            return
        if self._rate_limit("delete", 60):
            self._send(429, {"error": "Rate limit exceeded"})
            return
        if self.path != "/mcp":
            self._send(404, {"error": "not_found"})
            return
        token_map = self.server.token_map  # type: ignore[attr-defined]
        authorization = self.headers.get("Authorization", "")
        agent_id = _agent_for_token(authorization, token_map)
        if not agent_id and authorization.casefold().startswith("bearer "):
            raw_token = authorization.split(" ", 1)[1]
            token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            with self.server.access_tokens_lock:  # type: ignore[attr-defined]
                now = time.time()
                expired = [
                    key for key, value in self.server.access_tokens.items()
                    if value[1] <= now
                ]  # type: ignore[attr-defined]
                for key in expired:
                    self.server.access_tokens.pop(key, None)  # type: ignore[attr-defined]
                token_record = self.server.access_tokens.get(token_hash)  # type: ignore[attr-defined]
                if token_record and token_record[1] > now:
                    agent_id = token_record[0]
        if not agent_id:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Bearer realm="ArborRelay"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        session_id = self.headers.get("Mcp-Session-Id", "")
        if not session_id:
            self._send(400, {"error": "Mcp-Session-Id is required"})
            return
        protocol_version = _session_protocol_version(session_id)
        if not _close_session(session_id, agent_id):
            self._send(404, {"error": "Unknown session or authenticated Agent mismatch"})
            return
        self._send(200, protocol_version=protocol_version)

class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """Bound request threads and socket-read time without evicting MCP sessions."""

    daemon_threads = True

    def __init__(self, server_address: Any, request_handler: Any, max_workers: int = 128):
        self.max_workers = max(1, min(int(max_workers), 512))
        self._request_slots = threading.BoundedSemaphore(self.max_workers)
        super().__init__(server_address, request_handler)

    def get_request(self):
        request, client_address = super().get_request()
        request.settimeout(REQUEST_READ_TIMEOUT_SECONDS)
        return request, client_address

    def process_request(self, request, client_address):
        if not self._request_slots.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Connection: close\r\n"
                    b"Content-Length: 0\r\n\r\n"
                )
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._request_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._request_slots.release()


class IPv6BoundedThreadingHTTPServer(BoundedThreadingHTTPServer):
    """IPv6 counterpart for explicit loopback or allowlisted IPv6 deployments."""

    address_family = socket.AF_INET6


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] in {"--generate-token", "--generate-oauth-client"}:
        agent_id = CORE.Governance.valid_agent(sys.argv[2])
        if sys.argv[1] == "--generate-token":
            token = secrets.token_urlsafe(32)
            print(json.dumps({"agent_id": agent_id, "token": token,
                              "sha256": hashlib.sha256(token.encode("utf-8")).hexdigest()}, ensure_ascii=False))
        else:
            client_id = "worktree-" + agent_id + "-" + secrets.token_hex(6)
            client_secret = secrets.token_urlsafe(32)
            print(json.dumps({"agent_id": agent_id, "client_id": client_id,
                              "client_secret": client_secret,
                              "secret_sha256": hashlib.sha256(client_secret.encode("utf-8")).hexdigest()}, ensure_ascii=False))
        return 0
    _root()
    token_map = _token_map()
    oauth_clients = _oauth_clients()
    if not token_map and not oauth_clients:
        raise RuntimeError("Configure ARBORRELAY_AGENT_TOKEN_HASHES or ARBORRELAY_OAUTH_CLIENTS")
    port = int(os.environ.get("PORT", "8080"))
    bind_host = os.environ.get("ARBORRELAY_BIND_HOST", "127.0.0.1").strip()
    loopback_hosts = {"127.0.0.1", "::1", "localhost"}
    if bind_host not in loopback_hosts and os.environ.get("ARBORRELAY_ALLOW_REMOTE_BIND") != "1":
        raise RuntimeError("Non-loopback binding requires explicit ARBORRELAY_ALLOW_REMOTE_BIND=1")
    if bind_host not in loopback_hosts and not os.environ.get("ARBORRELAY_ALLOWED_HOSTS", "").strip():
        raise RuntimeError("Non-loopback binding requires ARBORRELAY_ALLOWED_HOSTS")
    try:
        max_workers = int(os.environ.get("ARBORRELAY_MAX_CONCURRENT_REQUESTS", "128"))
    except ValueError as error:
        raise RuntimeError("ARBORRELAY_MAX_CONCURRENT_REQUESTS must be an integer from 1 to 512") from error
    if not 1 <= max_workers <= 512:
        raise RuntimeError("ARBORRELAY_MAX_CONCURRENT_REQUESTS must be an integer from 1 to 512")
    server_type = IPv6BoundedThreadingHTTPServer if ":" in bind_host else BoundedThreadingHTTPServer
    server = server_type((bind_host, port), Handler, max_workers=max_workers)
    server.token_map = token_map  # type: ignore[attr-defined]
    server.oauth_clients = oauth_clients  # type: ignore[attr-defined]
    server.access_tokens = {}  # type: ignore[attr-defined]
    server.access_tokens_lock = threading.Lock()  # type: ignore[attr-defined]
    print(json.dumps({"service": "worktree-mcp", "port": port, "maxWorkers": max_workers,
                      "agents": sorted(set(token_map.values()) | {v["agent_id"] for v in oauth_clients.values()})}))
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
