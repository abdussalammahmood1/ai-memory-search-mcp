"""Parsers for DeepSeek, Qoder, Antigravity, and extensible custom AI sources."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .config import SourceConfig

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".system_generated"}
TEXT_EXTENSIONS = {
    ".md",
    ".markdown",
    ".txt",
    ".rst",
    ".log",
    ".yaml",
    ".yml",
    ".py",
    ".sh",
    ".ts",
    ".js",
    ".toml",
}
DB_EXTENSIONS = {".db", ".sqlite", ".sqlite3"}
MAX_TEXT_FILE_BYTES = 2 * 1024 * 1024  # 2 MiB guard for arbitrary text files
MAX_DOC_CHARS = 250_000


@dataclass
class ParsedDocument:
    """Normalized searchable memory, session, or artifact record."""

    doc_id: str
    source_id: str
    tool: str
    source_type: str
    title: str
    workspace: str
    created_at: str
    updated_at: str
    file_path: str
    file_mtime: float
    file_size: int
    user_text: str
    assistant_text: str
    metadata: dict[str, Any] = field(default_factory=dict)


def normalize_timestamp(value: Any, fallback_mtime: float | None = None) -> str:
    """Convert epoch seconds/ms or ISO strings into normalized UTC ISO-8601."""
    if value is not None and value != "":
        if isinstance(value, (int, float)):
            ts = float(value)
            if ts > 1e12:
                ts /= 1000.0
            if ts > 0:
                return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        elif isinstance(value, str):
            raw = value.strip()
            if raw.isdigit():
                return normalize_timestamp(int(raw), fallback_mtime)
            # Handle SQLite/Go timestamps like "2026-12-02 07:04:30.237681037+00:00"
            cleaned = raw.replace("Z", "+00:00")
            cleaned = re.sub(r"(\.\d{6})\d+", r"\1", cleaned)
            try:
                dt = datetime.fromisoformat(cleaned)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                else:
                    dt = dt.astimezone(timezone.utc)
                return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                pass
    if fallback_mtime is not None and fallback_mtime > 0:
        return datetime.fromtimestamp(fallback_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ""


def file_signature(path: Path) -> tuple[float, int]:
    """Return (mtime, size) including SQLite -wal file if present."""
    try:
        st = path.stat()
    except OSError:
        return (0.0, 0)
    mtime = st.st_mtime
    size = st.st_size
    wal = Path(f"{path}-wal")
    if wal.exists():
        try:
            wst = wal.stat()
            mtime = max(mtime, wst.st_mtime)
            size += wst.st_size
        except OSError:
            pass
    return (mtime, size)


def open_sqlite_readonly(path: Path) -> tuple[sqlite3.Connection, Path | None]:
    """Open a SQLite DB read-only; fall back to temp snapshot if WAL/locking prevents direct read."""
    uri = f"file:{path.as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        return conn, None
    except sqlite3.Error:
        tmp_dir = Path(tempfile.mkdtemp(prefix="ai-mem-sqlite-"))
        dst = tmp_dir / path.name
        shutil.copy2(path, dst)
        for suffix in ("-wal", "-shm"):
            side = Path(f"{path}{suffix}")
            if side.exists():
                shutil.copy2(side, Path(f"{dst}{suffix}"))
        conn = sqlite3.connect(str(dst), timeout=2.0)
        return conn, tmp_dir


def close_sqlite_readonly(conn: sqlite3.Connection, tmp_dir: Path | None) -> None:
    """Close SQLite connection and remove temporary snapshot directory if created."""
    try:
        conn.close()
    finally:
        if tmp_dir and tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)


def _truncate(text: str, limit: int = MAX_DOC_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...[truncated]"


def _extract_text_from_content(content: Any) -> str:
    """Extract readable text from string or list-of-blocks message content."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, dict):
        if "text" in content and isinstance(content["text"], str):
            return content["text"].strip()
        if "content" in content:
            return _extract_text_from_content(content["content"])
        return ""
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item.strip())
            elif isinstance(item, dict):
                item_type = item.get("type")
                if item_type in (None, "text", "output_text", "input_text") and isinstance(
                    item.get("text"), str
                ):
                    parts.append(item["text"].strip())
                elif "content" in item and item_type not in ("thinking", "reasoning", "tool_use"):
                    nested = _extract_text_from_content(item["content"])
                    if nested:
                        parts.append(nested)
        return "\n".join(p for p in parts if p)
    return ""


def _read_jsonl_lines(path: Path) -> list[str]:
    """Read lines from plain .jsonl or .jsonl.zstd."""
    if path.suffix in (".zst", ".zstd") or path.name.endswith(".jsonl.zstd"):
        proc = subprocess.run(
            ["zstd", "-dc", str(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"zstd failed on {path}: {proc.stderr.strip()}")
        return proc.stdout.splitlines()
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Extract simple key: value YAML frontmatter if present."""
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        return {}, text
    end_idx = None
    for idx in range(1, min(len(lines), 40)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text
    meta: dict[str, str] = {}
    for line in lines[1:end_idx]:
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip("'\"")
    body = "\n".join(lines[end_idx + 1 :]).lstrip()
    return meta, body


def _discover_files(source: SourceConfig, default_glob: str | None = None) -> list[Path]:
    """Resolve matching files from source.paths and optional glob."""
    pattern = source.glob or default_glob
    exclude = set(source.options.get("exclude_dirs", [])) | SKIP_DIRS
    found: list[Path] = []
    seen: set[Path] = set()

    for base in source.expanded_paths():
        if not base.exists():
            continue
        if base.is_file():
            if base not in seen:
                seen.add(base)
                found.append(base)
            continue
        iterator = base.glob(pattern) if pattern else base.rglob("*")
        for item in iterator:
            if not item.is_file():
                continue
            if any(part in exclude for part in item.relative_to(base).parts[:-1]):
                continue
            if item not in seen:
                seen.add(item)
                found.append(item)
    return sorted(found)


def parse_dsh_session_file(path: Path, source: SourceConfig) -> ParsedDocument | None:
    """Parse a DeepSeek Harness session.v4.jsonl(.zstd) file."""
    mtime, size = file_signature(path)
    lines = _read_jsonl_lines(path)
    session_id = path.parent.name if path.name.startswith("session.") else path.stem
    title = ""
    cwd = ""
    model = ""
    created_raw: Any = None
    latest_raw: Any = None
    user_msgs: list[str] = []
    asst_msgs: list[str] = []

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        rec_type = obj.get("type")
        if obj.get("time"):
            latest_raw = obj["time"]

        if rec_type == "session":
            session_id = str(obj.get("id") or session_id)
            cwd = str(obj.get("cwd") or cwd)
            created_raw = obj.get("createdAt") or created_raw
        elif rec_type == "session/title":
            t = obj.get("data", {}).get("title")
            if isinstance(t, str) and t.strip():
                title = t.strip()
        elif rec_type == "request/context":
            m = obj.get("data", {}).get("model")
            if isinstance(m, str) and m:
                model = m
        elif rec_type == "user/message":
            data = obj.get("data", {})
            src_kind = (data.get("source") or {}).get("kind")
            if src_kind not in ("user", None, ""):
                continue
            txt = _extract_text_from_content(data.get("content"))
            if txt and not txt.startswith("<system-reminder>"):
                user_msgs.append(txt)
        elif rec_type == "assistant/message":
            msg = obj.get("data", {}).get("message", {})
            txt = _extract_text_from_content(msg.get("content"))
            if txt:
                asst_msgs.append(txt)

    if not (user_msgs or asst_msgs or title):
        return None

    if not title:
        title = (user_msgs[0].splitlines()[0][:90] if user_msgs else session_id)

    created_at = normalize_timestamp(created_raw, mtime)
    updated_at = normalize_timestamp(latest_raw, mtime)
    return ParsedDocument(
        doc_id=f"{source.source_id}:{session_id}",
        source_id=source.source_id,
        tool=source.tool,
        source_type=source.source_type,
        title=title,
        workspace=cwd,
        created_at=created_at,
        updated_at=updated_at,
        file_path=str(path),
        file_mtime=mtime,
        file_size=size,
        user_text=_truncate("\n\n".join(user_msgs)),
        assistant_text=_truncate("\n\n".join(asst_msgs)),
        metadata={"session_id": session_id, "model": model},
    )


def parse_qoder_jsonl_file(path: Path, source: SourceConfig) -> ParsedDocument | None:
    """Parse a Qoder project .jsonl transcript file."""
    mtime, size = file_signature(path)
    session_id = path.stem
    cwd = ""
    model = ""
    created_raw: Any = None
    latest_raw: Any = None
    user_msgs: list[str] = []
    asst_msgs: list[str] = []

    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue

        rec_type = obj.get("type")
        if obj.get("timestamp"):
            if created_raw is None:
                created_raw = obj["timestamp"]
            latest_raw = obj["timestamp"]
        if obj.get("cwd") and not cwd:
            cwd = str(obj["cwd"])
        if obj.get("sessionId"):
            session_id = str(obj["sessionId"])
        if rec_type == "runtime-config" and obj.get("model"):
            model = str(obj["model"])
        elif rec_type == "user":
            origin_kind = (obj.get("origin") or {}).get("kind")
            if origin_kind and origin_kind not in ("human", "user"):
                continue
            txt = _extract_text_from_content((obj.get("message") or {}).get("content"))
            if txt:
                user_msgs.append(txt)
        elif rec_type == "assistant":
            msg = obj.get("message") or {}
            if msg.get("model"):
                model = str(msg["model"])
            txt = _extract_text_from_content(msg.get("content"))
            if txt:
                asst_msgs.append(txt)

    if not (user_msgs or asst_msgs):
        return None

    title = user_msgs[0].splitlines()[0][:90] if user_msgs else session_id
    return ParsedDocument(
        doc_id=f"{source.source_id}:{session_id}",
        source_id=source.source_id,
        tool=source.tool,
        source_type=source.source_type,
        title=title,
        workspace=cwd,
        created_at=normalize_timestamp(created_raw, mtime),
        updated_at=normalize_timestamp(latest_raw, mtime),
        file_path=str(path),
        file_mtime=mtime,
        file_size=size,
        user_text=_truncate("\n\n".join(user_msgs)),
        assistant_text=_truncate("\n\n".join(asst_msgs)),
        metadata={"session_id": session_id, "model": model},
    )


def parse_markdown_file(path: Path, source: SourceConfig) -> ParsedDocument | None:
    """Parse a Markdown or plain-text memory/artifact file."""
    mtime, size = file_signature(path)
    if size > MAX_TEXT_FILE_BYTES:
        return None
    raw = path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return None

    meta, body = _parse_frontmatter(raw)
    title = meta.get("name") or meta.get("title") or ""
    if not title:
        for line in body.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                title = stripped.lstrip("#").strip()
                break
    if not title:
        title = path.stem

    description = meta.get("description", "")
    full_body = f"{description}\n\n{body}".strip() if description else body

    # For Antigravity brain/<conversation_id>/<file>.md, record conversation folder as workspace hint
    rel_id = str(path)
    workspace = ""
    for base in source.expanded_paths():
        try:
            rel = path.relative_to(base)
            rel_id = rel.as_posix()
            if len(rel.parts) >= 2:
                workspace = rel.parts[0]
            break
        except ValueError:
            continue

    iso_ts = normalize_timestamp(None, mtime)
    return ParsedDocument(
        doc_id=f"{source.source_id}:{rel_id}",
        source_id=source.source_id,
        tool=source.tool,
        source_type=source.source_type,
        title=title,
        workspace=workspace,
        created_at=iso_ts,
        updated_at=iso_ts,
        file_path=str(path),
        file_mtime=mtime,
        file_size=size,
        user_text="",
        assistant_text=_truncate(full_body),
        metadata={"frontmatter": meta} if meta else {},
    )


def parse_generic_jsonl_file(path: Path, source: SourceConfig) -> ParsedDocument | None:
    """Parse an arbitrary .jsonl or .jsonl.zstd session/memory log."""
    mtime, size = file_signature(path)
    lines = _read_jsonl_lines(path)
    user_field = source.options.get("user_field")
    asst_field = source.options.get("assistant_field")
    title = ""
    cwd = ""
    created_raw: Any = None
    latest_raw: Any = None
    user_msgs: list[str] = []
    asst_msgs: list[str] = []

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        ts = obj.get("timestamp") or obj.get("time") or obj.get("created_at") or obj.get("createdAt")
        if ts:
            if created_raw is None:
                created_raw = ts
            latest_raw = ts
        if not cwd:
            cwd = str(obj.get("cwd") or obj.get("workspace") or obj.get("project") or "")
        if not title and isinstance(obj.get("title"), str):
            title = obj["title"].strip()

        if user_field and user_field in obj:
            txt = _extract_text_from_content(obj[user_field])
            if txt:
                user_msgs.append(txt)
        if asst_field and asst_field in obj:
            txt = _extract_text_from_content(obj[asst_field])
            if txt:
                asst_msgs.append(txt)
        if user_field or asst_field:
            continue

        msg = obj.get("message") if isinstance(obj.get("message"), dict) else obj
        role = str(msg.get("role") or obj.get("role") or obj.get("type") or "").lower()
        content = msg.get("content") if "content" in msg else obj.get("text") or obj.get("body")
        txt = _extract_text_from_content(content)
        if not txt:
            continue
        if "user" in role or "human" in role:
            user_msgs.append(txt)
        elif "assistant" in role or "model" in role or "agent" in role:
            asst_msgs.append(txt)
        elif role not in ("system", "hook", "tool"):
            asst_msgs.append(txt)

    if not (user_msgs or asst_msgs or title):
        return None
    if not title:
        title = user_msgs[0].splitlines()[0][:90] if user_msgs else path.stem

    return ParsedDocument(
        doc_id=f"{source.source_id}:{path}",
        source_id=source.source_id,
        tool=source.tool,
        source_type=source.source_type,
        title=title,
        workspace=cwd,
        created_at=normalize_timestamp(created_raw, mtime),
        updated_at=normalize_timestamp(latest_raw, mtime),
        file_path=str(path),
        file_mtime=mtime,
        file_size=size,
        user_text=_truncate("\n\n".join(user_msgs)),
        assistant_text=_truncate("\n\n".join(asst_msgs)),
    )


def parse_generic_json_file(path: Path, source: SourceConfig) -> list[ParsedDocument]:
    """Parse a JSON file containing a conversation, memory list, or key-value map."""
    mtime, size = file_signature(path)
    if size > MAX_TEXT_FILE_BYTES:
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError:
        return []

    docs: list[ParsedDocument] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict) and isinstance(data.get("messages"), list):
        items = [data]
    elif isinstance(data, dict):
        items = [
            {"id": k, **(v if isinstance(v, dict) else {"content": v})}
            for k, v in data.items()
        ]
    else:
        return []

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        user_msgs: list[str] = []
        asst_msgs: list[str] = []
        if isinstance(item.get("messages"), list):
            for m in item["messages"]:
                if not isinstance(m, dict):
                    continue
                role = str(m.get("role", "")).lower()
                txt = _extract_text_from_content(m.get("content") or m.get("text"))
                if not txt:
                    continue
                if "user" in role or "human" in role:
                    user_msgs.append(txt)
                else:
                    asst_msgs.append(txt)
        else:
            txt = _extract_text_from_content(
                item.get("content") or item.get("text") or item.get("body") or item.get("summary")
            )
            if not txt:
                txt = json.dumps(item, ensure_ascii=False)
            asst_msgs.append(txt)

        if not (user_msgs or asst_msgs):
            continue
        item_id = str(item.get("id") or item.get("sessionId") or idx)
        title = str(item.get("title") or item.get("name") or f"{path.stem} #{item_id}")[:120]
        ts = normalize_timestamp(
            item.get("updated_at") or item.get("updatedAt") or item.get("created_at") or item.get("createdAt"),
            mtime,
        )
        docs.append(
            ParsedDocument(
                doc_id=f"{source.source_id}:{path.name}:{item_id}",
                source_id=source.source_id,
                tool=source.tool,
                source_type=source.source_type,
                title=title,
                workspace=str(item.get("cwd") or item.get("workspace") or ""),
                created_at=ts,
                updated_at=ts,
                file_path=str(path),
                file_mtime=mtime,
                file_size=size,
                user_text=_truncate("\n\n".join(user_msgs)),
                assistant_text=_truncate("\n\n".join(asst_msgs)),
            )
        )
    return docs


def parse_qoder_sqlite_db(path: Path, source: SourceConfig) -> list[ParsedDocument]:
    """Parse Qoder desktop main.sqlite chat_sessions & chat_session_messages."""
    mtime, size = file_signature(path)
    conn, tmp_dir = open_sqlite_readonly(path)
    docs: list[ParsedDocument] = []
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "chat_sessions" not in tables or "chat_session_messages" not in tables:
            return []

        sessions = conn.execute(
            "SELECT session_id, title, cwd, model, created_at, updated_at FROM chat_sessions"
        ).fetchall()

        msg_rows = conn.execute(
            "SELECT session_id, role, payload_json FROM chat_session_messages "
            "WHERE role IN ('user', 'assistant') AND (subtype IS NULL OR subtype = '') "
            "ORDER BY session_id, sequence"
        ).fetchall()

        grouped_user: dict[str, list[str]] = {}
        grouped_asst: dict[str, list[str]] = {}
        for sid, role, payload_json in msg_rows:
            try:
                payload = json.loads(payload_json)
            except (TypeError, json.JSONDecodeError):
                continue
            txt = _extract_text_from_content(payload.get("parts") or payload.get("content"))
            if not txt:
                continue
            if role == "user":
                grouped_user.setdefault(sid, []).append(txt)
            else:
                grouped_asst.setdefault(sid, []).append(txt)

        for sid, title, cwd, model, created_at, updated_at in sessions:
            u_list = grouped_user.get(sid, [])
            a_list = grouped_asst.get(sid, [])
            if not (u_list or a_list or title):
                continue
            docs.append(
                ParsedDocument(
                    doc_id=f"{source.source_id}:{sid}",
                    source_id=source.source_id,
                    tool=source.tool,
                    source_type=source.source_type,
                    title=str(title or (u_list[0].splitlines()[0][:90] if u_list else sid)),
                    workspace=str(cwd or ""),
                    created_at=normalize_timestamp(created_at, mtime),
                    updated_at=normalize_timestamp(updated_at, mtime),
                    file_path=str(path),
                    file_mtime=mtime,
                    file_size=size,
                    user_text=_truncate("\n\n".join(u_list)),
                    assistant_text=_truncate("\n\n".join(a_list)),
                    metadata={"session_id": sid, "model": model or ""},
                )
            )
    finally:
        close_sqlite_readonly(conn, tmp_dir)
    return docs


def parse_qoder_memory_db(path: Path, source: SourceConfig) -> list[ParsedDocument]:
    """Parse Qoder long_term_memory table in memory.db."""
    mtime, size = file_signature(path)
    conn, tmp_dir = open_sqlite_readonly(path)
    docs: list[ParsedDocument] = []
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "long_term_memory" not in tables:
            return []
        rows = conn.execute(
            "SELECT id, title, content, keywords, category, scope, status, created_at, updated_at "
            "FROM long_term_memory"
        ).fetchall()
        for mid, title, content, keywords, category, scope, status, created_at, updated_at in rows:
            if not (title or content):
                continue
            body = content or ""
            if keywords:
                body = f"{body}\n\nKeywords: {keywords}"
            docs.append(
                ParsedDocument(
                    doc_id=f"{source.source_id}:{mid}",
                    source_id=source.source_id,
                    tool=source.tool,
                    source_type=source.source_type,
                    title=str(title or mid),
                    workspace=str(scope or ""),
                    created_at=normalize_timestamp(created_at, mtime),
                    updated_at=normalize_timestamp(updated_at, mtime),
                    file_path=str(path),
                    file_mtime=mtime,
                    file_size=size,
                    user_text="",
                    assistant_text=_truncate(body),
                    metadata={"category": category or "", "status": status or ""},
                )
            )
    finally:
        close_sqlite_readonly(conn, tmp_dir)
    return docs


def parse_antigravity_db(path: Path, source: SourceConfig) -> list[ParsedDocument]:
    """Parse Antigravity conversation_summaries.db (summaries + conversations_fts)."""
    mtime, size = file_signature(path)
    conn, tmp_dir = open_sqlite_readonly(path)
    docs: list[ParsedDocument] = []
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        summaries: dict[str, tuple[str, str, str, int]] = {}
        if "conversation_summaries" in tables:
            for cid, title, workspace_uris, last_mod, step_count in conn.execute(
                "SELECT conversation_id, title, workspace_uris, last_modified_time, step_count "
                "FROM conversation_summaries"
            ):
                summaries[cid] = (title or "", workspace_uris or "", last_mod or "", int(step_count or 0))

        user_chunks: dict[str, list[str]] = {}
        agent_chunks: dict[str, list[str]] = {}
        fts_meta: dict[str, tuple[str, str, str]] = {}
        if "conversations_fts" in tables:
            for cid, title, ws, proj, u_body, a_body, last_mod in conn.execute(
                "SELECT conversation_id, title, workspace, project, user_body, agent_body, last_modified_time "
                "FROM conversations_fts ORDER BY conversation_id, chunk_index"
            ):
                if u_body:
                    user_chunks.setdefault(cid, []).append(u_body.strip())
                if a_body:
                    agent_chunks.setdefault(cid, []).append(a_body.strip())
                prev = fts_meta.get(cid, ("", "", ""))
                fts_meta[cid] = (
                    prev[0] or (title or ""),
                    prev[1] or (ws or proj or ""),
                    prev[2] or (last_mod or ""),
                )

        all_ids = sorted(set(summaries) | set(fts_meta))
        for cid in all_ids:
            sum_title, sum_ws, sum_mod, steps = summaries.get(cid, ("", "", "", 0))
            fts_title, fts_ws, fts_mod = fts_meta.get(cid, ("", "", ""))
            title = sum_title or fts_title or cid
            workspace = sum_ws or fts_ws
            updated = normalize_timestamp(sum_mod or fts_mod, mtime)
            u_text = "\n\n".join(user_chunks.get(cid, []))
            a_text = "\n\n".join(agent_chunks.get(cid, []))
            if not (title or u_text or a_text):
                continue
            docs.append(
                ParsedDocument(
                    doc_id=f"{source.source_id}:{cid}",
                    source_id=source.source_id,
                    tool=source.tool,
                    source_type=source.source_type,
                    title=title,
                    workspace=workspace,
                    created_at=updated,
                    updated_at=updated,
                    file_path=str(path),
                    file_mtime=mtime,
                    file_size=size,
                    user_text=_truncate(u_text),
                    assistant_text=_truncate(a_text),
                    metadata={"conversation_id": cid, "step_count": steps},
                )
            )
    finally:
        close_sqlite_readonly(conn, tmp_dir)
    return docs


def parse_generic_sqlite_db(path: Path, source: SourceConfig) -> list[ParsedDocument]:
    """Parse an arbitrary SQLite DB by inspecting configured or text-bearing tables."""
    mtime, size = file_signature(path)
    conn, tmp_dir = open_sqlite_readonly(path)
    docs: list[ParsedDocument] = []
    try:
        tables = [
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if not r[0].startswith("sqlite_") and "_fts_" not in r[0]
        ]
        target_table = source.options.get("table")
        if target_table and target_table in tables:
            tables = [target_table]

        explicit_cols = source.options.get("text_columns")
        title_col = source.options.get("title_column")

        for table in tables:
            col_info = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
            col_names = [c[1] for c in col_info]
            if explicit_cols:
                text_cols = [c for c in explicit_cols if c in col_names]
            else:
                text_cols = [
                    c[1]
                    for c in col_info
                    if not c[2] or any(t in c[2].upper() for t in ("TEXT", "CHAR", "CLOB", "JSON"))
                ]
            if not text_cols:
                continue

            selected = ", ".join(f'"{c}"' for c in col_names)
            for row_idx, row in enumerate(conn.execute(f'SELECT {selected} FROM "{table}" LIMIT 2000')):
                row_map = dict(zip(col_names, row))
                parts = [str(row_map[c]).strip() for c in text_cols if row_map.get(c)]
                if not parts:
                    continue
                row_id = row_map.get("id") or row_map.get("uuid") or row_idx
                title = (
                    str(row_map[title_col])
                    if title_col and row_map.get(title_col)
                    else str(row_map.get("title") or row_map.get("name") or f"{table} #{row_id}")
                )[:120]
                ts = normalize_timestamp(
                    row_map.get("updated_at")
                    or row_map.get("created_at")
                    or row_map.get("timestamp"),
                    mtime,
                )
                docs.append(
                    ParsedDocument(
                        doc_id=f"{source.source_id}:{path.name}:{table}:{row_id}",
                        source_id=source.source_id,
                        tool=source.tool,
                        source_type=source.source_type,
                        title=title,
                        workspace=str(row_map.get("cwd") or row_map.get("workspace") or ""),
                        created_at=ts,
                        updated_at=ts,
                        file_path=str(path),
                        file_mtime=mtime,
                        file_size=size,
                        user_text="",
                        assistant_text=_truncate("\n\n".join(parts)),
                        metadata={"table": table},
                    )
                )
    finally:
        close_sqlite_readonly(conn, tmp_dir)
    return docs


def _detect_format_for_file(path: Path) -> str:
    """Infer the best parser format for an individual file."""
    name = path.name.lower()
    if name.endswith(".jsonl.zstd") or name.endswith(".jsonl.zst"):
        return "dsh_zstd_jsonl"
    if name.endswith(".jsonl"):
        return "generic_jsonl"
    if name.endswith(".json"):
        return "generic_json"
    if path.suffix.lower() in DB_EXTENSIONS:
        conn, tmp_dir = open_sqlite_readonly(path)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "conversation_summaries" in tables or "conversations_fts" in tables:
                return "antigravity_db"
            if "chat_sessions" in tables and "chat_session_messages" in tables:
                return "qoder_sqlite"
            if "long_term_memory" in tables:
                return "qoder_memory_db"
            return "generic_sqlite"
        finally:
            close_sqlite_readonly(conn, tmp_dir)
    if path.suffix.lower() in TEXT_EXTENSIONS:
        return "markdown_dir"
    return ""


SINGLE_DOC_PARSERS: dict[str, Callable[[Path, SourceConfig], ParsedDocument | None]] = {
    "dsh_zstd_jsonl": parse_dsh_session_file,
    "qoder_jsonl": parse_qoder_jsonl_file,
    "markdown_dir": parse_markdown_file,
    "text_dir": parse_markdown_file,
    "generic_jsonl": parse_generic_jsonl_file,
}

MULTI_DOC_PARSERS: dict[str, Callable[[Path, SourceConfig], list[ParsedDocument]]] = {
    "qoder_sqlite": parse_qoder_sqlite_db,
    "qoder_memory_db": parse_qoder_memory_db,
    "antigravity_db": parse_antigravity_db,
    "generic_json": parse_generic_json_file,
    "generic_sqlite": parse_generic_sqlite_db,
}

DEFAULT_GLOBS: dict[str, str] = {
    "dsh_zstd_jsonl": "**/*.jsonl*",
    "qoder_jsonl": "**/*.jsonl",
    "markdown_dir": "**/*.md",
    "generic_jsonl": "**/*.jsonl*",
    "generic_json": "**/*.json",
}


def discover_source_files(source: SourceConfig) -> list[Path]:
    """List candidate files for a source without parsing their contents."""
    return _discover_files(source, DEFAULT_GLOBS.get(source.format))


def parse_file_for_source(path: Path, source: SourceConfig) -> list[ParsedDocument]:
    """Parse one file according to source.format (or auto-detect)."""
    fmt = source.format
    if fmt == "auto":
        fmt = _detect_format_for_file(path)
        if not fmt:
            return []

    if fmt in SINGLE_DOC_PARSERS:
        doc = SINGLE_DOC_PARSERS[fmt](path, source)
        return [doc] if doc is not None else []
    if fmt in MULTI_DOC_PARSERS:
        return MULTI_DOC_PARSERS[fmt](path, source)
    raise ValueError(f"Unsupported source format: {fmt!r}")
