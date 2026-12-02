"""Tests for CLI commands and Antigravity/Qoder/DeepSeek installers."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ai_memory_search.installer import install_antigravity, install_deepseek, install_qoder


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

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
