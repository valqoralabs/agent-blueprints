"""Fail-closed post-LLM zero-secrets & PII output guardrail."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

SECRET_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(api[_-]?key\s*[:=]\s*['\"]?)([a-zA-Z0-9_\-\.]{12,})(['\"]?)"), r"\1[REDACTED_SECRET]\3"),
    (re.compile(r"(?i)(bearer\s+)([a-zA-Z0-9_\-\.]{12,})"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)(postgres(?:ql)?://[^:\s]+:)([^@\s]+)(@)"), r"\1[REDACTED_PASSWORD]\3"),
    (re.compile(r"(?i)((?:secret|token|password|credential)\s*[:=]\s*['\"]?)([^\s'\"]{8,})(['\"]?)"), r"\1[REDACTED_SECRET]\3"),
)

PII_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    (re.compile(r"\b(?:\d[ -]*?){13,16}\b"), "[REDACTED_CARD]"),
)


def assert_no_secrets(text: str) -> None:
    """Raise ValueError if raw credentials or secret tokens are detected."""
    for pat, _ in SECRET_PATTERNS:
        if pat.search(text or ""):
            raise ValueError("[Zero-Secrets Guardrail] Potential credential or secret leak blocked.")


def redact_secrets_and_pii(text: str, *, redact_pii: bool = True) -> Tuple[str, List[str]]:
    """Redact credentials and sensitive PII patterns from output text."""
    findings: List[str] = []
    cleaned = text
    for pat, replacement in SECRET_PATTERNS:
        if pat.search(cleaned):
            findings.append("secret_redacted")
            cleaned = pat.sub(replacement, cleaned)
    if redact_pii:
        for pat, replacement in PII_PATTERNS:
            if pat.search(cleaned):
                findings.append("pii_redacted")
                cleaned = pat.sub(replacement, cleaned)
    return cleaned, sorted(set(findings))


def sanitize_output(
    payload: Dict[str, Any],
    *,
    strict_secrets: bool = False,
    redact_pii: bool = True,
) -> Dict[str, Any]:
    """
    Fail-closed post-LLM sanitizer registered as `compile_flow(..., handlers={"guardrail": ...})`.
    Never returns a self-referential reference to `payload` and masks secrets in-place.
    """
    if not isinstance(payload, dict):
        raise ValueError("Guardrail expected a dictionary state payload.")

    flags: List[str] = []
    for key in ("response", "final_output"):
        val = payload.get(key)
        if isinstance(val, str) and val:
            if strict_secrets:
                assert_no_secrets(val)
            sanitized_text, found = redact_secrets_and_pii(val, redact_pii=redact_pii)
            payload[key] = sanitized_text
            flags.extend(found)

    return {
        "clean": len(flags) == 0,
        "redactions": sorted(set(flags)),
    }
