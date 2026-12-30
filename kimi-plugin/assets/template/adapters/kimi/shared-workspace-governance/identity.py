"""Trusted host-session to Agent identity binding."""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any

CORE_DEPENDENCIES = ["GovernanceError", "utcnow", "atomic_json"]


def bind(core_globals: dict[str, Any]) -> None:
    missing = [name for name in CORE_DEPENDENCIES if name not in core_globals]
    if missing:
        raise RuntimeError("Identity module core dependencies missing: " + ", ".join(missing))
    globals().update({name: core_globals[name] for name in CORE_DEPENDENCIES})


class IdentityMixin:
    def _identity_bindings(self) -> dict[str, Any]:
        if not self.identity_file.is_file():
            return {}
        return json.loads(self.identity_file.read_text(encoding="utf-8"))

    def bind_identity(self, agent_id: str, session_id: str) -> dict[str, Any]:
        agent_id = self.valid_agent(agent_id)
        session_id = str(session_id or "").strip()
        if not session_id or session_id == "unknown":
            raise GovernanceError("认领身份必须提供真实会话编号")
        created = False
        with self._lock():
            bindings = self._identity_bindings()
            existing = bindings.get(session_id, {}).get("agent_id")
            if existing and existing != agent_id:
                raise GovernanceError(f"会话 {session_id} 已绑定 {existing}，禁止改换身份为 {agent_id}")
            if not existing:
                bindings[session_id] = {"agent_id": agent_id, "created_at": utcnow()}
                atomic_json(self.identity_file, bindings)
                created = True
        if created:
            self._audit("identity_bound", agent_id, session_id=session_id)
        return {"agent_id": agent_id, "session_id": session_id, "unchanged": not created}

    def identity_is_bound(self, agent_id: str) -> bool:
        return any(item.get("agent_id") == agent_id for item in self._identity_bindings().values())

    def resolve_identity(self, payload: dict[str, Any], fallback: str = "") -> str:
        """Resolve identity only from host-controlled environment or an existing binding.

        Tool payload fields (including agent_id/agent_name) and caller-provided
        fallback values are model-controlled and are never identity credentials.
        A host session without a configured Agent identity receives a stable,
        session-scoped principal rather than inheriting another Agent's identity.
        """
        session_id = str(
            os.environ.get("WORKSPACE_HOST_SESSION_ID")
            or os.environ.get("WORKSPACE_SESSION_ID")
            or ""
        ).strip()
        host_agent = str(os.environ.get("WORKSPACE_AGENT_ID") or "").strip()
        bound = self._identity_bindings().get(session_id, {}).get("agent_id") if session_id else None

        if bound:
            if host_agent and self.valid_agent(host_agent) != bound:
                raise GovernanceError("宿主 Agent 身份与已绑定会话身份冲突，拒绝执行")
            attempted = str(payload.get("agent_id") or payload.get("agent_name") or fallback or "").strip()
            if attempted and attempted != bound:
                self._audit("identity_spoof_attempt", bound, session_id=session_id, attempted=attempted)
            return self.valid_agent(bound)

        if host_agent:
            resolved = self.valid_agent(host_agent)
            attempted = str(payload.get("agent_id") or payload.get("agent_name") or fallback or "").strip()
            if attempted and attempted != resolved:
                self._audit("identity_spoof_attempt", resolved, session_id=session_id, attempted=attempted)
            return resolved

        if session_id:
            return self.valid_agent("session-" + hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:20])

        raise GovernanceError("宿主未提供可信 Agent 身份或会话绑定；拒绝接受工具参数中的自报身份")

    def is_main(self, agent_id: str, requested: bool = False) -> bool:
        """Recognize main only when the configured ID is tied to a trusted host identity.

        A host-provided Agent ID or the current immutable session binding is already
        authenticated by resolve_identity; adapters may also inject trusted_main_ids.
        WORKSPACE_MAIN_AGENT remains an explicit host-side override, never a payload grant.
        """
        host_agent = str(os.environ.get("WORKSPACE_AGENT_ID") or "").strip()
        session_id = str(
            os.environ.get("WORKSPACE_HOST_SESSION_ID")
            or os.environ.get("WORKSPACE_SESSION_ID")
            or ""
        ).strip()
        bound = self._identity_bindings().get(session_id, {}).get("agent_id") if session_id else None
        current_identity_is_trusted = host_agent == agent_id or bound == agent_id
        return bool(
            agent_id in self.main_ids
            and (
                agent_id in self.trusted_main_ids
                or current_identity_is_trusted
                or (requested and os.environ.get("WORKSPACE_MAIN_AGENT") == "1")
            )
        )
