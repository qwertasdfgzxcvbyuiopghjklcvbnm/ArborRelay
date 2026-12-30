import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


class RemotePackageTests(unittest.TestCase):
    def test_zip_preserves_utf8_paths_and_file_contents(self):
        repository = Path(__file__).resolve().parents[1]
        script = repository / "scripts" / "create_remote_mcp_zip.py"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "bundle"
            target_dir = source / "kimi-plugin" / "assets" / "template" / "主工作区"
            target_dir.mkdir(parents=True)
            marker = target_dir / ".gitkeep"
            marker.write_bytes(b"")
            archive = root / "ArborRelay-Remote-MCP.zip"

            subprocess.run(
                [sys.executable, str(script), str(source), str(archive)],
                check=True,
                capture_output=True,
                text=True,
            )

            with zipfile.ZipFile(archive) as zipped:
                member = "kimi-plugin/assets/template/主工作区/.gitkeep"
                self.assertIn(member, zipped.namelist())
                self.assertEqual(zipped.read(member), b"")

    def test_zip_rejects_symlinked_package_files(self):
        repository = Path(__file__).resolve().parents[1]
        script = repository / "scripts" / "create_remote_mcp_zip.py"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "bundle"
            source.mkdir()
            outside = root / "outside.txt"
            outside.write_text("outside", encoding="utf-8")
            link = source / "outside-link.txt"
            try:
                os.symlink(outside, link)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is unavailable on this runner")
            archive = root / "ArborRelay-Remote-MCP.zip"
            result = subprocess.run(
                [sys.executable, str(script), str(source), str(archive)],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("symlink or junction", result.stderr)


if __name__ == "__main__":
    unittest.main()
