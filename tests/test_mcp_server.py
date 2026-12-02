"""End-to-end stdio JSON-RPC tests for the MCP server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ai_memory_search.config import SourceConfig, save_sources

SERVER_PATH = Path(__file__).resolve().parent.parent / "src" / "ai_memory_search" / "server.py"


class McpServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg_path = self.root / "sources.json"
        self.db_path = self.root / "index.db"

        mem_dir = self.root / "notes"
        mem_dir.mkdir()
        (mem_dir / "wifi.md").write_text(
            "# WiFi Fix\n\nRTL8192FU supports 2.4 GHz band 1 only.\n",
            encoding="utf-8",
        )
        save_sources(
            [
                SourceConfig(
                    source_id="seed-notes",
                    tool="qoder",
                    source_type="memory",
                    format="markdown_dir",
                    paths=[str(mem_dir)],
                )
            ],
            self.cfg_path,
        )

        self.extra_dir = self.root / "codex_sessions"
        self.extra_dir.mkdir()
        (self.extra_dir / "codex1.jsonl").write_text(
            '{"role":"user","content":"Check UFW firewall rules for port 47832"}\n'
            '{"role":"assistant","content":"Allowed 192.168.80.0/24 on TCP 47832"}\n',
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_stdio_protocol_and_dynamic_source_addition(self) -> None:
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test"}},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "search_memory", "arguments": {"query": "RTL8192FU"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "add_ai_source",
                    "arguments": {
                        "tool": "codex",
                        "paths": [str(self.extra_dir)],
                        "source_type": "session",
                        "format": "auto",
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "search_memory", "arguments": {"query": "47832", "tools": ["codex"]}},
            },
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "remove_ai_source", "arguments": {"source_id": "codex-session"}},
            },
        ]

        env = os.environ.copy()
        env["AI_MEMORY_SEARCH_CONFIG"] = str(self.cfg_path)
        env["AI_MEMORY_SEARCH_DB"] = str(self.db_path)

        proc = subprocess.run(
            [sys.executable, str(SERVER_PATH)],
            input="\n".join(json.dumps(r) for r in requests) + "\n",
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )

        responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        by_id = {r["id"]: r for r in responses}

        self.assertEqual(by_id[1]["result"]["protocolVersion"], "2025-03-26")
        tool_names = {t["name"] for t in by_id[2]["result"]["tools"]}
        self.assertIn("search_memory", tool_names)
        self.assertIn("add_ai_source", tool_names)

        search1 = json.loads(by_id[3]["result"]["content"][0]["text"])
        self.assertEqual(search1["count"], 1)
        self.assertEqual(search1["results"][0]["tool"], "qoder")

        add_res = json.loads(by_id[4]["result"]["content"][0]["text"])
        self.assertEqual(add_res["action"], "created")
        self.assertEqual(add_res["indexed_docs"], 1)

        search2 = json.loads(by_id[5]["result"]["content"][0]["text"])
        self.assertEqual(search2["count"], 1)
        self.assertEqual(search2["results"][0]["tool"], "codex")

        rm_res = json.loads(by_id[6]["result"]["content"][0]["text"])
        self.assertEqual(rm_res["removed"], "codex-session")
        self.assertEqual(rm_res["total_docs"], 1)


if __name__ == "__main__":
    unittest.main()
