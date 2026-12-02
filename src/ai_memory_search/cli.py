"""Command-line interface for ai-memory-search."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

if __package__ in (None, ""):
    _SRC_DIR = str(Path(__file__).resolve().parent.parent)
    if _SRC_DIR not in sys.path:
        sys.path.insert(0, _SRC_DIR)

from ai_memory_search.config import (  # noqa: E402
    SUPPORTED_FORMATS,
    SUPPORTED_SOURCE_TYPES,
    add_or_update_source,
    load_sources,
    remove_source,
)
from ai_memory_search.indexer import MemoryIndex  # noqa: E402
from ai_memory_search.installer import (  # noqa: E402
    add_repo_asset,
    install_all,
    install_antigravity,
    install_deepseek,
    install_qoder,
    list_repo_assets,
)
from ai_memory_search.server import run_stdio_server  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-memory-search",
        description="Search memories and sessions across DeepSeek, Qoder, Antigravity, and custom AI tools.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # search
    p_search = sub.add_parser("search", help="Search memories and sessions")
    p_search.add_argument("query", help="Search keywords or quoted phrase")
    p_search.add_argument("--tool", action="append", dest="tools", help="Filter by AI tool (repeatable)")
    p_search.add_argument("--type", action="append", dest="source_types", choices=SUPPORTED_SOURCE_TYPES)
    p_search.add_argument("--workspace", help="Filter by workspace/cwd substring")
    p_search.add_argument("--since", help="Filter updated_at >= ISO date")
    p_search.add_argument("--until", help="Filter updated_at <= ISO date")
    p_search.add_argument("--limit", type=int, default=15)
    p_search.add_argument("--no-refresh", action="store_true")
    p_search.add_argument("--json", action="store_true", dest="as_json")

    # recent
    p_recent = sub.add_parser("recent", help="List recent memories and sessions")
    p_recent.add_argument("--tool", action="append", dest="tools")
    p_recent.add_argument("--type", action="append", dest="source_types", choices=SUPPORTED_SOURCE_TYPES)
    p_recent.add_argument("--workspace")
    p_recent.add_argument("--limit", type=int, default=20)
    p_recent.add_argument("--json", action="store_true", dest="as_json")

    # get
    p_get = sub.add_parser("get", help="Print full item by doc_id")
    p_get.add_argument("doc_id")
    p_get.add_argument("--offset", type=int, default=0)
    p_get.add_argument("--max-chars", type=int, default=12000)
    p_get.add_argument("--json", action="store_true", dest="as_json")

    # reindex
    p_reindex = sub.add_parser("reindex", help="Rebuild or incrementally update index")
    p_reindex.add_argument("--force", action="store_true")
    p_reindex.add_argument("--source", action="append", dest="source_ids")

    # sources
    p_sources = sub.add_parser("sources", help="Manage configured AI tool sources")
    src_sub = p_sources.add_subparsers(dest="sources_cmd", required=True)
    src_sub.add_parser("list", help="List configured AI sources")

    p_add = src_sub.add_parser("add", help="Add or update an AI memory/session source")
    p_add.add_argument("--tool", required=True, help="AI tool name (e.g. claude-code, cursor, strata)")
    p_add.add_argument("--path", action="append", dest="paths", required=True, help="File or directory path (repeatable)")
    p_add.add_argument("--id", dest="source_id", help="Optional unique source_id")
    p_add.add_argument("--type", dest="source_type", default="mixed", choices=SUPPORTED_SOURCE_TYPES)
    p_add.add_argument("--format", dest="fmt", default="auto", choices=SUPPORTED_FORMATS)
    p_add.add_argument("--glob", help="Optional glob pattern for directory sources")
    p_add.add_argument("--description", default="")

    p_rm = src_sub.add_parser("remove", help="Remove a source by source_id")
    p_rm.add_argument("source_id")

    # mcp
    sub.add_parser("mcp", help="Run the stdio MCP server")

    # install
    p_inst = sub.add_parser("install", help="Install MCP/plugin config for AI tools")
    p_inst.add_argument(
        "--target",
        choices=("all", "antigravity", "qoder", "deepseek"),
        default="all",
    )

    # assets (agents/, skills/, tools/ folders in this git repo)
    p_assets = sub.add_parser("assets", help="Manage separate agents/, skills/, and tools/ folders in repo")
    assets_sub = p_assets.add_subparsers(dest="assets_cmd", required=True)
    assets_sub.add_parser("list", help="List files in agents/, skills/, and tools/")

    p_assets_add = assets_sub.add_parser("add", help="Add an agent, skill, or tool file/folder to the repo")
    p_assets_add.add_argument("--kind", required=True, choices=("agent", "skill", "tool"))
    p_assets_add.add_argument("--path", required=True, help="Source file or directory to add")
    p_assets_add.add_argument("--name", help="Optional target name inside agents/, skills/, or tools/")
    p_assets_add.add_argument(
        "--install",
        action="store_true",
        help="Re-sync installed Antigravity and Qoder plugins after adding",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "mcp":
        run_stdio_server()
        return 0

    if args.command == "install":
        if args.target == "all":
            results = install_all()
        elif args.target == "antigravity":
            results = [install_antigravity()]
        elif args.target == "qoder":
            results = [install_qoder()]
        else:
            results = [install_deepseek()]
        print(json.dumps(results, indent=2))
        return 0

    if args.command == "assets":
        if args.assets_cmd == "list":
            print(json.dumps(list_repo_assets(), indent=2))
            return 0
        if args.assets_cmd == "add":
            added = add_repo_asset(
                kind=args.kind,
                source_path=Path(args.path),
                name=args.name,
            )
            payload: dict[str, object] = {"added": added}
            if args.install:
                payload["installed"] = [install_antigravity(), install_qoder()]
            print(json.dumps(payload, indent=2))
            return 0

    index = MemoryIndex()

    if args.command == "search":
        results = index.search(
            args.query,
            tools=args.tools,
            source_types=args.source_types,
            workspace=args.workspace,
            since=args.since,
            until=args.until,
            limit=args.limit,
            auto_refresh=not args.no_refresh,
        )
        if args.as_json:
            print(json.dumps(results, indent=2, ensure_ascii=False))
            return 0
        if not results:
            print("No matches found.")
            return 0
        for item in results:
            print(f"[{item['tool']}/{item['source_type']}] {item['title']} ({item['updated_at']})")
            print(f"  doc_id: {item['doc_id']}")
            if item["workspace"]:
                print(f"  workspace: {item['workspace']}")
            print(f"  file: {item['file_path']}")
            if item["user_snippet"]:
                print(f"  user: {item['user_snippet']}")
            if item["assistant_snippet"]:
                print(f"  match: {item['assistant_snippet']}")
            print()
        return 0

    if args.command == "recent":
        items = index.list_recent(
            tools=args.tools,
            source_types=args.source_types,
            workspace=args.workspace,
            limit=args.limit,
        )
        if args.as_json:
            print(json.dumps(items, indent=2, ensure_ascii=False))
            return 0
        for item in items:
            print(f"[{item['tool']}/{item['source_type']}] {item['title']} ({item['updated_at']})")
            print(f"  doc_id: {item['doc_id']} | file: {item['file_path']}")
        return 0

    if args.command == "get":
        item = index.get_item(args.doc_id, offset=args.offset, max_chars=args.max_chars)
        if item is None:
            print(f"Not found: {args.doc_id}", file=sys.stderr)
            return 1
        if args.as_json:
            print(json.dumps(item, indent=2, ensure_ascii=False))
            return 0
        print(f"# {item['title']} [{item['tool']}/{item['source_type']}]")
        print(f"Updated: {item['updated_at']} | File: {item['file_path']}\n")
        print(item["content"])
        if item["next_offset"] is not None:
            print(f"\n--- More available at --offset {item['next_offset']} (total {item['total_chars']} chars) ---")
        return 0

    if args.command == "reindex":
        stats = index.sync_sources(force=args.force, source_ids=args.source_ids)
        print(json.dumps(stats.__dict__, indent=2))
        return 0

    if args.command == "sources":
        if args.sources_cmd == "list":
            index.sync_sources(force=False)
            counts = index.source_counts()
            out = [
                {**s.to_dict(), "indexed_docs": counts.get(s.source_id, 0)}
                for s in load_sources(index.config_path)
            ]
            print(json.dumps(out, indent=2))
            return 0
        if args.sources_cmd == "add":
            cfg, created = add_or_update_source(
                tool=args.tool,
                paths=args.paths,
                source_id=args.source_id,
                source_type=args.source_type,
                fmt=args.fmt,
                glob=args.glob,
                description=args.description,
                config_path=index.config_path,
            )
            stats = index.sync_sources(force=True, source_ids=[cfg.source_id])
            print(
                json.dumps(
                    {
                        "action": "created" if created else "updated",
                        "source": cfg.to_dict(),
                        "docs_indexed": stats.docs_indexed,
                        "errors": stats.errors,
                    },
                    indent=2,
                )
            )
            return 0
        if args.sources_cmd == "remove":
            ok = remove_source(args.source_id, config_path=index.config_path)
            if not ok:
                print(f"Source not found: {args.source_id}", file=sys.stderr)
                return 1
            index.sync_sources(force=False)
            print(json.dumps({"removed": args.source_id}))
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
