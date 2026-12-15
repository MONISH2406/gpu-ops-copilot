"""Put real load on the GPU by running LLM inference through Ollama, and print
the GPU's temperature, power and clock as it goes.

    python -m scripts.load_gpu [minutes]      (run from the project folder)
"""
import sys
import threading
import time

import httpx

from gpu_ops import nvsmi

MINUTES = float(sys.argv[1]) if len(sys.argv) > 1 else 3
MODEL = "llama3.2:3b"
stop = time.time() + MINUTES * 60


def generate():
    while time.time() < stop:
        httpx.post("http://127.0.0.1:11434/api/generate", timeout=300, json={
            "model": MODEL, "stream": False, "options": {"num_predict": 800},
            "prompt": "Explain in detail how a GPU data centre is cooled, step by step.",
        })


threading.Thread(target=generate, daemon=True).start()
peak = 0.0
while time.time() < stop:
    gpu = nvsmi.query()[0]
    peak = max(peak, gpu["temperature_c"] or 0)
    print(f"{time.strftime('%H:%M:%S')}  {gpu['temperature_c']:5.1f} C  {gpu['power_w'] or 0:5.1f} W  "
          f"util {gpu['utilization_pct']:3.0f}%  SM {gpu['sm_clock_mhz']:.0f} MHz  "
          f"reasons {','.join(gpu['clock_event_reasons'] or []) or '-'}", flush=True)
    time.sleep(15)
print(f"peak temperature {peak:.1f} C")
