"""SQLite FTS5 incremental indexer and search engine for AI memories and sessions."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import SourceConfig, get_config_path, get_db_path, load_sources
from .parsers import ParsedDocument, discover_source_files, file_signature, parse_file_for_source


@dataclass
class SyncStats:
    """Summary of an indexing pass."""

    sources_checked: int = 0
    files_discovered: int = 0
    files_parsed: int = 0
    files_skipped: int = 0
    docs_indexed: int = 0
    total_docs: int = 0
    errors: list[str] = field(default_factory=list)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _build_fts_query(raw_query: str) -> str:
    """Convert a natural-language or boolean query into a safe FTS5 MATCH expression."""
    stripped = raw_query.strip()
    if not stripped:
        return ""

    # Preserve quoted phrases and split remaining tokens safely
    tokens: list[str] = []
    pos = 0
    for match in re.finditer(r'"([^"]+)"|(\S+)', stripped):
        phrase, word = match.group(1), match.group(2)
        if phrase is not None:
            escaped = phrase.replace('"', '""')
            tokens.append(f'"{escaped}"')
        elif word is not None:
            if word.upper() == "OR" and tokens and tokens[-1] != "OR":
                tokens.append("OR")
            else:
                cleaned = word.strip()
                if cleaned:
                    escaped = cleaned.replace('"', '""')
                    tokens.append(f'"{escaped}"')
        pos = match.end()
    _ = pos

    while tokens and tokens[-1] == "OR":
        tokens.pop()
    if not tokens:
        return ""

    parts: list[str] = []
    for tok in tokens:
        if tok == "OR":
            parts.append("OR")
        else:
            if parts and parts[-1] != "OR":
                parts.append("AND")
            parts.append(tok)
    return " ".join(parts)


def _make_like_snippet(text: str, terms: list[str], radius: int = 140) -> str:
    """Extract a readable snippet around the first substring match."""
    if not text:
        return ""
    lower = text.lower()
    hit_idx = -1
    hit_len = 0
    for term in terms:
        idx = lower.find(term.lower())
        if idx != -1 and (hit_idx == -1 or idx < hit_idx):
            hit_idx = idx
            hit_len = len(term)
    if hit_idx == -1:
        return text[: radius * 2].replace("\n", " ").strip()
    start = max(0, hit_idx - radius)
    end = min(len(text), hit_idx + hit_len + radius)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    chunk = text[start:end].replace("\n", " ").strip()
    return f"{prefix}{chunk}{suffix}"


class MemoryIndex:
    """Manages the SQLite FTS5 index across all configured AI tools."""

    def __init__(self, db_path: Path | None = None, config_path: Path | None = None) -> None:
        self.db_path = db_path or get_db_path()
        self.config_path = config_path or get_config_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    file_mtime REAL NOT NULL,
                    file_size INTEGER NOT NULL,
                    user_text TEXT NOT NULL,
                    assistant_text TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    indexed_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source_id);
                CREATE INDEX IF NOT EXISTS idx_documents_tool ON documents(tool);
                CREATE INDEX IF NOT EXISTS idx_documents_updated ON documents(updated_at DESC);

                CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
                    doc_id UNINDEXED,
                    tool,
                    source_type,
                    title,
                    workspace,
                    user_text,
                    assistant_text,
                    tokenize = 'unicode61 remove_diacritics 2'
                );

                CREATE TABLE IF NOT EXISTS indexed_files (
                    source_id TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    file_mtime REAL NOT NULL,
                    file_size INTEGER NOT NULL,
                    PRIMARY KEY (source_id, file_path)
                );
                """
            )

    def sync_sources(
        self,
        *,
        force: bool = False,
        source_ids: list[str] | None = None,
    ) -> SyncStats:
        """Incrementally index new or modified source files and prune removed ones."""
        sources = load_sources(self.config_path)
        enabled_map: dict[str, SourceConfig] = {s.source_id: s for s in sources if s.enabled}
        stats = SyncStats()

        with self._connect() as conn:
            # Remove documents and file entries for disabled or removed sources
            if source_ids is None:
                stale_sources = [
                    r["source_id"]
                    for r in conn.execute("SELECT DISTINCT source_id FROM documents")
                    if r["source_id"] not in enabled_map
                ]
                stale_files = [
                    r["source_id"]
                    for r in conn.execute("SELECT DISTINCT source_id FROM indexed_files")
                    if r["source_id"] not in enabled_map
                ]
                for sid in set(stale_sources) | set(stale_files):
                    self._delete_by_source(conn, sid)

            targets = (
                [enabled_map[sid] for sid in source_ids if sid in enabled_map]
                if source_ids is not None
                else list(enabled_map.values())
            )

            for source in targets:
                stats.sources_checked += 1
                discovered = discover_source_files(source)
                discovered_strs = {str(p) for p in discovered}
                stats.files_discovered += len(discovered)

                # Prune files that vanished from disk for this source
                cached_rows = conn.execute(
                    "SELECT file_path, file_mtime, file_size FROM indexed_files WHERE source_id = ?",
                    (source.source_id,),
                ).fetchall()
                cached_sigs = {
                    r["file_path"]: (float(r["file_mtime"]), int(r["file_size"]))
                    for r in cached_rows
                }
                for gone_path in set(cached_sigs) - discovered_strs:
                    self._delete_by_source_file(conn, source.source_id, gone_path)

                for path in discovered:
                    path_str = str(path)
                    mtime, size = file_signature(path)
                    if not force and cached_sigs.get(path_str) == (mtime, size):
                        stats.files_skipped += 1
                        continue

                    stats.files_parsed += 1
                    try:
                        docs = parse_file_for_source(path, source)
                    except Exception as exc:  # noqa: BLE001
                        stats.errors.append(f"{source.source_id} ({path_str}): {exc}")
                        continue

                    self._delete_by_source_file(conn, source.source_id, path_str)
                    now = _now_iso()
                    for doc in docs:
                        self._upsert_document(conn, doc, now)
                        stats.docs_indexed += 1

                    conn.execute(
                        """
                        INSERT INTO indexed_files (source_id, file_path, file_mtime, file_size)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(source_id, file_path) DO UPDATE SET
                            file_mtime = excluded.file_mtime,
                            file_size = excluded.file_size
                        """,
                        (source.source_id, path_str, mtime, size),
                    )

            stats.total_docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        return stats

    def _delete_by_source(self, conn: sqlite3.Connection, source_id: str) -> None:
        doc_ids = [
            r[0] for r in conn.execute("SELECT doc_id FROM documents WHERE source_id = ?", (source_id,))
        ]
        if doc_ids:
            conn.executemany("DELETE FROM documents_fts WHERE doc_id = ?", [(d,) for d in doc_ids])
        conn.execute("DELETE FROM documents WHERE source_id = ?", (source_id,))
        conn.execute("DELETE FROM indexed_files WHERE source_id = ?", (source_id,))

    def _delete_by_source_file(self, conn: sqlite3.Connection, source_id: str, file_path: str) -> None:
        doc_ids = [
            r[0]
            for r in conn.execute(
                "SELECT doc_id FROM documents WHERE source_id = ? AND file_path = ?",
                (source_id, file_path),
            )
        ]
        if doc_ids:
            conn.executemany("DELETE FROM documents_fts WHERE doc_id = ?", [(d,) for d in doc_ids])
        conn.execute(
            "DELETE FROM documents WHERE source_id = ? AND file_path = ?",
            (source_id, file_path),
        )
        conn.execute(
            "DELETE FROM indexed_files WHERE source_id = ? AND file_path = ?",
            (source_id, file_path),
        )

    def _upsert_document(self, conn: sqlite3.Connection, doc: ParsedDocument, indexed_at: str) -> None:
        conn.execute("DELETE FROM documents_fts WHERE doc_id = ?", (doc.doc_id,))
        conn.execute(
            """
            INSERT INTO documents (
                doc_id, source_id, tool, source_type, title, workspace,
                created_at, updated_at, file_path, file_mtime, file_size,
                user_text, assistant_text, metadata_json, indexed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(doc_id) DO UPDATE SET
                source_id = excluded.source_id,
                tool = excluded.tool,
                source_type = excluded.source_type,
                title = excluded.title,
                workspace = excluded.workspace,
                created_at = excluded.created_at,
                updated_at = excluded.updated_at,
                file_path = excluded.file_path,
                file_mtime = excluded.file_mtime,
                file_size = excluded.file_size,
                user_text = excluded.user_text,
                assistant_text = excluded.assistant_text,
                metadata_json = excluded.metadata_json,
                indexed_at = excluded.indexed_at
            """,
            (
                doc.doc_id,
                doc.source_id,
                doc.tool,
                doc.source_type,
                doc.title,
                doc.workspace,
                doc.created_at,
                doc.updated_at,
                doc.file_path,
                doc.file_mtime,
                doc.file_size,
                doc.user_text,
                doc.assistant_text,
                json.dumps(doc.metadata, ensure_ascii=False),
                indexed_at,
            ),
        )
        conn.execute(
            """
            INSERT INTO documents_fts (
                doc_id, tool, source_type, title, workspace, user_text, assistant_text
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc.doc_id,
                doc.tool,
                doc.source_type,
                doc.title,
                doc.workspace,
                doc.user_text,
                doc.assistant_text,
            ),
        )

    def _build_filters(
        self,
        *,
        tools: list[str] | None = None,
        source_types: list[str] | None = None,
        workspace: str | None = None,
        since: str | None = None,
        until: str | None = None,
        table_alias: str = "d",
    ) -> tuple[list[str], list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if tools:
            norm = [t.strip().lower() for t in tools if t.strip()]
            if norm:
                placeholders = ", ".join("?" for _ in norm)
                clauses.append(f"{table_alias}.tool IN ({placeholders})")
                params.extend(norm)
        if source_types:
            norm_st = [s.strip().lower() for s in source_types if s.strip()]
            if norm_st:
                placeholders = ", ".join("?" for _ in norm_st)
                clauses.append(f"{table_alias}.source_type IN ({placeholders})")
                params.extend(norm_st)
        if workspace:
            clauses.append(f"LOWER({table_alias}.workspace) LIKE ?")
            params.append(f"%{workspace.strip().lower()}%")
        if since:
            clauses.append(f"{table_alias}.updated_at >= ?")
            params.append(since.strip())
        if until:
            clauses.append(f"{table_alias}.updated_at <= ?")
            params.append(until.strip())
        return clauses, params

    def search(
        self,
        query: str,
        *,
        tools: list[str] | None = None,
        source_types: list[str] | None = None,
        workspace: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 15,
        auto_refresh: bool = True,
    ) -> list[dict[str, Any]]:
        """Search indexed memories and sessions using FTS5 BM25 with LIKE fallback."""
        if auto_refresh:
            self.sync_sources(force=False)

        safe_limit = max(1, min(int(limit), 50))
        fts_expr = _build_fts_query(query)
        if not fts_expr:
            return self.list_recent(
                tools=tools,
                source_types=source_types,
                workspace=workspace,
                limit=safe_limit,
                auto_refresh=False,
            )

        filter_clauses, filter_params = self._build_filters(
            tools=tools,
            source_types=source_types,
            workspace=workspace,
            since=since,
            until=until,
        )
        where_extra = (" AND " + " AND ".join(filter_clauses)) if filter_clauses else ""

        sql = f"""
            SELECT
                d.doc_id,
                d.source_id,
                d.tool,
                d.source_type,
                d.title,
                d.workspace,
                d.created_at,
                d.updated_at,
                d.file_path,
                bm25(documents_fts, 0.0, 1.0, 0.5, 4.0, 2.0, 1.5, 1.0) AS rank,
                snippet(documents_fts, 5, '<<', '>>', '...', 24) AS user_snippet,
                snippet(documents_fts, 6, '<<', '>>', '...', 32) AS assistant_snippet
            FROM documents_fts
            JOIN documents d ON d.doc_id = documents_fts.doc_id
            WHERE documents_fts MATCH ? {where_extra}
            ORDER BY rank ASC, d.updated_at DESC
            LIMIT ?
        """
        with self._connect() as conn:
            try:
                rows = conn.execute(sql, [fts_expr, *filter_params, safe_limit]).fetchall()
            except sqlite3.OperationalError:
                rows = []

            if rows:
                return [
                    {
                        "doc_id": r["doc_id"],
                        "source_id": r["source_id"],
                        "tool": r["tool"],
                        "source_type": r["source_type"],
                        "title": r["title"],
                        "workspace": r["workspace"],
                        "created_at": r["created_at"],
                        "updated_at": r["updated_at"],
                        "file_path": r["file_path"],
                        "score": round(-float(r["rank"]), 4),
                        "user_snippet": r["user_snippet"] or "",
                        "assistant_snippet": r["assistant_snippet"] or "",
                    }
                    for r in rows
                ]

            # Substring fallback when FTS tokenization misses exact identifiers or punctuation
            terms = [t for t in re.split(r"\s+", query.strip().strip('"')) if t and t.upper() != "OR"]
            if not terms:
                return []
            like_clauses: list[str] = []
            like_params: list[Any] = []
            for term in terms[:6]:
                pat = f"%{term}%"
                like_clauses.append(
                    "(d.title LIKE ? OR d.workspace LIKE ? OR d.user_text LIKE ? OR d.assistant_text LIKE ?)"
                )
                like_params.extend([pat, pat, pat, pat])

            fallback_sql = f"""
                SELECT
                    d.doc_id, d.source_id, d.tool, d.source_type, d.title, d.workspace,
                    d.created_at, d.updated_at, d.file_path, d.user_text, d.assistant_text
                FROM documents d
                WHERE {" AND ".join(like_clauses)} {where_extra}
                ORDER BY d.updated_at DESC
                LIMIT ?
            """
            fb_rows = conn.execute(fallback_sql, [*like_params, *filter_params, safe_limit]).fetchall()
            return [
                {
                    "doc_id": r["doc_id"],
                    "source_id": r["source_id"],
                    "tool": r["tool"],
                    "source_type": r["source_type"],
                    "title": r["title"],
                    "workspace": r["workspace"],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                    "file_path": r["file_path"],
                    "score": 0.1,
                    "user_snippet": _make_like_snippet(r["user_text"], terms),
                    "assistant_snippet": _make_like_snippet(r["assistant_text"], terms),
                }
                for r in fb_rows
            ]

    def get_item(
        self,
        doc_id: str,
        *,
        offset: int = 0,
        max_chars: int = 12_000,
    ) -> dict[str, Any] | None:
        """Fetch full text and metadata for a specific indexed document."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
        if row is None:
            return None

        sections: list[str] = []
        if row["user_text"]:
            sections.append(f"## User\n{row['user_text']}")
        if row["assistant_text"]:
            sections.append(f"## Assistant / Memory\n{row['assistant_text']}")
        combined = "\n\n".join(sections)
        total_chars = len(combined)
        safe_offset = max(0, int(offset))
        safe_max = max(500, min(int(max_chars), 100_000))
        chunk = combined[safe_offset : safe_offset + safe_max]
        next_offset = safe_offset + len(chunk) if safe_offset + len(chunk) < total_chars else None

        return {
            "doc_id": row["doc_id"],
            "source_id": row["source_id"],
            "tool": row["tool"],
            "source_type": row["source_type"],
            "title": row["title"],
            "workspace": row["workspace"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "file_path": row["file_path"],
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "total_chars": total_chars,
            "offset": safe_offset,
            "next_offset": next_offset,
            "content": chunk,
        }

    def list_recent(
        self,
        *,
        tools: list[str] | None = None,
        source_types: list[str] | None = None,
        workspace: str | None = None,
        limit: int = 20,
        auto_refresh: bool = True,
    ) -> list[dict[str, Any]]:
        """List recent sessions, memories, and artifacts across AI tools."""
        if auto_refresh:
            self.sync_sources(force=False)
        safe_limit = max(1, min(int(limit), 100))
        clauses, params = self._build_filters(
            tools=tools, source_types=source_types, workspace=workspace
        )
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"""
            SELECT
                d.doc_id, d.source_id, d.tool, d.source_type, d.title, d.workspace,
                d.created_at, d.updated_at, d.file_path,
                substr(d.user_text, 1, 180) AS user_preview,
                substr(d.assistant_text, 1, 220) AS assistant_preview
            FROM documents d
            {where_sql}
            ORDER BY d.updated_at DESC
            LIMIT ?
        """
        with self._connect() as conn:
            rows = conn.execute(sql, [*params, safe_limit]).fetchall()
        return [dict(r) for r in rows]

    def source_counts(self) -> dict[str, int]:
        """Return indexed document counts keyed by source_id."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT source_id, COUNT(*) AS cnt FROM documents GROUP BY source_id"
            ).fetchall()
        return {r["source_id"]: int(r["cnt"]) for r in rows}
