"""Installers for Antigravity, Qoder, and DeepSeek Harness MCP/plugin integrations."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from . import __version__

PLUGIN_NAME = "ai-memory-search"
DSH_ENTRY_ID = "mcp-ai-memory-search"


def get_server_script_path() -> Path:
    """Return absolute path to server.py inside this repository/package."""
    return Path(__file__).resolve().parent / "server.py"


def get_python_executable() -> str:
    """Return the active Python executable path."""
    return sys.executable or "/usr/bin/python3"


def _skill_markdown() -> str:
    return """---
name: ai-memory-search
description: Search memories, past conversations, and artifacts across DeepSeek, Qoder, Antigravity, and custom AI tools, or register new AI memory/session file locations.
---

# AI Memory Search

Use the `ai-memory-search` MCP tools whenever the user asks about prior work, preferences, decisions, or conversations from DeepSeek, Qoder, Antigravity, or other local AI tools.

## Core Workflow

1. **Search across tools**: Call `search_memory` with concise keywords (optionally filtered by `tools`, `source_types`, `workspace`, or `since`).
2. **Browse recent activity**: Call `list_recent_sessions` when the user asks what they worked on recently without a specific keyword.
3. **Read full context**: Call `get_memory_item` with the returned `doc_id` (and paginate with `offset` if `next_offset` is present).
4. **Add new AI tools**: When the user wants to include another AI tool (e.g. Claude Code, Cursor, Strata, Codex, LM Studio, or custom logs), call `add_ai_source` with `tool` and `paths` (using `format: "auto"` unless a specific format is required).
"""


def _antigravity_rules_markdown() -> str:
    return """# AI Memory Search

The `ai-memory-search` MCP server is available in this environment.
- Use `search_memory`, `list_recent_sessions`, and `get_memory_item` to look up past conversations, notes, and memories across DeepSeek, Qoder, Antigravity, and any custom sources.
- Use `add_ai_source` when asked to register additional AI tools by their memory or session file locations.
"""


def install_antigravity(
    *,
    gemini_config_dir: Path | None = None,
    server_script: Path | None = None,
    python_bin: str | None = None,
) -> dict[str, Any]:
    """Install the ai-memory-search plugin into ~/.gemini/config/plugins/ai-memory-search."""
    base_dir = gemini_config_dir or (Path.home() / ".gemini" / "config")
    plugin_dir = base_dir / "plugins" / PLUGIN_NAME
    script = str(server_script or get_server_script_path())
    py = python_bin or get_python_executable()

    (plugin_dir / "skills" / PLUGIN_NAME).mkdir(parents=True, exist_ok=True)
    (plugin_dir / "rules").mkdir(parents=True, exist_ok=True)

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
    (plugin_dir / "skills" / PLUGIN_NAME / "SKILL.md").write_text(
        _skill_markdown(), encoding="utf-8"
    )
    (plugin_dir / "rules" / "AGENTS.md").write_text(
        _antigravity_rules_markdown(), encoding="utf-8"
    )

    return {
        "target": "antigravity",
        "plugin_dir": str(plugin_dir),
        "mcp_server": PLUGIN_NAME,
        "status": "installed",
    }


def install_qoder(
    *,
    qoder_dir: Path | None = None,
    server_script: Path | None = None,
    python_bin: str | None = None,
) -> dict[str, Any]:
    """Install and register the ai-memory-search plugin in ~/.qoder."""
    base_dir = qoder_dir or (Path.home() / ".qoder")
    cache_dir = base_dir / "plugins" / "cache" / "local" / PLUGIN_NAME / __version__
    script = str(server_script or get_server_script_path())
    py = python_bin or get_python_executable()

    (cache_dir / ".qoder-plugin").mkdir(parents=True, exist_ok=True)
    (cache_dir / "skills" / PLUGIN_NAME).mkdir(parents=True, exist_ok=True)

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
        "Provides the `ai-memory-search` MCP server to search memories and sessions "
        "across DeepSeek, Qoder, Antigravity, and user-registered AI tools.\n"
    )

    (cache_dir / ".qoder-plugin" / "plugin.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (cache_dir / ".mcp.json").write_text(json.dumps(mcp_json, indent=2) + "\n", encoding="utf-8")
    (cache_dir / "skills" / PLUGIN_NAME / "SKILL.md").write_text(
        _skill_markdown(), encoding="utf-8"
    )
    (cache_dir / "README.md").write_text(readme, encoding="utf-8")

    plugin_id = f"{PLUGIN_NAME}@local"

    # Merge installed_plugins_v2.json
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

    # Merge settings.json enabledPlugins without clobbering providers or other settings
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
        # Replace empty [] placeholder while preserving leading comments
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
