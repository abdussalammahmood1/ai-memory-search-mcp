"""Installers and asset managers for Antigravity, Qoder, and DeepSeek Harness."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

from . import __version__

PLUGIN_NAME = "ai-memory-search"
DSH_ENTRY_ID = "mcp-ai-memory-search"
ASSET_FOLDER_MAP = {
    "agent": "agents",
    "skill": "skills",
    "tool": "tools",
}


def get_repo_root() -> Path:
    """Return the repository root containing src/, agents/, skills/, and tools/."""
    return Path(__file__).resolve().parent.parent.parent


def get_server_script_path() -> Path:
    """Return absolute path to server.py inside this repository/package."""
    return Path(__file__).resolve().parent / "server.py"


def get_python_executable() -> str:
    """Return the active Python executable path."""
    return sys.executable or "/usr/bin/python3"


def _default_skill_markdown() -> str:
    return """---
name: ai-memory-search
description: Search memories, past conversations, artifacts, agents, skills, and tools across DeepSeek, Qoder, Antigravity, and custom AI tools, or register new AI file locations.
---

# AI Memory Search

Use the `ai-memory-search` MCP tools whenever the user asks about prior work, preferences, decisions, or conversations from DeepSeek, Qoder, Antigravity, or other local AI tools.

## Core Workflow

1. **Search across tools**: Call `search_memory` with concise keywords (optionally filtered by `tools`, `source_types`, `workspace`, or `since`).
2. **Browse recent activity**: Call `list_recent_sessions` when the user asks what they worked on recently without a specific keyword.
3. **Read full context**: Call `get_memory_item` with the returned `doc_id` (and paginate with `offset` if `next_offset` is present).
4. **Add new AI tools or folders**: Call `add_ai_source` with `tool`, `paths`, and `source_type` (`memory`, `session`, `artifact`, `agent`, `skill`, `tool`, or `mixed`).
"""


def _antigravity_rules_markdown() -> str:
    return """# AI Memory Search

The `ai-memory-search` MCP server is available in this environment.
- Use `search_memory`, `list_recent_sessions`, and `get_memory_item` to look up past conversations, notes, and memories across DeepSeek, Qoder, Antigravity, and any custom sources.
- Use `add_ai_source` when asked to register additional AI tools or separate agent, skill, and tool folders by their file locations.
"""


def _sync_asset_folders(repo_root: Path, plugin_dir: Path) -> dict[str, list[str]]:
    """Copy non-empty agents/, skills/, and tools/ folders from repo_root into plugin_dir."""
    synced: dict[str, list[str]] = {}
    for folder in ("agents", "skills", "tools"):
        src = repo_root / folder
        if not src.is_dir():
            continue
        entries = sorted(p for p in src.iterdir() if p.name != "__pycache__")
        if not entries:
            continue
        dst = plugin_dir / folder
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(
            src,
            dst,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
        )
        synced[folder] = [p.relative_to(dst).as_posix() for p in sorted(dst.rglob("*")) if p.is_file()]
    return synced


def list_repo_assets(repo_root: Path | None = None) -> dict[str, list[str]]:
    """List agent, skill, and tool files stored in the repository's separate folders."""
    root = repo_root or get_repo_root()
    out: dict[str, list[str]] = {}
    for folder in ("agents", "skills", "tools"):
        base = root / folder
        if not base.is_dir():
            out[folder] = []
            continue
        out[folder] = [
            p.relative_to(base).as_posix()
            for p in sorted(base.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts
        ]
    return out


def add_repo_asset(
    *,
    kind: str,
    source_path: Path,
    name: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, str]:
    """Copy an agent, skill, or tool file/folder into the repo's agents/, skills/, or tools/ folder."""
    if kind not in ASSET_FOLDER_MAP:
        raise ValueError(f"Unsupported asset kind {kind!r}. Choose from: agent, skill, tool.")
    src = source_path.expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"Asset path does not exist: {src}")

    root = repo_root or get_repo_root()
    target_dir = root / ASSET_FOLDER_MAP[kind]
    target_dir.mkdir(parents=True, exist_ok=True)

    if kind == "skill":
        skill_name = (name or (src.name if src.is_dir() else src.stem)).strip()
        dst = target_dir / skill_name
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            if not (dst / "SKILL.md").exists():
                raise ValueError(f"Skill directory {src} must contain SKILL.md.")
        else:
            dst.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst / "SKILL.md")
            dst = dst / "SKILL.md"
    else:
        target_name = (name or src.name).strip()
        dst = target_dir / target_name
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(src, dst)

    return {
        "kind": kind,
        "folder": ASSET_FOLDER_MAP[kind],
        "installed_to": str(dst),
    }


def install_antigravity(
    *,
    gemini_config_dir: Path | None = None,
    server_script: Path | None = None,
    python_bin: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Install the ai-memory-search plugin into ~/.gemini/config/plugins/ai-memory-search."""
    base_dir = gemini_config_dir or (Path.home() / ".gemini" / "config")
    plugin_dir = base_dir / "plugins" / PLUGIN_NAME
    script = str(server_script or get_server_script_path())
    py = python_bin or get_python_executable()
    root = repo_root or get_repo_root()

    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "rules").mkdir(parents=True, exist_ok=True)

    synced_assets = _sync_asset_folders(root, plugin_dir)
    if not (plugin_dir / "skills" / PLUGIN_NAME / "SKILL.md").exists():
        (plugin_dir / "skills" / PLUGIN_NAME).mkdir(parents=True, exist_ok=True)
        (plugin_dir / "skills" / PLUGIN_NAME / "SKILL.md").write_text(
            _default_skill_markdown(), encoding="utf-8"
        )

    plugin_manifest = {
        "name": PLUGIN_NAME,
        "displayName": "AI Memory Search",
        "version": __version__,
        "description": "Search memories, sessions, and artifacts across DeepSeek, Qoder, Antigravity, and custom AI tools.",
        "suggestedPrompts": [
            "Search all my AI memories and sessions for recent work",
            "Show my recent sessions across DeepSeek, Qoder, and Antigravity",
            "Add a new AI tool memory or session folder to memory search",
        ],
    }
    mcp_config = {
        "mcpServers": {
            PLUGIN_NAME: {
                "command": py,
                "args": [script],
            }
        }
    }

    (plugin_dir / "plugin.json").write_text(
        json.dumps(plugin_manifest, indent=2) + "\n", encoding="utf-8"
    )
    (plugin_dir / "mcp_config.json").write_text(
        json.dumps(mcp_config, indent=2) + "\n", encoding="utf-8"
    )
    (plugin_dir / "rules" / "AGENTS.md").write_text(
        _antigravity_rules_markdown(), encoding="utf-8"
    )

    return {
        "target": "antigravity",
        "plugin_dir": str(plugin_dir),
        "mcp_server": PLUGIN_NAME,
        "synced_assets": synced_assets,
        "status": "installed",
    }


def install_qoder(
    *,
    qoder_dir: Path | None = None,
    server_script: Path | None = None,
    python_bin: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Install and register the ai-memory-search plugin in ~/.qoder."""
    base_dir = qoder_dir or (Path.home() / ".qoder")
    cache_dir = base_dir / "plugins" / "cache" / "local" / PLUGIN_NAME / __version__
    script = str(server_script or get_server_script_path())
    py = python_bin or get_python_executable()
    root = repo_root or get_repo_root()

    (cache_dir / ".qoder-plugin").mkdir(parents=True, exist_ok=True)

    synced_assets = _sync_asset_folders(root, cache_dir)
    if not (cache_dir / "skills" / PLUGIN_NAME / "SKILL.md").exists():
        (cache_dir / "skills" / PLUGIN_NAME).mkdir(parents=True, exist_ok=True)
        (cache_dir / "skills" / PLUGIN_NAME / "SKILL.md").write_text(
            _default_skill_markdown(), encoding="utf-8"
        )

    manifest = {
        "name": PLUGIN_NAME,
        "displayName": "AI Memory Search",
        "version": __version__,
        "description": "Search memories, sessions, and artifacts across DeepSeek, Qoder, Antigravity, and custom AI tools.",
        "keywords": ["qoder-plugin", "memory", "search", "mcp"],
    }
    mcp_json = {
        "mcpServers": {
            PLUGIN_NAME: {
                "command": py,
                "args": [script],
            }
        }
    }
    readme = (
        "# AI Memory Search\n\n"
        "Provides the `ai-memory-search` MCP server along with bundled `agents/`, "
        "`skills/`, and `tools/` to search memories and sessions across DeepSeek, "
        "Qoder, Antigravity, and user-registered AI tools.\n"
    )

    (cache_dir / ".qoder-plugin" / "plugin.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (cache_dir / ".mcp.json").write_text(json.dumps(mcp_json, indent=2) + "\n", encoding="utf-8")
    (cache_dir / "README.md").write_text(readme, encoding="utf-8")

    plugin_id = f"{PLUGIN_NAME}@local"

    installed_file = base_dir / "plugins" / "installed_plugins_v2.json"
    installed_file.parent.mkdir(parents=True, exist_ok=True)
    if installed_file.exists():
        installed_data = json.loads(installed_file.read_text(encoding="utf-8"))
    else:
        installed_data = {"version": 2, "plugins": {}}
    installed_data.setdefault("version", 2)
    installed_data.setdefault("plugins", {})
    installed_data["plugins"][plugin_id] = [
        {
            "scope": "user",
            "installPath": str(cache_dir),
            "version": __version__,
            "displayName": "AI Memory Search",
        }
    ]
    installed_file.write_text(json.dumps(installed_data, indent=2) + "\n", encoding="utf-8")

    settings_file = base_dir / "settings.json"
    if settings_file.exists():
        settings_data = json.loads(settings_file.read_text(encoding="utf-8"))
    else:
        settings_data = {}
    settings_data.setdefault("enabledPlugins", {})
    settings_data["enabledPlugins"][plugin_id] = True
    settings_file.write_text(json.dumps(settings_data, indent=2) + "\n", encoding="utf-8")

    return {
        "target": "qoder",
        "plugin_id": plugin_id,
        "install_path": str(cache_dir),
        "installed_registry": str(installed_file),
        "settings_file": str(settings_file),
        "synced_assets": synced_assets,
        "status": "installed",
    }


def install_deepseek(
    *,
    dsh_dir: Path | None = None,
    profile: str = "web",
    server_script: Path | None = None,
    python_bin: str | None = None,
) -> dict[str, Any]:
    """Register @deepseek-ai/dsh-mcp-client entry in ~/.dsh/profiles/<profile>/cordis.patch.yml."""
    base_dir = dsh_dir or (Path.home() / ".dsh")
    patch_file = base_dir / "profiles" / profile / "cordis.patch.yml"
    patch_file.parent.mkdir(parents=True, exist_ok=True)
    script = str(server_script or get_server_script_path())
    py = python_bin or get_python_executable()

    entry_block = (
        f"- id: {DSH_ENTRY_ID}\n"
        f'  name: "@deepseek-ai/dsh-mcp-client"\n'
        f"  config:\n"
        f"    serverName: {PLUGIN_NAME}\n"
        f"    transport: stdio\n"
        f"    command: {json.dumps(py)}\n"
        f"    args:\n"
        f"      - {json.dumps(script)}\n"
        f"    env: {{}}\n"
    )

    existing = patch_file.read_text(encoding="utf-8") if patch_file.exists() else ""
    if DSH_ENTRY_ID in existing:
        return {
            "target": "deepseek",
            "patch_file": str(patch_file),
            "server_name": PLUGIN_NAME,
            "status": "already_configured",
        }

    lines = [ln for ln in existing.splitlines() if not ln.lstrip().startswith("#") and ln.strip()]
    if not lines or lines == ["[]"]:
        comment_lines = [ln for ln in existing.splitlines() if ln.lstrip().startswith("#")]
        prefix = ("\n".join(comment_lines) + "\n") if comment_lines else ""
        new_content = prefix + entry_block
    else:
        sep = "" if existing.endswith("\n") else "\n"
        new_content = existing + sep + entry_block

    patch_file.write_text(new_content, encoding="utf-8")
    return {
        "target": "deepseek",
        "patch_file": str(patch_file),
        "server_name": PLUGIN_NAME,
        "status": "installed",
    }


def install_all() -> list[dict[str, Any]]:
    """Install MCP/plugin configurations for Antigravity, Qoder, and DeepSeek Harness."""
    return [
        install_antigravity(),
        install_qoder(),
        install_deepseek(),
    ]
