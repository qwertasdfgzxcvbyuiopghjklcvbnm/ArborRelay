"""Kimi Chat remote-MCP contract tests with synthetic Agent credentials.

These are adapter/process-level tests, not proof that Kimi routes native tools
through ArborRelay. No real credential or user project data is used.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "kimi-plugin" / "assets" / "template"
REMOTE_PATH = TEMPLATE / "adapters" / "chatgpt" / "remote_mcp_server.py"
SPEC = importlib.util.spec_from_file_location("worktree_kimi_chat_contract", REMOTE_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("cannot load remote MCP adapter")
remote = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = remote
SPEC.loader.exec_module(remote)


class KimiChatCompatibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".governance" / "accounts").mkdir(parents=True)
        (self.root / ".governance" / "state").mkdir(parents=True)
        (self.root / "主工作区" / "Alpha").mkdir(parents=True)
        (self.root / "主工作区" / "Beta").mkdir(parents=True)
        (self.root / ".governance" / "config.json").write_text(json.dumps({
            "mainAgentIds": ["main"],
            "workspaceFolder": "主工作区",
            "credentialDirectories": ["accounts", ".governance/accounts"],
        }), encoding="utf-8")
        (self.root / ".governance" / "accounts" / "accounts.json").write_text(
            '{"accounts":[]}', encoding="utf-8"
        )
        (self.root / ".governance" / "accounts" / "credential-policy.json").write_text(
            "{}", encoding="utf-8"
        )
        self.registry = {
            "agents": {
                "main": {"function_id": "main", "platform": "kimi-chat", "worktree_id": None},
                "helper": {"function_id": "helper", "platform": "kimi-chat", "worktree_id": None},
                "newcomer": {"function_id": "newcomer", "platform": "kimi-chat", "worktree_id": None},
            },
            "nodes": {
                "Alpha": {"members": {"main": "worktree"}, "created_at": "synthetic"},
                "Beta": {"members": {"helper": "worktree"}, "created_at": "synthetic"},
            },
        }
        self._save_registry()
        (self.root / "主工作区" / "Alpha" / "shared.md").write_text("shared", encoding="utf-8")
        self.tokens = {"main": "synthetic-main", "helper": "synthetic-helper", "newcomer": "synthetic-newcomer"}
        token_map = {hashlib.sha256(value.encode()).hexdigest(): key for key, value in self.tokens.items()}
        self.env = patch.dict(os.environ, {
            "ARBORRELAY_ROOT": str(self.root),
            "ARBORRELAY_AGENT_TOKEN_HASHES": json.dumps(token_map),
            "WORKSPACE_HOST_SESSION_ID": "",
        }, clear=False)
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.temp.cleanup()

    def _save_registry(self) -> None:
        (self.root / ".governance" / "state" / "registry.json").write_text(
            json.dumps(self.registry), encoding="utf-8"
        )

    def _rpc(self, agent: str, method: str, params: dict | None = None) -> dict:
        result = remote._rpc({
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
        }, agent, "synthetic-transport-" + agent)
        self.assertIsNotNone(result)
        return result

    def _call(self, agent: str, name: str, args: dict | None = None) -> tuple[bool, dict | str]:
        response = self._rpc(agent, "tools/call", {"name": name, "arguments": args or {}})
        payload = response["result"]
        text = payload["content"][0]["text"]
        if payload.get("isError"):
            return True, text
        return False, json.loads(text)

    def test_authenticated_token_identity_and_schema(self) -> None:
        token_map = remote._token_map()
        for agent, token in self.tokens.items():
            self.assertEqual(remote._agent_for_token("Bearer " + token, token_map), agent)
        self.assertIsNone(remote._agent_for_token("Bearer invalid", token_map))
        tools = self._rpc("main", "tools/list")["result"]["tools"]
        names = {tool["name"] for tool in tools}
        self.assertTrue({"workspace_status", "workspace_list", "workspace_read_file", "workspace_write_file"} <= names)
        for tool in tools:
            self.assertNotIn("agent_id", tool["inputSchema"]["properties"])
            self.assertFalse(tool["inputSchema"]["additionalProperties"])

    def test_full_workspace_status_is_main_agent_only(self) -> None:
        error, message = self._call("helper", "workspace_status")
        self.assertTrue(error)
        self.assertIn("main Agent administrator", str(message))
        error, status = self._call("main", "workspace_status")
        self.assertFalse(error, status)
        self.assertEqual(status["registry"], self.registry)

    def test_main_and_subordinate_preassigned_read_write_boundaries(self) -> None:
        error, _ = self._call("main", "workspace_write_file", {
            "path": "主工作区/Alpha/main.md", "content": "main write",
        })
        self.assertFalse(error)
        error, _ = self._call("helper", "workspace_write_file", {
            "path": "主工作区/Beta/helper.md", "content": "helper write",
        })
        self.assertFalse(error)
        error, read = self._call("helper", "workspace_read_file", {"path": "主工作区/Alpha/main.md"})
        self.assertFalse(error)
        self.assertEqual(read["content"], "main write")
        error, _ = self._call("helper", "workspace_write_file", {
            "path": "主工作区/Alpha/forbidden.md", "content": "sibling write",
        })
        self.assertTrue(error)

    def test_credentials_and_identity_spoofing_are_denied_even_for_main(self) -> None:
        for agent in ("main", "helper"):
            error, _ = self._call(agent, "workspace_read_file", {
                "path": ".governance/accounts/accounts.json",
            })
            self.assertTrue(error)
            error, _ = self._call(agent, "workspace_read_file", {
                "path": ".governance/state/registry.json",
            })
            self.assertTrue(error)
        error, message = self._call("helper", "workspace_write_file", {
            "agent_id": "main", "path": "主工作区/Beta/spoof.md", "content": "spoof",
        })
        self.assertTrue(error)
        self.assertIn("identity", str(message).lower())

    def test_remote_first_prompt_claim_fails_closed_without_host_bridge(self) -> None:
        error, message = self._call("helper", "workspace_claim", {
            "name": "UnbridgedCreation", "platform": "kimi-chat",
        })
        self.assertTrue(error)
        self.assertIn("WORKSPACE_HOST_SESSION_ID", str(message))

    def test_main_creates_unassigned_child_then_assigns_independent_agent(self) -> None:
        error, created = self._call("main", "workspace_create", {"parent": "Alpha", "name": "Child"})
        self.assertFalse(error, created)
        child_id = "Alpha/Child"
        registry = json.loads((self.root / ".governance" / "state" / "registry.json").read_text(encoding="utf-8"))
        self.assertIn(child_id, registry["nodes"])
        self.assertEqual(registry["nodes"][child_id].get("members", {}), {})
        self.assertNotIn("main", registry["nodes"][child_id].get("members", {}))
        error, assigned = self._call("main", "workspace_assign", {
            "member": "newcomer", "node": child_id, "role": "worktree",
        })
        self.assertFalse(error, assigned)
        child_path = Path("主工作区/Alpha/Child")
        self.assertTrue((self.root / child_path).is_dir())
        error, result = self._call("newcomer", "workspace_write_file", {
            "path": (child_path / "newcomer.md").as_posix(), "content": "assigned write",
        })
        self.assertFalse(error, result)
        error, _ = self._call("main", "workspace_assign", {
            "member": "newcomer", "node": "Beta", "role": "worktree",
        })
        self.assertTrue(error, "moving the final responsible Agent must not leave Child unassigned")

    def test_manifest_claims_and_kimi_documentation_match_shipped_files(self) -> None:
        manifest = json.loads((TEMPLATE / "release-manifest.json").read_text(encoding="utf-8"))
        kimi = manifest["platforms"]["kimi-chat"]
        self.assertFalse(kimi["hostVerified"])
        self.assertFalse(kimi["firstPromptBridge"])
        for relative in (kimi["entry"], "adapters/kimi-chat/README.md"):
            self.assertTrue((TEMPLATE / relative).is_file(), relative)
        text = (TEMPLATE / "adapters/kimi-chat/README.md").read_text(encoding="utf-8")
        self.assertIn("does not intercept", text)
        self.assertIn("standard remote MCP does not receive", text)
        dsh = manifest["platforms"]["deepseek-harness"]
        if dsh.get("adapterVerified"):
            for relative in (
                "adapters/deepseek-harness/deepseek_harness_bridge.py",
                "adapters/deepseek-harness/selftest.mjs",
                "adapters/deepseek-harness/README.md",
            ):
                self.assertTrue((TEMPLATE / relative).is_file(), "adapterVerified but missing " + relative)
            self.assertTrue((ROOT / "tests" / "test_deepseek_harness_adapter.py").is_file())


if __name__ == "__main__":
    unittest.main()
