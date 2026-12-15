# SOP: nvidia-smi not responding

Alert: `NvidiaSmiNotResponding`.

## 1. Confirm
- Run `nvidia-smi` by hand. Real if it hangs, or prints "Unable to determine the device handle" or "GPU has fallen off the bus".

## 2. Collect evidence before changing anything
- XID errors: Linux `dmesg | grep -i xid`; Windows Event Viewer, System log, source `nvlddmkm`.
- Common XIDs: 79 = GPU has fallen off the bus; 48 = double-bit ECC memory error; 31 = GPU memory page fault (often a bug in the application, not the hardware).
- On Linux run `nvidia-bug-report.sh` and keep the output file.

## 3. Recover
- Drain the node so no new jobs land on it.
- If no processes are using the GPU, try a GPU reset: `nvidia-smi -r -i <gpu index>` (needs admin rights).
- If the reset fails, reboot the server through the BMC (`ipmitool chassis power cycle`) only after the on-call lead approves.

## 4. Escalate
- XID 79 or 48, or the same fault coming back after a reboot, means hardware: raise an RMA with the XID log and bug report.

## 5. Record
- Log the time, XID numbers, evidence collected, recovery steps and result.
