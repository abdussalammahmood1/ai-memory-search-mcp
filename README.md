# ai-memory-search-mcp

A zero-dependency Python **CLI + MCP Server + Plugin** for searching memories, chat sessions, artifacts, agents, skills, and tools across **DeepSeek Harness**, **Qoder**, **Antigravity**, and any additional AI tools you register by pointing to their file or folder locations.

## Repository Structure

```text
ai-memory-search-mcp/
├── agents/                     # Agent markdown definitions (synced to Antigravity & Qoder plugins)
├── skills/                     # Skill folders (<name>/SKILL.md, synced to plugins)
├── tools/                      # Standalone helper tools & scripts (synced to plugins)
├── src/ai_memory_search/       # Core search engine, parsers, MCP server, CLI, and installer
├── integrations/               # Reference plugin manifests & MCP configs
└── tests/                      # Unit & MCP protocol tests
```

## Features

- **Cross-AI Full-Text Search (SQLite FTS5 + BM25)**: Incrementally indexes and searches across all configured AI tools in milliseconds, with automatic substring fallback for code identifiers, paths, and CJK text.
- **Built-in Support for**:
  - **DeepSeek Harness (`deepseek`)**: Compressed `~/.dsh/sessions/**/session.v4.jsonl.zstd` transcripts.
  - **Qoder (`qoder`)**: Markdown memories (`~/.qoder/memory/*.md`), SQLite long-term memory (`~/.qoder/memories/db/memory.db`), desktop chat sessions (`~/.config/com.qoder.app.stable/main.sqlite`), and JSONL project logs (`~/.qoder/projects`).
  - **Antigravity (`antigravity`)**: Conversation archive (`~/.gemini/antigravity/conversation_summaries.db`) and brain artifacts (`~/.gemini/antigravity/brain/*/*.md`).
- **Separate `agents/`, `skills/`, and `tools/` Folders**:
  - Add agent `.md` files into `agents/`, skill folders into `skills/`, and helper scripts/tool files into `tools/` (or use `ai-memory-search assets add --kind agent|skill|tool --path ... --install`), and `install` automatically bundles them into Antigravity and Qoder plugins.
  - Index external `agents/`, `skills/`, and `tools/` directories from any AI tool via `add_ai_source` with `source_type: "agent" | "skill" | "tool"`.
- **Zero External Python Dependencies**: Pure Python 3.10+ standard library (uses system `zstd` for `.jsonl.zstd` files).

## Quick Start

```bash
# Install MCP & plugin integrations (including agents/, skills/, tools/) for Antigravity, Qoder, and DeepSeek Harness
python3 src/ai_memory_search/cli.py install --target all

# Search across all AI tools from the terminal
python3 src/ai_memory_search/cli.py search "wifi driver"

# List recent sessions across all tools
python3 src/ai_memory_search/cli.py recent --limit 10
```

## Managing `agents/`, `skills/`, and `tools/` Folders in the Repo

```bash
# List files in agents/, skills/, and tools/
ai-memory-search assets list

# Add a new agent, skill, or tool file/folder and sync to Antigravity & Qoder plugins
ai-memory-search assets add --kind agent --path ./my-agent.md --install
ai-memory-search assets add --kind skill --path ./my-skill-dir --install
ai-memory-search assets add --kind tool --path ./my-tool.py --install
```

## MCP Tools

| Tool | Purpose |
| :--- | :--- |
| `search_memory` | Full-text BM25 search across all or selected AI tools (`tools`, `source_types`, `workspace`, `since`, `until`, `limit`). |
| `get_memory_item` | Retrieve full text and metadata for a `doc_id` (paginated via `offset` and `max_chars`). |
| `list_recent_sessions` | List the most recently updated memories, sessions, and artifacts. |
| `list_ai_sources` | Show all registered AI sources, disk paths, formats, and indexed document counts. |
| `add_ai_source` | Register a new AI tool (or separate memory, session, agent, skill, or tool folder) by providing `tool` and `paths`. |
| `remove_ai_source` | Remove a registered source and purge its indexed entries. |
| `reindex_memories` | Run an incremental or forced full re-index. |

## Adding More AI Tools to Search

### Via MCP (ask any connected AI)
> "Add my Claude Code sessions at `~/.claude/projects` as tool `claude-code` to `ai-memory-search`."

The agent calls `add_ai_source`:
```json
{
  "tool": "claude-code",
  "paths": ["~/.claude/projects"],
  "source_type": "session",
  "format": "auto"
}
```

### Via CLI
```bash
ai-memory-search sources add \
  --tool strata \
  --type session \
  --format dsh_zstd_jsonl \
  --path ~/.strata/data/agent/home/sessions
```

### Supported Formats
- `auto` (detects `.md`/`.txt`/`.py`/`.sh`/`.json`/`.jsonl`/`.jsonl.zstd`/`.db`/`.sqlite` automatically)
- `dsh_zstd_jsonl`
- `qoder_jsonl`
- `qoder_sqlite`
- `qoder_memory_db`
- `antigravity_db`
- `markdown_dir`
- `text_dir`
- `generic_jsonl`
- `generic_json`
- `generic_sqlite`

## Environment Variables

- `AI_MEMORY_SEARCH_CONFIG`: Override config path (default `~/.config/ai-memory-search-mcp/sources.json`).
- `AI_MEMORY_SEARCH_DB`: Override index DB path (default `~/.cache/ai-memory-search-mcp/index.db`).
