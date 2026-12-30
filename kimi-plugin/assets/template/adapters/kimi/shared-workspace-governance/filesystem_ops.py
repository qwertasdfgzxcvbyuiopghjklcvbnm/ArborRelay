"""Filesystem lifecycle operations for the ArborRelay governance facade.

The mixin owns governed move/recycle/restore/cleanup operations. Authorization,
identity and registry primitives remain supplied by the Governance facade.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import uuid
from pathlib import Path, PureWindowsPath
from typing import Any

CORE_DEPENDENCIES = ["GovernanceError", "ENTRY_RE", "CLEAN_EXCLUDED_DIRS", "CLEAN_ACTIVE_FILES", "LOG_DIRS", "ONE_TIME_DIRS", "atomic_json", "utcnow", "inside"]

def bind(core_globals: dict[str, Any]) -> None:
    missing = [name for name in CORE_DEPENDENCIES if name not in core_globals]
    if missing:
        raise RuntimeError("Filesystem service core dependencies missing: " + ", ".join(missing))
    globals().update({name: core_globals[name] for name in CORE_DEPENDENCIES})

class FilesystemOperationsMixin:
    def _directory_contains_protected_content(self, directory: Path, logical_root: Path | None = None) -> bool:
        """Fail closed when a directory contains credentials or protected system files."""
        if not directory.is_dir():
            return False
        visited = 0

        def fail_closed(error: OSError) -> None:
            raise GovernanceError("无法完整检查目录内容，拒绝整体移动或回收") from error

        def protected(candidate: Path) -> bool:
            logical_candidate = logical_root / candidate.relative_to(directory) if logical_root else candidate
            return (
                self.is_credential_file(logical_candidate)
                or self.is_architecture_path(logical_candidate)
                or self.is_governance_private_path(logical_candidate)
            )

        for parent, directories, files in os.walk(directory, followlinks=False, onerror=fail_closed):
            parent_path = Path(parent)
            for name in list(directories):
                candidate = parent_path / name
                visited += 1
                if visited > 50000:
                    raise GovernanceError(
                        "目录包含超过 50000 个条目，无法安全确认其中不含受保护内容；请缩小操作范围"
                    )
                if candidate.is_symlink() or (os.name == "nt" and candidate.is_junction()):
                    return True
                if protected(candidate):
                    return True
            for name in files:
                candidate = parent_path / name
                visited += 1
                if visited > 50000:
                    raise GovernanceError(
                        "目录包含超过 50000 个条目，无法安全确认其中不含受保护内容；请缩小操作范围"
                    )
                if candidate.is_symlink() or (os.name == "nt" and candidate.is_junction()):
                    return True
                if protected(candidate):
                    return True
        return False

    def _directory_contains_registered_workspace(self, directory: Path, registry: dict[str, Any]) -> bool:
        return any(
            inside(directory, self._node_path(node_id))
            for node_id in registry.get("nodes", {})
        )

    def move_path(self, agent_id: str, source_raw: str, target_raw: str) -> dict[str, Any]:
        # Serialize the permission decision and filesystem mutation with registry
        # changes so a concurrent release/reassignment cannot revoke authority
        # between require_write() and os.replace().
        with self._lock():
            source = self.require_write(agent_id, source_raw, "move")
            target = self.require_write(agent_id, target_raw, "move")
            if not source.exists():
                raise GovernanceError("源路径不存在")
            registry = self._load_registry()
            if inside(source, self.root):
                raise GovernanceError("不能移动项目根目录或其父目录")
            if source.is_dir() and self._directory_contains_protected_content(source):
                raise GovernanceError("目录内含受保护内容（凭据或链接、基础架构或治理状态文件），禁止整体移动；请逐项处理普通文件")
            if source.is_dir() and self._directory_contains_registered_workspace(source, registry):
                raise GovernanceError("目录内含已登记工作区节点，必须使用 move-node 迁移工作区树")
            source_node = self._nearest_node(registry, source)
            if source_node and source == self._node_path(source_node):
                raise GovernanceError("移动分工作区节点必须使用 move-node")
            target.parent.mkdir(parents=True, exist_ok=True)
            if self._has_reparse(source) or self._has_reparse(target):
                raise GovernanceError("移动路径在授权后出现链接或重解析点，已拒绝")
            if not source.exists():
                raise GovernanceError("源路径在移动期间消失")
            if source == target:
                raise GovernanceError("源路径与目标路径相同")
            if target.exists() or target.is_symlink():
                raise GovernanceError("移动目标已存在；如需替换，请先将目标回收到 Agent bin")
            # Registry lock serializes governed moves. The guard is not an OS
            # sandbox; a separate unguided writer must not race this operation.
            os.rename(source, target)
        self._audit("move_path", agent_id, source=os.fspath(source), target=os.fspath(target))
        return {"source": os.fspath(source), "target": os.fspath(target)}

    def _recycle_locked(self, agent_id: str, source: Path) -> dict[str, Any]:
        """Move an already-authorized source into the Agent bin under registry lock."""
        if not source.exists():
            raise GovernanceError("待回收路径不存在")
        registry = self._load_registry()
        if inside(source, self.root):
            raise GovernanceError("不能回收项目根目录或其父目录")
        if source.is_dir() and self._directory_contains_protected_content(source):
            raise GovernanceError("目录内含受保护内容（凭据或链接、基础架构或治理状态文件），禁止整体回收")
        if source.is_dir() and self._directory_contains_registered_workspace(source, registry):
            raise GovernanceError("目录内含已登记工作区节点，禁止整体回收")
        node = self._nearest_node(registry, source)
        if node and source == self._node_path(node):
            raise GovernanceError("分工作区节点不能由普通 Agent 整体回收")
        entry_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ") + "-" + uuid.uuid4().hex[:12]
        entry = self._agent_bin(agent_id) / entry_id
        entry.mkdir(parents=True, exist_ok=False)
        manifest = {
            "entry_id": entry_id, "agent_id": agent_id, "original_relative": os.fspath(source.relative_to(self.root)),
            "recycled_at": utcnow(), "status": "recycled",
        }
        atomic_json(entry / "manifest.json", manifest)
        try:
            shutil.move(os.fspath(source), os.fspath(entry / "item"))
        except Exception:
            shutil.rmtree(entry)
            raise
        return manifest

    def recycle(self, agent_id: str, raw_path: str) -> dict[str, Any]:
        with self._lock():
            source = self.require_write(agent_id, raw_path, "move")
            manifest = self._recycle_locked(agent_id, source)
        self._audit("recycle", agent_id, entry_id=manifest["entry_id"], original=manifest["original_relative"])
        return manifest

    def restore(self, agent_id: str, entry_id: str) -> dict[str, Any]:
        if not ENTRY_RE.fullmatch(entry_id):
            raise GovernanceError("回收条目编号无效")
        entry = self._agent_bin(agent_id) / entry_id
        manifest_path = entry / "manifest.json"
        recycled_manifest = None
        with self._lock():
            if self._has_reparse(manifest_path, self.root):
                raise GovernanceError("回收条目清单包含符号链接或重解析点")
            if not manifest_path.is_file():
                raise GovernanceError("回收条目不存在")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest.get("agent_id") != agent_id:
                raise GovernanceError("回收条目不属于当前 Agent")
            if manifest.get("status") != "recycled" or not (entry / "item").exists():
                raise GovernanceError("条目已恢复或内容缺失")
            original_relative = manifest.get("original_relative")
            if not isinstance(original_relative, str) or not original_relative.strip():
                raise GovernanceError("回收条目原始路径无效")
            relative_path = Path(original_relative)
            windows_relative = PureWindowsPath(original_relative)
            if (
                relative_path.is_absolute() or windows_relative.is_absolute()
                or windows_relative.drive or windows_relative.root
                or ".." in relative_path.parts or ".." in windows_relative.parts
            ):
                raise GovernanceError("回收条目原始路径越界")
            candidate = self._canonical(self.root / relative_path)
            if not inside(self.root, candidate):
                raise GovernanceError("回收条目原始路径越界")
            target = self.require_write(agent_id, candidate, "move")
            item_path = entry / "item"
            if item_path.is_dir():
                registry = self._load_registry()
                if inside(target, self.root):
                    raise GovernanceError("不能把回收目录恢复到项目根目录或其父目录")
                if self._directory_contains_protected_content(item_path, target):
                    raise GovernanceError("回收目录内含受保护内容（凭据或链接、基础架构或治理状态文件），拒绝恢复到普通工作区")
                if self._directory_contains_registered_workspace(item_path, registry):
                    raise GovernanceError("回收目录内含已登记工作区节点，拒绝恢复")
                if any(inside(target, self._node_path(node_id)) for node_id in registry.get("nodes", {})):
                    raise GovernanceError("恢复目标是已登记工作区节点或其父目录")
            target.parent.mkdir(parents=True, exist_ok=True)
            if self._has_reparse(target):
                raise GovernanceError("恢复目标路径包含链接或重解析点")
            if self._has_reparse(item_path, self.root):
                raise GovernanceError("回收内容包含符号链接或重解析点")
            if target.exists():
                # Preserve any displaced content, and restore it on a failed rename.
                recycled_manifest = self._recycle_locked(agent_id, target)
            try:
                # Same-volume atomic rename; avoid shutil.move's partial copies.
                os.rename(item_path, target)
            except OSError:
                if recycled_manifest and not target.exists() and not target.is_symlink():
                    displaced = self._agent_bin(agent_id) / recycled_manifest["entry_id"]
                    os.rename(displaced / "item", target)
                    recycled_manifest.update({"status": "restored", "restored_at": utcnow()})
                    atomic_json(displaced / "manifest.json", recycled_manifest)
                raise
            manifest.update({"status": "restored", "restored_at": utcnow()})
            atomic_json(manifest_path, manifest)
        if recycled_manifest:
            self._audit("recycle", agent_id, entry_id=recycled_manifest["entry_id"],
                        original=recycled_manifest["original_relative"])
        self._audit("restore", agent_id, entry_id=entry_id)
        return manifest

    def _clean_kind(self, target: Path) -> str | None:
        relative = target.relative_to(self.work_root)
        parts = set(relative.parts[:-1])
        if parts & CLEAN_EXCLUDED_DIRS or target.name in CLEAN_ACTIVE_FILES:
            return None
        age = dt.datetime.now(dt.timezone.utc).timestamp() - target.stat().st_mtime
        old_log = bool(parts & LOG_DIRS) and target.suffix.casefold() in {".log", ".jsonl"}
        if old_log and age > int(self.config.get("logRetentionDays", 7)) * 86400:
            return "old_log"
        if parts & ONE_TIME_DIRS:
            return "one_time"
        return None

    def clean(self, agent_id: str, raw_path: str) -> dict[str, Any]:
        with self._lock():
            target = self.require_write(agent_id, raw_path)
            if not target.is_file():
                raise GovernanceError("主动彻底清理仅限单个文件")
            kind = self._clean_kind(target)
            if not kind:
                raise GovernanceError("只有非活动的一次性文件或过时日志可自主彻底删除；依赖目录、活动会话文件和其他文件不得清理")
            if self._has_reparse(target):
                raise GovernanceError("清理目标包含链接或重解析点，已拒绝")
            target.unlink()
            relative = os.fspath(target.relative_to(self.work_root))
        self._audit("clean", agent_id, path=relative, kind=kind)
        return {"deleted": relative}

    def clean_auto(self, agent_id: str, execute: bool = False) -> dict[str, Any]:
        registry = self._load_registry()
        if agent_id not in registry["agents"]:
            raise GovernanceError("Agent 未登记，不能生成自主清理计划")
        candidates = []
        for parent, directories, files in os.walk(self.work_root, followlinks=False):
            parent_path = Path(parent)
            directories[:] = sorted(
                name for name in directories
                if name not in CLEAN_EXCLUDED_DIRS and not (parent_path / name).is_symlink()
            )
            for name in sorted(files):
                target = parent_path / name
                try:
                    if target.is_symlink() or not target.is_file():
                        continue
                    kind = self._clean_kind(target)
                    if not kind:
                        continue
                    self.require_write(agent_id, str(target))
                    stat = target.stat()
                except (GovernanceError, OSError, ValueError):
                    continue
                candidates.append({
                    "path": os.fspath(target.relative_to(self.work_root)),
                    "kind": kind,
                    "bytes": stat.st_size,
                    "modifiedUtc": dt.datetime.fromtimestamp(stat.st_mtime, dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                })
        deleted = []
        errors = []
        if execute:
            for item in candidates:
                try:
                    deleted.append(self.clean(agent_id, os.fspath(self.work_root / item["path"]))["deleted"])
                except (GovernanceError, OSError, ValueError) as error:
                    errors.append({"path": item["path"], "error": str(error)})
        else:
            self._audit("clean_plan", agent_id, count=len(candidates))
        return {
            "dryRun": not execute,
            "executed": execute,
            "candidateCount": len(candidates),
            "candidates": candidates,
            "deleted": deleted,
            "errors": errors,
            "excludedDirectories": sorted(CLEAN_EXCLUDED_DIRS),
            "excludedActiveFiles": sorted(CLEAN_ACTIVE_FILES),
        }

