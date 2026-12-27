"""Generic structured & unstructured data sources + editable Data Dictionary (`data/state.db` SQLite WAL)."""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import threading
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from infra.config import RuntimeConfig, load_config

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MiB safety cap
MAX_CSV_ROWS = 50_000
CHUNK_TARGET_CHARS = 650

INTERNAL_TABLE_PREFIXES = ("valqora_", "sqlite_")
INTERNAL_TABLES = frozenset({"audit_log", "sync_state"})
IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")

DEFAULT_SEED_DOC_NAME = "operational_policy_guide.md"
DEFAULT_SEED_DOC_CONTENT = """# Operational Policy & Escalation Guide

## Variance & SLA Escalation
Records exceeding their daily tolerance threshold by more than 2x must be escalated to the zone owner within 30 minutes. Human-in-the-loop (HITL) approval is required before marking any critical finding as resolved.

## Provenance & Audit Standards
Every analytical claim returned to operators must cite either **Domain Data** (from validated read-only SQL queries) or **Indexed Documents** (exact filename and section heading). Unverified estimates must never be recorded as operational facts.

## Connector & Refresh Cadence
Uploaded CSV datasets are profiled into the editable Data Dictionary immediately so analysts can annotate column definitions and business aliases. Unstructured policy guides, reports, and SOPs are indexed into searchable citation chunks.
"""


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _sanitize_identifier(raw: str, *, fallback: str = "col") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", str(raw or "").strip().lower()).strip("_")
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"{fallback}_{cleaned}"
    cleaned = cleaned[:48].rstrip("_")
    if not IDENTIFIER_RE.match(cleaned):
        raise ValueError(f"Invalid identifier derived from '{raw}'.")
    return cleaned


def _dedupe_columns(headers: Sequence[str]) -> List[str]:
    seen: Dict[str, int] = {}
    out: List[str] = []
    for idx, raw in enumerate(headers):
        base = _sanitize_identifier(raw or f"col_{idx + 1}", fallback=f"col_{idx + 1}")
        count = seen.get(base, 0)
        seen[base] = count + 1
        col = base if count == 0 else f"{base[:44]}_{count + 1}"
        out.append(col)
    return out


def _infer_sqlite_type(values: Sequence[str]) -> str:
    non_empty = [v.strip() for v in values if v is not None and str(v).strip() != ""]
    if not non_empty:
        return "TEXT"
    all_int = True
    all_real = True
    for v in non_empty[:200]:
        try:
            int(v)
        except ValueError:
            all_int = False
        try:
            float(v)
        except ValueError:
            all_real = False
    if all_int:
        return "INTEGER"
    if all_real:
        return "REAL"
    return "TEXT"


def _coerce_value(val: str, col_type: str) -> Any:
    s = "" if val is None else str(val).strip()
    if s == "":
        return None
    if col_type == "INTEGER":
        try:
            return int(s)
        except ValueError:
            return None
    if col_type == "REAL":
        try:
            return float(s)
        except ValueError:
            return None
    return s


def _docx_element_text(el: ET.Element, ns: Dict[str, str]) -> str:
    """Extract text inside a Word XML element preserving tabs and explicit line breaks."""
    w_ns = f"{{{ns['w']}}}"
    parts: List[str] = []
    for node in el.iter():
        tag = node.tag
        if tag == f"{w_ns}t" and node.text:
            parts.append(node.text)
        elif tag == f"{w_ns}tab":
            parts.append(" ")
        elif tag == f"{w_ns}br":
            parts.append("\n")
    return "".join(parts).strip()


def _extract_docx_text(raw_bytes: bytes) -> List[Tuple[str, str]]:
    """Extract structured headings, paragraphs, and tables from a `.docx` file using Python stdlib only."""
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("Invalid .docx archive: missing word/document.xml")
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    w_ns = f"{{{ns['w']}}}"
    body = root.find("w:body", ns)
    blocks: List[str] = []
    children = list(body) if body is not None else root.findall(".//w:p", ns)

    for child in children:
        if child.tag == f"{w_ns}p":
            line = _docx_element_text(child, ns)
            if not line:
                continue
            style_el = child.find("w:pPr/w:pStyle", ns)
            style_val = (style_el.get(f"{w_ns}val") or "").strip().lower() if style_el is not None else ""
            if style_val in ("title", "heading1", "heading 1"):
                blocks.append(f"# {line}")
            elif style_val in ("subtitle", "heading2", "heading 2"):
                blocks.append(f"## {line}")
            elif style_val in ("heading3", "heading 3", "heading4", "heading 4"):
                blocks.append(f"### {line}")
            else:
                blocks.append(line)
        elif child.tag == f"{w_ns}tbl":
            table_rows: List[List[str]] = []
            for tr in child.findall("w:tr", ns):
                cells: List[str] = []
                for tc in tr.findall("w:tc", ns):
                    cell_parts = [
                        _docx_element_text(p, ns)
                        for p in tc.findall(".//w:p", ns)
                    ]
                    cell_txt = " ".join(cp for cp in cell_parts if cp).replace("\n", " ").replace("|", "/")
                    cells.append(re.sub(r"\s{2,}", " ", cell_txt).strip())
                if any(cells):
                    table_rows.append(cells)
            if table_rows:
                md_lines = [f"| {' | '.join(table_rows[0])} |"]
                md_lines.append(f"| {' | '.join('---' for _ in table_rows[0])} |")
                for row in table_rows[1:]:
                    md_lines.append(f"| {' | '.join(row)} |")
                blocks.append("\n".join(md_lines))

    full_text = "\n\n".join(blocks)
    return _chunk_markdown_or_text(full_text)


def _normalize_pdf_layout_text(raw: str) -> str:
    """Clean layout-mode PDF text while keeping multi-column/table structure readable."""
    cleaned_lines: List[str] = []
    for line in (raw or "").replace("\r\n", "\n").splitlines():
        trimmed = line.rstrip()
        if not trimmed.strip():
            cleaned_lines.append("")
            continue
        compact = re.sub(r" {3,}", " | ", trimmed.strip())
        cleaned_lines.append(compact)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned_lines)).strip()


def _ocr_pdf_page(raw_bytes: bytes, page_idx_zero: int) -> str:
    """Render one scanned PDF page to PNG via pypdfium2 and run local Tesseract OCR."""
    try:
        import pypdfium2 as pdfium  # type: ignore
        import pytesseract  # type: ignore
    except ImportError:
        return ""
    pdf = pdfium.PdfDocument(raw_bytes)
    try:
        page = pdf[page_idx_zero]
        bitmap = page.render(scale=2.0)
        pil_img = bitmap.to_pil()
        return (pytesseract.image_to_string(pil_img) or "").strip()
    finally:
        pdf.close()


def _extract_image_ocr(raw_bytes: bytes) -> List[Tuple[str, str]]:
    """Run local Tesseract OCR on an uploaded image file (.png/.jpg/.tiff/.webp)."""
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
    except ImportError as exc:
        raise ValueError("Image OCR requires 'pytesseract' and 'Pillow' (install from requirements.txt).") from exc
    img = Image.open(io.BytesIO(raw_bytes))
    try:
        txt = (pytesseract.image_to_string(img) or "").strip()
    except Exception as exc:
        raise ValueError(f"Tesseract OCR failed: {exc}") from exc
    if not txt:
        raise ValueError("No readable text detected in uploaded image.")
    chunks: List[Tuple[str, str]] = []
    for idx, part in enumerate(_split_text(txt, CHUNK_TARGET_CHARS), start=1):
        label = "Image (OCR)" if idx == 1 else f"Image (OCR part {idx})"
        chunks.append((label, part))
    return chunks


def _extract_pdf_text(raw_bytes: bytes) -> List[Tuple[str, str]]:
    """Extract page-labeled text chunks from a PDF via `pypdf` layout mode with Tesseract OCR fallback."""
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError as exc:
        raise ValueError("PDF ingestion requires 'pypdf' (install from requirements.txt).") from exc
    reader = PdfReader(io.BytesIO(raw_bytes))
    chunks: List[Tuple[str, str]] = []
    for page_idx, page in enumerate(reader.pages, start=1):
        try:
            raw_txt = page.extract_text(extraction_mode="layout") or ""
        except TypeError:
            raw_txt = page.extract_text() or ""
        txt = _normalize_pdf_layout_text(raw_txt)
        used_ocr = False
        if len(txt) < 20:
            try:
                ocr_txt = _ocr_pdf_page(raw_bytes, page_idx - 1)
            except Exception:
                ocr_txt = ""
            if ocr_txt:
                txt = _normalize_pdf_layout_text(ocr_txt)
                used_ocr = True
        if not txt:
            continue
        for sub_idx, part in enumerate(_split_text(txt, CHUNK_TARGET_CHARS), start=1):
            if used_ocr:
                label = f"Page {page_idx} (OCR)" if sub_idx == 1 else f"Page {page_idx} (OCR part {sub_idx})"
            else:
                label = f"Page {page_idx}" if sub_idx == 1 else f"Page {page_idx} (part {sub_idx})"
            chunks.append((label, part))
    if not chunks:
        raise ValueError("No extractable text found in PDF document (scanned/image-only PDFs require Tesseract OCR).")
    return chunks


def _split_text(text: str, target_chars: int) -> List[str]:
    clean = re.sub(r"\n{3,}", "\n\n", text.strip())
    if not clean:
        return []
    if len(clean) <= target_chars:
        return [clean]
    paragraphs = [p.strip() for p in clean.split("\n\n") if p.strip()]
    out: List[str] = []
    buf = ""
    for p in paragraphs:
        if not buf:
            buf = p
        elif len(buf) + len(p) + 2 <= target_chars:
            buf = f"{buf}\n\n{p}"
        else:
            out.append(buf)
            buf = p
        while len(buf) > target_chars * 1.6:
            out.append(buf[:target_chars].rstrip())
            buf = buf[target_chars:].lstrip()
    if buf:
        out.append(buf)
    return out


def _chunk_markdown_or_text(text: str) -> List[Tuple[str, str]]:
    lines = text.replace("\r\n", "\n").splitlines()
    sections: List[Tuple[str, List[str]]] = []
    current_label = "Overview"
    current_lines: List[str] = []
    for line in lines:
        heading = re.match(r"^(#{1,3})\s+(.+)$", line.strip())
        if heading:
            if any(ln.strip() for ln in current_lines):
                sections.append((current_label, current_lines))
            current_label = heading.group(2).strip()[:80]
            current_lines = []
        else:
            current_lines.append(line)
    if any(ln.strip() for ln in current_lines):
        sections.append((current_label, current_lines))

    chunks: List[Tuple[str, str]] = []
    for label, slines in sections:
        body = "\n".join(slines).strip()
        parts = _split_text(body, CHUNK_TARGET_CHARS)
        for idx, part in enumerate(parts, start=1):
            sec_label = label if idx == 1 else f"{label} ({idx})"
            chunks.append((sec_label, part))
    return chunks


class SourcesStore:
    """SQLite-WAL-backed store for uploaded CSV tables, Data Dictionary, and indexed documents."""

    def __init__(
        self,
        config: Optional[RuntimeConfig] = None,
        db: Optional[Any] = None,
        *,
        skip_default_seed: Optional[bool] = None,
    ) -> None:
        self.config = config or load_config()
        self.db = db
        self.sqlite_path = self.config.resolve_path(self.config.data.sqlite_path)
        if skip_default_seed is None:
            has_ext_db = self.db is not None and getattr(self.db, "has_external_connector", lambda: False)()
            try:
                from infra.packs import list_configured_doc_files

                has_configured_docs = bool(list_configured_doc_files())
            except Exception:
                has_configured_docs = False
            self._skip_default_seed = bool(has_ext_db or has_configured_docs)
        else:
            self._skip_default_seed = bool(skip_default_seed)
        self._lock = threading.RLock()
        self._fts_enabled = False
        self._initialized = False
        self._ext_profile_cache: Optional[List[Dict[str, Any]]] = None
        self._ext_profile_cache_ts: float = 0.0
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.sqlite_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _ensure_schema(self) -> None:
        with self._lock:
            if self._initialized:
                return
            with self._connect() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS valqora_data_dictionary (
                        table_name TEXT NOT NULL,
                        column_name TEXT NOT NULL,
                        inferred_type TEXT NOT NULL,
                        description TEXT NOT NULL DEFAULT '',
                        aliases TEXT NOT NULL DEFAULT '',
                        sample_values_json TEXT NOT NULL DEFAULT '[]',
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (table_name, column_name)
                    );

                    CREATE TABLE IF NOT EXISTS valqora_documents (
                        doc_id TEXT PRIMARY KEY,
                        filename TEXT NOT NULL,
                        category TEXT NOT NULL DEFAULT 'general',
                        mime_type TEXT NOT NULL DEFAULT 'text/plain',
                        char_count INTEGER NOT NULL DEFAULT 0,
                        chunk_count INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS valqora_document_chunks (
                        chunk_id TEXT PRIMARY KEY,
                        doc_id TEXT NOT NULL,
                        chunk_index INTEGER NOT NULL,
                        section_label TEXT NOT NULL,
                        content TEXT NOT NULL,
                        FOREIGN KEY (doc_id) REFERENCES valqora_documents(doc_id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS valqora_connector_settings (
                        key TEXT PRIMARY KEY,
                        value_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    """
                )
                try:
                    conn.execute(
                        """
                        CREATE VIRTUAL TABLE IF NOT EXISTS valqora_document_chunks_fts
                        USING fts5(chunk_id UNINDEXED, doc_id UNINDEXED, section_label, content);
                        """
                    )
                    self._fts_enabled = True
                except sqlite3.OperationalError:
                    self._fts_enabled = False

                doc_count = conn.execute("SELECT COUNT(*) FROM valqora_documents").fetchone()[0]
                if doc_count == 0 and not self._skip_default_seed:
                    self._insert_document_locked(
                        conn,
                        filename=DEFAULT_SEED_DOC_NAME,
                        category="policy",
                        mime_type="text/markdown",
                        chunks=_chunk_markdown_or_text(DEFAULT_SEED_DOC_CONTENT),
                    )
                conn.commit()
            self._initialized = True

    def _insert_document_locked(
        self,
        conn: sqlite3.Connection,
        *,
        filename: str,
        category: str,
        mime_type: str,
        chunks: Sequence[Tuple[str, str]],
    ) -> Dict[str, Any]:
        doc_id = f"doc-{uuid.uuid4().hex[:10]}"
        ts = _utc_iso()
        char_count = sum(len(c[1]) for c in chunks)
        conn.execute(
            """
            INSERT INTO valqora_documents(doc_id, filename, category, mime_type, char_count, chunk_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (doc_id, filename, category or "general", mime_type, char_count, len(chunks), ts),
        )
        for idx, (sec_label, content) in enumerate(chunks):
            chunk_id = f"{doc_id}-c{idx + 1}"
            conn.execute(
                """
                INSERT INTO valqora_document_chunks(chunk_id, doc_id, chunk_index, section_label, content)
                VALUES (?, ?, ?, ?, ?)
                """,
                (chunk_id, doc_id, idx, sec_label, content),
            )
            if self._fts_enabled:
                conn.execute(
                    "INSERT INTO valqora_document_chunks_fts(chunk_id, doc_id, section_label, content) VALUES (?, ?, ?, ?)",
                    (chunk_id, doc_id, sec_label, content),
                )
        return {
            "doc_id": doc_id,
            "filename": filename,
            "category": category or "general",
            "mime_type": mime_type,
            "char_count": char_count,
            "chunk_count": len(chunks),
            "created_at": ts,
        }

    @staticmethod
    def _is_user_table(name: str) -> bool:
        if not name or name in INTERNAL_TABLES:
            return False
        return not any(name.startswith(p) for p in INTERNAL_TABLE_PREFIXES)

    def _list_table_names(self, conn: sqlite3.Connection) -> List[str]:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
        return [r["name"] for r in rows if self._is_user_table(r["name"])]

    def _profile_external_tables(
        self,
        conn: sqlite3.Connection,
        existing: Dict[Tuple[str, str], Tuple[str, str]],
        ts: str,
        *,
        force: bool = False,
    ) -> List[Dict[str, Any]]:
        if self.db is None or not getattr(self.db, "has_external_connector", lambda: False)():
            return []
        if (
            not force
            and self._ext_profile_cache is not None
            and (time.monotonic() - self._ext_profile_cache_ts) < 30.0
        ):
            # Merge latest analyst descriptions/aliases into cached snapshot without hitting Postgres.
            merged: List[Dict[str, Any]] = []
            for tbl_entry in self._ext_profile_cache:
                tname = tbl_entry["table_name"]
                cols = [
                    {
                        **c,
                        "description": existing.get((tname, c["column_name"]), ("", ""))[0],
                        "aliases": existing.get((tname, c["column_name"]), ("", ""))[1],
                    }
                    for c in tbl_entry["columns"]
                ]
                merged.append({**tbl_entry, "columns": cols})
            return merged
        native_profile = None
        if hasattr(self.db, "profile_external_tables"):
            try:
                native_profile = self.db.profile_external_tables()
            except Exception:
                native_profile = None
        if native_profile is not None:
            out_native: List[Dict[str, Any]] = []
            for tbl_entry in native_profile:
                tname = str(tbl_entry.get("table_name") or "").strip()
                if not IDENTIFIER_RE.match(tname) or not self._is_user_table(tname):
                    continue
                col_list: List[Dict[str, Any]] = []
                for c in (tbl_entry.get("columns") or []):
                    cname = str(c.get("column_name") or "").strip()
                    if not IDENTIFIER_RE.match(cname):
                        continue
                    ctype = str(c.get("inferred_type") or "TEXT").upper()
                    samples = list(c.get("sample_values") or [])[:3]
                    desc, aliases = existing.get((tname, cname), ("", ""))
                    conn.execute(
                        """
                        INSERT INTO valqora_data_dictionary
                          (table_name, column_name, inferred_type, description, aliases, sample_values_json, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(table_name, column_name) DO UPDATE SET
                          inferred_type = excluded.inferred_type,
                          sample_values_json = excluded.sample_values_json,
                          updated_at = excluded.updated_at
                        """,
                        (tname, cname, ctype, desc, aliases, json.dumps(samples), ts),
                    )
                    col_list.append(
                        {
                            "column_name": cname,
                            "inferred_type": ctype,
                            "description": desc,
                            "aliases": aliases,
                            "sample_values": samples,
                        }
                    )
                out_native.append(
                    {
                        "table_name": tname,
                        "row_count": int(tbl_entry.get("row_count") or 0),
                        "column_count": len(col_list),
                        "columns": col_list,
                        "origin": str(tbl_entry.get("origin") or "external_sql"),
                    }
                )
            self._ext_profile_cache = out_native
            self._ext_profile_cache_ts = time.monotonic()
            return out_native
        try:
            tables_res = self.db.query_external_metadata(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public' AND table_type IN ('BASE TABLE', 'VIEW')
                ORDER BY table_name
                """,
                max_rows=200,
            )
            cols_res = self.db.query_external_metadata(
                """
                SELECT table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'public'
                ORDER BY table_name, ordinal_position
                """,
                max_rows=500,
            )
        except Exception:
            return []

        ext_table_names = [
            str(r.get("table_name") or "").strip()
            for r in (tables_res.get("data") or [])
            if isinstance(r, dict)
        ]
        ext_table_names = [
            t for t in ext_table_names
            if IDENTIFIER_RE.match(t) and self._is_user_table(t)
        ]
        if not ext_table_names:
            return []

        cols_by_table: Dict[str, List[Tuple[str, str]]] = {}
        for r in cols_res.get("data") or []:
            if not isinstance(r, dict):
                continue
            tname = str(r.get("table_name") or "").strip()
            cname = str(r.get("column_name") or "").strip()
            ctype = str(r.get("data_type") or "TEXT").upper()
            if tname in ext_table_names and IDENTIFIER_RE.match(cname):
                cols_by_table.setdefault(tname, []).append((cname, ctype))

        out: List[Dict[str, Any]] = []
        for tbl in ext_table_names:
            row_count = 0
            try:
                cnt_res = self.db.execute_safe_query(f'SELECT COUNT(*) AS cnt FROM "{tbl}"', max_rows=1)
                cnt_rows = cnt_res.get("data") or []
                if cnt_rows and isinstance(cnt_rows[0], dict):
                    row_count = int(cnt_rows[0].get("cnt") or cnt_rows[0].get("count") or 0)
            except Exception:
                row_count = 0

            # Sample up to 25 rows in a single round-trip instead of 1 query per column.
            samples_by_col: Dict[str, List[str]] = {}
            try:
                s_res = self.db.execute_safe_query(f'SELECT * FROM "{tbl}" LIMIT 25', max_rows=25)
                for sr in (s_res.get("data") or []):
                    if not isinstance(sr, dict):
                        continue
                    for cname, _ in cols_by_table.get(tbl, []):
                        val = sr.get(cname)
                        if val is None:
                            continue
                        bucket = samples_by_col.setdefault(cname, [])
                        if len(bucket) >= 3:
                            continue
                        sval = str(val)[:64]
                        if sval not in bucket:
                            bucket.append(sval)
            except Exception:
                samples_by_col = {}

            col_list: List[Dict[str, Any]] = []
            for cname, ctype in cols_by_table.get(tbl, []):
                samples = samples_by_col.get(cname, [])
                desc, aliases = existing.get((tbl, cname), ("", ""))
                conn.execute(
                    """
                    INSERT INTO valqora_data_dictionary
                      (table_name, column_name, inferred_type, description, aliases, sample_values_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(table_name, column_name) DO UPDATE SET
                      inferred_type = excluded.inferred_type,
                      sample_values_json = excluded.sample_values_json,
                      updated_at = excluded.updated_at
                    """,
                    (tbl, cname, ctype, desc, aliases, json.dumps(samples), ts),
                )
                col_list.append(
                    {
                        "column_name": cname,
                        "inferred_type": ctype,
                        "description": desc,
                        "aliases": aliases,
                        "sample_values": samples,
                    }
                )
            out.append(
                {
                    "table_name": tbl,
                    "row_count": int(row_count),
                    "column_count": len(col_list),
                    "columns": col_list,
                    "origin": "external_postgres",
                }
            )
        self._ext_profile_cache = out
        self._ext_profile_cache_ts = time.monotonic()
        return out

    def invalidate_external_cache(self) -> None:
        """Clear cached external schema profiling results."""
        with self._lock:
            self._ext_profile_cache = None
            self._ext_profile_cache_ts = 0.0

    def get_selected_external_tables(self) -> Optional[List[str]]:
        """Return explicitly selected external table names, or None when all discovered tables are enabled."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT value_json FROM valqora_connector_settings WHERE key = 'external_selected_tables'"
            ).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row["value_json"])
        except Exception:
            return None
        if not isinstance(data, list):
            return None
        return [str(t) for t in data if isinstance(t, str) and IDENTIFIER_RE.match(t)]

    def set_selected_external_tables(self, tables: Optional[List[str]]) -> Optional[List[str]]:
        """Persist explicitly selected external tables (None resets to all tables)."""
        ts = _utc_iso()
        with self._lock, self._connect() as conn:
            if tables is None:
                conn.execute("DELETE FROM valqora_connector_settings WHERE key = 'external_selected_tables'")
                conn.commit()
                cleaned: Optional[List[str]] = None
            else:
                cleaned = []
                seen = set()
                for t in tables:
                    name = str(t or "").strip()
                    if not name:
                        continue
                    if not IDENTIFIER_RE.match(name):
                        raise ValueError(f"Invalid table identifier '{name}'.")
                    if name not in seen:
                        seen.add(name)
                        cleaned.append(name)
                conn.execute(
                    """
                    INSERT INTO valqora_connector_settings (key, value_json, updated_at)
                    VALUES ('external_selected_tables', ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                      value_json = excluded.value_json,
                      updated_at = excluded.updated_at
                    """,
                    (json.dumps(cleaned), ts),
                )
                conn.commit()
        return cleaned

    def cached_external_table_counts(self) -> Dict[str, Optional[int]]:
        """Return (available, selected) external table counts without triggering a network round-trip."""
        selected = self.get_selected_external_tables()
        avail = len(self._ext_profile_cache) if self._ext_profile_cache is not None else None
        sel_count = len(selected) if selected is not None else avail
        return {"available_tables_count": avail, "selected_tables_count": sel_count}

    def browse_external_tables(self, *, force: bool = False) -> List[Dict[str, Any]]:
        """Return ALL discovered external tables with `selected` status flags (ignoring selection filter)."""
        if self.db is None or not getattr(self.db, "has_external_connector", lambda: False)():
            return []
        with self._lock, self._connect() as conn:
            ts = _utc_iso()
            existing = {
                (r["table_name"], r["column_name"]): (r["description"], r["aliases"])
                for r in conn.execute("SELECT table_name, column_name, description, aliases FROM valqora_data_dictionary").fetchall()
            }
            all_ext = self._profile_external_tables(conn, existing, ts, force=force)
            conn.commit()
        selected = self.get_selected_external_tables()
        selected_set = set(selected) if selected is not None else None
        return [
            {
                **t,
                "selected": True if selected_set is None else (t["table_name"] in selected_set),
            }
            for t in all_ext
        ]

    def profile_tables(self) -> List[Dict[str, Any]]:
        """Inspect all active structured tables (external SQL filtered by selection + local SQLite) and refresh Data Dictionary."""
        with self._lock, self._connect() as conn:
            table_names = self._list_table_names(conn)
            ts = _utc_iso()
            existing = {
                (r["table_name"], r["column_name"]): (r["description"], r["aliases"])
                for r in conn.execute("SELECT table_name, column_name, description, aliases FROM valqora_data_dictionary").fetchall()
            }
            has_ext = self.db is not None and getattr(self.db, "has_external_connector", lambda: False)()
            ext_all = self._profile_external_tables(conn, existing, ts)
            selected = self.get_selected_external_tables()
            ext_out = (
                [t for t in ext_all if t["table_name"] in set(selected)]
                if selected is not None
                else list(ext_all)
            )
            ext_names = {t["table_name"] for t in ext_all}
            if ext_all:
                for stale_tbl in ("records", "trend_metrics"):
                    if stale_tbl not in ext_names:
                        conn.execute(
                            "DELETE FROM valqora_data_dictionary WHERE table_name = ?",
                            (stale_tbl,),
                        )
            out: List[Dict[str, Any]] = list(ext_out)
            for tbl in table_names:
                if not IDENTIFIER_RE.match(tbl):
                    continue
                if has_ext and not tbl.startswith("src_"):
                    continue
                if tbl in ext_names and not tbl.startswith("src_"):
                    continue
                row_count = conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0]
                cols_info = conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()
                col_list: List[Dict[str, Any]] = []
                for c in cols_info:
                    cname = str(c["name"])
                    ctype = str(c["type"] or "TEXT").upper()
                    samples_rows = conn.execute(
                        f'SELECT DISTINCT "{cname}" AS v FROM "{tbl}" WHERE "{cname}" IS NOT NULL LIMIT 3'
                    ).fetchall()
                    samples = [str(sr["v"])[:64] for sr in samples_rows]
                    desc, aliases = existing.get((tbl, cname), ("", ""))
                    conn.execute(
                        """
                        INSERT INTO valqora_data_dictionary
                          (table_name, column_name, inferred_type, description, aliases, sample_values_json, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(table_name, column_name) DO UPDATE SET
                          inferred_type = excluded.inferred_type,
                          sample_values_json = excluded.sample_values_json,
                          updated_at = excluded.updated_at
                        """,
                        (tbl, cname, ctype, desc, aliases, json.dumps(samples), ts),
                    )
                    col_list.append(
                        {
                            "column_name": cname,
                            "inferred_type": ctype,
                            "description": desc,
                            "aliases": aliases,
                            "sample_values": samples,
                        }
                    )
                out.append(
                    {
                        "table_name": tbl,
                        "row_count": int(row_count),
                        "column_count": len(col_list),
                        "columns": col_list,
                        "origin": "uploaded_csv" if tbl.startswith("src_") else "inbuilt",
                    }
                )
            conn.commit()
            return out

    def get_data_dictionary(self, table_name: str = "") -> List[Dict[str, Any]]:
        """Return merged auto-profiled + analyst-edited Data Dictionary entries for active tables."""
        active_tables = self.profile_tables()
        active_names = {str(t["table_name"]) for t in active_tables}
        tfilter = table_name.strip()
        with self._lock, self._connect() as conn:
            if tfilter:
                rows = conn.execute(
                    """
                    SELECT table_name, column_name, inferred_type, description, aliases, sample_values_json, updated_at
                    FROM valqora_data_dictionary
                    WHERE table_name = ?
                    ORDER BY table_name, column_name
                    """,
                    (tfilter,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT table_name, column_name, inferred_type, description, aliases, sample_values_json, updated_at
                    FROM valqora_data_dictionary
                    ORDER BY table_name, column_name
                    """
                ).fetchall()
        selected = self.get_selected_external_tables()
        return [
            {
                "table_name": r["table_name"],
                "column_name": r["column_name"],
                "inferred_type": r["inferred_type"],
                "description": r["description"],
                "aliases": r["aliases"],
                "sample_values": json.loads(r["sample_values_json"] or "[]"),
                "updated_at": r["updated_at"],
            }
            for r in rows
            if selected is None or r["table_name"] in active_names
        ]

    def update_dictionary_entry(
        self,
        table_name: str,
        column_name: str,
        description: str,
        aliases: str = "",
    ) -> Dict[str, Any]:
        """Persist human-edited description and business aliases for a table column."""
        tbl = str(table_name or "").strip()
        col = str(column_name or "").strip()
        if not IDENTIFIER_RE.match(tbl) or not IDENTIFIER_RE.match(col):
            raise ValueError("Invalid table_name or column_name identifier.")
        ts = _utc_iso()
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT inferred_type, sample_values_json FROM valqora_data_dictionary WHERE table_name=? AND column_name=?",
                (tbl, col),
            ).fetchone()
        if existing is None:
            self.profile_tables()
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT inferred_type, sample_values_json FROM valqora_data_dictionary WHERE table_name=? AND column_name=?",
                (tbl, col),
            ).fetchone()
            if existing is None:
                raise ValueError(f"Column '{tbl}.{col}' does not exist in Data Dictionary.")
            conn.execute(
                """
                UPDATE valqora_data_dictionary
                SET description = ?, aliases = ?, updated_at = ?
                WHERE table_name = ? AND column_name = ?
                """,
                (str(description or "").strip()[:500], str(aliases or "").strip()[:240], ts, tbl, col),
            )
            conn.commit()
            return {
                "table_name": tbl,
                "column_name": col,
                "inferred_type": existing["inferred_type"],
                "description": str(description or "").strip()[:500],
                "aliases": str(aliases or "").strip()[:240],
                "sample_values": json.loads(existing["sample_values_json"] or "[]"),
                "updated_at": ts,
            }

    def inspect_tabular_bytes(self, filename: str, raw_bytes: bytes) -> Dict[str, Any]:
        """Inspect columns, inferred types, and sample values for CSV/XLSX/Parquet without writing to SQLite."""
        if not raw_bytes:
            raise ValueError("File is empty.")
        safe_name = Path(filename or "dataset.csv").name
        ext = Path(safe_name).suffix.lower()
        stem = _sanitize_identifier(Path(safe_name).stem, fallback="dataset")
        suggested_tbl = stem if stem.startswith("src_") else f"src_{stem[:44].rstrip('_')}"

        def _build_cols(headers: List[str], rows: List[List[str]]) -> List[Dict[str, Any]]:
            cols: List[Dict[str, Any]] = []
            for idx, cname in enumerate(headers):
                col_vals = [r[idx] if idx < len(r) else "" for r in rows]
                samples: List[str] = []
                for v in col_vals:
                    sv = str(v).strip()
                    if sv and sv not in samples:
                        samples.append(sv[:64])
                    if len(samples) >= 3:
                        break
                cols.append(
                    {
                        "column_name": cname,
                        "inferred_type": _infer_sqlite_type(col_vals),
                        "sample_values": samples,
                    }
                )
            return cols

        if ext == ".csv":
            text = raw_bytes.decode("utf-8-sig", errors="replace")
            rows = list(csv.reader(io.StringIO(text)))
            if len(rows) < 1:
                raise ValueError("CSV file has no header row.")
            headers = _dedupe_columns(rows[0])
            data_rows = rows[1:26]
            return {
                "filename": safe_name,
                "format": "csv",
                "suggested_table_name": suggested_tbl,
                "row_count_estimate": max(0, len(rows) - 1),
                "columns": _build_cols(headers, data_rows),
            }

        if ext == ".xlsx":
            try:
                from openpyxl import load_workbook  # type: ignore
            except ImportError as exc:
                raise ValueError("Excel (.xlsx) inspection requires 'openpyxl'.") from exc
            wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
            try:
                sheets_out: List[Dict[str, Any]] = []
                for sname in wb.sheetnames:
                    ws = wb[sname]
                    srows: List[List[str]] = []
                    total_rows = 0
                    for row in ws.iter_rows(values_only=True):
                        str_row = ["" if c is None else str(c) for c in row]
                        if any(v.strip() for v in str_row):
                            total_rows += 1
                            if len(srows) < 26:
                                srows.append(str_row)
                    if len(srows) >= 1:
                        headers = _dedupe_columns(srows[0])
                        sheets_out.append(
                            {
                                "name": sname,
                                "row_count_estimate": max(0, total_rows - 1),
                                "columns": _build_cols(headers, srows[1:26]),
                            }
                        )
            finally:
                wb.close()
            primary = sheets_out[0] if sheets_out else {"row_count_estimate": 0, "columns": []}
            return {
                "filename": safe_name,
                "format": "xlsx",
                "suggested_table_name": suggested_tbl,
                "row_count_estimate": primary["row_count_estimate"],
                "columns": primary["columns"],
                "sheets_or_tables": sheets_out,
            }

        if ext == ".parquet":
            try:
                import duckdb  # type: ignore
            except ImportError as exc:
                raise ValueError("Parquet inspection requires 'duckdb'.") from exc
            import tempfile

            tmp_path: Optional[Path] = None
            try:
                with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as tmp:
                    tmp.write(raw_bytes)
                    tmp_path = Path(tmp.name)
                dconn = duckdb.connect(":memory:")
                try:
                    cur = dconn.execute("SELECT * FROM read_parquet(?) LIMIT 25", [str(tmp_path)])
                    raw_cols = [d[0] for d in (cur.description or [])]
                    raw_rows = cur.fetchall()
                    cnt_row = dconn.execute("SELECT COUNT(*) FROM read_parquet(?)", [str(tmp_path)]).fetchone()
                    est = int(cnt_row[0]) if cnt_row else len(raw_rows)
                finally:
                    dconn.close()
            finally:
                if tmp_path is not None:
                    tmp_path.unlink(missing_ok=True)
            headers = _dedupe_columns(raw_cols)
            str_rows = [["" if v is None else str(v) for v in r] for r in raw_rows]
            return {
                "filename": safe_name,
                "format": "parquet",
                "suggested_table_name": suggested_tbl,
                "row_count_estimate": est,
                "columns": _build_cols(headers, str_rows),
            }

        raise ValueError(f"Unsupported tabular format '{ext}'.")

    def ingest_records(
        self,
        name: str,
        rows: List[Dict[str, Any]],
        *,
        selected_columns: Optional[List[str]] = None,
        column_types: Optional[Dict[str, str]] = None,
        table_name: str = "",
        origin_prefix: str = "src_",
        description: str = "",
    ) -> Dict[str, Any]:
        """Create a sanitized `src_<slug>` SQLite table from structured dict records (e.g. SharePoint Lists)."""
        if not rows:
            raise ValueError("No records available to import.")
        all_keys: List[str] = []
        seen_keys = set()
        for r in rows[:200]:
            if not isinstance(r, dict):
                continue
            for k in r.keys():
                ks = str(k).strip()
                if ks and ks not in seen_keys:
                    seen_keys.add(ks)
                    all_keys.append(ks)
        if not all_keys:
            raise ValueError("Records contain no columns.")

        raw_headers = _dedupe_columns(all_keys)
        key_to_col = dict(zip(all_keys, raw_headers))
        col_to_key = {v: k for k, v in key_to_col.items()}

        if selected_columns is not None:
            sel_set = {str(c).strip() for c in selected_columns if str(c).strip()}
            headers = [c for c in raw_headers if c in sel_set or col_to_key[c] in sel_set]
            if not headers:
                raise ValueError("At least one column must be selected for import.")
        else:
            headers = raw_headers

        allowed_types = {"TEXT", "INTEGER", "REAL"}
        override_types = {str(k).strip(): str(v).strip().upper() for k, v in (column_types or {}).items()}
        str_rows = [
            [
                "" if r.get(col_to_key[c]) is None else (
                    json.dumps(r.get(col_to_key[c]))
                    if isinstance(r.get(col_to_key[c]), (dict, list))
                    else str(r.get(col_to_key[c]))
                )
                for c in headers
            ]
            for r in rows[:MAX_CSV_ROWS]
            if isinstance(r, dict)
        ]
        col_types: List[str] = []
        for idx, c in enumerate(headers):
            ov = override_types.get(c) or override_types.get(col_to_key[c])
            if ov in allowed_types:
                col_types.append(ov)
            else:
                col_types.append(_infer_sqlite_type([r[idx] for r in str_rows if idx < len(r)]))

        prefix = origin_prefix if origin_prefix.startswith("src_") else "src_"
        base_slug = _sanitize_identifier(table_name or name, fallback="dataset")
        tbl = base_slug if base_slug.startswith("src_") else f"{prefix}{base_slug[:44].rstrip('_')}"
        if not IDENTIFIER_RE.match(tbl):
            raise ValueError(f"Could not derive valid table name from '{table_name or name}'.")

        col_defs = ", ".join(f'"{col}" {ctype}' for col, ctype in zip(headers, col_types))
        placeholders = ", ".join("?" for _ in headers)
        quoted_cols = ", ".join(f'"{col}"' for col in headers)
        coerced_batch = [
            tuple(_coerce_value(r[i] if i < len(r) else "", col_types[i]) for i in range(len(headers)))
            for r in str_rows
        ]
        with self._lock, self._connect() as conn:
            conn.execute(f'DROP TABLE IF EXISTS "{tbl}"')
            conn.execute(f'CREATE TABLE "{tbl}" ({col_defs})')
            if coerced_batch:
                conn.executemany(
                    f'INSERT INTO "{tbl}" ({quoted_cols}) VALUES ({placeholders})',
                    coerced_batch,
                )
            conn.commit()
        self.profile_tables()
        if description.strip() and headers:
            self.update_dictionary_entry(tbl, headers[0], description.strip())
        return {
            "kind": "table",
            "table_name": tbl,
            "filename": name,
            "row_count": len(coerced_batch),
            "columns": [{"column_name": c, "inferred_type": t} for c, t in zip(headers, col_types)],
        }

    def ingest_csv(
        self,
        filename: str,
        raw_bytes: bytes,
        *,
        table_name: str = "",
        description: str = "",
        selected_columns: Optional[List[str]] = None,
        column_types: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Validate and load a CSV file into a sanitized `src_<slug>` SQLite table and profile it."""
        if not raw_bytes:
            raise ValueError("Uploaded CSV file is empty.")
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise ValueError(f"CSV file exceeds maximum size ({MAX_UPLOAD_BYTES} bytes).")
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(text))
        rows = list(reader)
        if len(rows) < 2:
            raise ValueError("CSV file must include a header row and at least one data row.")
        all_headers = _dedupe_columns(rows[0])
        if selected_columns is not None:
            sel_set = {str(c).strip() for c in selected_columns if str(c).strip()}
            keep_indices = [i for i, h in enumerate(all_headers) if h in sel_set]
            if not keep_indices:
                raise ValueError("At least one column must be selected for import.")
            headers = [all_headers[i] for i in keep_indices]
            data_rows = [[r[i] if i < len(r) else "" for i in keep_indices] for r in rows[1 : MAX_CSV_ROWS + 1]]
        else:
            headers = all_headers
            data_rows = rows[1 : MAX_CSV_ROWS + 1]

        stem = Path(filename or "dataset.csv").stem
        base_slug = _sanitize_identifier(table_name or stem, fallback="dataset")
        tbl = base_slug if base_slug.startswith("src_") else f"src_{base_slug[:44].rstrip('_')}"
        if not IDENTIFIER_RE.match(tbl):
            raise ValueError(f"Could not derive valid table name from '{filename}'.")

        allowed_types = {"TEXT", "INTEGER", "REAL"}
        ov_types = {str(k).strip(): str(v).strip().upper() for k, v in (column_types or {}).items()}
        col_types = [
            ov_types[headers[i]]
            if ov_types.get(headers[i]) in allowed_types
            else _infer_sqlite_type([r[i] for r in data_rows if i < len(r)])
            for i in range(len(headers))
        ]
        col_defs = ", ".join(f'"{col}" {ctype}' for col, ctype in zip(headers, col_types))
        placeholders = ", ".join("?" for _ in headers)
        quoted_cols = ", ".join(f'"{col}"' for col in headers)

        with self._lock, self._connect() as conn:
            conn.execute(f'DROP TABLE IF EXISTS "{tbl}"')
            conn.execute(f'CREATE TABLE "{tbl}" ({col_defs})')
            coerced_batch = [
                tuple(_coerce_value(r[i] if i < len(r) else "", col_types[i]) for i in range(len(headers)))
                for r in data_rows
                if any(str(cell).strip() for cell in r)
            ]
            if coerced_batch:
                conn.executemany(
                    f'INSERT INTO "{tbl}" ({quoted_cols}) VALUES ({placeholders})',
                    coerced_batch,
                )
            conn.commit()

        self.profile_tables()
        if description.strip() and headers:
            self.update_dictionary_entry(tbl, headers[0], description.strip())

        return {
            "kind": "table",
            "table_name": tbl,
            "filename": Path(filename).name,
            "row_count": len(coerced_batch),
            "columns": [{"column_name": c, "inferred_type": t} for c, t in zip(headers, col_types)],
        }

    def ingest_xlsx(self, filename: str, raw_bytes: bytes, *, description: str = "") -> Dict[str, Any]:
        """Validate and load every non-empty sheet of an `.xlsx` workbook into sanitized `src_<slug>` SQLite tables."""
        if not raw_bytes:
            raise ValueError("Uploaded Excel workbook is empty.")
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise ValueError(f"Excel workbook exceeds maximum size ({MAX_UPLOAD_BYTES} bytes).")
        try:
            from openpyxl import load_workbook  # type: ignore
        except ImportError as exc:
            raise ValueError("Excel (.xlsx) ingestion requires 'openpyxl' (install from requirements.txt).") from exc

        wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        try:
            non_empty_sheets: List[Tuple[str, List[List[str]]]] = []
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                rows: List[List[str]] = []
                for row in ws.iter_rows(values_only=True):
                    str_row = ["" if cell is None else str(cell) for cell in row]
                    if any(v.strip() for v in str_row):
                        rows.append(str_row)
                    if len(rows) > MAX_CSV_ROWS + 1:
                        break
                if len(rows) >= 2:
                    non_empty_sheets.append((sheet_name, rows))
        finally:
            wb.close()

        if not non_empty_sheets:
            raise ValueError("Excel workbook must contain at least one sheet with a header row and data row.")

        file_slug = _sanitize_identifier(Path(filename or "workbook.xlsx").stem, fallback="workbook")
        multi = len(non_empty_sheets) > 1
        ingested_tables: List[Dict[str, Any]] = []
        used_names: set = set()

        for sheet_name, rows in non_empty_sheets:
            headers = _dedupe_columns(rows[0])
            max_cols = len(headers)
            data_rows = rows[1 : MAX_CSV_ROWS + 1]
            if multi:
                sheet_slug = _sanitize_identifier(sheet_name, fallback="sheet")
                base = f"src_{file_slug[:22].rstrip('_')}_{sheet_slug[:20].rstrip('_')}"
            else:
                base = file_slug if file_slug.startswith("src_") else f"src_{file_slug[:44].rstrip('_')}"
            tbl = base[:48].rstrip("_")
            idx = 2
            while tbl in used_names:
                tbl = f"{base[:44].rstrip('_')}_{idx}"
                idx += 1
            used_names.add(tbl)
            if not IDENTIFIER_RE.match(tbl):
                raise ValueError(f"Could not derive valid table name from sheet '{sheet_name}'.")

            col_types = [
                _infer_sqlite_type([r[i] for r in data_rows if i < len(r)])
                for i in range(max_cols)
            ]
            col_defs = ", ".join(f'"{col}" {ctype}' for col, ctype in zip(headers, col_types))
            placeholders = ", ".join("?" for _ in headers)
            quoted_cols = ", ".join(f'"{col}"' for col in headers)
            coerced_batch = [
                tuple(_coerce_value(r[i] if i < len(r) else "", col_types[i]) for i in range(max_cols))
                for r in data_rows
                if any(str(cell).strip() for cell in r)
            ]
            with self._lock, self._connect() as conn:
                conn.execute(f'DROP TABLE IF EXISTS "{tbl}"')
                conn.execute(f'CREATE TABLE "{tbl}" ({col_defs})')
                if coerced_batch:
                    conn.executemany(
                        f'INSERT INTO "{tbl}" ({quoted_cols}) VALUES ({placeholders})',
                        coerced_batch,
                    )
                conn.commit()
            ingested_tables.append(
                {
                    "sheet_name": sheet_name,
                    "table_name": tbl,
                    "row_count": len(coerced_batch),
                    "columns": [{"column_name": c, "inferred_type": t} for c, t in zip(headers, col_types)],
                }
            )

        self.profile_tables()
        if description.strip() and ingested_tables and ingested_tables[0]["columns"]:
            self.update_dictionary_entry(
                ingested_tables[0]["table_name"],
                ingested_tables[0]["columns"][0]["column_name"],
                description.strip(),
            )

        return {
            "kind": "tables",
            "filename": Path(filename).name,
            "sheets_ingested": len(ingested_tables),
            "tables": ingested_tables,
            "table_name": ingested_tables[0]["table_name"],
            "row_count": ingested_tables[0]["row_count"],
        }

    def ingest_parquet(
        self,
        filename: str,
        raw_bytes: bytes,
        *,
        table_name: str = "",
        description: str = "",
        selected_columns: Optional[List[str]] = None,
        column_types: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Validate and load a `.parquet` file via DuckDB into a sanitized `src_<slug>` SQLite table."""
        if not raw_bytes:
            raise ValueError("Uploaded Parquet file is empty.")
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise ValueError(f"Parquet file exceeds maximum size ({MAX_UPLOAD_BYTES} bytes).")
        try:
            import duckdb  # type: ignore
        except ImportError as exc:
            raise ValueError("Parquet ingestion requires 'duckdb' (install from requirements.txt).") from exc
        import tempfile

        stem = Path(filename or "dataset.parquet").stem
        base_slug = _sanitize_identifier(table_name or stem, fallback="dataset")
        tbl = base_slug if base_slug.startswith("src_") else f"src_{base_slug[:44].rstrip('_')}"
        if not IDENTIFIER_RE.match(tbl):
            raise ValueError(f"Could not derive valid table name from '{filename}'.")

        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as tmp:
                tmp.write(raw_bytes)
                tmp_path = Path(tmp.name)
            dconn = duckdb.connect(":memory:")
            try:
                cur = dconn.execute(
                    "SELECT * FROM read_parquet(?) LIMIT ?",
                    [str(tmp_path), MAX_CSV_ROWS],
                )
                raw_cols = [desc[0] for desc in (cur.description or [])]
                raw_rows = cur.fetchall()
            finally:
                dconn.close()
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except Exception:
                    pass

        if not raw_cols:
            raise ValueError("Parquet file contains no columns.")
        all_headers = _dedupe_columns(raw_cols)
        if selected_columns is not None:
            sel_set = {str(c).strip() for c in selected_columns if str(c).strip()}
            keep_indices = [i for i, h in enumerate(all_headers) if h in sel_set]
            if not keep_indices:
                raise ValueError("At least one column must be selected for import.")
            headers = [all_headers[i] for i in keep_indices]
            str_rows = [["" if row[i] is None else str(row[i]) for i in keep_indices] for row in raw_rows]
        else:
            headers = all_headers
            str_rows = [["" if v is None else str(v) for v in row] for row in raw_rows]
        allowed_types = {"TEXT", "INTEGER", "REAL"}
        ov_types = {str(k).strip(): str(v).strip().upper() for k, v in (column_types or {}).items()}
        col_types = [
            ov_types[headers[i]]
            if ov_types.get(headers[i]) in allowed_types
            else _infer_sqlite_type([r[i] for r in str_rows if i < len(r)])
            for i in range(len(headers))
        ]
        col_defs = ", ".join(f'"{col}" {ctype}' for col, ctype in zip(headers, col_types))
        placeholders = ", ".join("?" for _ in headers)
        quoted_cols = ", ".join(f'"{col}"' for col in headers)
        coerced_batch = [
            tuple(_coerce_value(r[i] if i < len(r) else "", col_types[i]) for i in range(len(headers)))
            for r in str_rows
        ]
        with self._lock, self._connect() as conn:
            conn.execute(f'DROP TABLE IF EXISTS "{tbl}"')
            conn.execute(f'CREATE TABLE "{tbl}" ({col_defs})')
            if coerced_batch:
                conn.executemany(
                    f'INSERT INTO "{tbl}" ({quoted_cols}) VALUES ({placeholders})',
                    coerced_batch,
                )
            conn.commit()
        self.profile_tables()
        if description.strip() and headers:
            self.update_dictionary_entry(tbl, headers[0], description.strip())
        return {
            "kind": "table",
            "table_name": tbl,
            "filename": Path(filename).name,
            "row_count": len(coerced_batch),
            "columns": [{"column_name": c, "inferred_type": t} for c, t in zip(headers, col_types)],
        }

    def ingest_document(self, filename: str, raw_bytes: bytes, *, category: str = "general") -> Dict[str, Any]:
        """Extract text from `.txt`/`.md`/`.docx`/`.pdf` (with OCR) or image files and index citation chunks."""
        if not raw_bytes:
            raise ValueError("Uploaded document is empty.")
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise ValueError(f"Document exceeds maximum size ({MAX_UPLOAD_BYTES} bytes).")

        safe_name = Path(filename or "document.txt").name
        ext = Path(safe_name).suffix.lower()
        if ext in (".md", ".markdown", ".txt", ".log", ".csv"):
            mime = "text/markdown" if ext in (".md", ".markdown") else "text/plain"
            text = raw_bytes.decode("utf-8-sig", errors="replace")
            chunks = _chunk_markdown_or_text(text)
        elif ext == ".docx":
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            chunks = _extract_docx_text(raw_bytes)
        elif ext == ".pdf":
            mime = "application/pdf"
            chunks = _extract_pdf_text(raw_bytes)
        elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"):
            mime = f"image/{ext.lstrip('.').replace('jpg', 'jpeg')}"
            chunks = _extract_image_ocr(raw_bytes)
        else:
            raise ValueError(
                f"Unsupported document format '{ext}'. Use .csv, .xlsx, .parquet, .md, .txt, .docx, .pdf, .png, .jpg, or .tiff."
            )

        if not chunks:
            raise ValueError("Document contains no indexable text.")

        with self._lock, self._connect() as conn:
            meta = self._insert_document_locked(
                conn,
                filename=safe_name,
                category=str(category or "general").strip()[:48],
                mime_type=mime,
                chunks=chunks,
            )
            conn.commit()
        return {"kind": "document", **meta}

    def search_documents(self, query: str, *, category: str = "", limit: int = 5) -> List[Dict[str, Any]]:
        """Search indexed document chunks via FTS5 (or safe tokenized LIKE fallback)."""
        q = str(query or "").strip()
        if not q:
            return []
        cap = max(1, min(int(limit or 5), 20))
        cat_filter = str(category or "").strip().lower()
        tokens = [t for t in re.findall(r"[a-zA-Z0-9_]{2,}", q.lower())][:8]
        if not tokens:
            tokens = [q.lower()]

        with self._lock, self._connect() as conn:
            rows: List[sqlite3.Row] = []
            if self._fts_enabled:
                match_expr = " OR ".join(f'"{t}"*' for t in tokens)
                try:
                    sql = """
                        SELECT c.chunk_id, c.doc_id, d.filename, d.category, c.section_label, c.content,
                               bm25(valqora_document_chunks_fts) AS rank
                        FROM valqora_document_chunks_fts f
                        JOIN valqora_document_chunks c ON c.chunk_id = f.chunk_id
                        JOIN valqora_documents d ON d.doc_id = c.doc_id
                        WHERE valqora_document_chunks_fts MATCH ?
                    """
                    params: List[Any] = [match_expr]
                    if cat_filter:
                        sql += " AND LOWER(d.category) = ?"
                        params.append(cat_filter)
                    sql += " ORDER BY rank LIMIT ?"
                    params.append(cap)
                    rows = conn.execute(sql, params).fetchall()
                except sqlite3.OperationalError:
                    rows = []

            if not rows:
                where_parts = ["(LOWER(c.content) LIKE ? OR LOWER(c.section_label) LIKE ?)"] * len(tokens)
                params = []
                for t in tokens:
                    like = f"%{t}%"
                    params.extend([like, like])
                sql = f"""
                    SELECT c.chunk_id, c.doc_id, d.filename, d.category, c.section_label, c.content, 0.0 AS rank
                    FROM valqora_document_chunks c
                    JOIN valqora_documents d ON d.doc_id = c.doc_id
                    WHERE ({' OR '.join(where_parts)})
                """
                if cat_filter:
                    sql += " AND LOWER(d.category) = ?"
                    params.append(cat_filter)
                sql += " LIMIT ?"
                params.append(cap * 3)
                cand = conn.execute(sql, params).fetchall()
                scored = []
                for r in cand:
                    hay = (r["section_label"] + " " + r["content"]).lower()
                    score = sum(hay.count(t) for t in tokens)
                    scored.append((score, r))
                scored.sort(key=lambda item: -item[0])
                rows = [r for _, r in scored[:cap]]

        out: List[Dict[str, Any]] = []
        for idx, r in enumerate(rows, start=1):
            excerpt = str(r["content"]).strip()
            if len(excerpt) > 750:
                excerpt = excerpt[:747].rstrip() + "..."
            out.append(
                {
                    "citation_key": f"[{idx}]",
                    "doc_id": r["doc_id"],
                    "chunk_id": r["chunk_id"],
                    "filename": r["filename"],
                    "category": r["category"],
                    "section": r["section_label"],
                    "excerpt": excerpt,
                }
            )
        return out

    def list_documents(self) -> List[Dict[str, Any]]:
        """Return indexed unstructured documents without triggering external table profiling."""
        with self._lock, self._connect() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT doc_id, filename, category, mime_type, char_count, chunk_count, created_at FROM valqora_documents ORDER BY created_at DESC"
                ).fetchall()
            ]

    def list_sources(self) -> Dict[str, Any]:
        """Return structured tables, indexed documents, and dictionary summary."""
        tables = self.profile_tables()
        with self._lock, self._connect() as conn:
            docs = [
                dict(r)
                for r in conn.execute(
                    "SELECT doc_id, filename, category, mime_type, char_count, chunk_count, created_at FROM valqora_documents ORDER BY created_at DESC"
                ).fetchall()
            ]
            dict_count = conn.execute("SELECT COUNT(*) FROM valqora_data_dictionary").fetchone()[0]
        return {
            "tables": tables,
            "documents": docs,
            "dictionary_count": int(dict_count),
            "fts_enabled": self._fts_enabled,
        }


_SOURCES_LOCK = threading.Lock()
_SOURCES_CACHE: Dict[Tuple[str, str, int], SourcesStore] = {}


def get_sources(config: Optional[RuntimeConfig] = None, db: Optional[Any] = None) -> SourcesStore:
    cfg = config or load_config()
    key = (cfg.data.provider, str(cfg.resolve_path(cfg.data.sqlite_path)), id(db) if db is not None else 0)
    with _SOURCES_LOCK:
        if key not in _SOURCES_CACHE:
            _SOURCES_CACHE[key] = SourcesStore(cfg, db=db)
        return _SOURCES_CACHE[key]


def reset_sources_cache() -> None:
    with _SOURCES_LOCK:
        _SOURCES_CACHE.clear()
