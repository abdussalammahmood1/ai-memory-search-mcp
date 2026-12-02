# Tools Folder

This folder holds standalone helper scripts and tool files distributed alongside `ai-memory-search-mcp`.

- `quick_search.py` — Standalone script to query the cross-AI memory index and print JSON or readable text.
- `register_custom_folders.py` — Helper script to register separate `agents/`, `skills/`, `tools/`, `memory/`, or `session/` folders from any AI tool into `ai-memory-search`.

## Adding More Tool Files

Place additional `.py`, `.sh`, `.json`, or `.md` tool files into this `tools/` folder (or run `ai-memory-search assets add --kind tool --path <file>`), then run `ai-memory-search install --target all` to sync them to installed plugins.
