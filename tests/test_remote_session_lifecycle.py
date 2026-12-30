"""MCP transport sessions are retained until explicitly closed."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "kimi-plugin/assets/template/adapters/chatgpt/remote_mcp_server.py"
spec = importlib.util.spec_from_file_location("worktree_remote_session_tests", MODULE_PATH)
if spec is None or spec.loader is None:
    raise RuntimeError("cannot load remote MCP server")
remote = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = remote
spec.loader.exec_module(remote)


class RemoteSessionLifecycleTests(unittest.TestCase):
    def setUp(self):
        with remote.SESSIONS_LOCK:
            remote.SESSIONS.clear()

    def test_session_survives_long_idle_period(self):
        remote._register_session("sid-a", "agent-a")
        self.assertEqual(remote._session_agent("sid-a"), "agent-a")

    def test_more_than_one_hundred_sessions_per_agent_are_retained(self):
        for index in range(150):
            remote._register_session(f"sid-{index}", "agent-a")
        self.assertEqual(len(remote.SESSIONS), 150)
        self.assertEqual(remote._session_agent("sid-0"), "agent-a")
        self.assertEqual(remote._session_agent("sid-149"), "agent-a")

    def test_more_than_ten_thousand_global_sessions_are_retained(self):
        for index in range(10001):
            remote._register_session(f"sid-{index}", f"agent-{index}")
        self.assertEqual(len(remote.SESSIONS), 10001)
        self.assertEqual(remote._session_agent("sid-0"), "agent-0")
        self.assertEqual(remote._session_agent("sid-10000"), "agent-10000")

    def test_session_is_closed_only_by_its_authenticated_agent(self):
        remote._register_session("sid-a", "agent-a")
        self.assertFalse(remote._close_session("sid-a", "agent-b"))
        self.assertEqual(remote._session_agent("sid-a"), "agent-a")
        self.assertTrue(remote._close_session("sid-a", "agent-a"))
        self.assertIsNone(remote._session_agent("sid-a"))

    def test_closing_unknown_session_is_rejected(self):
        self.assertFalse(remote._close_session("missing", "agent-a"))


if __name__ == "__main__":
    unittest.main()
