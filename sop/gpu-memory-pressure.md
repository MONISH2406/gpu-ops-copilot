# SOP: GPU memory nearly full

Alert: `GpuMemoryNearlyFull`.

## 1. Confirm the reading
- Run `nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv` and compare it with the dashboard.
- List the processes holding GPU memory: `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv`.

## 2. Find the owner
- Match each PID to its job, container or user (for example `docker top <container>` or the scheduler's job list).
- Memory held by a process whose job has already ended is an orphan and is the most common real problem.

## 3. Expected or a leak?
- Expected: a large model is loaded. LLM inference servers keep the model weights in GPU memory the whole time they run, so high memory use is normal for them.
- Leak: memory keeps growing while the workload stays the same, or memory stays used after the job ended.
- Repeated "CUDA out of memory" errors in the job log mean the job does not fit on this GPU.

## 4. Act
- Orphan process: confirm with the owner or on-call lead, then stop it.
- Never stop a customer workload without approval.
- Leak or out-of-memory errors: report to the job owner with the memory graph; suggest a smaller batch size or a quantised model.

## 5. Record
- Log the time, memory used, processes found, owner, action taken, and result.
