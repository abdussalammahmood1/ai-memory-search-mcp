#!/usr/bin/env python3
"""Standalone helper tool to query ai-memory-search from any script or shell."""

from __future__ import annotations

import json
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if not SRC_DIR.exists():
    # Also support running from an installed plugin's tools/ directory
    SRC_DIR = Path("/home/npdadmin/.gemini/antigravity/scratch/ai-memory-search-mcp/src")
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ai_memory_search.indexer import MemoryIndex  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: quick_search.py <query> [limit]", file=sys.stderr)
        return 2
    query = sys.argv[1]
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    results = MemoryIndex().search(query, limit=limit)
    print(json.dumps({"count": len(results), "results": results}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
