---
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
