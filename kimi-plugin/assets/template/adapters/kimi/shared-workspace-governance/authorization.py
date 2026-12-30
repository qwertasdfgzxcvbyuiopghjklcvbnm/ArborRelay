"""First explicit workspace-authorization-intent grants and user-action approvals for ArborRelay.

This module owns prompt-derived authorization only. Trusted host capture, identity
binding, workspace membership and filesystem enforcement remain in the governance
facade and host adapters respectively.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import re
from pathlib import Path
from typing import Any

CORE_DEPENDENCIES = ["GovernanceError", "utcnow", "atomic_json"]


def bind(core_globals: dict[str, Any]) -> None:
    missing = [name for name in CORE_DEPENDENCIES if name not in core_globals]
    if missing:
        raise RuntimeError("Authorization module core dependencies missing: " + ", ".join(missing))
    globals().update({name: core_globals[name] for name in CORE_DEPENDENCIES})


class AuthorizationMixin:
    def prompt_from_payload(self, payload: dict[str, Any]) -> str:
        """Read only host-captured prompt evidence, never prompt text echoed in tool payloads."""
        session_id = str(
            os.environ.get("WORKSPACE_HOST_SESSION_ID")
            or os.environ.get("WORKSPACE_SESSION_ID")
            or ""
        ).strip()
        if session_id:
            return self.host_prompt(session_id)
        # This variable is reserved for an explicit host-side bridge. Tool payload
        # keys such as prompt/user_prompt/user_input are intentionally ignored.
        return os.environ.get("WORKSPACE_USER_PROMPT", "")

    def _prompt_records_path(self) -> Path:
        return self.state / "user-prompts.json"

    def _action_approvals_path(self) -> Path:
        return self.state / "action-approvals.json"

    def _load_action_approvals(self) -> dict[str, Any]:
        path = self._action_approvals_path()
        if not path.is_file():
            return {"actions": {}}
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value.get("actions"), dict) else {"actions": {}}

    @staticmethod
    def _now() -> dt.datetime:
        return dt.datetime.now(dt.timezone.utc)

    @classmethod
    def _prompt_age(cls, value: str) -> float:
        try:
            recorded = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return float("inf")
        return (cls._now() - recorded).total_seconds()

    def _approval_ttl_seconds(self) -> int:
        """计数刷新窗口（分钟换算秒），窗口内同类至多消费 max_repeat 次。"""
        try:
            return max(1, int(self.config.get("hostPromptApprovalTtlMinutes", 5))) * 60
        except (TypeError, ValueError):
            return 300

    def _approval_max_age_seconds(self) -> int:
        """单次授权硬有效期：整个单次回复期间有效，超过该上限须重新确认。"""
        try:
            return max(5, int(self.config.get("hostPromptApprovalMaxAgeMinutes", 120))) * 60
        except (TypeError, ValueError):
            return 7200

    def _prompt_recorded_at(self, session_id: str) -> str:
        path = self._prompt_records_path()
        if not path.is_file():
            return ""
        records = json.loads(path.read_text(encoding="utf-8"))
        return str(records.get(session_id, {}).get("recorded_at") or "")

    def _prompt_window(self, session_id: str) -> int:
        recorded_at = self._prompt_recorded_at(session_id)
        if not recorded_at:
            return 0
        age = max(0.0, self._prompt_age(recorded_at))
        return int(age // self._approval_ttl_seconds())

    def _approval_max_repeat(self) -> int:
        try:
            return max(1, int(self.config.get("hostPromptApprovalMaxRepeat", 10)))
        except (TypeError, ValueError):
            return 10

    @staticmethod
    def _prompt_use_key(session_id: str, prompt_hash: str, kind: str, window: int) -> str:
        return f"{session_id}|{prompt_hash}|{kind}|{window}"

    def _prompt_uses(self, state: dict[str, Any], session_id: str, prompt_hash: str, kind: str) -> int:
        counts = state.get("promptUseCounts") or {}
        key = self._prompt_use_key(session_id, prompt_hash, kind, self._prompt_window(session_id))
        try:
            return int(counts.get(key, 0))
        except (TypeError, ValueError):
            return 0

    def _prompt_has_budget(self, state: dict[str, Any], session_id: str, prompt_hash: str, kind: str) -> bool:
        if prompt_hash in (state.get("consumedPromptHashes") or []):
            return False
        return self._prompt_uses(state, session_id, prompt_hash, kind) < self._approval_max_repeat()

    def _prompt_record_use(self, state: dict[str, Any], session_id: str, prompt_hash: str, kind: str) -> None:
        counts = state.setdefault("promptUseCounts", {})
        key = self._prompt_use_key(session_id, prompt_hash, kind, self._prompt_window(session_id))
        counts[key] = self._prompt_uses(state, session_id, prompt_hash, kind) + 1
        if len(counts) > 200:
            for stale in list(counts)[: len(counts) - 200]:
                counts.pop(stale, None)

    @staticmethod
    def _verified_prompt(record: dict[str, Any], prompt_key: str, digest_key: str) -> str:
        prompt = str(record.get(prompt_key) or "")
        expected = str(record.get(digest_key) or "")
        if expected:
            actual = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(expected, actual):
                return ""
        return prompt

    def host_prompt(self, session_id: str) -> str:
        path = self._prompt_records_path()
        if not path.is_file():
            return ""
        records = json.loads(path.read_text(encoding="utf-8"))
        record = records.get(session_id, {})
        if self._prompt_age(str(record.get("recorded_at", ""))) > self._approval_max_age_seconds():
            return ""
        return self._verified_prompt(record, "prompt", "prompt_sha256")

    def host_initial_prompt(self, session_id: str) -> str:
        """Return the immutable first explicit workspace-authorization-intent prompt.

        This is not necessarily the first chat message: ordinary conversation does
        not consume the authorization position. Unlike one-shot action approvals,
        the latched workspace grant does not expire merely because the Agent has
        been running or compacting context. It remains authoritative until an
        authenticated host-session termination lifecycle explicitly removes it.
        """
        if not session_id:
            return ""
        path = self._prompt_records_path()
        if not path.is_file():
            return ""
        records = json.loads(path.read_text(encoding="utf-8"))
        record = records.get(session_id, {})
        return self._verified_prompt(record, "first_authorization_prompt", "first_authorization_prompt_sha256")

    def host_prompt_events(self, session_id: str) -> list[str]:
        """Return the bounded, integrity-checked user-prompt history for one host session."""
        if not session_id:
            return []
        path = self._prompt_records_path()
        if not path.is_file():
            return []
        records = json.loads(path.read_text(encoding="utf-8"))
        record = records.get(session_id, {})
        events = record.get("prompt_events")
        if not isinstance(events, list):
            # Migrate legacy records without treating tool payload text as host evidence.
            events = []
            first = self._verified_prompt(record, "first_prompt", "first_prompt_sha256")
            if first:
                events.append({
                    "prompt": first,
                    "prompt_sha256": str(record.get("first_prompt_sha256") or hashlib.sha256(first.encode("utf-8")).hexdigest()),
                    "recorded_at": str(record.get("first_recorded_at") or record.get("recorded_at") or ""),
                })
            latest = self._verified_prompt(record, "prompt", "prompt_sha256")
            if latest and latest != first:
                events.append({
                    "prompt": latest,
                    "prompt_sha256": str(record.get("prompt_sha256") or hashlib.sha256(latest.encode("utf-8")).hexdigest()),
                    "recorded_at": str(record.get("recorded_at") or ""),
                })
        result: list[str] = []
        for event in events[-100:]:
            if not isinstance(event, dict):
                continue
            prompt = self._verified_prompt(event, "prompt", "prompt_sha256")
            if prompt:
                result.append(prompt)
        return result

    @staticmethod
    def _workspace_prompt_name_matches(prompt: str, name: str) -> bool:
        if re.fullmatch(r"[a-z0-9_.-]+", name, re.IGNORECASE):
            return bool(re.search(rf"(?<![a-z0-9_.-]){re.escape(name)}(?![a-z0-9_.-])", prompt, re.IGNORECASE))
        return name.casefold() in prompt.casefold()

    @staticmethod
    def _workspace_action_words(action: str) -> str:
        if action == "co_manage":
            return r"(?:认领|共管|加入|claim|co-manage|join)"
        return r"(?:创建|认领|create|claim)"

    @staticmethod
    def _prompt_has_workspace_authorization_intent(prompt: str) -> bool:
        """Identify the first affirmative or negative, explicit workspace grant intent.

        Ordinary conversation, questions and hypotheticals do not consume the
        authorization slot. Once an explicit grant/denial intent is captured,
        later prompts cannot replace it or add missing target/action scope.
        """
        if not prompt or AuthorizationMixin._prompt_is_question_or_conditional(prompt):
            return False
        action = r"(?:认领|共管|加入|创建|claim|co-manage|co-own|join|create)"
        grant = r"(?:授权|允许|同意|批准|authorize|authorise|allow|approve|permit|consent)"
        denial = r"(?:不授权|未授权|未经授权|没有授权|不批准|未批准|禁止|不允许|不得|拒绝|取消|撤销|收回|撤回|not authorized|unauthorized|not allowed|do not|don't|revoke|withdraw)"
        return bool(
            re.search(grant + r".{0,64}" + action, prompt, re.IGNORECASE)
            or re.search(action + r".{0,64}" + grant, prompt, re.IGNORECASE)
            or re.search(denial + r".{0,64}" + action, prompt, re.IGNORECASE)
            or re.search(action + r".{0,64}" + denial, prompt, re.IGNORECASE)
        )

    @staticmethod
    def _prompt_is_question_or_conditional(prompt: str) -> bool:
        """Questions and hypothetical grants never constitute affirmative authorization."""
        folded = prompt.casefold()
        if re.search(
            r"(?:[?？]|(?:吗|么)(?:\s|[，。！？,.!;；]|$)|是否|能否|可否|能不能|可不可以|可以不可以|要不要|行不行|是不是)",
            folded,
        ):
            return True
        if re.search(
            r"(?:如果|假如|倘若|要是|除非|若).{0,48}(?:授权|允许|同意|批准|确认|可以|直接|能否|可否).{0,48}"
            r"(?:创建|认领|共管|加入|提交|上传|github|fork|克隆|环境|安装|构建|编译|lean|lake|elan|toolchain)",
            folded,
        ):
            return True
        if re.search(
            r"\b(?:if|unless|assuming|suppose|whether)\b.{0,80}"
            r"\b(?:authorize|authorise|allow|approve|permit|consent|can|could|may|might|would)\b.{0,80}"
            r"\b(?:create|claim|co-own|join|submit|upload|fork|install|build|compile)\b",
            folded,
        ):
            return True
        return False

    @staticmethod
    def _prompt_revokes_workspace(prompt: str, name: str, action: str = "create") -> bool:
        """Recognize an explicit later revocation for this exact workspace/action."""
        if not prompt:
            return False
        folded = prompt.casefold()
        action_words = AuthorizationMixin._workspace_action_words(action)
        negative = r"(?:不授权|未授权|未经授权|没有授权|并未授权|尚未授权|不批准|未批准|不确认|未确认|禁止|不允许|不可以|不可|不得|不要|不准|拒绝|取消|撤销|收回|撤回|停止|作废|do not|don't|not authorized|unauthorized|not allowed|never|revoke|cancel|withdraw)"
        clauses = re.split(r"[。.!?；;\\n]|但是|不过|但|however|but", folded)
        for clause in clauses:
            if AuthorizationMixin._workspace_prompt_name_matches(clause, name):
                if re.search(negative + r".{0,32}" + action_words, clause) or re.search(action_words + r".{0,32}" + negative, clause):
                    return True
        global_scope = re.search(r"(?:所有|全部|任何|all|any).{0,16}(?:工作区|workspace)", folded)
        return bool(global_scope and re.search(negative + r".{0,32}" + action_words, folded))

    @staticmethod
    def _prompt_authorizes_workspace(prompt: str, name: str, action: str = "create") -> bool:
        """Require explicit, operation-specific authorization and the exact workspace name."""
        if not prompt or not name:
            return False
        folded = prompt.casefold()
        if AuthorizationMixin._prompt_is_question_or_conditional(prompt):
            return False
        if not AuthorizationMixin._workspace_prompt_name_matches(prompt, name):
            return False
        if AuthorizationMixin._prompt_revokes_workspace(prompt, name, action):
            return False
        action_words = AuthorizationMixin._workspace_action_words(action)
        return bool(re.search(
            r"(?:授权|允许|同意|批准|可以).{0,48}" + action_words
            + r"|" + action_words + r".{0,48}(?:授权|允许|同意|批准)"
            + r"|(?:authorize|authorise|allow|approve|permit|consent).{0,48}" + action_words
            + r"|" + action_words + r".{0,48}(?:authorize|authorise|allow|approve|permit|consent)",
            folded,
        ))

    def host_prompts_authorize_workspace(self, session_id: str, name: str, action: str = "create") -> bool:
        """Only the first trusted prompt expressing explicit workspace authorization intent may grant.

        Earlier ordinary conversation does not consume the authorization slot.
        Once the first explicit grant or denial intent is captured, later prompts
        cannot create, broaden, revoke or replace that workspace authorization.
        """
        prompt = self.host_initial_prompt(session_id)
        return self._prompt_authorizes_workspace(prompt, name, action)

    def record_user_prompt(self, session_id: str, prompt: str) -> dict[str, Any]:
        if not session_id or not isinstance(prompt, str) or len(prompt) > 200000:
            raise GovernanceError("宿主提示词缺少有效会话或长度超限")
        path = self._prompt_records_path()
        with self._lock(path):
            records = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            previous = records.get(session_id, {})
            recorded_at = utcnow()
            prompt_digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
            record = {
                "prompt": prompt,
                "prompt_sha256": prompt_digest,
                "recorded_at": recorded_at,
            }

            # Preserve the first chat prompt for audit, but latch workspace
            # authority only on the first trusted prompt with explicit grant/denial intent.
            if "first_prompt" in previous:
                first_prompt = str(previous.get("first_prompt") or "")
                record["first_prompt"] = first_prompt
                record["first_prompt_sha256"] = str(
                    previous.get("first_prompt_sha256")
                    or hashlib.sha256(first_prompt.encode("utf-8")).hexdigest()
                )
                record["first_recorded_at"] = previous.get("first_recorded_at", "")
            elif session_id not in records:
                record["first_prompt"] = prompt
                record["first_prompt_sha256"] = prompt_digest
                record["first_recorded_at"] = recorded_at
            else:
                legacy_first = str(previous.get("prompt") or "")
                if legacy_first:
                    record["first_prompt"] = legacy_first
                    record["first_prompt_sha256"] = str(
                        previous.get("prompt_sha256")
                        or hashlib.sha256(legacy_first.encode("utf-8")).hexdigest()
                    )
                    record["first_recorded_at"] = previous.get("recorded_at", recorded_at)

            # Keep the most recent 100 host-captured prompts. Each event is
            # individually hashed; arbitrary tool payload prompt text is never added.
            previous_events = previous.get("prompt_events")
            if isinstance(previous_events, list):
                prompt_events = [item for item in previous_events if isinstance(item, dict)][-100:]
            else:
                prompt_events = []
                first = self._verified_prompt(previous, "first_prompt", "first_prompt_sha256")
                if first:
                    prompt_events.append({
                        "prompt": first,
                        "prompt_sha256": str(previous.get("first_prompt_sha256") or hashlib.sha256(first.encode("utf-8")).hexdigest()),
                        "recorded_at": str(previous.get("first_recorded_at") or previous.get("recorded_at") or ""),
                    })
                latest = self._verified_prompt(previous, "prompt", "prompt_sha256")
                if latest and latest != first:
                    prompt_events.append({
                        "prompt": latest,
                        "prompt_sha256": str(previous.get("prompt_sha256") or hashlib.sha256(latest.encode("utf-8")).hexdigest()),
                        "recorded_at": str(previous.get("recorded_at") or ""),
                    })
            prompt_events.append({
                "prompt": prompt,
                "prompt_sha256": prompt_digest,
                "recorded_at": recorded_at,
            })
            record["prompt_events"] = prompt_events[-100:]

            # Migrate from retained trusted events where possible. Legacy records
            # with only a non-authorizing first chat message remain eligible for the
            # first explicit authorization-intent event captured from this point.
            history_complete = previous.get("authorization_intent_history_complete", True) is not False
            if "first_authorization_prompt" in previous:
                authorization_prompt = str(previous.get("first_authorization_prompt") or "")
                record["first_authorization_prompt"] = authorization_prompt
                record["first_authorization_prompt_sha256"] = str(
                    previous.get("first_authorization_prompt_sha256")
                    or hashlib.sha256(authorization_prompt.encode("utf-8")).hexdigest()
                )
                record["first_authorization_recorded_at"] = previous.get("first_authorization_recorded_at", "")
            else:
                historical_events = previous.get("prompt_events")
                candidates: list[dict[str, Any]] = []
                if isinstance(historical_events, list):
                    candidates.extend(item for item in historical_events if isinstance(item, dict))
                    # A full rolling buffer may have dropped an earlier grant event.
                    if len(historical_events) >= 100:
                        history_complete = False
                else:
                    legacy_first = self._verified_prompt(previous, "first_prompt", "first_prompt_sha256")
                    if legacy_first:
                        candidates.append({
                            "prompt": legacy_first,
                            "prompt_sha256": str(previous.get("first_prompt_sha256") or hashlib.sha256(legacy_first.encode("utf-8")).hexdigest()),
                            "recorded_at": str(previous.get("first_recorded_at") or ""),
                        })
                    legacy_latest = self._verified_prompt(previous, "prompt", "prompt_sha256")
                    if legacy_latest and legacy_latest != legacy_first:
                        # Without a complete event list, unseen prompts may contain
                        # an earlier authorization intent; never infer a new grant.
                        history_complete = False
                        candidates.append({
                            "prompt": legacy_latest,
                            "prompt_sha256": str(previous.get("prompt_sha256") or hashlib.sha256(legacy_latest.encode("utf-8")).hexdigest()),
                            "recorded_at": str(previous.get("recorded_at") or ""),
                        })
                    elif legacy_first and str(previous.get("recorded_at") or "") != str(previous.get("first_recorded_at") or ""):
                        history_complete = False
                authorization_prompt = ""
                authorization_digest = ""
                authorization_recorded_at = ""
                # The separately retained first chat message is always an earliest
                # event and can safely establish the latch if it already contains
                # explicit intent, even when older history is incomplete.
                first_chat_prompt = self._verified_prompt(previous, "first_prompt", "first_prompt_sha256")
                if first_chat_prompt and self._prompt_has_workspace_authorization_intent(first_chat_prompt):
                    authorization_prompt = first_chat_prompt
                    authorization_digest = hashlib.sha256(first_chat_prompt.encode("utf-8")).hexdigest()
                    authorization_recorded_at = str(previous.get("first_recorded_at") or recorded_at)
                elif history_complete:
                    for candidate in candidates:
                        candidate_prompt = self._verified_prompt(candidate, "prompt", "prompt_sha256")
                        if candidate_prompt and self._prompt_has_workspace_authorization_intent(candidate_prompt):
                            authorization_prompt = candidate_prompt
                            authorization_digest = hashlib.sha256(candidate_prompt.encode("utf-8")).hexdigest()
                            authorization_recorded_at = str(candidate.get("recorded_at") or recorded_at)
                            break
                if not authorization_prompt and history_complete and self._prompt_has_workspace_authorization_intent(prompt):
                    authorization_prompt = prompt
                    authorization_digest = prompt_digest
                    authorization_recorded_at = recorded_at
                if authorization_prompt:
                    record["first_authorization_prompt"] = authorization_prompt
                    record["first_authorization_prompt_sha256"] = authorization_digest
                    record["first_authorization_recorded_at"] = authorization_recorded_at
            record["authorization_intent_history_complete"] = history_complete

            records[session_id] = record
            atomic_json(path, records)

        approved = self.approve_pending_actions(session_id, prompt)
        return {
            "recorded": True,
            "approvedActions": approved,
            "promptEventCount": len(record["prompt_events"]),
        }

    @staticmethod
    def _approval_scope(prompt: str) -> set[str]:
        folded = prompt.casefold()
        if AuthorizationMixin._prompt_is_question_or_conditional(prompt):
            return set()
        if re.search(
            r"(?:不授权|未授权|未经授权|没有授权|并未授权|尚未授权|不批准|未批准|不确认|未确认|不要|不准|禁止|不允许|不能|不可以|不可|别|拒绝|取消|无需|不需要|暂不)"
            r".{0,12}(?:提交|上传|github|fork|克隆|环境|安装|构建|编译)",
            folded,
        ) or re.search(
            r"(?:提交|上传|github|fork|克隆|环境|安装|构建|编译)"
            r".{0,8}(?:不要|不准|禁止|不允许|不能|不可以|不可|拒绝|取消)",
            folded,
        ):
            return set()

        scopes = set()
        # "访问/使用 GitHub" alone is read/reachability intent, not write approval.
        # The broad scope requires explicit unrestricted or read/write wording.
        if "github" in folded and (
            re.search(r"(?:完全|全部|任意|自由).{0,8}(?:操作|管理|读写)", folded)
            or "读写" in folded
        ):
            scopes.add("github")

        grant = r"(?:授权|允许|同意|批准|确认|可以|直接)"
        if re.search(rf"{grant}.{{0,12}}(?:提交|上传)", folded) or re.search(
            rf"(?:提交|上传).{{0,6}}(?:授权|允许|同意|批准|确认)", folded
        ):
            scopes.add("submit")
        if re.search(rf"{grant}.{{0,16}}(?:pr|pull request|issue|评论|discussion)", folded) or re.search(
            r"(?:pr|pull request|issue|评论|discussion).{0,10}(?:授权|允许|同意|批准|确认)", folded
        ):
            scopes.add("submit")
        if "fork" in folded and re.search(grant, folded):
            scopes.add("fork")
        if re.search(
            rf"{grant}.{{0,16}}(?:环境|安装|构建|编译|lean|lake|elan|toolchain)|"
            rf"(?:环境|安装|构建|编译|lean|lake|elan|toolchain).{{0,12}}(?:授权|允许|同意|批准|确认|可以)",
            folded,
        ):
            scopes.add("environment")
        return scopes

    def _fingerprint(self, agent_id: str, session_id: str, kind: str, target: dict[str, Any]) -> str:
        raw = json.dumps({"agent": agent_id, "session": session_id, "kind": kind, "target": target}, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def register_action_pending(self, agent_id: str, session_id: str, kind: str,
                                target: dict[str, Any]) -> str:
        path = self._action_approvals_path()
        fingerprint = self._fingerprint(agent_id, session_id, kind, target)
        with self._lock(path):
            state = self._load_action_approvals()
            actions = state["actions"]
            record = actions.get(fingerprint, {
                "agent_id": agent_id, "session_id": session_id, "kind": kind, "target": target,
                "created_at": utcnow(), "status": "pending",
            })
            record["last_seen"] = utcnow()
            if target.get("path") and record.get("status") != "approved":
                target_path = self._canonical(target["path"])
                record["sha256"] = hashlib.sha256(target_path.read_bytes()).hexdigest() if target_path.is_file() else ""
            actions[fingerprint] = record
            atomic_json(path, state)
        return fingerprint

    def _action_matches_scope(self, record: dict[str, Any], scopes: set[str], prompt: str, pending_count: int) -> bool:
        kind = record.get("kind")
        if kind == "github-command":
            matched = "github" in scopes or "submit" in scopes or "fork" in scopes
        elif kind == "local-command":
            matched = "environment" in scopes or "submit" in scopes
        else:
            matched = "submit" in scopes
        if not matched:
            return False
        if "github" in scopes:
            return True
        if pending_count <= 1:
            return True
        target = record.get("target", {})
        command = str(target.get("command", "")).casefold()
        terms = [str(target.get("host", "")).casefold(), Path(str(target.get("path", ""))).name.casefold()]
        terms += [word for word in ("fork", "clone", "pr", "issue", "discussion", "upload", "提交", "上传") if word in command]
        terms = [term for term in terms if term]
        return not terms or any(term in prompt.casefold() for term in terms)

    def approve_pending_actions(self, session_id: str, prompt: str) -> list[str]:
        scopes = self._approval_scope(prompt)
        if not scopes:
            return []
        path = self._action_approvals_path()
        with self._lock(path):
            state = self._load_action_approvals()
            prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
            state.setdefault("consumedPromptHashes", [])
            pending_counts: dict[str, int] = {}
            ttl = self._approval_ttl_seconds()
            for item in state["actions"].values():
                if item.get("session_id") == session_id and item.get("status") == "pending" and self._prompt_age(str(item.get("created_at", ""))) <= ttl:
                    kind = item.get("kind", "")
                    pending_counts[kind] = pending_counts.get(kind, 0) + 1
            approved = []
            for fingerprint, record in state["actions"].items():
                if record.get("session_id") != session_id or record.get("status") != "pending":
                    continue
                if self._prompt_age(str(record.get("created_at", ""))) > self._approval_max_age_seconds():
                    continue
                if not self._prompt_has_budget(state, session_id, prompt_hash, str(record.get("kind", ""))):
                    continue
                if not self._action_matches_scope(record, scopes, prompt, pending_counts.get(record.get("kind", ""), 0)):
                    continue
                record["status"] = "approved"
                record["approved_at"] = utcnow()
                record["prompt_sha256"] = prompt_hash
                approved.append(fingerprint)
            if approved:
                atomic_json(path, state)
            return approved

    def consume_prompt_action(self, agent_id: str, session_id: str, kind: str,
                              target: dict[str, Any]) -> tuple[bool, str]:
        fingerprint = self.register_action_pending(agent_id, session_id, kind, target)
        path = self._action_approvals_path()
        with self._lock(path):
            state = self._load_action_approvals()
            record = state["actions"].get(fingerprint, {})
            if record.get("status") == "consumed":
                record["status"] = "pending"
                record["created_at"] = utcnow()
                record.pop("approved_at", None)
                record.pop("consumed_at", None)
                record.pop("prompt_sha256", None)
                atomic_json(path, state)
            if record.get("status") == "pending":
                prompt = self.host_prompt(session_id)
                if prompt:
                    prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
                    consumed_hashes = state.setdefault("consumedPromptHashes", [])
                    pending_count = sum(
                        1 for item in state["actions"].values()
                        if item.get("session_id") == session_id and item.get("status") == "pending"
                        and item.get("kind") == kind and self._prompt_age(str(item.get("created_at", ""))) <= self._approval_max_age_seconds()
                    )
                    if self._prompt_has_budget(state, session_id, prompt_hash, kind) and self._action_matches_scope(record, self._approval_scope(prompt), prompt, pending_count):
                        record["status"] = "approved"
                        record["approved_at"] = utcnow()
                        record["prompt_sha256"] = prompt_hash
                        atomic_json(path, state)
            if record.get("status") != "approved":
                if record.get("prompt_sha256"):
                    return False, "该类在当前 5 分钟窗口内已达次数上限，下个窗口自动恢复，或请用户重新确认"
                return False, "该操作需要当前 Qoder 会话中的用户直接授权；请授权后重试同一操作"
            if self._prompt_age(str(record.get("approved_at", ""))) > self._approval_max_age_seconds():
                return False, "用户本次授权已过期，请重新确认"
            if target.get("path"):
                target_path = self._canonical(target["path"])
                if not target_path.is_file() or hashlib.sha256(target_path.read_bytes()).hexdigest() != record.get("sha256"):
                    record["status"] = "pending"
                    record.pop("approved_at", None)
                    prompt_hash = record.pop("prompt_sha256", None)
                    if prompt_hash:
                        consumed_hashes = state.setdefault("consumedPromptHashes", [])
                        if prompt_hash not in consumed_hashes:
                            consumed_hashes.append(prompt_hash)
                    atomic_json(path, state)
                    return False, "目标文件在用户授权后已变化，须重新确认"
            record["status"] = "consumed"
            record["consumed_at"] = utcnow()
            prompt_hash = record.get("prompt_sha256")
            if prompt_hash:
                self._prompt_record_use(state, session_id, prompt_hash, kind)
                consumed_hashes = state.setdefault("consumedPromptHashes", [])
                if len(consumed_hashes) > 100:
                    state["consumedPromptHashes"] = consumed_hashes[-100:]
            atomic_json(path, state)
            return True, "宿主用户提示词授权已核验并消费（同类预算内，超次或过期须重新确认）"

    def quota_apply(self, agent_id: str, session_id: str, note: str = "", main: bool = False) -> dict[str, Any]:
        if not (main or agent_id in self.main_ids):
            raise GovernanceError("只有主 Agent 可以代提交额度申请")
        if not session_id:
            raise GovernanceError("缺少会话标识")
        try:
            maximum = max(1, int(self.config.get("quotaApplyMaxPerConversation", 10)))
        except (TypeError, ValueError):
            maximum = 10
        path = self.state / "quota-applications.json"
        with self._lock(path):
            data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"conversations": {}}
            conversations = data.setdefault("conversations", {})
            entry = conversations.get(session_id, {"count": 0, "updated_at": ""})
            if int(entry.get("count", 0)) >= maximum:
                raise GovernanceError(f"同一会话额度申请次数已达上限 {maximum}，如需继续请由用户明确确认")
            entry["count"] = int(entry.get("count", 0)) + 1
            entry["updated_at"] = utcnow()
            conversations[session_id] = entry
            if len(conversations) > 50:
                data["conversations"] = dict(sorted(conversations.items(), key=lambda item: item[1].get("updated_at", ""))[-50:])
            atomic_json(path, data)
        self._audit("quota_apply", agent_id, session_id=session_id, note=str(note)[:200])
        return {"recorded": True, "count": entry["count"], "maximum": maximum, "sessionId": session_id}
