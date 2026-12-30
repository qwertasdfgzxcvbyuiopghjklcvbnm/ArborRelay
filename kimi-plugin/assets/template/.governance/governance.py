#!/usr/bin/env python3
from pathlib import Path
import importlib.util

ROOT = Path(__file__).resolve().parent.parent
IMPLEMENTATION = ROOT / "adapters" / "kimi" / "shared-workspace-governance" / "governance.py"
SPEC = importlib.util.spec_from_file_location("shared_workspace_governance", IMPLEMENTATION)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Cannot load workspace governance core")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

if __name__ == "__main__":
    raise SystemExit(MODULE.main())
