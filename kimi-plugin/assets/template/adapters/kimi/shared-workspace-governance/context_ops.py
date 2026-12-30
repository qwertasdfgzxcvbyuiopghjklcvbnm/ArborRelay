"""Shared-context persistence, integrity-checked loading and governance health reporting."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Any

CORE_DEPENDENCIES = [
    "GovernanceError", "normalize_context_summary", "CONTEXT_SECTIONS",
    "utcnow", "atomic_text", "atomic_json", "VISUALIZATION_FILES",
]


def bind(core_globals: dict[str, Any]) -> None:
    missing = [name for name in CORE_DEPENDENCIES if name not in core_globals]
    if missing:
        raise RuntimeError("Context service core dependencies missing: " + ", ".join(missing))
    globals().update({name: core_globals[name] for name in CORE_DEPENDENCIES})


class ContextOperationsMixin:
    CONTEXT_INDEX_MAX_BYTES = 16 * 1024 * 1024

    def _context_plain_file(self, path: Path, label: str) -> bool:
        if not path.exists() and not path.is_symlink():
            return False
        if self._has_reparse(path, self.root) or self._is_governance_hardlink_alias(path) or not path.is_file():
            raise GovernanceError(label + "包含链接或不是普通文件")
        return True

    def _read_context_sessions(self) -> dict[str, Any]:
        path = self.state / "context-sessions.json"
        if not self._context_plain_file(path, "共享上下文会话索引"):
            return {}
        if path.stat().st_size > self.CONTEXT_INDEX_MAX_BYTES:
            raise GovernanceError("共享上下文会话索引超过安全读取上限")
        try:
            sessions = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise GovernanceError("共享上下文会话索引损坏") from error
        if not isinstance(sessions, dict):
            raise GovernanceError("共享上下文会话索引结构损坏")
        return sessions

    def _check_context_index_size(self, sessions: dict[str, Any]) -> None:
        encoded = json.dumps(sessions, ensure_ascii=False, indent=2) + "\n"
        # atomic_text uses platform-default newline translation.
        if os.linesep != "\n":
            encoded = encoded.replace("\n", os.linesep)
        if len(encoded.encode("utf-8")) > self.CONTEXT_INDEX_MAX_BYTES:
            raise GovernanceError("共享上下文会话索引将超过安全读取上限；未执行保存")

    def _recover_context_transaction(self) -> None:
        # Called only while holding the registry lock. A process crash after
        # the atomic journal write leaves the same idempotent redo operation.
        journal = self.state / "context-pending.json"
        if not self._context_plain_file(journal, "共享上下文事务日志"):
            return
        maximum = int(self.config.get("contextMaxChars", 12000))
        if journal.stat().st_size > maximum * 12 + 65536:
            raise GovernanceError("共享上下文事务日志超过安全读取上限")
        try:
            pending = json.loads(journal.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise GovernanceError("共享上下文事务日志损坏") from error
        if not isinstance(pending, dict) or set(pending) != {"journal_format", "markdown", "metadata"} or pending["journal_format"] != 1:
            raise GovernanceError("共享上下文事务日志结构损坏")
        metadata, markdown = pending["metadata"], pending["markdown"]
        fields = {"function_id", "agent_id", "platform", "session_id", "updated_at", "characters", "sections", "sha256"}
        if not isinstance(metadata, dict) or set(metadata) != fields or not isinstance(markdown, str):
            raise GovernanceError("共享上下文事务元数据损坏")
        if any(not isinstance(metadata[k], str) or not metadata[k] for k in
               ("function_id", "agent_id", "platform", "session_id", "updated_at", "sha256")):
            raise GovernanceError("共享上下文事务元数据损坏")
        function_id = self.valid_agent(metadata["function_id"])
        agent_id = self.valid_agent(metadata["agent_id"])
        session_id = metadata["session_id"]
        header, separator, summary = markdown.partition("\n\n")
        summary = summary.rstrip("\n")
        if (len(session_id) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in session_id)
                or not separator or f"function_id: {function_id};" not in header
                or metadata["sections"] != list(CONTEXT_SECTIONS)
                or type(metadata["characters"]) is not int or metadata["characters"] != len(summary)
                or len(summary) > maximum or len(metadata["sha256"]) != 64
                or any(c not in "0123456789abcdef" for c in metadata["sha256"])
                or not hmac.compare_digest(metadata["sha256"], hashlib.sha256(summary.encode("utf-8")).hexdigest())
                or self.outbound_problem(summary)):
            raise GovernanceError("共享上下文事务完整性校验失败")
        target = self.context_root / function_id
        if self._has_reparse(self.context_root, self.root) or self._has_reparse(target, self.root) or (
                self.context_root.exists() and not self.context_root.is_dir()) or (
                target.exists() and not target.is_dir()):
            raise GovernanceError("共享上下文目标目录包含链接或不是普通目录")
        target.mkdir(parents=True, exist_ok=True)
        markdown_path, metadata_path = target / "latest.md", target / "latest.json"
        self._context_plain_file(markdown_path, "共享上下文目标文件")
        self._context_plain_file(metadata_path, "共享上下文目标文件")
        sessions = self._read_context_sessions()
        sessions[f"{agent_id}:{session_id}"] = metadata
        self._check_context_index_size(sessions)
        atomic_text(markdown_path, markdown)
        atomic_json(metadata_path, metadata)
        atomic_json(self.state / "context-sessions.json", sessions)
        journal.unlink()

    def context_save(self, agent_id: str, session_id: str, summary_raw: str) -> dict[str, Any]:
        if (
            not isinstance(session_id, str) or not session_id or len(session_id) > 512
            or any(ord(char) < 32 or ord(char) == 127 for char in session_id)
        ):
            raise GovernanceError("共享上下文 session_id 必须是 1–512 个无控制字符的文本")
        # The permission decision, registry snapshot and shared-context replacement
        # must be serialized with assignment/release operations.
        with self._lock():
            registry = self._load_registry()
            agent_record = registry["agents"].get(agent_id)
            is_admin = self.is_main(agent_id, True)
            if agent_record is None and not is_admin:
                raise GovernanceError("Agent 未登记")
            self._recover_context_transaction()
            ok, reason, summary_path = self.check(agent_id, summary_raw, "write", main=is_admin)
            if not ok:
                self._audit("deny", agent_id, operation="context_save", path=os.fspath(summary_path), reason=reason)
                raise GovernanceError(reason)
            if not summary_path.is_file() or self._has_reparse(summary_path):
                raise GovernanceError("压缩上下文草稿不存在或包含链接")
            maximum = int(self.config.get("contextMaxChars", 12000))
            if summary_path.stat().st_size > maximum * 4 + 8192:
                raise GovernanceError("压缩上下文草稿超过安全读取上限")
            summary = summary_path.read_text(encoding="utf-8").strip()
            if not summary:
                raise GovernanceError(f"压缩上下文须为 1–{maximum} 字符")
            summary = normalize_context_summary(summary)
            if len(summary) > maximum:
                raise GovernanceError(f"压缩上下文规范化后须不超过 {maximum} 字符")
            problem = self.outbound_problem(summary)
            if problem:
                raise GovernanceError("共享上下文不得包含账号秘密：" + problem)
            function_id = (
                (agent_record.get("function_id") or agent_id) if agent_record is not None else agent_id
            )
            platform = (agent_record.get("platform") or "unknown") if agent_record is not None else "main"
            function_id = self.valid_agent(function_id)
            if self._has_reparse(self.context_root, self.root) or (
                self.context_root.exists() and not self.context_root.is_dir()
            ):
                raise GovernanceError("共享上下文根目录不是安全的普通目录")
            target = self.context_root / function_id
            if self._has_reparse(target, self.root) or (
                target.exists() and not target.is_dir()
            ):
                raise GovernanceError("共享上下文目标目录包含链接或不是普通目录")
            target.mkdir(parents=True, exist_ok=True)
            if self._has_reparse(target, self.root):
                raise GovernanceError("共享上下文目标目录包含链接或重解析点")
            for existing in (target / "latest.md", target / "latest.json"):
                if (
                    existing.is_symlink()
                    or self._has_reparse(existing, self.root)
                    or self._is_governance_hardlink_alias(existing)
                ):
                    raise GovernanceError("共享上下文目标文件包含链接别名")
            header = (
                "<!-- shared-context: 固定保留当前任务、用户最新要求、已完成、验证与证据、已知问题与未验证项、关键路径和下一步；不含完整对话或秘密。 -->\n"
                f"<!-- function_id: {function_id}; updated_at: {utcnow()} -->\n\n"
            )
            metadata = {
                "function_id": function_id, "agent_id": agent_id, "platform": platform,
                "session_id": session_id, "updated_at": utcnow(), "characters": len(summary),
                "sections": list(CONTEXT_SECTIONS),
                "sha256": hashlib.sha256(summary.encode("utf-8")).hexdigest(),
            }
            # The journal is the commit point for an accepted context update.
            # All API readers hold the same registry lock and finish a pending
            # transaction before reading the legacy materialized files.
            sessions = self._read_context_sessions()
            sessions[f"{agent_id}:{session_id}"] = metadata
            self._check_context_index_size(sessions)
            journal = self.state / "context-pending.json"
            atomic_json(journal, {"journal_format": 1, "markdown": header + summary + "\n", "metadata": metadata})
            self._recover_context_transaction()
        self._audit("context_save", agent_id, function_id=function_id, characters=len(summary))
        return metadata

    def context_load(self, agent_id: str, function_id: str | None = None) -> dict[str, Any]:
        # Shared context is intentionally readable across registered Agents, but
        # only through this integrity-checked API (never by exposing .governance).
        with self._lock():
            registry = self._load_registry()
            agent_record = registry["agents"].get(agent_id)
            is_admin = self.is_main(agent_id, True)
            if agent_record is None and not is_admin:
                raise GovernanceError("Agent 未登记")
            self._recover_context_transaction()
            if function_id is None:
                function_id = agent_record.get("function_id") if agent_record is not None else agent_id
            if not isinstance(function_id, str) or not function_id:
                raise GovernanceError("当前 Agent 缺少有效 function_id")
            function_id = self.valid_agent(function_id)
            known_function_ids = {
                record.get("function_id")
                for record in registry["agents"].values()
                if isinstance(record, dict) and isinstance(record.get("function_id"), str)
            }
            if function_id not in known_function_ids and not is_admin:
                raise GovernanceError("目标 function_id 未登记")
            target = self.context_root / function_id
            if not target.exists() and not target.is_symlink():
                return {"saved": False, "function_id": function_id, "summary": "", "metadata": None}
            if not target.is_dir() or self._has_reparse(target, self.root):
                raise GovernanceError("共享上下文目录不是安全的普通目录")
            markdown_path = target / "latest.md"
            metadata_path = target / "latest.json"
            markdown_present = markdown_path.exists() or markdown_path.is_symlink()
            metadata_present = metadata_path.exists() or metadata_path.is_symlink()
            if not markdown_present and not metadata_present:
                return {"saved": False, "function_id": function_id, "summary": "", "metadata": None}
            if not markdown_path.is_file() or not metadata_path.is_file():
                raise GovernanceError("共享上下文文件不完整或不是普通文件，已拒绝读取")
            if (
                self._has_reparse(markdown_path, self.root)
                or self._has_reparse(metadata_path, self.root)
                or self._is_governance_hardlink_alias(markdown_path)
                or self._is_governance_hardlink_alias(metadata_path)
            ):
                raise GovernanceError("共享上下文文件包含链接别名，已拒绝读取")
            maximum = int(self.config.get("contextMaxChars", 12000))
            if markdown_path.stat().st_size > maximum * 4 + 8192 or metadata_path.stat().st_size > 65536:
                raise GovernanceError("共享上下文文件超过安全读取上限")
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                markdown = markdown_path.read_text(encoding="utf-8")
            except (OSError, UnicodeError, json.JSONDecodeError) as error:
                raise GovernanceError("共享上下文文件损坏，已拒绝读取") from error
            allowed_metadata_fields = {
                "function_id", "agent_id", "platform", "session_id",
                "updated_at", "characters", "sections", "sha256",
            }
            if (
                not isinstance(metadata, dict)
                or set(metadata) - allowed_metadata_fields
                or metadata.get("function_id") != function_id
                or not isinstance(metadata.get("agent_id"), str)
                or not metadata.get("agent_id")
                or not isinstance(metadata.get("platform"), str)
                or not metadata.get("platform")
                or not isinstance(metadata.get("session_id"), str)
                or not metadata.get("session_id")
                or len(metadata.get("session_id", "")) > 512
                or any(ord(char) < 32 or ord(char) == 127 for char in metadata.get("session_id", ""))
                or not isinstance(metadata.get("updated_at"), str)
                or not metadata.get("updated_at")
                or not isinstance(metadata.get("characters"), int)
                or isinstance(metadata.get("characters"), bool)
                or not isinstance(metadata.get("sections"), list)
                or metadata.get("sections") != list(CONTEXT_SECTIONS)
            ):
                raise GovernanceError("共享上下文元数据结构或目标 function_id 不一致")
            source_record = registry["agents"].get(metadata["agent_id"])
            if not is_admin and (
                not isinstance(source_record, dict)
                or source_record.get("function_id") != function_id
            ):
                raise GovernanceError("共享上下文来源 Agent 与登记身份不一致")
            header, separator, summary = markdown.partition("\n\n")
            if not separator or f"function_id: {function_id};" not in header:
                raise GovernanceError("共享上下文缺少规范化内容分隔符或 function_id 标记")
            summary = summary.rstrip("\n")
            expected_digest = metadata.get("sha256")
            actual_digest = hashlib.sha256(summary.encode("utf-8")).hexdigest()
            if (
                not isinstance(expected_digest, str)
                or len(expected_digest) != 64
                or any(char not in "0123456789abcdef" for char in expected_digest)
                or not hmac.compare_digest(expected_digest, actual_digest)
            ):
                raise GovernanceError("共享上下文完整性校验失败，已拒绝读取")
            if len(summary) > maximum or metadata.get("characters") != len(summary):
                raise GovernanceError("共享上下文字符数与当前读取上限不匹配")
            if self.outbound_problem(summary):
                raise GovernanceError("共享上下文包含疑似账号秘密，已拒绝读取")
            public_metadata = {
                key: value for key, value in metadata.items()
                if key != "session_id"
            }
            result = {
                "saved": True,
                "function_id": function_id,
                "summary": summary,
                "metadata": public_metadata,
            }
            self._audit("context_load", agent_id, function_id=function_id, characters=len(summary))
            return result

    def context_status(self, agent_id: str, session_id: str) -> dict[str, Any]:
        if (
            not isinstance(session_id, str) or not session_id or len(session_id) > 512
            or any(ord(char) < 32 or ord(char) == 127 for char in session_id)
        ):
            raise GovernanceError("共享上下文 session_id 必须是 1–512 个无控制字符的文本")
        with self._lock():
            registry = self._load_registry()
            if agent_id not in registry["agents"] and not self.is_main(agent_id, True):
                raise GovernanceError("Agent 未登记")
            self._recover_context_transaction()
            sessions = self._read_context_sessions()
            record = sessions.get(f"{agent_id}:{session_id}")
            if record is not None:
                allowed_fields = {
                    "function_id", "agent_id", "platform", "session_id",
                    "updated_at", "characters", "sections", "sha256",
                }
                if not isinstance(record, dict) or set(record) - allowed_fields:
                    raise GovernanceError("共享上下文会话记录结构损坏")
                if (
                    record.get("agent_id") != agent_id
                    or record.get("session_id") != session_id
                    or not isinstance(record.get("function_id"), str)
                    or not isinstance(record.get("platform"), str)
                    or not isinstance(record.get("updated_at"), str)
                    or not isinstance(record.get("characters"), int)
                    or isinstance(record.get("characters"), bool)
                    or not isinstance(record.get("sections"), list)
                    or not isinstance(record.get("sha256"), str)
                    or len(record["sha256"]) != 64
                    or any(char not in "0123456789abcdef" for char in record["sha256"])
                ):
                    raise GovernanceError("共享上下文会话记录结构损坏")
                record = {key: value for key, value in record.items() if key != "session_id"}
            return {"saved": bool(record), "latest": record}

    def status(self) -> dict[str, Any]:
        registry = self._load_registry()
        problems = []
        folded = [key.casefold() for key in registry["nodes"]]
        if len(folded) != len(set(folded)):
            problems.append("节点存在大小写冲突")
        for agent_id, record in registry["agents"].items():
            if len(self._related_roots(registry, agent_id)) > 1:
                problems.append(f"{agent_id} 的上下级关系网横跨多个顶级分支")
            responsible_nodes = self._agent_worktree_nodes(registry, agent_id)
            if len(responsible_nodes) > 1:
                problems.append(f"{agent_id} 同时负责多个工作区")
            if not self._agent_bin(agent_id).is_dir():
                problems.append(f"{agent_id} 缺少唯一 Agent bin")
            worktree_id = record.get("worktree_id")
            if worktree_id and worktree_id not in registry["agents"]:
                problems.append(f"{agent_id} 的上级 Agent 未登记")
            seen = set()
            current = worktree_id
            while current:
                if current in seen or current == agent_id:
                    problems.append(f"{agent_id} 的上下级关系存在循环")
                    break
                seen.add(current)
                current = registry["agents"].get(current, {}).get("worktree_id")
        for node_id, node in registry["nodes"].items():
            if not any(role == "worktree" for role in node.get("members", {}).values()):
                problems.append(f"{node_id} 尚未分配负责 Agent")
            path = self._node_path(node_id)
            if not path.is_dir():
                problems.append(f"节点目录不存在：{node_id}")
                continue
            parent = self._parent_id(node_id)
            if parent and parent not in registry["nodes"]:
                problems.append(f"节点父级缺失：{node_id}")
            for filename in VISUALIZATION_FILES:
                if not (path / filename).is_file():
                    problems.append(f"节点可视化文件缺失：{node_id}/{filename}")
        return {"root": os.fspath(self.root), "registry": registry, "problems": problems}
