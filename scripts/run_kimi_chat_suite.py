#!/usr/bin/env python3
"""Run the repository suite and persist bounded, non-secret test evidence."""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
DOCS.mkdir(exist_ok=True)


def run(name: str, command: list[str], cwd: Path = ROOT) -> dict:
    started = time.monotonic()
    proc = subprocess.run(command, cwd=cwd, text=True, capture_output=True, timeout=1800)
    output = ((proc.stdout or "") + (proc.stderr or "")).replace(str(ROOT), "<WORKSPACE>")
    if len(output) > 24000:
        output = "<output truncated>\n" + output[-24000:]
    return {"name": name, "command": command, "returncode": proc.returncode,
            "seconds": round(time.monotonic() - started, 3), "output_tail": output}


def main() -> int:
    results = [
        run("python-unittest", [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"]),
        run("release-template", [sys.executable, "-B", "release_checks.py"], ROOT / "kimi-plugin" / "assets" / "template"),
    ]
    report = {
        "schema": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": "ArborRelay",
        "branch": os.environ.get("GITHUB_REF_NAME", "local"),
        "commit": os.environ.get("GITHUB_SHA", "unknown"),
        "runner_os": platform.platform(), "python": sys.version,
        "evidence_level": "adapter-and-process-level; not live-Kimi-host-verified",
        "ok": all(item["returncode"] == 0 for item in results), "results": results,
    }
    (DOCS / "KIMI_CHAT_CI_RESULTS.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# Kimi Chat compatibility CI evidence", "",
        "This file is generated from synthetic adapter/process-level tests.",
        "It is not evidence that live Kimi native tools are intercepted.", "",
        f"- Commit: `{report['commit']}`", f"- Overall: `{'PASS' if report['ok'] else 'FAIL'}`", "",
        "| Check | Exit code | Seconds |", "| --- | ---: | ---: |",
    ]
    lines += [f"| {item['name']} | {item['returncode']} | {item['seconds']} |" for item in results]
    (DOCS / "KIMI_CHAT_CI_SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "results": [{k: v for k, v in item.items() if k != "output_tail"} for item in results]}, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
