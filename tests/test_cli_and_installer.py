"""Tests for CLI commands and Antigravity/Qoder/DeepSeek installers."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ai_memory_search.config import SourceConfig, save_sources
from ai_memory_search.indexer import MemoryIndex
from ai_memory_search.installer import (
    add_repo_asset,
    install_antigravity,
    install_deepseek,
    install_qoder,
    list_repo_assets,
)


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_add_repo_assets_and_sync_into_plugins(self) -> None:
        repo = self.root / "repo"
        repo.mkdir()
        agent_src = self.root / "custom-agent.md"
        agent_src.write_text("---\nname: custom-agent\ndescription: Custom\n---\nBody\n", encoding="utf-8")
        skill_src = self.root / "custom-skill"
        skill_src.mkdir()
        (skill_src / "SKILL.md").write_text("---\nname: custom-skill\ndescription: Skill\n---\nSteps\n", encoding="utf-8")
        tool_src = self.root / "helper_tool.py"
        tool_src.write_text("#!/usr/bin/env python3\nprint('hello tool')\n", encoding="utf-8")

        add_repo_asset(kind="agent", source_path=agent_src, repo_root=repo)
        add_repo_asset(kind="skill", source_path=skill_src, repo_root=repo)
        add_repo_asset(kind="tool", source_path=tool_src, repo_root=repo)

        assets = list_repo_assets(repo_root=repo)
        self.assertEqual(assets["agents"], ["custom-agent.md"])
        self.assertEqual(assets["skills"], ["custom-skill/SKILL.md"])
        self.assertEqual(assets["tools"], ["helper_tool.py"])

        cfg_dir = self.root / ".gemini" / "config"
        agy_res = install_antigravity(gemini_config_dir=cfg_dir, repo_root=repo)
        self.assertEqual(agy_res["synced_assets"]["agents"], ["custom-agent.md"])
        self.assertEqual(agy_res["synced_assets"]["tools"], ["helper_tool.py"])
        self.assertTrue((cfg_dir / "plugins" / "ai-memory-search" / "agents" / "custom-agent.md").exists())
        self.assertTrue((cfg_dir / "plugins" / "ai-memory-search" / "tools" / "helper_tool.py").exists())

        qoder_dir = self.root / ".qoder"
        q_res = install_qoder(qoder_dir=qoder_dir, repo_root=repo)
        self.assertIn("custom-skill/SKILL.md", q_res["synced_assets"]["skills"])
        self.assertTrue(
            (qoder_dir / "plugins" / "cache" / "local" / "ai-memory-search" / "0.1.0" / "tools" / "helper_tool.py").exists()
        )

        # Verify indexing the separate tools/ folder works with format='auto'
        cfg_file = self.root / "sources.json"
        db_file = self.root / "index.db"
        save_sources(
            [
                SourceConfig(
                    source_id="repo-tools",
                    tool="custom",
                    source_type="tool",
                    format="auto",
                    paths=[str(repo / "tools")],
                )
            ],
            cfg_file,
        )
        idx = MemoryIndex(db_path=db_file, config_path=cfg_file)
        hits = idx.search("hello tool", tools=["custom"], source_types=["tool"])
        self.assertEqual(len(hits), 1)

    def test_install_antigravity(self) -> None:
        cfg_dir = self.root / ".gemini" / "config"
        res = install_antigravity(gemini_config_dir=cfg_dir)
        self.assertEqual(res["status"], "installed")
        plugin_dir = cfg_dir / "plugins" / "ai-memory-search"
        self.assertTrue((plugin_dir / "plugin.json").exists())
        mcp_cfg = json.loads((plugin_dir / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertIn("ai-memory-search", mcp_cfg["mcpServers"])

    def test_install_qoder_preserves_existing_settings(self) -> None:
        qoder_dir = self.root / ".qoder"
        (qoder_dir / "plugins").mkdir(parents=True)
        (qoder_dir / "plugins" / "installed_plugins_v2.json").write_text(
            json.dumps({"version": 2, "plugins": {"existing@market": [{"scope": "user"}]}}),
            encoding="utf-8",
        )
        (qoder_dir / "settings.json").write_text(
            json.dumps({"enabledPlugins": {"existing@market": True}, "providers": {"p1": {}}}),
            encoding="utf-8",
        )

        res = install_qoder(qoder_dir=qoder_dir)
        self.assertEqual(res["status"], "installed")

        installed = json.loads((qoder_dir / "plugins" / "installed_plugins_v2.json").read_text(encoding="utf-8"))
        self.assertIn("existing@market", installed["plugins"])
        self.assertIn("ai-memory-search@local", installed["plugins"])

        settings = json.loads((qoder_dir / "settings.json").read_text(encoding="utf-8"))
        self.assertTrue(settings["enabledPlugins"]["existing@market"])
        self.assertTrue(settings["enabledPlugins"]["ai-memory-search@local"])
        self.assertIn("p1", settings["providers"])

    def test_install_deepseek_preserves_existing_entries(self) -> None:
        dsh_dir = self.root / ".dsh"
        patch = dsh_dir / "profiles" / "web" / "cordis.patch.yml"
        patch.parent.mkdir(parents=True)
        patch.write_text(
            "# comment\n- id: agent-default-model\n  name: '@deepseek-ai/dsh-agent-default-model'\n  config:\n    expr: !!js process.cwd()\n",
            encoding="utf-8",
        )

        res1 = install_deepseek(dsh_dir=dsh_dir)
        self.assertEqual(res1["status"], "installed")
        content = patch.read_text(encoding="utf-8")
        self.assertIn("!!js process.cwd()", content)
        self.assertIn("id: mcp-ai-memory-search", content)

        # Idempotent second call
        res2 = install_deepseek(dsh_dir=dsh_dir)
        self.assertEqual(res2["status"], "already_configured")


if __name__ == "__main__":
    unittest.main()
