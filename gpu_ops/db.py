"""Incident log in SQLite (stdlib, one file, no server to run)."""
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "incidents.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint   TEXT NOT NULL,      -- Alertmanager's id for this alert + labels
    started_at    TEXT NOT NULL,
    alertname     TEXT NOT NULL,
    severity      TEXT,
    gpu           TEXT,
    summary       TEXT,
    runbook       TEXT,               -- SOP file name, from the alert annotation
    labels        TEXT NOT NULL,      -- all labels as JSON
    status        TEXT NOT NULL,      -- firing | resolved
    resolved_at   TEXT,
    report        TEXT,               -- JSON incident report
    report_source TEXT,               -- llm | fallback
    created_at    TEXT NOT NULL,
    UNIQUE (fingerprint, started_at)  -- Alertmanager repeats alerts; store each once
)"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect():
    path = Path(os.environ.get("INCIDENT_DB", DEFAULT_PATH))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    return conn


def record_alert(alert):
    """Store one alert from an Alertmanager webhook.

    Returns (incident id, needs_report). needs_report is True only the first
    time a firing alert is seen, so repeats do not trigger new reports.
    """
    labels, notes = alert["labels"], alert["annotations"]
    key = (alert["fingerprint"], alert["startsAt"])
    conn = connect()
    try:
        row = conn.execute(
            "SELECT id FROM incidents WHERE fingerprint = ? AND started_at = ?", key
        ).fetchone()
        if row and alert["status"] == "resolved":
            conn.execute(
                "UPDATE incidents SET status = 'resolved', resolved_at = ? WHERE id = ?",
                (alert["endsAt"], row["id"]),
            )
            conn.commit()
            return row["id"], False
        if row:
            return row["id"], False
        cur = conn.execute(
            """INSERT INTO incidents (fingerprint, started_at, alertname, severity, gpu,
                   summary, runbook, labels, status, resolved_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (*key, labels.get("alertname", "unknown"), labels.get("severity"), labels.get("gpu"),
             notes.get("summary"), notes.get("runbook"), json.dumps(labels), alert["status"],
             alert["endsAt"] if alert["status"] == "resolved" else None, now()),
        )
        conn.commit()
        return cur.lastrowid, alert["status"] == "firing"
    finally:
        conn.close()


def save_report(incident_id, report, source):
    conn = connect()
    try:
        conn.execute(
            "UPDATE incidents SET report = ?, report_source = ? WHERE id = ?",
            (json.dumps(report), source, incident_id),
        )
        conn.commit()
    finally:
        conn.close()


def _as_dict(row):
    item = dict(row)
    item["labels"] = json.loads(item["labels"])
    item["report"] = json.loads(item["report"]) if item["report"] else None
    return item


def get(incident_id):
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        return _as_dict(row) if row else None
    finally:
        conn.close()


def latest(limit=20):
    conn = connect()
    try:
        rows = conn.execute("SELECT * FROM incidents ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [_as_dict(r) for r in rows]
    finally:
        conn.close()
