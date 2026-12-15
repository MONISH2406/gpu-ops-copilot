import json

import httpx
import pytest
from fastapi.testclient import TestClient

from gpu_ops import api, copilot


def alert(status="firing", **labels):
    return {
        "status": status,
        "labels": {"alertname": "GpuHighTemperature", "severity": "warning", "gpu": "0", **labels},
        "annotations": {"summary": "GPU 0 at 82.0 C for over 1 minute", "runbook": "gpu-overheat"},
        "startsAt": "2026-12-15T10:00:00Z",
        "endsAt": "2026-12-15T10:05:00Z" if status == "resolved" else "0001-01-01T00:00:00Z",
        "fingerprint": "abc123",
    }


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("INCIDENT_DB", str(tmp_path / "test.db"))
    copilot._vectors.clear()
    return TestClient(api.app)


def ollama_down(*args, **kwargs):
    raise httpx.ConnectError("connection refused")


def fake_ollama(chat_reply):
    """Stand-in for Ollama + Prometheus: word-count embeddings, fixed chat reply."""
    words = ["temperature", "heat", "memory", "power", "cooling", "workload", "nvidia-smi", "exporter"]

    def post(url, payload, timeout=120):
        if url.endswith("/api/embed"):
            return {"embeddings": [[t.lower().count(w) + 0.01 for w in words] for t in payload["input"]]}
        return {"message": {"content": json.dumps(chat_reply)}}

    return post


def test_firing_then_resolved_is_one_incident(client, monkeypatch):
    monkeypatch.setattr(copilot, "_post", ollama_down)
    monkeypatch.setattr(copilot, "_get", ollama_down)
    first = client.post("/alerts", json={"alerts": [alert()]}).json()["stored"][0]
    again = client.post("/alerts", json={"alerts": [alert()]}).json()["stored"][0]  # Alertmanager repeat
    client.post("/alerts", json={"alerts": [alert("resolved")]})
    assert first == again
    incidents = client.get("/incidents").json()
    assert len(incidents) == 1
    assert incidents[0]["status"] == "resolved"


def test_ollama_down_gives_sop_fallback(client, monkeypatch):
    monkeypatch.setattr(copilot, "_post", ollama_down)
    monkeypatch.setattr(copilot, "_get", ollama_down)
    incident_id = client.post("/alerts", json={"alerts": [alert()]}).json()["stored"][0]
    incident = client.get(f"/incidents/{incident_id}").json()
    assert incident["report_source"] == "fallback"
    assert "gpu-overheat#1" in incident["report"]["sop_refs"]
    assert incident["report"]["review_status"].startswith("draft")


def fake_prometheus(reasons):
    """Stand-in for Prometheus: a flat 82 C series and the given clock event reasons."""
    def get(url, params, timeout=5):
        if url.endswith("/query_range"):
            return {"data": {"result": [{"metric": {"gpu": "0"}, "values": [[0, "80"], [15, "82"]]}]}}
        return {"data": {"result": [{"metric": {"gpu": "0", "reason": r}, "value": [0, "1"]} for r in reasons]}}
    return get


GOOD_REPLY = {
    "summary": "GPU 0 ran hot under load", "likely_cause": "sustained inference load",
    "actions": ["Check what is running with nvidia-smi", "gpu-overheat#4"],
    "sop_refs": ["gpu-overheat#4", "made-up#9"],
    # a model may also try to decide escalation itself; it must be ignored
    "escalate": True, "escalation_reason": "0x40 stays active",
}


def test_grounded_llm_report_is_kept_and_cleaned(client, monkeypatch):
    monkeypatch.setattr(copilot, "_post", fake_ollama(GOOD_REPLY))
    monkeypatch.setattr(copilot, "_get", ollama_down)  # Prometheus down: metrics unknown
    incident_id = client.post("/alerts", json={"alerts": [alert()]}).json()["stored"][0]
    report = client.get(f"/incidents/{incident_id}").json()["report"]
    assert report["sop_refs"] == ["gpu-overheat#4"]  # invented section dropped
    assert report["actions"] == ["Check what is running with nvidia-smi"]  # id-only action dropped
    assert any("metrics unknown" in line for line in report["evidence"])
    assert report["escalate"] is False  # warning alert, no hardware reason: the model's "True" is ignored


def test_hardware_thermal_slowdown_escalates(client, monkeypatch):
    monkeypatch.setattr(copilot, "_post", fake_ollama(GOOD_REPLY))
    monkeypatch.setattr(copilot, "_get", fake_prometheus({"hw_thermal_slowdown"}))
    incident_id = client.post("/alerts", json={"alerts": [alert()]}).json()["stored"][0]
    report = client.get(f"/incidents/{incident_id}").json()["report"]
    assert report["escalate"] is True
    assert "hw_thermal_slowdown" in report["escalation_reason"]
    assert "temperature C: min 80.0, max 82.0, last 82.0" in report["evidence"]


def test_ungrounded_llm_report_is_rejected(client, monkeypatch):
    reply = {"summary": "x", "likely_cause": "x", "actions": ["Reboot now"], "sop_refs": ["made-up#1"]}
    monkeypatch.setattr(copilot, "_post", fake_ollama(reply))
    monkeypatch.setattr(copilot, "_get", ollama_down)
    incident_id = client.post("/alerts", json={"alerts": [alert()]}).json()["stored"][0]
    incident = client.get(f"/incidents/{incident_id}").json()
    assert incident["report_source"] == "fallback"
    assert "Reboot now" not in incident["report"]["actions"]


def test_sop_sections_are_numbered():
    ids = {s["id"] for s in copilot.sop_sections()}
    assert {"gpu-overheat#1", "gpu-memory-pressure#4", "exporter-down#2"} <= ids
