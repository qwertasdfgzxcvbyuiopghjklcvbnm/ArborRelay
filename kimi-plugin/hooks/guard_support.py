#!/usr/bin/env python3
"""工作树 Kimi 插件钩子的公共支持：多项目根发现与治理根选择。

设计要点：
- 钩子只对“受治理目录”内的操作强制校验；不在任何受治理目录内时一律放行。
- 受治理根只能来自显式绝对路径 WORKSPACE_ROOT，或用户登记的项目文件夹
  （主目录 ~/.arborrelay/projects.json 的 JSON 数组，或环境变量 ARBORRELAY_PROJECTS，
  以 os.pathsep 分隔）；登记目录必须已含 .governance/config.json。
- cwd 只用于判断本次调用属于哪个已登记根，绝不能单独创建信任根；
  Agent 可写目录中自行创建的嵌套 .governance/config.json 不会被信任。
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def plugin_root(hooks_dir: Path | None = None) -> Path:
    return (hooks_dir or Path(__file__).resolve().parent).parent


def implementation_path(hooks_dir: Path | None = None) -> Path:
    """治理核心取自随插件打包的生态模板，保持与模板内版本字节一致。"""
    return plugin_root(hooks_dir) / "assets" / "template" / "adapters" / "kimi" / "shared-workspace-governance" / "governance.py"


def load_implementation(hooks_dir: Path | None = None):
    """加载插件自带的治理核心 governance.py，返回模块对象。"""
    import importlib.util

    implementation = implementation_path(hooks_dir)
    spec = importlib.util.spec_from_file_location("worktree_governance", implementation)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载治理实现 governance.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def designated_roots() -> list[Path]:
    """读取插件级指定项目文件夹清单，返回其中已初始化治理的目录。"""
    candidates: list[str] = []
    raw = os.environ.get("ARBORRELAY_PROJECTS", "")
    candidates.extend(item for item in raw.split(os.pathsep) if item.strip())
    config = Path.home() / ".arborrelay" / "projects.json"
    if config.is_file():
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
            items = data.get("projects", []) if isinstance(data, dict) else data
            if isinstance(items, list):
                candidates.extend(str(item) for item in items if isinstance(item, str))
        except Exception:
            pass
    roots: list[Path] = []
    seen: set[Path] = set()
    for item in candidates:
        try:
            path = Path(item).expanduser().resolve()
        except Exception:
            continue
        if path in seen or not (path / ".governance" / "config.json").is_file():
            continue
        seen.add(path)
        roots.append(path)
    return roots


def governed_roots(start: Path):
    """返回 (治理模块, 受治理根列表)。cwd 发现失败不抛错，只保留指定目录。"""
    module = load_implementation()
    roots: list[Path] = []
    try:
        roots.append(module.discover_root(start))
    except Exception:
        pass
    for root in designated_roots():
        if root not in roots:
            roots.append(root)
    return module, roots


def select_roots(module, roots: list[Path], payload: dict) -> list[Path]:
    """选出真正管辖本次工具调用的根：cwd 或任一工具路径落在该根内。"""
    data = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    anchors: list[Path] = []
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        try:
            anchors.append(Path(cwd).resolve())
        except Exception:
            pass
    try:
        raw_paths = module._path_values(data)
    except Exception:
        raw_paths = []
    for raw in raw_paths:
        try:
            anchors.append(Path(raw).resolve())
        except Exception:
            continue
    selected: list[Path] = []
    for root in roots:
        try:
            if any(anchor == root or module.inside(root, anchor) for anchor in anchors):
                selected.append(root)
        except Exception:
            continue
    return selected
