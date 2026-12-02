"""Unit tests for AI memory and session parsers."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from ai_memory_search.config import SourceConfig
from ai_memory_search.parsers import parse_file_for_source


class ParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_dsh_zstd_jsonl_parser(self) -> None:
        raw_lines = [
            json.dumps({
                "type": "session",
                "id": "session-abc",
                "createdAt": 1796038496420,
                "cwd": "/tmp/ws",
            }),
            json.dumps({
                "type": "session/title",
                "time": 1796038500000,
                "data": {"title": "Optimize RTX A4000 inference"},
            }),
            json.dumps({
                "type": "user/message",
                "time": 1796038501000,
                "data": {
                    "source": {"kind": "runtime-context"},
                    "content": [{"type": "text", "text": "<system-reminder>ignore me</system-reminder>"}],
                },
            }),
            json.dumps({
                "type": "user/message",
                "time": 1796038502000,
                "data": {
                    "source": {"kind": "user"},
                    "content": [{"type": "text", "text": "How do I tune llama.cpp batch size?"}],
                },
            }),
            json.dumps({
                "type": "assistant/message",
                "time": 1796038505000,
                "data": {
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "reasoning", "text": "internal thinking"},
                            {"type": "text", "text": "Set -b 2048 and enable flash attention."},
                        ],
                    }
                },
            }),
        ]
        zst_path = self.root / "session.v4.jsonl.zstd"
        subprocess.run(
            ["zstd", "-q", "-o", str(zst_path)],
            input="\n".join(raw_lines) + "\n",
            text=True,
            check=True,
        )

        src = SourceConfig(source_id="dsh", tool="deepseek", source_type="session", format="dsh_zstd_jsonl")
        docs = parse_file_for_source(zst_path, src)
        self.assertEqual(len(docs), 1)
        doc = docs[0]
        self.assertEqual(doc.title, "Optimize RTX A4000 inference")
        self.assertEqual(doc.workspace, "/tmp/ws")
        self.assertIn("llama.cpp batch size", doc.user_text)
        self.assertNotIn("ignore me", doc.user_text)
        self.assertIn("flash attention", doc.assistant_text)

    def test_qoder_sqlite_and_markdown_parsers(self) -> None:
        db_path = self.root / "main.sqlite"
        conn = sqlite3.connect(db_path)
        conn.executescript(
            """
            CREATE TABLE chat_sessions (
                session_id TEXT PRIMARY KEY,
                title TEXT,
                cwd TEXT,
                model TEXT,
                created_at INTEGER,
                updated_at INTEGER
            );
            CREATE TABLE chat_session_messages (
                session_id TEXT,
                message_id TEXT,
                sequence INTEGER,
                role TEXT,
                subtype TEXT,
                payload_json TEXT
            );
            """
        )
        conn.execute(
            "INSERT INTO chat_sessions VALUES (?, ?, ?, ?, ?, ?)",
            ("s1", "Fix USB WiFi", "/home/user/proj", "qwen", 1795401570000, 1795490820000),
        )
        conn.execute(
            "INSERT INTO chat_session_messages VALUES (?, ?, ?, ?, ?, ?)",
            ("s1", "m1", 1, "user", None, json.dumps({"parts": [{"type": "text", "text": "rtl8xxxu drops"}]})),
        )
        conn.execute(
            "INSERT INTO chat_session_messages VALUES (?, ?, ?, ?, ?, ?)",
            ("s1", "m2", 2, "assistant", None, json.dumps({"parts": [{"type": "text", "text": "Disable power save"}]})),
        )
        conn.commit()
        conn.close()

        src_db = SourceConfig(source_id="qs", tool="qoder", source_type="session", format="auto")
        docs = parse_file_for_source(db_path, src_db)
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0].title, "Fix USB WiFi")
        self.assertIn("rtl8xxxu", docs[0].user_text)
        self.assertIn("power save", docs[0].assistant_text)

        md_path = self.root / "workstation.md"
        md_path.write_text(
            "---\nname: Workstation Notes\ndescription: Hardware specs\n---\n\nNVIDIA RTX A4000 16GB\n",
            encoding="utf-8",
        )
        src_md = SourceConfig(source_id="qm", tool="qoder", source_type="memory", format="auto")
        md_docs = parse_file_for_source(md_path, src_md)
        self.assertEqual(len(md_docs), 1)
        self.assertEqual(md_docs[0].title, "Workstation Notes")
        self.assertIn("RTX A4000", md_docs[0].assistant_text)

    def test_antigravity_db_and_generic_formats(self) -> None:
        agy_db = self.root / "conversation_summaries.db"
        conn = sqlite3.connect(agy_db)
        conn.executescript(
            """
            CREATE TABLE conversation_summaries (
                conversation_id TEXT PRIMARY KEY,
                title TEXT,
                workspace_uris TEXT,
                last_modified_time TEXT,
                step_count INTEGER
            );
            CREATE TABLE conversations_fts (
                conversation_id TEXT,
                chunk_index INTEGER,
                title TEXT,
                workspace TEXT,
                project TEXT,
                user_body TEXT,
                agent_body TEXT,
                last_modified_time TEXT
            );
            """
        )
        conn.execute(
            "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?)",
            ("cid-1", "Strata Tuning", "file:///ws", "2026-12-02 07:04:30+00:00", 12),
        )
        conn.execute(
            "INSERT INTO conversations_fts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("cid-1", 0, "Strata Tuning", "/ws", "", "Why 45 tok/s?", "Increase context batching", "2026-12-02 07:04:30+00:00"),
        )
        conn.commit()
        conn.close()

        src_agy = SourceConfig(source_id="agy", tool="antigravity", source_type="session", format="auto")
        agy_docs = parse_file_for_source(agy_db, src_agy)
        self.assertEqual(len(agy_docs), 1)
        self.assertEqual(agy_docs[0].title, "Strata Tuning")
        self.assertIn("45 tok/s", agy_docs[0].user_text)
        self.assertIn("context batching", agy_docs[0].assistant_text)

        # Generic JSONL custom AI tool
        jsonl_path = self.root / "claude_session.jsonl"
        jsonl_path.write_text(
            "\n".join([
                json.dumps({"role": "user", "content": "Deploy FastAPI service", "cwd": "/srv/api", "timestamp": "2026-12-01T10:00:00Z"}),
                json.dumps({"role": "assistant", "content": "Use uvicorn with 4 workers.", "timestamp": "2026-12-01T10:00:05Z"}),
            ]) + "\n",
            encoding="utf-8",
        )
        src_gen = SourceConfig(source_id="claude", tool="claude-code", source_type="session", format="auto")
        gen_docs = parse_file_for_source(jsonl_path, src_gen)
        self.assertEqual(len(gen_docs), 1)
        self.assertEqual(gen_docs[0].workspace, "/srv/api")
        self.assertIn("uvicorn", gen_docs[0].assistant_text)


if __name__ == "__main__":
    unittest.main()
