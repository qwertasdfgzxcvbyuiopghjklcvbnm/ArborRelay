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

    def test_remote_docker_copy_layout_loads_core(self):
        """Exercise the Dockerfile COPY layout without a container engine."""
        import shutil
        repository = Path(__file__).resolve().parents[1]
        dockerfile = repository / "kimi-plugin/assets/template/adapters/chatgpt/remote/Dockerfile"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for line in dockerfile.read_text(encoding="utf-8").splitlines():
                if not line.startswith("COPY "):
                    continue
                _, src, dst = line.split()
                source = repository / src
                self.assertTrue(dst.startswith("/app/"))
                target = root / dst.lstrip("/")
                target.parent.mkdir(parents=True, exist_ok=True)
                if source.is_dir():
                    shutil.copytree(source, target, dirs_exist_ok=True)
                else:
                    shutil.copy2(source, target)
            entry = root / "app/adapters/chatgpt/remote_mcp_server.py"
            result = subprocess.run(
                [sys.executable, "-B", "-c",
                 "import runpy,sys; runpy.run_path(sys.argv[1], run_name='layout_smoke')",
                 str(entry)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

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
