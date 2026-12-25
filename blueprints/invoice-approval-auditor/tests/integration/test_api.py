"""Integration tests for Invoice Approval Auditor HTTP runtime contract."""

import json
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest
from valqora.client import GatewayClient
from valqora.serve import create_server

from infra.config import AGENT_ROOT


@pytest.fixture()
def running_server(monkeypatch: pytest.MonkeyPatch):
    tmp_dir = Path(tempfile.mkdtemp(prefix="vq-inv-api-"))
    monkeypatch.setenv("VALQORA_API_KEY", "test-api-key-123")
    monkeypatch.setenv("VALQORA_SQLITE_DB", str(tmp_dir / "state.db"))
    monkeypatch.setenv("VALQORA_MEMORY_DB", str(tmp_dir / "checkpoints.db"))
    monkeypatch.chdir(AGENT_ROOT)

    srv = create_server(entrypoint="agent.py:app", host="127.0.0.1", port=0)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", "test-api-key-123"
    finally:
        srv.shutdown()
        srv.server_close()


def _http_json(url: str, *, method: str = "GET", token: str = "", body: dict | None = None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_healthz_auth_state_action_ask_and_threads(running_server) -> None:
    base_url, token = running_server

    status, health = _http_json(f"{base_url}/healthz")
    assert status == 200
    assert health["status"] == "ok"

    with pytest.raises(urllib.error.HTTPError) as unauth:
        _http_json(f"{base_url}/api/state")
    assert unauth.value.code == 401

    status, state = _http_json(f"{base_url}/api/state", token=token)
    assert status == 200
    assert state["status"] == "OK"
    assert len(state["records"]) == 10
    assert len(state["kpis"]) == 4
    inv_8805 = next(r for r in state["records"] if r["id"] == "INV-2026-8805")
    assert inv_8805["variance_usd"] == 1780.0
    assert len(inv_8805["line_comparisons"]) == 2

    status, act_res = _http_json(
        f"{base_url}/api/action",
        method="POST",
        token=token,
        body={"action": "dispute", "record_id": "INV-2026-8805", "note": "GRN qty mismatch"},
    )
    assert status == 200
    assert act_res["new_status"] == "disputed"

    turn1 = {
        "choices": [{
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "get_record",
                        "arguments": json.dumps({"record_id": "INV-2026-8802"}),
                    },
                }],
            }
        }]
    }
    turn2 = {
        "choices": [{
            "message": {
                "role": "assistant",
                "content": "**Domain Data:** `INV-2026-8802` bills **$4,200.00** with no PO reference.",
            }
        }]
    }
    with patch.object(GatewayClient, "chat_completion", side_effect=[turn1, turn2]):
        status, ask_res = _http_json(
            f"{base_url}/ask",
            method="POST",
            token=token,
            body={"prompt": "Audit INV-2026-8802", "thread_id": "thr-inv-1"},
        )
    assert status == 200
    assert ask_res["llm_fallback"] is False
    assert "4,200" in ask_res["response"]

    status, threads_res = _http_json(f"{base_url}/api/threads", token=token)
    assert status == 200
    assert any(t["thread_id"] == "thr-inv-1" for t in threads_res["threads"])


def test_sweep_endpoint_auth_and_domain_variances(running_server) -> None:
    base_url, token = running_server

    with pytest.raises(urllib.error.HTTPError) as unauth:
        _http_json(f"{base_url}/api/sweep", method="POST", body={})
    assert unauth.value.code == 401

    status, receipt = _http_json(f"{base_url}/api/sweep", method="POST", token=token, body={})
    assert status == 200
    assert receipt["status"] == "ok"
    assert "AP audit:" in receipt["headline"]
    assert "$" in receipt["headline"]
    assert receipt["findings_count"] > 0
    assert receipt["critical_count"] > 0
    assert receipt["pending_approvals"] > 0
    assert receipt["llm_cost_usd"] == 0.0
    assert receipt["warehouse_bytes_billed"] == 0
    assert receipt["warehouse_cost_usd"] == 0.0
    assert len(receipt["items"]) > 0
    assert set(receipt.keys()) == {
        "status",
        "headline",
        "summary",
        "findings_count",
        "critical_count",
        "pending_approvals",
        "guardrail_blocks",
        "llm_cost_usd",
        "warehouse_bytes_billed",
        "warehouse_cost_usd",
        "items",
    }
