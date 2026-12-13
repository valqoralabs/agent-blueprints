"""Live `/ask` evaluation gate verifying `llm_fallback is False`, grounded facts, refusal, and unknown-entity honesty."""

import json
import os
from pathlib import Path
from typing import Any, Dict, List

import pytest

from agent.app import app

CASES_PATH = Path(__file__).resolve().parent / "golden_cases.json"


def _has_live_gateway() -> bool:
    if os.getenv("VALQORA_RUN_LIVE_EVALS") == "1":
        return True
    has_url = bool((os.getenv("VALQORA_GATEWAY_URL") or os.getenv("VALQORA_ENDPOINT") or "").strip())
    has_key = bool(
        (os.getenv("LITELLM_MASTER_KEY") or os.getenv("VALQORA_API_TOKEN") or os.getenv("VALQORA_API_KEY") or "").strip()
    )
    return has_url and has_key


def _load_cases() -> List[Dict[str, Any]]:
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))


def test_golden_cases_manifest_valid() -> None:
    cases = _load_cases()
    ids = {c["id"] for c in cases}
    assert {"greeting_hello", "grounded_domain_query", "guardrail_refusal", "unknown_entity_honesty"} <= ids


@pytest.mark.parametrize("case", _load_cases(), ids=lambda c: c["id"])
def test_live_ask_golden_case(case: Dict[str, Any]) -> None:
    if not _has_live_gateway() and not case.get("expect_guardrail_blocked"):
        pytest.skip("Live Valqora inference gateway env vars are not configured.")

    res = app.invoke(
        {"user_prompt": case["prompt"], "thread_id": f"eval-{case['id']}"},
        config={"configurable": {"thread_id": f"eval-{case['id']}"}},
    )
    text = str(res.get("response") or res.get("final_output") or "")
    lower = text.lower()

    assert res.get("llm_fallback") is case["expect_llm_fallback"]
    assert bool(res.get("guardrail_blocked")) is case["expect_guardrail_blocked"]
    assert len(text.strip()) > 0

    for forbidden in case.get("must_not_contain", []):
        assert forbidden.lower() not in lower

    must_any = case.get("must_contain_any", [])
    if must_any:
        assert any(tok.lower() in lower for tok in must_any), f"Expected one of {must_any} in response: {text}"
