"""Workspace registry graph queries and hierarchy invariants.

This service contains pure registry/tree operations. Filesystem mutation and
authorization remain owned by the Governance facade and their domain services.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

CORE_DEPENDENCIES = ["GovernanceError", "inside"]


def bind(core_globals: dict[str, Any]) -> None:
    missing = [name for name in CORE_DEPENDENCIES if name not in core_globals]
    if missing:
        raise RuntimeError("Workspace graph core dependencies missing: " + ", ".join(missing))
    globals().update({name: core_globals[name] for name in CORE_DEPENDENCIES})


class WorkspaceGraphMixin:

    def _validate_registry(self, registry: dict[str, Any]) -> None:
        """Validate graph references before they can influence any permission decision."""
        if not isinstance(registry, dict):
            raise GovernanceError("registry.json 必须是对象")
        agents = registry.get("agents")
        nodes = registry.get("nodes")
        if not isinstance(agents, dict) or not isinstance(nodes, dict):
            raise GovernanceError("registry.json 的 agents/nodes 必须是对象")

        for agent_id, record in agents.items():
            try:
                self.valid_agent(agent_id)
            except (TypeError, GovernanceError) as error:
                raise GovernanceError("registry.json 包含无效 Agent 编号") from error
            if not isinstance(record, dict):
                raise GovernanceError(f"Agent {agent_id} 的登记记录损坏")
            function_id = record.get("function_id")
            if function_id not in (None, ""):
                try:
                    self.valid_agent(function_id)
                except (TypeError, GovernanceError) as error:
                    raise GovernanceError(f"Agent {agent_id} 的 function_id 无效") from error
            platform = record.get("platform")
            if platform not in (None, ""):
                try:
                    self.valid_platform(platform)
                except (TypeError, GovernanceError) as error:
                    raise GovernanceError(f"Agent {agent_id} 的 platform 无效") from error
            parent = record.get("worktree_id")
            if parent not in (None, "") and (
                not isinstance(parent, str) or parent not in agents
            ):
                raise GovernanceError(f"Agent {agent_id} 引用了不存在的上级 Agent")

        visit_state: dict[str, int] = {}
        for agent_id in agents:
            current: str | None = agent_id
            trail: list[str] = []
            while current and visit_state.get(current, 0) == 0:
                visit_state[current] = 1
                trail.append(current)
                record = agents.get(current)
                if not isinstance(record, dict):
                    raise GovernanceError("registry.json 的 Agent 上下级关系引用了损坏记录")
                parent = record.get("worktree_id")
                current = parent if isinstance(parent, str) and parent else None
            if current and visit_state.get(current) == 1:
                raise GovernanceError("registry.json 的 Agent 上下级关系存在循环")
            for visited_agent in trail:
                visit_state[visited_agent] = 2

        folded_nodes: dict[str, str] = {}
        for node_id, node in nodes.items():
            if not isinstance(node_id, str):
                raise GovernanceError("registry.json 包含非字符串工作区节点编号")
            try:
                if self.valid_node_id(node_id) != node_id:
                    raise GovernanceError("registry.json 工作区节点编号未规范化")
            except GovernanceError as error:
                raise GovernanceError("registry.json 包含无效工作区节点编号") from error
            folded = node_id.casefold()
            previous = folded_nodes.get(folded)
            if previous is not None and previous != node_id:
                raise GovernanceError("registry.json 包含大小写冲突的工作区节点")
            folded_nodes[folded] = node_id
            if not isinstance(node, dict) or not isinstance(node.get("members"), dict):
                raise GovernanceError(f"工作区节点 {node_id} 的 members 结构损坏")
            if "read_policy" in node:
                policy = node["read_policy"]
                if (
                    not isinstance(policy, dict)
                    or set(policy) != {"inbound", "outbound"}
                    or any(type(value) is not bool for value in policy.values())
                ):
                    raise GovernanceError("自治读取策略只接受完整的 inbound/outbound 布尔设置")
            if "read_policy_delegates" in node:
                delegates = node["read_policy_delegates"]
                if (not isinstance(delegates, list)
                        or any(not isinstance(delegate, str) or delegate not in agents for delegate in delegates)
                        or len(set(delegates)) != len(delegates)):
                    raise GovernanceError("自治读取策略的授权成员登记无效")
            if "read_policy_nonce" in node and (
                not isinstance(node["read_policy_nonce"], str) or len(node["read_policy_nonce"]) != 32
            ):
                raise GovernanceError("自治读取策略的变更标识无效")
            parent = self._parent_id(node_id)
            if parent and parent not in nodes:
                raise GovernanceError(f"工作区节点 {node_id} 的父节点不存在")
            for member_id, role in node["members"].items():
                try:
                    self.valid_agent(member_id)
                except (TypeError, GovernanceError) as error:
                    raise GovernanceError(f"工作区节点 {node_id} 包含无效成员编号") from error
                if member_id not in agents:
                    raise GovernanceError(f"工作区节点 {node_id} 引用了未登记 Agent {member_id}")
                if not isinstance(role, str) or role not in {"worktree", "editor"}:
                    raise GovernanceError(f"工作区节点 {node_id} 包含无效成员角色")

    def _node_key(self, registry: dict[str, Any], node_id: str) -> str | None:
        matches = [key for key in registry["nodes"] if key.casefold() == node_id.casefold()]
        if len(matches) > 1:
            raise GovernanceError("节点登记存在大小写冲突")
        return matches[0] if matches else None

    def _resolve_claim_node(self, registry: dict[str, Any], requested_name: str) -> str | None:
        existing = self._node_key(registry, requested_name)
        if existing or "/" in requested_name:
            return existing
        matches = [
            node_id for node_id in registry["nodes"]
            if node_id.rsplit("/", 1)[-1].casefold() == requested_name.casefold()
        ]
        if len(matches) > 1:
            raise GovernanceError("工作区名称在多个分支中重复，请使用完整节点路径")
        return matches[0] if matches else None

    def _node_path(self, node_id: str) -> Path:
        return self.work_root.joinpath(*node_id.split("/"))

    def _parent_id(self, node_id: str) -> str | None:
        return node_id.rsplit("/", 1)[0] if "/" in node_id else None

    def _ancestors(self, node_id: str):
        current: str | None = node_id
        while current:
            yield current
            current = self._parent_id(current)

    def _agent_roots(self, registry: dict[str, Any], agent_id: str) -> set[str]:
        return {node_id.split("/", 1)[0].casefold() for node_id, node in registry["nodes"].items() if agent_id in node["members"]}

    def _agent_worktree_nodes(self, registry: dict[str, Any], agent_id: str) -> set[str]:
        """Return the exact workspace nodes for which this Agent is a responsible member."""
        return {
            node_id.casefold()
            for node_id, node in registry["nodes"].items()
            if node.get("members", {}).get(agent_id) == "worktree"
        }

    def _subordinates(self, registry: dict[str, Any], agent_id: str) -> set[str]:
        # Build an adjacency index for this exact registry snapshot; no
        # cross-request cache that could outlive authorization changes.
        children: dict[str | None, list[str]] = {}
        for candidate, record in registry["agents"].items():
            children.setdefault(record.get("worktree_id"), []).append(candidate)
        result: set[str] = set()
        pending = [agent_id]
        while pending:
            supervisor = pending.pop()
            for candidate in children.get(supervisor, ()):
                if candidate not in result:
                    result.add(candidate)
                    pending.append(candidate)
        return result

    def _supervisors(self, registry: dict[str, Any], agent_id: str) -> set[str]:
        result: set[str] = set()
        current = registry["agents"].get(agent_id, {}).get("worktree_id")
        while current and current not in result:
            result.add(current)
            current = registry["agents"].get(current, {}).get("worktree_id")
        return result

    def _related_roots(self, registry: dict[str, Any], agent_id: str) -> set[str]:
        related = {agent_id, *self._subordinates(registry, agent_id), *self._supervisors(registry, agent_id)}
        return {
            node_id.split("/", 1)[0].casefold()
            for node_id, node in registry["nodes"].items()
            if any(member in related for member in node["members"])
        }

    def _assert_single_related_root(self, registry: dict[str, Any], agent_id: str, new_root: str) -> None:
        roots = self._related_roots(registry, agent_id)
        if roots - {new_root.casefold()}:
            raise GovernanceError("认领、共管或移动会使上下级关系网进入第二个顶级分支")

    def _role(self, registry: dict[str, Any], agent_id: str, node_id: str) -> str | None:
        effective = {agent_id, *self._subordinates(registry, agent_id)}
        role = None
        for ancestor in self._ancestors(node_id):
            node = registry["nodes"].get(ancestor)
            if not node:
                continue
            for member, member_role in node["members"].items():
                if member in effective:
                    if member_role == "worktree":
                        return "worktree"
                    role = role or "editor"
        return role

    def _primary_worktree(self, registry: dict[str, Any], node_id: str | None) -> str | None:
        if not node_id:
            return None
        expected = self._primary_worktree(registry, self._parent_id(node_id))
        candidates = [
            agent_id for agent_id, role in registry["nodes"].get(node_id, {}).get("members", {}).items()
            if role == "worktree"
        ]
        inherited = [
            agent_id for agent_id in candidates
            if registry["agents"].get(agent_id, {}).get("worktree_id") == expected
        ]
        if inherited:
            return sorted(inherited)[0]
        if expected in candidates:
            return expected
        # An unassigned intermediate node inherits its nearest responsible ancestor.
        return sorted(candidates)[0] if candidates else expected

    def _nearest_node(self, registry: dict[str, Any], path: Path) -> str | None:
        if not inside(self.work_root, path) or path == self.work_root:
            return None
        relative = path.relative_to(self.work_root)
        parts = relative.parts
        for length in range(len(parts), 0, -1):
            candidate = "/".join(parts[:length])
            actual = self._node_key(registry, candidate)
            if actual:
                return actual
        return None

    def _workspace_read_boundary(self, agent_id: str, path: Path) -> str | None:
        registry = self._load_registry()
        nodes = registry["nodes"]
        if not any("read_policy" in node for node in nodes.values()):
            return None
        source_nodes = [
            key for key, node in nodes.items() if node["members"].get(agent_id) == "worktree"
        ]
        if len(source_nodes) > 1:
            return "Agent 的工作区有歧义，无法确定自治读取范围"
        source = source_nodes[0] if source_nodes else None
        target = self._nearest_node(registry, path)

        def policy_for(node_id: str | None) -> tuple[str | None, dict[str, bool]]:
            for ancestor in self._ancestors(node_id) if node_id else ():
                if "read_policy" in nodes[ancestor]:
                    return ancestor, nodes[ancestor]["read_policy"]
            return None, {"inbound": True, "outbound": True}

        source_boundary, source_policy = policy_for(source)
        if source_boundary and not source_policy["outbound"] and not inside(
            self._node_path(source_boundary), path,
        ):
            return "来源工作区的自治策略禁止读取范围外的数据"

        def inbound_denied(node_id: str | None) -> bool:
            boundary, policy = policy_for(node_id)
            if boundary is None or policy["inbound"]:
                return False
            return source is None or not inside(self._node_path(boundary), self._node_path(source))

        if inbound_denied(target):
            return "目标工作区的自治策略禁止外部 Agent 读取"
        # Host directory/search tools can traverse all descendants after one check.
        # Deny broad reads at this boundary even if another adapter filters its results.
        if any(
            self._node_path(key) != path and inside(path, self._node_path(key)) and inbound_denied(key)
            for key, node in nodes.items() if "read_policy" in node
        ):
            return "读取范围包含禁止外部读取的子工作区，请指定允许读取的目录或文件"
        return None
