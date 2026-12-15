# SOP: GPU hardware slowdown or power brake

Alert: `GpuPowerOrHardwareSlowdown`.

## 1. Confirm the reason
- Read `clocks_event_reasons.active`: bit 0x8 is hardware slowdown (power or thermal protection, or an external signal), bit 0x80 is hardware power brake (asserted from outside the GPU, often by the power supply).
- Bit 0x4 (software power cap) under full load is normal: the GPU is simply at its power limit. It is not this alert.
- Run `nvidia-smi -q -d PERFORMANCE,POWER` for the detailed view.

## 2. Check the power path
- Check the server power supplies through the BMC: `ipmitool sdr type "Power Supply"` and `ipmitool sel list`.
- Check PDU readings for the rack, and whether a redundant power supply has failed.
- Check power cables are fully seated.

## 3. Check for GPU errors
- Look for XID errors in the system log. Linux: `dmesg | grep -i xid`. Windows: Event Viewer, System log, source `nvlddmkm`.
- Note every XID number and time; the vendor will ask for them.

## 4. Escalate
- Slowdown that persists while power supplies and temperatures are healthy points to a hardware fault: drain the node and raise an RMA with `nvidia-bug-report.sh` output.

## 5. Record
- Log the reasons seen, power supply status, XID errors, actions taken and result.
