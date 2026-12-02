#!/usr/bin/env python3
"""Helper tool to register separate agent, skill, tool, memory, or session folders."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if not SRC_DIR.exists():
    SRC_DIR = Path("/home/npdadmin/.gemini/antigravity/scratch/ai-memory-search-mcp/src")
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ai_memory_search.config import SUPPORTED_FORMATS, SUPPORTED_SOURCE_TYPES, add_or_update_source  # noqa: E402
from ai_memory_search.indexer import MemoryIndex  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Register an AI folder into ai-memory-search")
    parser.add_argument("--tool", required=True, help="AI tool name (e.g. claude-code, cursor, custom)")
    parser.add_argument("--type", dest="source_type", default="mixed", choices=SUPPORTED_SOURCE_TYPES)
    parser.add_argument("--format", dest="fmt", default="auto", choices=SUPPORTED_FORMATS)
    parser.add_argument("--path", action="append", dest="paths", required=True)
    args = parser.parse_args()

    cfg, created = add_or_update_source(
        tool=args.tool,
        paths=args.paths,
        source_type=args.source_type,
        fmt=args.fmt,
    )
    stats = MemoryIndex().sync_sources(force=True, source_ids=[cfg.source_id])
    print(
        json.dumps(
            {
                "action": "created" if created else "updated",
                "source_id": cfg.source_id,
                "docs_indexed": stats.docs_indexed,
                "errors": stats.errors,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
