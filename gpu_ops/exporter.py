"""Prometheus exporter for NVIDIA GPU health.

Runs nvidia-smi on every scrape (no background thread), so Prometheus always
gets a fresh reading and `nvidia_smi_up` drops to 0 the moment the driver
stops answering.

    python -m gpu_ops.exporter            # serves http://localhost:9835/metrics
"""
import os
import time

from prometheus_client import REGISTRY, start_http_server
from prometheus_client.core import GaugeMetricFamily

from gpu_ops import nvsmi

LABELS = ["gpu", "uuid", "name"]

# metric name, help text, key in nvsmi.parse() output, multiplier to base unit
GAUGES = [
    ("gpu_temperature_celsius", "GPU core temperature", "temperature_c", 1),
    ("gpu_power_draw_watts", "Board power draw", "power_w", 1),
    ("gpu_utilization_percent", "Percent of time a kernel was running", "utilization_pct", 1),
    ("gpu_memory_utilization_percent", "Percent of time memory was read or written", "memory_utilization_pct", 1),
    ("gpu_memory_used_bytes", "Framebuffer memory in use", "memory_used_mib", 1024 * 1024),
    ("gpu_memory_total_bytes", "Framebuffer memory size", "memory_total_mib", 1024 * 1024),
    ("gpu_sm_clock_hertz", "Current SM clock", "sm_clock_mhz", 1_000_000),
    ("gpu_sm_clock_max_hertz", "Maximum SM clock", "sm_clock_max_mhz", 1_000_000),
    ("gpu_pstate", "Performance state, 0 = max performance, 12 = idle", "pstate", 1),
]


class GpuCollector:
    def collect(self):
        up = GaugeMetricFamily("nvidia_smi_up", "1 if nvidia-smi answered this scrape")
        seconds = GaugeMetricFamily("nvidia_smi_duration_seconds", "Time nvidia-smi took")
        start = time.perf_counter()
        try:
            gpus = nvsmi.query()
        except Exception:  # driver hung, nvidia-smi missing, timeout
            up.add_metric([], 0)
            yield up
            return
        up.add_metric([], 1)
        seconds.add_metric([], time.perf_counter() - start)
        yield up
        yield seconds

        families = {name: GaugeMetricFamily(name, help_, labels=LABELS) for name, help_, _, _ in GAUGES}
        reasons = GaugeMetricFamily(
            "gpu_clock_event_reason_active",
            "1 if this reason is lowering the GPU clock (thermal, power cap, idle...)",
            labels=LABELS + ["reason"],
        )
        for gpu in gpus:
            labels = [gpu["index"], gpu["uuid"], gpu["name"]]
            for name, _, key, scale in GAUGES:
                if gpu[key] is not None:  # skip fields this GPU does not support
                    families[name].add_metric(labels, gpu[key] * scale)
            if gpu["clock_event_reasons"] is not None:
                for reason in nvsmi.EVENT_REASON_BITS:
                    reasons.add_metric(labels + [reason], 1 if reason in gpu["clock_event_reasons"] else 0)
        yield from families.values()
        yield reasons


def main():
    port = int(os.environ.get("EXPORTER_PORT", "9835"))
    REGISTRY.register(GpuCollector())
    start_http_server(port, addr="127.0.0.1")
    print(f"GPU exporter on http://127.0.0.1:{port}/metrics")
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
