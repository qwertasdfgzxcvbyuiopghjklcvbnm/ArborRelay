"""Regression tests for remote MCP deployment trust boundaries."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REMOTE = ROOT / "kimi-plugin" / "assets" / "template" / "adapters" / "chatgpt" / "remote_mcp_server.py"
sys.path.insert(0, str(REMOTE.parent))
import remote_mcp_server as remote  # noqa: E402


class PublicBaseUrlTests(unittest.TestCase):
    def setUp(self):
        self.handler = object.__new__(remote.Handler)

    def test_missing_public_url_fails_closed_instead_of_trusting_host_header(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "ARBORRELAY_PUBLIC_URL"):
                self.handler._public_base()

    def test_non_https_public_url_is_rejected(self):
        with patch.dict(os.environ, {"ARBORRELAY_PUBLIC_URL": "http://arborrelay.example"}):
            with self.assertRaisesRegex(RuntimeError, "HTTPS"):
                self.handler._public_base()

    def test_url_with_userinfo_or_path_is_rejected(self):
        for value in (
            "https://user:pass@arborrelay.example",
            "https://arborrelay.example/mcp",
            "https://arborrelay.example?issuer=attacker",
            "https://arborrelay.example#fragment",
        ):
            with self.subTest(value=value), patch.dict(os.environ, {"ARBORRELAY_PUBLIC_URL": value}):
                with self.assertRaisesRegex(RuntimeError, "origin"):
                    self.handler._public_base()

    def test_valid_https_origin_is_used(self):
        with patch.dict(os.environ, {"ARBORRELAY_PUBLIC_URL": "https://arborrelay.example:8443/"}):
            self.assertEqual(self.handler._public_base(), "https://arborrelay.example:8443")


if __name__ == "__main__":
    unittest.main()
