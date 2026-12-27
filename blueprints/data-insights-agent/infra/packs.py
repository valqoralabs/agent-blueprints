"""Domain pack registry, document seeding, and Data Dictionary glossary defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

from infra.config import AGENT_ROOT


@dataclass(frozen=True)
class DomainPack:
    id: str
    default_title: str
    description: str
    docs_dir: str
    suggested_prompts: Tuple[str, ...] = ()
    glossary: Tuple[Tuple[str, str, str, str], ...] = ()  # (table, col, description, aliases)
    extra_rules: str = ""
    enabled_live_tools: Tuple[str, ...] = field(default_factory=tuple)


PACKS: Dict[str, DomainPack] = {
    "generic": DomainPack(
        id="generic",
        default_title="Data Insights",
        description="Unified structured SQL and unstructured document analytics workspace.",
        docs_dir="",
        suggested_prompts=(
            "Summarize all available tables and indexed documents.",
            "Show flagged records and cite the relevant escalation policy.",
        ),
        enabled_live_tools=(),
    ),
    "banking": DomainPack(
        id="banking",
        default_title="Settlement Operations",
        description="Nigerian banking & fintech settlement reconciliation, EDMS disputes, and CBN/NFIU compliance.",
        docs_dir="data/packs/banking",
        suggested_prompts=(
            "Show unreconciled NIP and POS transactions above 500,000 NGN older than 24 hours by switch, and cite the EDMS reversal deadline.",
            "Which POS agents exceed a 5% chargeback rate?",
            "List open AML alerts awaiting goAML filing and check current USD/NGN FX rate.",
        ),
        glossary=(
            ("transactions_nip_pos", "response_code", "Switch ISO-8583/NIP code: 00 settled, 09 in-progress/timeout, 91 issuer unavailable, 68 late response.", "code, nip_code, status_code"),
            ("transactions_nip_pos", "switch_name", "Payment switch rail (NIBSS, Interswitch, UnifiedPayments).", "rail, switch"),
            ("transactions_nip_pos", "amount_ngn", "Transaction principal in Nigerian Naira (NGN).", "amount, value, naira"),
            ("disputes_edms", "sla_due_at", "NIBSS EDMS Electronic Dispute Management System reversal deadline.", "deadline, edms_sla"),
            ("accounts_kyc", "kyc_tier", "CBN Tiered KYC level (1=50k/day, 2=200k/day, 3=5M/day).", "tier, cbn_tier"),
            ("aml_alerts", "goaml_filed", "Whether a Suspicious Transaction Report (STR) was filed to NFIU goAML.", "str_filed, nfiu"),
        ),
        extra_rules=(
            "Domain notes: NIBSS Instant Payment (NIP) timeouts use response code 09/91. "
            "Use `query_nibss_tsq` for single-transaction status checks and `fetch_live_fx_rates` for FX conversions."
        ),
        enabled_live_tools=("fetch_live_fx_rates", "query_nibss_tsq"),
    ),
    "retail_supply": DomainPack(
        id="retail_supply",
        default_title="Inventory & Supply Operations",
        description="Multi-branch retail replenishment, stock-out risk, supplier SLA compliance, and shrinkage.",
        docs_dir="data/packs/retail_supply",
        suggested_prompts=(
            "Which branches have fast-moving SKUs below 5 days of supply, and which delayed supplier POs apply?",
            "List purchase orders with billed unit cost above contracted cost and cite the SLA penalty rule.",
            "Check weather advisory for Lagos and Abuja delivery corridors.",
        ),
        glossary=(
            ("branch_inventory", "days_of_supply", "On-hand units divided by average daily sales velocity (DOS).", "dos, cover_days"),
            ("branch_inventory", "reorder_point", "Minimum on-hand threshold triggering central hub replenishment.", "rop, min_stock"),
            ("purchase_orders", "contracted_unit_cost_ngn", "Agreed supplier rate-card unit cost in NGN.", "rate_card, agreed_cost"),
            ("purchase_orders", "billed_unit_cost_ngn", "Invoiced unit cost in NGN; variances >5% require review.", "invoice_cost, billed"),
            ("suppliers", "otif_target_pct", "On-Time In-Full (OTIF) contractual delivery target percentage.", "otif, sla_target"),
            ("store_sales_shrinkage", "shrinkage_units", "Units lost to expiry, damage, or unexplained stock loss.", "loss, wastage, shrink"),
        ),
        extra_rules=(
            "Domain notes: DOS < 5 days flags imminent stock-out risk. "
            "Use `fetch_city_weather` for corridor dispatch advisories and `fetch_live_fx_rates` for imported SKU price checks."
        ),
        enabled_live_tools=("fetch_city_weather", "fetch_live_fx_rates"),
    ),
    "healthcare": DomainPack(
        id="healthcare",
        default_title="Claims Review",
        description="HMO/NHIA claims adjudication, pre-authorization compliance, cold-chain pharmacy, and lab SLA.",
        docs_dir="data/packs/healthcare",
        suggested_prompts=(
            "Flag pending HMO claims exceeding the NHIA tariff ceiling by more than 15%, grouped by hospital, and cite the rejection rule.",
            "Check active OpenFDA recalls for any low-stock insulin or vaccine batches.",
            "Which lab orders breached turnaround SLA this month?",
        ),
        glossary=(
            ("hmo_claims", "pa_code", "HMO Pre-Authorization (PA) approval reference required before inpatient or surgical billing.", "preauth, pa, auth_code"),
            ("hmo_claims", "tariff_ceiling_ngn", "Approved NHIA/HMO maximum reimbursable tariff in NGN.", "tariff, ceiling, cap"),
            ("hmo_claims", "icd10_code", "WHO ICD-10 standardized clinical diagnosis code.", "diagnosis_code, icd"),
            ("hmo_claims", "claim_flag", "Automated adjudication flag: clean, missing_pa, tariff_overbill, potential_duplicate.", "flag, exception"),
            ("pharmacy_inventory", "cold_chain", "Temperature-sensitive stock requiring continuous 2–8°C refrigeration.", "refrigerated, temp_sensitive"),
            ("lab_orders_lims", "turnaround_minutes", "Elapsed minutes from lab order creation to verified result (TAT).", "tat, lab_time"),
        ),
        extra_rules=(
            "Domain notes: Claims exceeding tariff_ceiling_ngn by >15% without exception require hold & resubmission. "
            "Use `check_openfda_recalls` to verify active drug enforcement/recall notices against `pharmacy_inventory`."
        ),
        enabled_live_tools=("check_openfda_recalls",),
    ),
}


def get_active_pack() -> DomainPack:
    raw = (os.getenv("INSIGHTS_DOMAIN_PACK") or "generic").strip().lower()
    return PACKS.get(raw, PACKS["generic"])


def get_app_title() -> str:
    override = (os.getenv("APP_TITLE") or "").strip()
    if override:
        return override
    return get_active_pack().default_title


def seed_pack_documents_and_glossary(sources_store, pack: DomainPack | None = None) -> Dict[str, int]:
    """Idempotently index the active pack's Markdown docs and seed blank glossary entries."""
    active = pack or get_active_pack()
    docs_indexed = 0
    glossary_seeded = 0

    if active.docs_dir:
        docs_path = Path(AGENT_ROOT) / active.docs_dir
        if docs_path.is_dir():
            doc_rows = (
                sources_store.list_documents()
                if hasattr(sources_store, "list_documents")
                else sources_store.list_sources().get("documents", [])
            )
            existing_names = {str(d.get("filename") or "").lower() for d in doc_rows}
            supported_exts = {".pdf", ".docx", ".md", ".txt"}
            doc_files = sorted(
                p for p in docs_path.iterdir()
                if p.is_file() and p.suffix.lower() in supported_exts
            )
            for doc_file in doc_files:
                if doc_file.name.lower() in existing_names:
                    continue
                sources_store.ingest_document(
                    doc_file.name,
                    doc_file.read_bytes(),
                    category=active.id,
                )
                docs_indexed += 1

    if active.glossary:
        current_dict = {
            (e["table_name"], e["column_name"]): e
            for e in sources_store.get_data_dictionary()
        }
        for table_name, col_name, desc, aliases in active.glossary:
            existing = current_dict.get((table_name, col_name))
            if existing is None:
                continue
            if (existing.get("description") or "").strip():
                continue  # Never overwrite analyst edits
            sources_store.update_dictionary_entry(table_name, col_name, desc, aliases=aliases)
            glossary_seeded += 1

    return {"docs_indexed": docs_indexed, "glossary_seeded": glossary_seeded}
