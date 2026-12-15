"""Writes incident reports with a local LLM (Ollama), grounded in the SOPs.

Flow for one incident:
  1. retrieve the SOP sections closest to the alert (embeddings = small RAG)
  2. pull the last 10 minutes of metrics for that GPU from Prometheus
  3. the local model writes the analysis as JSON that must match `Analysis`
  4. guardrails: the model must cite SOP sections it was given and write real
     steps; facts (evidence) and the escalation decision come from code, never
     from the model. If anything fails, store a fallback built from the SOP.
Every report is a draft: an engineer reviews it before acting (human in the loop).
"""
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import httpx
from pydantic import BaseModel, Field, ValidationError

from gpu_ops import db

OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
PROMETHEUS = os.environ.get("PROMETHEUS_URL", "http://127.0.0.1:9090")
SOP_DIR = Path(__file__).resolve().parent.parent / "sop"

# Clock event reasons that mean the hardware itself is protecting the GPU.
HARDWARE_REASONS = {"hw_thermal_slowdown", "hw_slowdown", "hw_power_brake_slowdown"}


class Analysis(BaseModel):
    """The only part of the report the model writes."""
    summary: str = Field(description="One sentence: what happened and on which GPU, using only given facts")
    likely_cause: str = Field(description="Most likely cause the evidence supports, or what is still unknown")
    actions: list[str] = Field(description="3 to 6 steps for the engineer, written as instructions, from the SOP")
    sop_refs: list[str] = Field(description="Ids of the SOP sections the actions came from, e.g. gpu-overheat#4")


SYSTEM_PROMPT = """You are a data-centre GPU operations assistant. You write the analysis part
of an incident report for the on-site engineer.
Rules:
1. Use only the alert, the metrics and the SOP sections given. Never invent a reading, time or
   cause they do not support. If the metrics are unknown, say the cause cannot be confirmed yet.
2. actions: 3 to 6 steps written as plain instructions, for example
   "Run nvidia-smi and check the temperature stayed above 80 C for over a minute".
   Take them from the SOP sections. Do not write section ids inside actions.
3. sop_refs: the ids of the SOP sections your actions came from, exactly as shown in square
   brackets, for example "gpu-overheat#1".
4. Never tell the engineer to stop a customer workload or reboot a server without approval
   from the on-call lead."""


# ---------- HTTP (one place, so tests can replace it) ----------

def _post(url, payload, timeout=180):
    response = httpx.post(url, json=payload, timeout=timeout)
    response.raise_for_status()
    return response.json()


def _get(url, params, timeout=5):
    response = httpx.get(url, params=params, timeout=timeout)
    response.raise_for_status()
    return response.json()


# ---------- SOP retrieval ----------

def sop_sections():
    """Split every SOP into its numbered '## ' sections: id = '<file>#<number>'."""
    sections = []
    for path in sorted(SOP_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = text.splitlines()[0].lstrip("# ").strip()
        for part in text.split("\n## ")[1:]:
            heading, _, body = part.partition("\n")
            number = heading.split(".")[0].strip()
            sections.append({
                "id": f"{path.stem}#{number}",
                "sop": path.stem,
                "text": f"{title} - {heading.strip()}\n{body.strip()}",
            })
    return sections


_vectors = {}  # section id -> embedding; the SOPs are small, so keep them in memory


def _embed(texts):
    return _post(f"{OLLAMA}/api/embed", {"model": EMBED_MODEL, "input": texts})["embeddings"]


def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def retrieve(query, k=4):
    """Return the k SOP sections closest in meaning to the query."""
    sections = sop_sections()
    missing = [s for s in sections if s["id"] not in _vectors]
    if missing:
        for section, vector in zip(missing, _embed([s["text"] for s in missing])):
            _vectors[section["id"]] = vector
    query_vector = _embed([query])[0]
    ranked = sorted(sections, key=lambda s: _cosine(query_vector, _vectors[s["id"]]), reverse=True)
    return ranked[:k]


# ---------- metrics context ----------

METRICS = {
    "temperature C": "gpu_temperature_celsius",
    "power W": "gpu_power_draw_watts",
    "utilization %": "gpu_utilization_percent",
    "memory used %": "100 * gpu_memory_used_bytes / gpu_memory_total_bytes",
    "SM clock MHz": "gpu_sm_clock_hertz / 1e6",
}


def metrics_context(gpu, minutes=10):
    """Min / max / last of each metric over the last minutes, plus active clock
    event reasons. Returns (text lines, set of reasons or None if unknown).
    Stops at the first Prometheus failure: on Windows each refused connection
    costs about 2 seconds."""
    end = datetime.now(timezone.utc).timestamp()
    lines = []
    try:
        for label, expr in METRICS.items():
            data = _get(f"{PROMETHEUS}/api/v1/query_range",
                        {"query": expr, "start": end - minutes * 60, "end": end, "step": 15})
            series = [s for s in data["data"]["result"] if s["metric"].get("gpu") == gpu]
            values = [float(v) for _, v in series[0]["values"]] if series else []
            lines.append(f"{label}: min {min(values):.1f}, max {max(values):.1f}, last {values[-1]:.1f}"
                         if values else f"{label}: unknown (no data)")
        data = _get(f"{PROMETHEUS}/api/v1/query",
                    {"query": f'gpu_clock_event_reason_active{{gpu="{gpu}"}} == 1'})
        reasons = {r["metric"]["reason"] for r in data["data"]["result"]}
        lines.append(f"clock event reasons active now: {', '.join(sorted(reasons)) or 'none'}")
        return lines, reasons
    except (httpx.HTTPError, KeyError):
        return [f"metrics unknown: Prometheus at {PROMETHEUS} did not answer"], None


def escalation(incident, reasons):
    """Decided by rules, not by the model, so it cannot be talked into or out of it."""
    hardware = sorted((reasons or set()) & HARDWARE_REASONS)
    if hardware:
        return True, "Hardware protection active: " + ", ".join(hardware)
    if incident.get("severity") == "critical":
        return True, "Critical alert"
    return False, "No escalation trigger in the data: follow the SOP steps"


# ---------- report ----------

def _analyse(incident, sections, metrics):
    context = "\n\n".join(f"[{s['id']}]\n{s['text']}" for s in sections)
    prompt = (
        f"ALERT: {incident['alertname']} (severity {incident['severity']}) on GPU {incident['gpu']}\n"
        f"Alert summary: {incident['summary']}\nStarted: {incident['started_at']}\n\n"
        "METRICS, last 10 minutes:\n" + "\n".join(metrics) +
        f"\n\nSOP SECTIONS:\n{context}"
    )
    reply = _post(f"{OLLAMA}/api/chat", {
        "model": MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": prompt}],
        "format": Analysis.model_json_schema(),  # Ollama structured output: JSON shaped like Analysis
        "stream": False,
        "options": {"temperature": 0},
    })
    return Analysis.model_validate_json(reply["message"]["content"])


def _check(analysis, sections):
    """Guardrails on the model's output. Raises ValueError if it is unusable."""
    given = {s["id"] for s in sections}
    refs = [r for r in analysis.sop_refs if r in given]
    actions = [a for a in analysis.actions if not re.fullmatch(r"\s*[\w-]+#\d+\s*", a)]
    if not refs:
        raise ValueError("model cited no SOP section it was given")
    if not actions:
        raise ValueError("model wrote no usable actions")
    return analysis.model_copy(update={"sop_refs": refs, "actions": actions})


def fallback_analysis(incident, reason):
    """No usable model output: give the engineer the SOP steps for this alert, unchanged."""
    steps = [s for s in sop_sections() if s["sop"] == (incident.get("runbook") or "")]
    return Analysis(
        summary=incident.get("summary") or incident["alertname"],
        likely_cause="Not analysed: " + reason,
        actions=[s["text"].splitlines()[0] for s in steps] or ["No SOP for this alert: escalate to the on-call lead."],
        sop_refs=[s["id"] for s in steps],
    )


def write_report(incident_id):
    incident = db.get(incident_id)
    gpu = incident["gpu"] or "0"
    metrics, reasons = metrics_context(gpu)
    try:
        nearest = retrieve(f"{incident['alertname']}: {incident['summary']}")
        # always give the alert's own runbook, plus the two closest sections from other SOPs
        own = [s for s in sop_sections() if s["sop"] == incident["runbook"]]
        sections = own + [s for s in nearest if s["sop"] != incident["runbook"]][:2]
        analysis = _check(_analyse(incident, sections, metrics), sections)
        source, model = "llm", MODEL
    except (httpx.HTTPError, ValidationError, ValueError, KeyError) as error:
        analysis = fallback_analysis(incident, f"{type(error).__name__}: {error}"[:200])
        source, model = "fallback", None
    escalate, why = escalation(incident, reasons)
    report = analysis.model_dump() | {
        "evidence": [f"alert: {incident['summary']}"] + metrics,
        "escalate": escalate,
        "escalation_reason": why,
        "model": model,
        "review_status": "draft - engineer must review before acting",
        "generated_at": db.now(),
    }
    db.save_report(incident_id, report, source)
    return report
