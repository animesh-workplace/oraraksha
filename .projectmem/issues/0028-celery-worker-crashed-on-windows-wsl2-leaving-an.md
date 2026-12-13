# #0028 Celery worker crashed on Windows WSL2 (leaving analyses queued) with billiard.heap.Arena FileNotFoundError because prefork tried to mmap in missing/unmounted /dev/shm or 9P TMPDIR

- 2026-12-13T19:42:23Z `issue`: Celery worker crashed on Windows WSL2 (leaving analyses queued) with billiard.heap.Arena FileNotFoundError because prefork tried to mmap in missing/unmounted /dev/shm or 9P TMPDIR
- 2026-12-13T19:42:23Z `fix`: Mount tmpfs /dev/shm (1777) and run Celery worker with --pool=solo in deploy/desktop/oraraksha-start.sh
