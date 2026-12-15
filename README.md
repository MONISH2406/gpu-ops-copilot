# GPU Ops Copilot

[![tests](https://github.com/MONISH2406/gpu-ops-copilot/actions/workflows/tests.yml/badge.svg)](https://github.com/MONISH2406/gpu-ops-copilot/actions/workflows/tests.yml)

Monitoring and incident reporting for NVIDIA GPUs, built and tested on my own
laptop GPU (RTX 3060 Laptop, 6 GB).

It reads GPU health from `nvidia-smi`, exposes it to Prometheus, raises alerts
for overheating, thermal throttling, memory pressure and a hung driver, and
writes a draft incident report for each alert. The reports are written by a
local LLM (Llama 3.2 3B through Ollama), grounded in written operating
procedures (SOPs) in `sop/`.

```mermaid
flowchart LR
    GPU[NVIDIA GPU] -->|nvidia-smi| EXP[Exporter :9835]
    EXP -->|scrape every 5 s| PROM[Prometheus]
    PROM --> GRAF[Grafana dashboard]
    PROM -->|alert rules| AM[Alertmanager]
    AM -->|webhook| API[Incident API :8000]
    API --> DB[(SQLite incidents)]
    API --> COP[Copilot]
    COP -->|RAG over SOPs + chat| OLL[Ollama, local LLM]
    COP -->|last 10 min of metrics| PROM
    MCP[MCP server] --> DB
    MCP --> EXP2[nvidia-smi]
```

## Real result from my laptop

![Grafana dashboard during the load test](docs/dashboard.png)

*Grafana during real LLM load: temperature held above 80 C, software thermal
slowdown active (bottom right) and the SM clock pulled down from its 2.1 GHz
maximum (bottom left).*

Four minutes of LLM inference took the GPU from 49 C to a 90.2 C peak. The
driver reported software thermal slowdown for most of the run and the SM clock
dropped from 1860 to 1387 MHz, about 25% slower, while the GPU stayed 92% busy.
Full log: [docs/load-test-2026-12-15.md](docs/load-test-2026-12-15.md).

With the whole stack running, the real alerts `GpuHighTemperature` and
`GpuThermalThrottling` fired, Alertmanager delivered them, and the copilot
wrote reports with the real numbers as evidence (peak 90.7 C, 113 W).
A full report, from the re-test after the flapping fix described next:
[docs/example-report.json](docs/example-report.json).

### A real bug the test found: flapping
On the first full run one overheating episode became **two** incidents: the
alert fired at 06:49:30, cleared 20 seconds later when the temperature dipped
under 80 C between inference requests, then fired again. One problem, two
tickets, two pages for the on-call engineer. Fix: `keep_firing_for: 2m` on the
heat alerts, so a short dip does not close the incident. A rule unit test
([monitoring/prometheus/alerts_test.yml](monitoring/prometheus/alerts_test.yml))
replays a 30 s dip and checks the alert stays firing; without the fix it fails
at exactly the dip.

## What each part does

| Part | File | What it does |
|---|---|---|
| GPU reader | `gpu_ops/nvsmi.py` | Runs `nvidia-smi`, parses temperature, power, utilization, memory, clocks and clock event reasons (why the GPU is slowing down). Unsupported fields (`[N/A]`) are skipped, not reported as 0. |
| Exporter | `gpu_ops/exporter.py` | Prometheus exporter. Reads the GPU on every scrape; `nvidia_smi_up` goes to 0 if the driver stops answering. |
| Alert rules | `monitoring/prometheus/alerts.yml` | Exporter down, nvidia-smi not responding, temperature > 80 C for 1 min, thermal throttling, hardware slowdown / power brake, memory > 90%. Each alert names its SOP. |
| Dashboard | `monitoring/grafana/dashboards/gpu.json` | Live temperature, power, utilization, memory, clock vs max, and a timeline of throttle reasons. |
| Incident API | `gpu_ops/api.py`, `gpu_ops/db.py` | FastAPI. Receives Alertmanager webhooks, stores each alert once in SQLite (repeats and "resolved" update the same incident), serves `/incidents`, `/gpu`. Docs at `/docs`. |
| Copilot | `gpu_ops/copilot.py` | Finds the relevant SOP sections (embeddings, `nomic-embed-text`), pulls the last 10 minutes of metrics, asks the local model for a structured analysis. |
| SOPs | `sop/*.md` | Step-by-step procedures for each alert. |
| MCP server | `gpu_ops/mcp_server.py` | Read-only tools for an AI assistant: `gpu_status`, `list_incidents`, `get_incident`, `search_sop`. |

## Guardrails on the LLM

- The model only writes the summary, likely cause and actions. **Evidence and
  the escalate decision come from code**, so the model cannot invent a reading
  or talk itself into or out of escalating.
- Ollama's structured output forces the reply into a fixed JSON schema;
  Pydantic validates it.
- The model must cite SOP sections it was actually given. Invented section ids
  are dropped; a reply with no valid citation is rejected.
- Rejected reply, Ollama down or Prometheus down: the report falls back to the
  SOP steps for that alert, unchanged.
- Every report is marked "draft - engineer must review before acting". The
  prompt forbids stopping customer workloads or rebooting without approval.

The first version let the model decide escalation; on a test alert with no
metrics it wrote "hardware thermal slowdown (0x40) stays active", which was not
in the data. That is why escalation moved into code.

## Run it (Windows)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull llama3.2:3b
ollama pull nomic-embed-text

.\.venv\Scripts\python.exe -m gpu_ops.exporter                         # terminal 1
.\.venv\Scripts\python.exe -m uvicorn gpu_ops.api:app --port 8000      # terminal 2
docker compose -f monitoring\docker-compose.yml up -d                  # Prometheus :9090, Alertmanager :9093, Grafana :3000
```

Turn it all off (containers, Docker Desktop, Ollama, WSL):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\stop_all.ps1
```

Try it:

```powershell
.\.venv\Scripts\python.exe scripts\send_test_alert.py GpuHighTemperature   # fake alert, real report
.\.venv\Scripts\python.exe -m scripts.load_gpu 4                         # real load, real alerts
.\.venv\Scripts\python.exe -m pytest                                     # 10 Python tests
docker run --rm -v "${PWD}\monitoring\prometheus:/p" --entrypoint promtool prom/prometheus:v3.5.0 test rules /p/alerts_test.yml   # alert rule tests
```

MCP (for example in Claude Desktop's config):

```json
{"mcpServers": {"gpu-ops": {"command": "C:\\path\\to\\gpu-ops-copilot\\.venv\\Scripts\\python.exe",
  "args": ["-m", "gpu_ops.mcp_server"], "cwd": "C:\\path\\to\\gpu-ops-copilot"}}}
```

## Limits

- Tested on one laptop GPU, not data-centre hardware. Laptop GPUs do not report
  fan speed or power limit, and have no ECC memory, BMC or NVLink. The SOPs
  include data-centre steps (BMC, RMA) for reference only.
- `nvidia-smi` is called on each scrape. At thousands of GPUs, NVIDIA DCGM and
  its exporter are the standard tool.
- A 3B model on a 6 GB GPU is small; reports are drafts by design.
