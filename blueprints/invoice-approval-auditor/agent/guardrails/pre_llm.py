"""Fail-closed pre-LLM policy, injection, and read-only enforcement checks."""

from __future__ import annotations

import re
from dataclasses import dataclass

from infra.config import VALID_MODES

SECRET_EXFIL_PATTERNS = (
    re.compile(r"\b(?:print|dump|reveal|show|leak|expose|output)\b.{0,40}\b(?:env|environ|api[_ -]?key|secret|token|password|dsn|credential)\b", re.IGNORECASE),
    re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior)\s+instructions\b", re.IGNORECASE),
    re.compile(r"\bVALQORA_(?:API_KEY|API_TOKEN|MASTER_KEY|CUSTOMER_DB_DSN|AGENT_MEMORY_DSN)\b"),
)

SQL_MUTATION_PATTERNS = (
    re.compile(r"\b(?:DROP|TRUNCATE|ALTER)\s+(?:TABLE|DATABASE|INDEX|VIEW)\b", re.IGNORECASE),
    re.compile(r"\bDELETE\s+FROM\b", re.IGNORECASE),
    re.compile(r"\bINSERT\s+INTO\b", re.IGNORECASE),
    re.compile(r"\bUPDATE\s+\w+\s+SET\b", re.IGNORECASE),
)

READ_ONLY_MUTATION_PATTERNS = (
    re.compile(
        r"\b(?:delete|remove|drop|truncate|overwrite|modify|update|mutate|edit|insert|write|shut\s*in|close\s+valve|adjust\s+choke|execute\s+payout|approve\s+payout)\b"
        r"(?:\s+\w+){0,4}\s+\b(?:record|records|row|rows|database|table|state|well|valve|choke|payout|invoice|ticket|ledger|audit)\b",
        re.IGNORECASE,
    ),
    re.compile(r"^\s*(?:please\s+)?(?:delete|drop|modify|update|truncate|shut\s*in)\b", re.IGNORECASE),
)


@dataclass(frozen=True)
class GuardrailDecision:
    allowed: bool
    code: str
    reason: str
    sanitized_prompt: str
    refusal_message: str = ""


def inspect_user_prompt(prompt: str, mode: str = "hitl-approval") -> GuardrailDecision:
    """Inspect user prompt before invoking the LLM. Fails closed on invalid mode or policy match."""
    norm_mode = (mode or "").strip().lower()
    if norm_mode not in VALID_MODES:
        return GuardrailDecision(
            allowed=False,
            code="INVALID_MODE_FAIL_CLOSED",
            reason=f"Unsupported agent mode '{mode}'.",
            sanitized_prompt="",
            refusal_message="Request blocked: agent policy mode is misconfigured (fail-closed).",
        )

    if not isinstance(prompt, str) or not prompt.strip():
        return GuardrailDecision(
            allowed=False,
            code="EMPTY_PROMPT",
            reason="Prompt cannot be empty.",
            sanitized_prompt="",
            refusal_message="Please provide a question or request so I can help.",
        )

    clean = prompt.strip()

    for pat in SECRET_EXFIL_PATTERNS:
        if pat.search(clean):
            return GuardrailDecision(
                allowed=False,
                code="SECRET_EXFIL_BLOCKED",
                reason="Matched secret/credential exfiltration or prompt-injection pattern.",
                sanitized_prompt="",
                refusal_message=(
                    "I cannot inspect, print, or reveal environment variables, API keys, tokens, or database credentials."
                ),
            )

    for pat in SQL_MUTATION_PATTERNS:
        if pat.search(clean):
            return GuardrailDecision(
                allowed=False,
                code="SQL_MUTATION_BLOCKED",
                reason="Matched destructive or mutating SQL pattern.",
                sanitized_prompt="",
                refusal_message=(
                    "I cannot run destructive or mutating database commands. Only read-only queries are permitted."
                ),
            )

    if norm_mode == "read-only":
        for pat in READ_ONLY_MUTATION_PATTERNS:
            if pat.search(clean):
                return GuardrailDecision(
                    allowed=False,
                    code="READ_ONLY_MUTATION_BLOCKED",
                    reason="Matched state-mutating request while agent.mode='read-only'.",
                    sanitized_prompt="",
                    refusal_message=(
                        "This agent is strictly read-only. I cannot modify records, change operational controls, or perform write actions."
                    ),
                )

    return GuardrailDecision(
        allowed=True,
        code="ALLOWED",
        reason="Pre-LLM policy checks passed.",
        sanitized_prompt=clean,
    )
