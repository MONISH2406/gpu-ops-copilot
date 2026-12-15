# SOP: GPU overheating or thermal throttling

Alerts: `GpuHighTemperature`, `GpuThermalThrottling`.

## 1. Confirm the reading
- Run `nvidia-smi --query-gpu=index,temperature.gpu,clocks_event_reasons.active,clocks.sm,clocks.max.sm,power.draw --format=csv` and compare it with the dashboard.
- One high reading is not an incident. Check the temperature stayed high for over a minute on the graph.
- Read `clocks_event_reasons.active`: bit 0x20 is software thermal slowdown, bit 0x40 is hardware thermal slowdown. If either is set, the GPU is already running slower to protect itself.

## 2. One GPU or many?
- One GPU hot while its neighbours are normal: suspect that GPU (fan, heatsink contact, dust, worn thermal paste). Go to section 4.
- Several GPUs in the same server or rack hot at once: suspect cooling (inlet air, cooling unit, blocked airflow). Go to section 3.

## 3. Check cooling (data centre)
- Check rack inlet temperature and the cooling unit status in the monitoring system. ASHRAE's recommended inlet range is 18-27 C.
- Look for missing blanking panels, open rack doors, cables blocking fans, and hot-aisle air leaking into the cold aisle.
- Check server fan speeds and fan faults through the BMC: `ipmitool sdr type Fan` and `ipmitool sel list`.

## 4. Check the workload
- List what is running: `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv`.
- A training or inference job at 100% is normal in a GPU cloud. Never stop a customer workload without approval from the on-call lead.
- If throttling continues, tell the on-call lead so the customer can be informed about reduced performance.

## 5. Fix or escalate
- Fixable onsite: clear the airflow blockage, replace a failed fan module (hot-swap only if the server supports it).
- Not fixable onsite: drain the node (stop new jobs being scheduled on it), then raise a hardware ticket or vendor RMA with the serial number, `nvidia-bug-report.sh` output and the temperature graph.
- Escalate at once if hardware thermal slowdown (0x40) stays active or the temperature keeps rising.

## 6. Record
- Log start time, peak temperature, clock event reasons seen, actions taken, who was informed, and end time.

Lab note: this project runs on a laptop GPU. Sections 3 and 5 are data-centre steps kept for reference; a laptop has no rack, BMC or RMA process.
