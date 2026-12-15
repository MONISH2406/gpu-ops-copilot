"""Incident API: receives Alertmanager webhooks, stores incidents, serves reports.

    uvicorn gpu_ops.api:app --port 8000        # docs at http://127.0.0.1:8000/docs
"""
from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict

from gpu_ops import copilot, db, nvsmi

app = FastAPI(title="GPU Ops Copilot", description="GPU alerts in, incident reports out.")


class Alert(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: str  # firing | resolved
    labels: dict[str, str]
    annotations: dict[str, str] = {}
    startsAt: str
    endsAt: str = ""
    fingerprint: str


class AlertmanagerWebhook(BaseModel):
    model_config = ConfigDict(extra="ignore")
    alerts: list[Alert]


@app.post("/alerts")
def receive_alerts(payload: AlertmanagerWebhook, background: BackgroundTasks):
    """Alertmanager calls this. New firing alerts get a report written in the background."""
    stored = []
    for alert in payload.alerts:
        incident_id, needs_report = db.record_alert(alert.model_dump())
        if needs_report:
            background.add_task(copilot.write_report, incident_id)
        stored.append(incident_id)
    return {"stored": stored}


@app.get("/incidents")
def list_incidents(limit: int = 20):
    return db.latest(limit)


@app.get("/incidents/{incident_id}")
def get_incident(incident_id: int):
    incident = db.get(incident_id)
    if incident is None:
        raise HTTPException(404, "No such incident")
    return incident


@app.post("/incidents/{incident_id}/report")
def rewrite_report(incident_id: int):
    """Write the report again, e.g. after Ollama was down the first time."""
    if db.get(incident_id) is None:
        raise HTTPException(404, "No such incident")
    return copilot.write_report(incident_id)


@app.get("/gpu")
def gpu_now():
    """Live reading straight from nvidia-smi."""
    try:
        return nvsmi.query()
    except Exception as error:
        raise HTTPException(503, f"nvidia-smi failed: {error}")


@app.get("/health")
def health():
    return {"ok": True}
