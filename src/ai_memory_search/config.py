"""Configuration and extensible AI source registry."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SUPPORTED_FORMATS = (
    "auto",
    "dsh_zstd_jsonl",
    "qoder_jsonl",
    "qoder_sqlite",
    "qoder_memory_db",
    "antigravity_db",
    "markdown_dir",
    "text_dir",
    "generic_jsonl",
    "generic_json",
    "generic_sqlite",
)

SUPPORTED_SOURCE_TYPES = ("memory", "session", "artifact", "agent", "skill", "tool", "mixed")


@dataclass
class SourceConfig:
    """Configuration for a single AI memory or session source."""

    source_id: str
    tool: str
    source_type: str = "mixed"
    format: str = "auto"
    paths: list[str] = field(default_factory=list)
    glob: str | None = None
    enabled: bool = True
    description: str = ""
    options: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> SourceConfig:
        """Create a SourceConfig from a JSON dictionary."""
        return cls(
            source_id=str(raw["source_id"]),
            tool=str(raw["tool"]).strip().lower(),
            source_type=str(raw.get("source_type", "mixed")),
            format=str(raw.get("format", "auto")),
            paths=[str(p) for p in raw.get("paths", [])],
            glob=raw.get("glob"),
            enabled=bool(raw.get("enabled", True)),
            description=str(raw.get("description", "")),
            options=dict(raw.get("options") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return asdict(self)

    def expanded_paths(self) -> list[Path]:
        """Return resolved Path objects with ~ and env vars expanded."""
        resolved: list[Path] = []
        for raw_path in self.paths:
            expanded = os.path.expandvars(os.path.expanduser(raw_path))
            resolved.append(Path(expanded))
        return resolved


def get_config_path() -> Path:
    """Return the path to sources.json."""
    env_path = os.environ.get("AI_MEMORY_SEARCH_CONFIG")
    if env_path:
        return Path(os.path.expanduser(env_path))
    return Path.home() / ".config" / "ai-memory-search-mcp" / "sources.json"


def get_db_path() -> Path:
    """Return the path to the SQLite FTS5 index database."""
    env_path = os.environ.get("AI_MEMORY_SEARCH_DB")
    if env_path:
        return Path(os.path.expanduser(env_path))
    return Path.home() / ".cache" / "ai-memory-search-mcp" / "index.db"


def slugify_id(value: str) -> str:
    """Normalize a string into a safe lowercase source_id slug."""
    slug = re.sub(r"[^a-z0-9_-]+", "-", value.strip().lower()).strip("-")
    return slug or "custom-source"


def build_default_sources(home: Path | None = None) -> list[SourceConfig]:
    """Build default source definitions for DeepSeek, Qoder, and Antigravity."""
    base = home or Path.home()
    candidates = [
        SourceConfig(
            source_id="deepseek-sessions",
            tool="deepseek",
            source_type="session",
            format="dsh_zstd_jsonl",
            paths=[str(base / ".dsh" / "sessions")],
            glob="**/session*.jsonl*",
            enabled=True,
            description="DeepSeek Harness compressed session transcripts (~/.dsh/sessions)",
        ),
        SourceConfig(
            source_id="qoder-memory-md",
            tool="qoder",
            source_type="memory",
            format="markdown_dir",
            paths=[str(base / ".qoder" / "memory")],
            glob="**/*.md",
            enabled=True,
            description="Qoder Markdown long-term memory files (~/.qoder/memory)",
        ),
        SourceConfig(
            source_id="qoder-memory-db",
            tool="qoder",
            source_type="memory",
            format="qoder_memory_db",
            paths=[str(base / ".qoder" / "memories" / "db" / "memory.db")],
            enabled=True,
            description="Qoder SQLite long-term memory database (~/.qoder/memories/db/memory.db)",
        ),
        SourceConfig(
            source_id="qoder-sessions",
            tool="qoder",
            source_type="session",
            format="qoder_sqlite",
            paths=[str(base / ".config" / "com.qoder.app.stable" / "main.sqlite")],
            enabled=True,
            description="Qoder desktop chat sessions and messages (main.sqlite)",
        ),
        SourceConfig(
            source_id="antigravity-conversations",
            tool="antigravity",
            source_type="session",
            format="antigravity_db",
            paths=[str(base / ".gemini" / "antigravity" / "conversation_summaries.db")],
            enabled=True,
            description="Antigravity conversation summaries and FTS archive",
        ),
        SourceConfig(
            source_id="antigravity-brain",
            tool="antigravity",
            source_type="artifact",
            format="markdown_dir",
            paths=[str(base / ".gemini" / "antigravity" / "brain")],
            glob="*/*.md",
            enabled=True,
            description="Antigravity conversation brain artifacts and notes",
        ),
    ]
    return candidates


def load_sources(config_path: Path | None = None, create_if_missing: bool = True) -> list[SourceConfig]:
    """Load configured AI sources from disk, initializing defaults on first run."""
    path = config_path or get_config_path()
    if not path.exists():
        defaults = build_default_sources()
        if create_if_missing:
            save_sources(defaults, path)
        return defaults

    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw.get("sources", []) if isinstance(raw, dict) else raw
    return [SourceConfig.from_dict(item) for item in items]


def save_sources(sources: list[SourceConfig], config_path: Path | None = None) -> Path:
    """Persist configured AI sources to disk."""
    path = config_path or get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "sources": [src.to_dict() for src in sources],
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def add_or_update_source(
    *,
    tool: str,
    paths: list[str],
    source_id: str | None = None,
    source_type: str = "mixed",
    fmt: str = "auto",
    glob: str | None = None,
    description: str = "",
    options: dict[str, Any] | None = None,
    config_path: Path | None = None,
) -> tuple[SourceConfig, bool]:
    """Add a new AI source or update an existing one by source_id.

    Returns (source_config, created_new).
    """
    if fmt not in SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported format {fmt!r}. Supported: {', '.join(SUPPORTED_FORMATS)}")
    if source_type not in SUPPORTED_SOURCE_TYPES:
        raise ValueError(
            f"Unsupported source_type {source_type!r}. Supported: {', '.join(SUPPORTED_SOURCE_TYPES)}"
        )
    cleaned_paths = [str(p).strip() for p in paths if str(p).strip()]
    if not cleaned_paths:
        raise ValueError("At least one memory or session path must be provided.")

    norm_tool = tool.strip().lower()
    if not norm_tool:
        raise ValueError("tool name must not be empty.")

    sources = load_sources(config_path)
    resolved_id = slugify_id(source_id) if source_id else _generate_unique_id(norm_tool, source_type, sources)

    new_cfg = SourceConfig(
        source_id=resolved_id,
        tool=norm_tool,
        source_type=source_type,
        format=fmt,
        paths=cleaned_paths,
        glob=glob,
        enabled=True,
        description=description or f"Custom {norm_tool} {source_type} source",
        options=dict(options or {}),
    )

    for idx, existing in enumerate(sources):
        if existing.source_id == resolved_id:
            sources[idx] = new_cfg
            save_sources(sources, config_path)
            return new_cfg, False

    sources.append(new_cfg)
    save_sources(sources, config_path)
    return new_cfg, True


def _generate_unique_id(tool: str, source_type: str, existing: list[SourceConfig]) -> str:
    base = slugify_id(f"{tool}-{source_type}")
    existing_ids = {s.source_id for s in existing}
    if base not in existing_ids:
        return base
    idx = 2
    while f"{base}-{idx}" in existing_ids:
        idx += 1
    return f"{base}-{idx}"


def remove_source(source_id: str, config_path: Path | None = None) -> bool:
    """Remove a configured source by source_id. Returns True if removed."""
    sources = load_sources(config_path)
    filtered = [s for s in sources if s.source_id != source_id]
    if len(filtered) == len(sources):
        return False
    save_sources(filtered, config_path)
    return True
