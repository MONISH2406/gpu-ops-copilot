"""Send a fake Alertmanager webhook to the incident API, to test the report
pipeline without waiting for the GPU to really overheat.

    python scripts/send_test_alert.py [GpuHighTemperature|GpuMemoryNearlyFull|NvidiaSmiNotResponding]
"""
import sys
import time
import uuid

import httpx

ALERTS = {
    "GpuHighTemperature": ("warning", "gpu-overheat", "GPU 0 at 82.4 C for over 1 minute"),
    "GpuMemoryNearlyFull": ("warning", "gpu-memory-pressure", "GPU 0 memory 93% used"),
    "NvidiaSmiNotResponding": ("critical", "gpu-driver-unresponsive",
                               "nvidia-smi stopped answering on laptop-rtx3060 (driver hang or GPU lost)"),
}

name = sys.argv[1] if len(sys.argv) > 1 else "GpuHighTemperature"
severity, runbook, summary = ALERTS[name]
alert = {
    "status": "firing",
    "labels": {"alertname": name, "severity": severity, "gpu": "0", "host": "laptop-rtx3060", "test": "true"},
    "annotations": {"summary": f"[TEST] {summary}", "runbook": runbook},
    "startsAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "fingerprint": uuid.uuid4().hex[:16],
}
incident_id = httpx.post("http://127.0.0.1:8000/alerts", json={"alerts": [alert]}).json()["stored"][0]
print(f"incident {incident_id}: report at http://127.0.0.1:8000/incidents/{incident_id}")
