from prometheus_client import CollectorRegistry, generate_latest

from gpu_ops import exporter, nvsmi

# Real output from an RTX 3060 Laptop GPU at idle, plus a second GPU that is
# throttling for heat and reports some fields as [N/A].
SAMPLE = (
    "0, GPU-1d827e7d, NVIDIA GeForce RTX 3060 Laptop GPU, 46.66, 12.96, 0, 0, 299, 6144, 232, 2100, P8, 0x0000000000000001\n"
    "1, GPU-ffff0000, NVIDIA H100 80GB HBM3, 88, [N/A], 97, 60, 70000, 81559, 1500, 1980, P0, 0x0000000000000060\n"
)


def test_parse_idle_laptop_gpu():
    gpu = nvsmi.parse(SAMPLE)[0]
    assert gpu["temperature_c"] == 46.66
    assert gpu["memory_total_mib"] == 6144
    assert gpu["pstate"] == 8
    assert gpu["clock_event_reasons"] == ["gpu_idle"]


def test_parse_hot_gpu_with_missing_fields():
    gpu = nvsmi.parse(SAMPLE)[1]
    assert gpu["power_w"] is None
    assert gpu["clock_event_reasons"] == ["hw_thermal_slowdown", "sw_thermal_slowdown"]


def test_exporter_output(monkeypatch):
    monkeypatch.setattr(nvsmi, "query", lambda: nvsmi.parse(SAMPLE))
    registry = CollectorRegistry()
    registry.register(exporter.GpuCollector())
    text = generate_latest(registry).decode()
    assert "nvidia_smi_up 1.0" in text
    assert 'gpu_temperature_celsius{gpu="1",name="NVIDIA H100 80GB HBM3",uuid="GPU-ffff0000"} 88.0' in text
    assert 'gpu_memory_total_bytes{gpu="0"' in text
    assert 'gpu_power_draw_watts{gpu="1"' not in text  # [N/A] is skipped, not exported as 0
    assert 'reason="hw_thermal_slowdown",uuid="GPU-ffff0000"} 1.0' in text


def test_exporter_reports_driver_down(monkeypatch):
    def broken():
        raise TimeoutError("nvidia-smi hung")
    monkeypatch.setattr(nvsmi, "query", broken)
    registry = CollectorRegistry()
    registry.register(exporter.GpuCollector())
    assert "nvidia_smi_up 0.0" in generate_latest(registry).decode()
