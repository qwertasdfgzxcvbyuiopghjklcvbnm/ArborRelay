from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_ROOT = ROOT / "kimi-plugin/assets/template"
BRIDGE_PATH = TEMPLATE_ROOT / "adapters/deepseek-harness/deepseek_harness_bridge.py"
SELFTEST_PATH = TEMPLATE_ROOT / "adapters/deepseek-harness/selftest.mjs"
CORE_DIR = TEMPLATE_ROOT / "adapters/kimi/shared-workspace-governance"
CORE_PATH = CORE_DIR / "governance.py"
CORE_RELATIVE = Path("adapters/kimi/shared-workspace-governance")


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


CORE = _load_module("worktree_dsh_test_core", CORE_PATH)
BRIDGE = _load_module("worktree_dsh_test_bridge", BRIDGE_PATH)


class DeepSeekHarnessAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        shutil.copytree(CORE_DIR, self.root / CORE_RELATIVE)
        (self.root / ".governance/accounts").mkdir(parents=True)
        (self.root / ".governance/state").mkdir(parents=True)
        (self.root / "主工作区/DSH工作区").mkdir(parents=True)
        (self.root / "主工作区/其他工作区").mkdir(parents=True)
        (self.root / ".governance/config.json").write_text(
            json.dumps(
                {
                    "mainAgentIds": ["main"],
                    "workspaceFolder": "主工作区",
                    "credentialDirectories": ["accounts", ".governance/accounts"],
                }
            ),
            encoding="utf-8",
        )
        (self.root / ".governance/accounts/accounts.json").write_text('{"accounts":[]}', encoding="utf-8")
        (self.root / ".governance/accounts/credential-policy.json").write_text("{}", encoding="utf-8")
        (self.root / ".governance/state/registry.json").write_text(
            json.dumps(
                {
                    "agents": {
                        "main": {"function_id": "main", "platform": "deepseek-harness", "worktree_id": None},
                        "helper": {"function_id": "helper", "platform": "deepseek-harness", "worktree_id": None},
                    },
                    "nodes": {
                        "DSH工作区": {"members": {"main": "worktree"}, "created_at": "test"},
                        "其他工作区": {"members": {"helper": "worktree"}, "created_at": "test"},
                    },
                }
            ),
            encoding="utf-8",
        )
        (self.root / ".governance/state/identity-bindings.json").write_text(
            json.dumps(
                {
                    "session-main": {"agent_id": "main", "created_at": "test"},
                    "session-helper": {"agent_id": "helper", "created_at": "test"},
                }
            ),
            encoding="utf-8",
        )
        (self.root / "README.md").write_text("ArborRelay", encoding="utf-8")
        self.gov = CORE.Governance(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    # ------------------------------------------------------------------ helpers
    def _payload(self, session: str, tool: str, tool_input: dict, **extra) -> dict:
        default_cwd = self.root / "主工作区" / ("DSH工作区" if session == "session-main" else "其他工作区")
        host_cwd = extra.pop("host_cwd", default_cwd)
        payload = {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "workspace_root": str(self.root),
            "host_cwd": str(host_cwd),
            "cwd": str(host_cwd),
            "tool_name": tool,
            "tool_input": tool_input,
            "config": {"unboundSessionPolicy": "deny"},
        }
        payload.update(extra)
        return payload

    def _run_bridge(self, payload: dict | str) -> dict:
        env = os.environ.copy()
        for key in ("WORKSPACE_ROOT", "WORKSPACE_AGENT_ID", "WORKSPACE_MAIN_AGENT", "WORKSPACE_HOST_SESSION_ID"):
            env.pop(key, None)
        text = payload if isinstance(payload, str) else json.dumps(payload)
        proc = subprocess.run(
            [sys.executable, "-B", str(BRIDGE_PATH)],
            input=text,
            text=True,
            capture_output=True,
            env=env,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout.strip()) if proc.stdout.strip() else {}

    def _decision(self, payload: dict | str) -> str:
        return str(self._run_bridge(payload).get("decision") or "")

    # --------------------------------------------------------------- main Agent
    def test_main_session_allows_workspace_writes_and_denies_secrets(self) -> None:
        self.assertEqual(
            self._decision(self._payload("session-main", "write", {"file_path": str(self.root / "主工作区/DSH工作区/main.txt")})),
            "allow",
        )
        main_read = self._run_bridge(self._payload("session-main", "read", {"file_path": str(self.root / "README.md")}))
        self.assertEqual(main_read.get("decision"), "allow")
        self.assertEqual(main_read.get("agent_id"), "main")
        self.assertTrue(main_read.get("session_bound"))
        self.assertEqual(
            self._decision(self._payload("session-main", "read", {"file_path": str(self.root / ".governance/accounts/accounts.json")})),
            "deny",
        )
        self.assertEqual(
            self._decision(self._payload("session-main", "read", {"file_path": str(self.root / ".governance/state/registry.json")})),
            "deny",
        )

    def test_shell_remains_disabled_even_with_a_trusted_host_working_directory(self) -> None:
        safe_listing = self._run_bridge(self._payload("session-main", "pwsh", {"command": "Get-ChildItem"}))
        self.assertEqual(safe_listing.get("decision"), "deny")
        self.assertIn("Shell remains disabled", safe_listing.get("reason", ""))

    def test_apply_patch_accepts_relative_targets_only_inside_the_bound_workspace(self) -> None:
        allowed = self._run_bridge(
            self._payload("session-main", "apply_patch", {"input": "\n".join(["*** Begin Patch", "*** Update File: relative.txt", "*** End Patch"])})
        )
        self.assertEqual(allowed.get("decision"), "allow", allowed.get("reason"))
        denied = self._run_bridge(
            self._payload("session-helper", "apply_patch", {"input": "\n".join(["*** Begin Patch", "*** Update File: ../DSH工作区/sibling.txt", "*** End Patch"])})
        )
        self.assertEqual(denied.get("decision"), "deny")

    def test_host_cwd_must_be_absolute_inside_root_and_free_of_reparse_points(self) -> None:
        relative = self._payload("session-helper", "write", {"file_path": "relative.txt"}, host_cwd="主工作区/其他工作区")
        self.assertEqual(self._decision(relative), "deny")

        missing = self._payload("session-helper", "write", {"file_path": "relative.txt"})
        missing.pop("host_cwd")
        self.assertEqual(self._decision(missing), "deny")

        outside = self.root.parent / "outside-worktree"
        outside.mkdir(exist_ok=True)
        escaped = self._payload("session-helper", "write", {"file_path": "relative.txt"}, host_cwd=outside)
        self.assertEqual(self._decision(escaped), "deny")

        alias = self.root / "cwd-alias"
        try:
            alias.symlink_to(self.root / "主工作区" / "其他工作区", target_is_directory=True)
        except OSError:
            self.skipTest("directory symlink creation is unavailable on this runner")
        linked = self._payload("session-helper", "write", {"file_path": "relative.txt"}, host_cwd=alias)
        self.assertEqual(self._decision(linked), "deny")

    def test_windows_drive_relative_and_root_relative_paths_are_denied(self) -> None:
        self.assertEqual(
            self._decision(self._payload("session-helper", "write", {"file_path": "C:relative.txt"})),
            "deny",
        )
        self.assertEqual(
            self._decision(self._payload("session-helper", "write", {"file_path": r"\rooted-relative.txt"})),
            "deny",
        )
        patch = self._run_bridge(
            self._payload("session-helper", "apply_patch", {"input": "\n".join(["*** Begin Patch", "*** Update File: C:relative-patch.txt", "*** End Patch"])})
        )
        self.assertEqual(patch.get("decision"), "deny")

    # ------------------------------------------------------------ ordinary Agent
    def test_ordinary_session_cannot_write_sibling_but_keeps_shared_read(self) -> None:
        self.assertEqual(
            self._decision(self._payload("session-helper", "write", {"file_path": str(self.root / "主工作区/其他工作区/own.txt")})),
            "allow",
        )
        self.assertEqual(
            self._decision(self._payload("session-helper", "write", {"file_path": "relative-own.txt"})),
            "allow",
        )
        self.assertEqual(
            self._decision(self._payload("session-helper", "write", {"file_path": "../DSH工作区/relative-sibling.txt"})),
            "deny",
        )
        self.assertEqual(
            self._decision(self._payload("session-helper", "write", {"file_path": "../../../outside-worktree.txt"})),
            "deny",
        )
        sibling = self._run_bridge(
            self._payload("session-helper", "write", {"file_path": str(self.root / "主工作区/DSH工作区/sibling.txt")})
        )
        self.assertEqual(sibling.get("decision"), "deny")
        self.assertEqual(sibling.get("agent_id"), "helper")
        self.assertEqual(
            self._decision(self._payload("session-helper", "read", {"file_path": str(self.root / "README.md")})),
            "allow",
        )
        self.assertEqual(
            self._decision(self._payload("session-helper", "edit", {"file_path": str(self.root / "README.md"), "old_string": "a", "new_string": "b"})),
            "deny",
        )

    def test_payload_identity_spoofing_is_ignored(self) -> None:
        spoofed = self._payload(
            "session-helper",
            "write",
            {"file_path": str(self.root / "主工作区/DSH工作区/spoof.txt")},
            agent_id="main",
            agent_name="main",
            main_agent=True,
        )
        result = self._run_bridge(spoofed)
        self.assertEqual(result.get("decision"), "deny")
        self.assertEqual(result.get("agent_id"), "helper")

    def test_unknown_tool_is_denied_for_ordinary_agent_but_read_tools_allowed(self) -> None:
        self.assertEqual(
            self._decision(self._payload("session-helper", "steward_run", {"action": "exec", "command": "Get-ChildItem"})),
            "deny",
        )
        self.assertEqual(self._decision(self._payload("session-helper", "glob", {"pattern": "*.md", "path": "."})), "allow")
        self.assertEqual(self._decision(self._payload("session-helper", "grep", {"pattern": "needle", "path": "."})), "allow")
        self.assertEqual(self._decision(self._payload("session-helper", "grep", {"pattern": "needle"})), "deny")
        self.assertEqual(self._decision(self._payload("session-helper", "glob", {"pattern": "*.md"})), "deny")
        self.assertEqual(self._decision(self._payload("session-helper", "read", {})), "deny")
        self.assertEqual(
            self._decision(self._payload("session-helper", "write", {"file_path": "../../../outside-worktree.txt"})),
            "deny",
        )
        self.assertEqual(
            self._decision(self._payload("session-helper", "read", {"file_path": "../../../outside-worktree.txt"})),
            "deny",
        )
        self.assertEqual(self._decision(self._payload("session-helper", "glob", {"pattern": ".env", "path": str(self.root / "主工作区/其他工作区")})), "deny")
        self.assertEqual(self._decision(self._payload("session-helper", "todo_write", {"todos": []})), "allow")
        self.assertEqual(self._decision(self._payload("session-helper", "working_directory", {})), "deny")
        self.assertEqual(self._decision(self._payload("session-helper", "working_directory", {"cd": str(self.root)})), "deny")

    # ------------------------------------------------------------ unbound session
    def test_unbound_session_denied_by_default_and_pass_through_requires_opt_in(self) -> None:
        denied = self._run_bridge(self._payload("session-unbound", "write", {"file_path": str(self.root / "主工作区/DSH工作区/u.txt")}))
        self.assertEqual(denied.get("decision"), "deny")
        passed = self._run_bridge(
            self._payload(
                "session-unbound",
                "write",
                {"file_path": str(self.root / "主工作区/DSH工作区/u.txt")},
                config={"unboundSessionPolicy": "pass-through"},
            )
        )
        self.assertEqual(passed.get("decision"), "allow")
        self.assertFalse(passed.get("session_bound"))

        remote_pass_through = self._payload(
            "session-unbound",
            "write",
            {"file_path": "outside-profile.txt"},
            config={"unboundSessionPolicy": "pass-through"},
        )
        remote_pass_through["non_local_environment"] = True
        remote_pass_through.pop("host_cwd")
        self.assertEqual(self._decision(remote_pass_through), "allow")

        bound_remote = self._payload("session-main", "read", {"file_path": "README.md"})
        bound_remote["non_local_environment"] = True
        bound_remote.pop("host_cwd")
        self.assertEqual(self._decision(bound_remote), "deny")

    # --------------------------------------------------------------- fail closed
    def test_malformed_and_missing_root_fail_closed(self) -> None:
        self.assertEqual(self._decision("{not json"), "deny")
        self.assertEqual(self._decision("[1, 2, 3]"), "deny")
        payload = self._payload("session-main", "read", {"file_path": str(self.root / "README.md")})
        payload["workspace_root"] = str(self.root / "does-not-exist")
        self.assertEqual(self._decision(payload), "deny")
        payload.pop("workspace_root")
        self.assertEqual(self._decision(payload), "deny")
        payload = self._payload("session-main", "read", {"file_path": str(self.root / "README.md")})
        payload["session_id"] = "unknown"
        self.assertEqual(self._decision(payload), "deny")

    # ------------------------------------------------------------------ events
    def test_unverified_and_unknown_host_events_are_rejected_and_stop_is_noop(self) -> None:
        for event in ("UserPromptSubmit", "PreInvocation", "plugin-generated-user-message", ""):
            payload = {
                "hook_event_name": event,
                "session_id": "session-helper",
                "cwd": str(self.root),
                "prompt": "请认领 DSH工作区 作为我的工作区",
            }
            rejected = self._run_bridge(payload)
            self.assertEqual(rejected.get("decision"), "deny", event)
        self.assertEqual(self.gov.host_initial_prompt("session-helper"), "")
        stop = self._run_bridge({"hook_event_name": "Stop", "session_id": "session-main", "workspace_root": str(self.root)})
        self.assertEqual(stop.get("decision"), "allow")

    # ------------------------------------------------------- node wiring selftest
    def test_node_adapter_selftest_when_node_is_available(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not available")
        env = os.environ.copy()
        env["ARBORRELAY_DSH_TEST_ROOT"] = str(self.root)
        proc = subprocess.run(
            [node, str(SELFTEST_PATH), str(self.root)],
            text=True,
            capture_output=True,
            env=env,
            timeout=180,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + "\n" + proc.stdout)
        result = json.loads(proc.stdout)
        self.assertTrue(result.get("ok"), json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
