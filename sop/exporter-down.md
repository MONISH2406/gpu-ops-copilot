# SOP: GPU exporter down

Alert: `GpuExporterDown`.

## 1. Exporter or whole host?
- Check whether the host itself is reachable and its other services answer.
- Try the exporter directly: open `http://<host>:9835/metrics`.

## 2. Restart the exporter
- In this project: `python -m gpu_ops.exporter`.
- If it will not start, check that port 9835 is not already in use and that `nvidia-smi` runs by hand.

## 3. Cover the monitoring gap
- While the exporter is down the GPU is not monitored. Check it by hand with `nvidia-smi` until the exporter is back.

## 4. Record
- Log when monitoring stopped and restarted, the cause, and any GPU readings taken by hand.
