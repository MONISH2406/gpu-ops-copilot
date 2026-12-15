"""Read GPU health from nvidia-smi.

Shared by the Prometheus exporter, the incident API and the MCP server, so
every part of the project reads the GPU the same way.
"""
import csv
import io
import subprocess

# Order matters: nvidia-smi prints the values in this order.
FIELDS = [
    "index",
    "uuid",
    "name",
    "temperature.gpu",
    "power.draw",
    "utilization.gpu",
    "utilization.memory",
    "memory.used",
    "memory.total",
    "clocks.sm",
    "clocks.max.sm",
    "pstate",
    "clocks_event_reasons.active",
]

# Bits of clocks_event_reasons.active: why the GPU is running below max clock.
# From NVIDIA's NVML docs (nvmlClocksEventReasons).
EVENT_REASON_BITS = {
    "gpu_idle": 0x1,
    "applications_clocks_setting": 0x2,
    "sw_power_cap": 0x4,
    "hw_slowdown": 0x8,
    "sync_boost": 0x10,
    "sw_thermal_slowdown": 0x20,
    "hw_thermal_slowdown": 0x40,
    "hw_power_brake_slowdown": 0x80,
}


def _value(text):
    """Turn one nvidia-smi cell into a number, or None when not supported."""
    text = text.strip()
    if not text or text.startswith("[") or text == "N/A":
        return None  # e.g. "[N/A]": laptop GPUs do not report fan speed
    if text.startswith("0x"):
        return int(text, 16)
    if text[0] == "P" and text[1:].isdigit():
        return int(text[1:])  # performance state P0 (max) .. P12 (idle)
    return float(text)


def parse(csv_text):
    """Parse `nvidia-smi --format=csv,noheader,nounits` output, one dict per GPU."""
    gpus = []
    for row in csv.reader(io.StringIO(csv_text)):
        if not row:
            continue
        cell = dict(zip(FIELDS, (c.strip() for c in row)))
        reasons_mask = _value(cell["clocks_event_reasons.active"])
        gpus.append({
            "index": cell["index"],
            "uuid": cell["uuid"],
            "name": cell["name"],
            "temperature_c": _value(cell["temperature.gpu"]),
            "power_w": _value(cell["power.draw"]),
            "utilization_pct": _value(cell["utilization.gpu"]),
            "memory_utilization_pct": _value(cell["utilization.memory"]),
            "memory_used_mib": _value(cell["memory.used"]),
            "memory_total_mib": _value(cell["memory.total"]),
            "sm_clock_mhz": _value(cell["clocks.sm"]),
            "sm_clock_max_mhz": _value(cell["clocks.max.sm"]),
            "pstate": _value(cell["pstate"]),
            "clock_event_reasons": None if reasons_mask is None else sorted(
                name for name, bit in EVENT_REASON_BITS.items() if reasons_mask & bit
            ),
        })
    return gpus


def query(timeout=10):
    """Run nvidia-smi once. Raises if the driver does not answer."""
    out = subprocess.run(
        ["nvidia-smi", f"--query-gpu={','.join(FIELDS)}", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=timeout, check=True,
    )
    return parse(out.stdout)


if __name__ == "__main__":
    import json
    print(json.dumps(query(), indent=2))
