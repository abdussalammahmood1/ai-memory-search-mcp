"""Unit tests for the SQLite FTS5 MemoryIndex."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ai_memory_search.config import SourceConfig, save_sources
from ai_memory_search.indexer import MemoryIndex


class IndexerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg_path = self.root / "sources.json"
        self.db_path = self.root / "index.db"

        self.qoder_dir = self.root / "qoder_mem"
        self.qoder_dir.mkdir()
        (self.qoder_dir / "gpu.md").write_text(
            "# GPU Configuration\n\nNVIDIA RTX A4000 uses driver nvidia_580 and Secure Boot MOK.\n",
            encoding="utf-8",
        )

        self.custom_dir = self.root / "cursor_sessions"
        self.custom_dir.mkdir()
        (self.custom_dir / "session1.jsonl").write_text(
            '{"role":"user","content":"Configure Tailscale subnet routing"}\n'
            '{"role":"assistant","content":"Run tailscale up --advertise-routes=192.168.80.0/24"}\n',
            encoding="utf-8",
        )

        save_sources(
            [
                SourceConfig(
                    source_id="qoder-mem",
                    tool="qoder",
                    source_type="memory",
                    format="markdown_dir",
                    paths=[str(self.qoder_dir)],
                ),
                SourceConfig(
                    source_id="cursor-sess",
                    tool="cursor",
                    source_type="session",
                    format="auto",
                    paths=[str(self.custom_dir)],
                ),
            ],
            self.cfg_path,
        )
        self.index = MemoryIndex(db_path=self.db_path, config_path=self.cfg_path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_incremental_sync_and_search(self) -> None:
        stats1 = self.index.sync_sources()
        self.assertEqual(stats1.docs_indexed, 2)
        self.assertEqual(stats1.files_parsed, 2)

        # Second sync with no changes skips parsing
        stats2 = self.index.sync_sources()
        self.assertEqual(stats2.files_parsed, 0)
        self.assertEqual(stats2.files_skipped, 2)

        # FTS search across tools
        hits = self.index.search("Tailscale subnet")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["tool"], "cursor")

        # Tool filter
        qoder_hits = self.index.search("RTX A4000", tools=["qoder"])
        self.assertEqual(len(qoder_hits), 1)
        self.assertEqual(self.index.search("RTX A4000", tools=["cursor"]), [])

        # Substring fallback with punctuation
        fb_hits = self.index.search("nvidia_580")
        self.assertEqual(len(fb_hits), 1)

        # get_item pagination
        item = self.index.get_item(qoder_hits[0]["doc_id"], offset=0, max_chars=500)
        self.assertIsNotNone(item)
        assert item is not None
        self.assertIn("RTX A4000", item["content"])

        # File deletion pruning
        (self.qoder_dir / "gpu.md").unlink()
        stats3 = self.index.sync_sources()
        self.assertEqual(stats3.total_docs, 1)


if __name__ == "__main__":
    unittest.main()
