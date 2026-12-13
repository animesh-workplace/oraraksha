# Debugging: Windows WSL2 Analysis Stuck in `queued`

When `POST /projects/{id}/start` succeeds (`status = queued`) but never transitions to `running`, the task was pushed to Redis (or failed before reaching the Celery worker) and the worker inside the `OraRaksha` WSL2 distro did not pick it up or crashed on startup.

Run these checks in **PowerShell** on the Windows machine while the OraRaksha app is open:

## 1. Check if Redis, API, and Celery Worker are actually running inside WSL2
```powershell
wsl.exe -d OraRaksha -- bash -lc "ps aux | grep -E 'redis|uvicorn|celery|rclone' | grep -v grep"
```
- **If `celery` is missing:** The worker crashed on startup (or was killed by WSL2's 8-second idle shutdown if `WslKeepAlive` exited). Check `worker.log` in Step 3.
- **If `redis-server` is missing:** Redis stopped or failed to bind `127.0.0.1:6379`.

## 2. Check Redis queue depth
```powershell
wsl.exe -d OraRaksha -- redis-cli LLEN celery
wsl.exe -d OraRaksha -- redis-cli PING
```
- `PING` must return `PONG`.
- If `LLEN celery` is `> 0`, the job is sitting in Redis waiting for a worker.
- If `LLEN celery` is `0` and `status` is still `queued`, either the worker already popped the task and hit an error before updating SQLite, or the task is stuck in an unacked state (e.g. a previous hung `snakemake` / `bwa` job is holding `--concurrency=1`).

## 3. Read the worker, API, and Snakemake logs
Replace `D:\OraRaksha` with your chosen install root:
```powershell
Get-Content D:\OraRaksha\data\.tmp\worker.log -Tail 80
Get-Content D:\OraRaksha\data\.tmp\api.log -Tail 50
```
Also check the project's own Snakemake log inside `D:\OraRaksha\data\projects\<user>\<project>\.snakemake\log\`.

**Common causes in `worker.log`:**
1. **`sqlite3.OperationalError: database is locked`:** API and worker contended on SQLite, or an old `celery`/`uvicorn` process survived a restart.
2. **Mounted resources unreachable (`/app/resources` empty or I/O error):** Check:
   ```powershell
   wsl.exe -d OraRaksha -- bash -lc "mountpoint -q /mnt/oraraksha-resources && ls -la /app/resources/"
   ```
   If `/app/resources` is empty or returns `Transport endpoint is not connected`, `rclone mount` dropped or wasn't mounted.
3. **Hung previous job (`--concurrency=1`):** Celery runs 1 task at a time; if an earlier analysis is stuck (e.g., waiting on network/FUSE or OOM-killed inside WSL2), all new runs stay `queued`. Check `wsl.exe -d OraRaksha -- ps aux` and `dmesg | tail -30` for OOM kills.
4. **Pixi env missing or broken:** Verify `/app/workflow/.pixi/envs/default/bin/snakemake --version` works inside WSL2.

## 4. Test running a task directly inside WSL2
To separate Celery/Redis from Snakemake itself:
```powershell
wsl.exe -d OraRaksha -- bash -lc "cd /app/backend && /app/workflow/.pixi/envs/default/bin/celery -A app.worker.celery_app inspect active"
```
If `inspect active` times out, the Celery worker is not connected to `redis://127.0.0.1:6379/0`. Restarting the app (or running `wsl.exe --shutdown` and reopening OraRaksha) cleanly restarts Redis, API, and Celery.
