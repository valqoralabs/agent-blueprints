"""Generic workspace profile, document directory loader, and optional JSON glossary seeder."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from infra.config import AGENT_ROOT

SUPPORTED_DOC_EXTS = frozenset({".pdf", ".docx", ".md", ".txt"})


@dataclass(frozen=True)
class DomainPack:
    id: str = "generic"
    default_title: str = "Data Insights"
    description: str = "Unified structured SQL and unstructured document analytics workspace."
    docs_dir: str = "data/documents"
    glossary_path: str = ""
    suggested_prompts: Tuple[str, ...] = ()
    extra_rules: str = ""
    enabled_live_tools: Tuple[str, ...] = field(default_factory=tuple)


def resolve_docs_dir(raw: Optional[str] = None) -> Path:
    val = (raw if raw is not None else os.getenv("INSIGHTS_DOCS_DIR") or "data/documents").strip()
    p = Path(val)
    return p if p.is_absolute() else (AGENT_ROOT / p)


def list_configured_doc_files(docs_dir: Optional[Path | str] = None) -> List[Path]:
    target = Path(docs_dir) if isinstance(docs_dir, Path) else resolve_docs_dir(docs_dir)
    if not target.is_dir():
        return []
    return sorted(
        p for p in target.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_DOC_EXTS
    )


def get_active_pack() -> DomainPack:
    title = (os.getenv("APP_TITLE") or "").strip() or "Data Insights"
    description = (
        (os.getenv("INSIGHTS_DOMAIN_DESCRIPTION") or "").strip()
        or "Unified structured SQL and unstructured document analytics workspace."
    )
    docs_dir = (os.getenv("INSIGHTS_DOCS_DIR") or "data/documents").strip()
    glossary_path = (os.getenv("INSIGHTS_GLOSSARY_PATH") or "").strip()
    extra_rules = (os.getenv("INSIGHTS_SYSTEM_NOTES") or "").strip()
    return DomainPack(
        id="generic",
        default_title=title,
        description=description,
        docs_dir=docs_dir,
        glossary_path=glossary_path,
        suggested_prompts=(
            "Summarize all available tables and indexed documents.",
            "Show flagged records and cite the relevant policy document.",
        ),
        extra_rules=extra_rules,
        enabled_live_tools=(),
    )


def get_app_title() -> str:
    override = (os.getenv("APP_TITLE") or "").strip()
    return override if override else get_active_pack().default_title


def _load_glossary_file(path_str: str) -> List[Tuple[str, str, str, str]]:
    if not path_str:
        return []
    p = Path(path_str)
    target = p if p.is_absolute() else (AGENT_ROOT / p)
    if not target.is_file():
        return []
    raw = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        return []
    out: List[Tuple[str, str, str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        t = str(item.get("table_name") or "").strip()
        c = str(item.get("column_name") or "").strip()
        d = str(item.get("description") or "").strip()
        a = str(item.get("aliases") or "").strip()
        if t and c and d:
            out.append((t, c, d, a))
    return out


def seed_pack_documents_and_glossary(
    sources_store,
    pack: Optional[DomainPack] = None,
    *,
    docs_dir: Optional[str] = None,
    glossary_path: Optional[str] = None,
) -> Dict[str, int]:
    """Idempotently index docs from `INSIGHTS_DOCS_DIR` and apply blank glossary entries from JSON."""
    active = pack or get_active_pack()
    docs_indexed = 0
    glossary_seeded = 0

    eff_docs_dir = docs_dir if docs_dir is not None else active.docs_dir
    doc_files = list_configured_doc_files(eff_docs_dir)
    if doc_files:
        doc_rows = (
            sources_store.list_documents()
            if hasattr(sources_store, "list_documents")
            else sources_store.list_sources().get("documents", [])
        )
        existing_names = {str(d.get("filename") or "").lower() for d in doc_rows}
        for doc_file in doc_files:
            if doc_file.name.lower() in existing_names:
                continue
            sources_store.ingest_document(
                doc_file.name,
                doc_file.read_bytes(),
                category="reference",
            )
            docs_indexed += 1

    eff_glossary = glossary_path if glossary_path is not None else active.glossary_path
    glossary_entries = _load_glossary_file(eff_glossary)
    if glossary_entries:
        current_dict = {
            (e["table_name"], e["column_name"]): e
            for e in sources_store.get_data_dictionary()
        }
        for table_name, col_name, desc, aliases in glossary_entries:
            existing = current_dict.get((table_name, col_name))
            if existing is None:
                continue
            if (existing.get("description") or "").strip():
                continue  # Never overwrite analyst edits
            sources_store.update_dictionary_entry(table_name, col_name, desc, aliases=aliases)
            glossary_seeded += 1

    return {"docs_indexed": docs_indexed, "glossary_seeded": glossary_seeded}
