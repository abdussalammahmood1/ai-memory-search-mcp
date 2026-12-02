"""Pure-Python stdio MCP server for cross-AI memory and session search."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

# Support direct execution (`python3 .../src/ai_memory_search/server.py`) without PYTHONPATH
if __package__ in (None, ""):
    _SRC_DIR = str(Path(__file__).resolve().parent.parent)
    if _SRC_DIR not in sys.path:
        sys.path.insert(0, _SRC_DIR)

from ai_memory_search import __version__  # noqa: E402
from ai_memory_search.config import (  # noqa: E402
    SUPPORTED_FORMATS,
    SUPPORTED_SOURCE_TYPES,
    add_or_update_source,
    load_sources,
    remove_source,
)
from ai_memory_search.indexer import MemoryIndex  # noqa: E402

SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)

SERVER_INSTRUCTIONS = (
    "Use ai-memory-search to search past conversations, long-term memories, and "
    "artifacts across DeepSeek, Qoder, Antigravity, and any custom AI tools registered "
    "with add_ai_source. Start with search_memory or list_recent_sessions, then call "
    "get_memory_item with a doc_id to inspect full details. Use add_ai_source whenever "
    "the user wants to index another AI tool by providing its memory or session paths."
)

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "search_memory",
        "description": (
            "Search memories, chat sessions, and artifacts across DeepSeek, Qoder, "
            "Antigravity, and any custom AI tool sources."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search keywords or quoted phrases (leave empty to list recent items).",
                },
                "tools": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional tool filter, e.g. ['deepseek', 'qoder', 'antigravity'].",
                },
                "source_types": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(SUPPORTED_SOURCE_TYPES)},
                    "description": "Filter by record kind: memory, session, artifact, agent, skill, tool, or mixed.",
                },
                "workspace": {
                    "type": "string",
                    "description": "Optional substring filter on workspace/cwd path.",
                },
                "since": {
                    "type": "string",
                    "description": "Optional ISO-8601 lower bound on updated_at (e.g. '2026-11-25T00:00:00Z').",
                },
                "until": {
                    "type": "string",
                    "description": "Optional ISO-8601 upper bound on updated_at.",
                },
                "limit": {
                    "type": "integer",
                    "default": 15,
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Maximum number of results to return (default 15).",
                },
                "auto_refresh": {
                    "type": "boolean",
                    "default": True,
                    "description": "Incrementally sync modified files before searching (default true).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_memory_item",
        "description": (
            "Read the full content and metadata of a specific memory or session returned by "
            "search_memory or list_recent_sessions."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_id": {
                    "type": "string",
                    "description": "The doc_id returned by search_memory or list_recent_sessions.",
                },
                "offset": {
                    "type": "integer",
                    "default": 0,
                    "minimum": 0,
                    "description": "Character offset for paginating long sessions.",
                },
                "max_chars": {
                    "type": "integer",
                    "default": 12000,
                    "minimum": 500,
                    "maximum": 100000,
                    "description": "Maximum characters to return per call.",
                },
            },
            "required": ["doc_id"],
        },
    },
    {
        "name": "list_recent_sessions",
        "description": "List the most recently updated memories, sessions, and artifacts across AI tools.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tools": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional AI tool filter.",
                },
                "source_types": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(SUPPORTED_SOURCE_TYPES)},
                    "description": "Optional source_type filter.",
                },
                "workspace": {
                    "type": "string",
                    "description": "Optional substring filter on workspace/cwd path.",
                },
                "limit": {
                    "type": "integer",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 100,
                },
                "auto_refresh": {
                    "type": "boolean",
                    "default": True,
                },
            },
        },
    },
    {
        "name": "list_ai_sources",
        "description": "List all configured AI tool memory/session sources and their indexed document counts.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "add_ai_source",
        "description": (
            "Add or update an AI tool memory, session, agent, skill, or tool source by providing "
            "its file or directory locations, then index it immediately."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "tool": {
                    "type": "string",
                    "description": "AI tool name, e.g. 'claude-code', 'cursor', 'strata', 'codex', 'deepseek'.",
                },
                "paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "description": "File or directory paths to memory or session files (supports ~).",
                },
                "source_id": {
                    "type": "string",
                    "description": "Optional unique source_id; auto-generated if omitted.",
                },
                "source_type": {
                    "type": "string",
                    "enum": list(SUPPORTED_SOURCE_TYPES),
                    "default": "mixed",
                    "description": "Kind of records stored at this location.",
                },
                "format": {
                    "type": "string",
                    "enum": list(SUPPORTED_FORMATS),
                    "default": "auto",
                    "description": "Parser format (defaults to 'auto' detection).",
                },
                "glob": {
                    "type": "string",
                    "description": "Optional glob pattern when paths include directories (e.g. '**/*.jsonl').",
                },
                "description": {
                    "type": "string",
                    "description": "Human-readable description of this source.",
                },
                "options": {
                    "type": "object",
                    "description": "Optional parser options (e.g. table, text_columns, title_column, user_field, assistant_field).",
                },
            },
            "required": ["tool", "paths"],
        },
    },
    {
        "name": "remove_ai_source",
        "description": "Remove an AI source from configuration and purge its indexed entries.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_id": {
                    "type": "string",
                    "description": "The source_id to remove (from list_ai_sources).",
                },
            },
            "required": ["source_id"],
        },
    },
    {
        "name": "reindex_memories",
        "description": "Trigger incremental or full re-indexing across all or selected AI sources.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "force": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, re-parse all files regardless of mtime/size cache.",
                },
                "source_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of source_ids to reindex (defaults to all enabled sources).",
                },
            },
        },
    },
]


class McpServer:
    """Stateless-friendly JSON-RPC 2.0 MCP server backed by MemoryIndex."""

    def __init__(self, index: MemoryIndex | None = None) -> None:
        self.index = index or MemoryIndex()

    def handle_tool_call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Dispatch an MCP tools/call invocation."""
        if name == "search_memory":
            results = self.index.search(
                str(args.get("query", "")),
                tools=args.get("tools"),
                source_types=args.get("source_types"),
                workspace=args.get("workspace"),
                since=args.get("since"),
                until=args.get("until"),
                limit=int(args.get("limit", 15)),
                auto_refresh=bool(args.get("auto_refresh", True)),
            )
            return {"count": len(results), "results": results}

        if name == "get_memory_item":
            doc_id = str(args.get("doc_id", "")).strip()
            if not doc_id:
                raise ValueError("doc_id is required.")
            item = self.index.get_item(
                doc_id,
                offset=int(args.get("offset", 0)),
                max_chars=int(args.get("max_chars", 12000)),
            )
            if item is None:
                raise ValueError(f"No memory item found for doc_id={doc_id!r}")
            return item

        if name == "list_recent_sessions":
            items = self.index.list_recent(
                tools=args.get("tools"),
                source_types=args.get("source_types"),
                workspace=args.get("workspace"),
                limit=int(args.get("limit", 20)),
                auto_refresh=bool(args.get("auto_refresh", True)),
            )
            return {"count": len(items), "items": items}

        if name == "list_ai_sources":
            sources = load_sources(self.index.config_path)
            counts = self.index.source_counts()
            return {
                "config_path": str(self.index.config_path),
                "db_path": str(self.index.db_path),
                "sources": [
                    {
                        **src.to_dict(),
                        "existing_paths": [str(p) for p in src.expanded_paths() if p.exists()],
                        "indexed_docs": counts.get(src.source_id, 0),
                    }
                    for src in sources
                ],
            }

        if name == "add_ai_source":
            cfg, created = add_or_update_source(
                tool=str(args["tool"]),
                paths=[str(p) for p in args["paths"]],
                source_id=args.get("source_id"),
                source_type=str(args.get("source_type", "mixed")),
                fmt=str(args.get("format", "auto")),
                glob=args.get("glob"),
                description=str(args.get("description", "")),
                options=args.get("options"),
                config_path=self.index.config_path,
            )
            stats = self.index.sync_sources(force=True, source_ids=[cfg.source_id])
            counts = self.index.source_counts()
            return {
                "action": "created" if created else "updated",
                "source": cfg.to_dict(),
                "indexed_docs": counts.get(cfg.source_id, 0),
                "files_discovered": stats.files_discovered,
                "errors": stats.errors,
            }

        if name == "remove_ai_source":
            sid = str(args.get("source_id", "")).strip()
            if not sid:
                raise ValueError("source_id is required.")
            removed = remove_source(sid, config_path=self.index.config_path)
            if not removed:
                raise ValueError(f"Unknown source_id={sid!r}")
            stats = self.index.sync_sources(force=False)
            return {"removed": sid, "total_docs": stats.total_docs}

        if name == "reindex_memories":
            stats = self.index.sync_sources(
                force=bool(args.get("force", False)),
                source_ids=args.get("source_ids"),
            )
            return {
                "sources_checked": stats.sources_checked,
                "files_discovered": stats.files_discovered,
                "files_parsed": stats.files_parsed,
                "files_skipped": stats.files_skipped,
                "docs_indexed": stats.docs_indexed,
                "total_docs": stats.total_docs,
                "errors": stats.errors,
            }

        raise ValueError(f"Unknown tool: {name}")

    def handle_request(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process one JSON-RPC 2.0 request/notification and return response dict (or None)."""
        msg_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        # Notifications have no id (or null id only when error)
        is_notification = "id" not in message or msg_id is None

        if method == "notifications/initialized" or (
            isinstance(method, str) and method.startswith("notifications/")
        ):
            return None

        if method == "initialize":
            req_ver = str(params.get("protocolVersion") or "")
            proto = req_ver if req_ver in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                    },
                    "serverInfo": {
                        "name": "ai-memory-search",
                        "version": __version__,
                    },
                    "instructions": SERVER_INSTRUCTIONS,
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOL_DEFINITIONS}}

        if method == "tools/call":
            tool_name = str(params.get("name", ""))
            tool_args = params.get("arguments") or {}
            try:
                payload = self.handle_tool_call(tool_name, tool_args)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(payload, indent=2, ensure_ascii=False),
                            }
                        ],
                        "isError": False,
                    },
                }
            except Exception as exc:  # noqa: BLE001
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                }

        if is_notification:
            return None

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {
                "code": -32601,
                "message": f"Method not found: {method}",
            },
        }


def run_stdio_server(index: MemoryIndex | None = None) -> None:
    """Run the MCP JSON-RPC 2.0 stdio loop."""
    server = McpServer(index=index)
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue

        if not isinstance(message, dict):
            continue

        response = server.handle_request(message)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    run_stdio_server()
