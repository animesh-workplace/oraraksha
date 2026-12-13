# oraraksha — plan

> Editable **intent** file: ideas + plans — what we *mean to do*.
> This is NOT the event log. `events.jsonl` -> `summary.md` records what
> *happened*; this file records what we *intend*. The AI reads it at
> session start and edits it directly (like `PROJECT_MAP.md`): add ideas
> and plans, check items off, move done work down to Shipped. Plans are
> never logged as events.

## Ideas
- Polish upload step: make Somatic workflow rings identical with no card shadow, clarify labels/connectors, move TSV template download beside Sample Sheet, distinguish a shared mint upload color, make Target BED upload opt-in, and show parsed sample/FASTQ/targeting status before verification; rebuild standalone web.
- Fix OraRaksha upload wizard visual consistency: compact animated workflow selection cards, step labels below numbered steps, accessible light/dark styles for analysis input, verification and launch panels, and theme-responsive FilePond backgrounds; then rebuild and serve on 8003/8004.
- Phase 1: workflow/ (Pixi + Snakemake 8+ with germline enabled); Phase 2: backend/ (FastAPI + Celery + SSE + chunked uploads); Phase 3: frontend/ (Nuxt 4 + Bun); Phase 4: deploy/ (Server A + Server B split); Phase 5: desktop/ (Tauri v2 Windows+Linux)
_Loose thoughts, not yet committed to._

## Active plans
### Desktop Licensing, Bundled Rootfs/rclone, Hidden RustFS Mount & Cross-Platform Bundles
- [x] Phase A — Backend license service (`access_keys`, `activations`, `analysis_consumptions`, Ed25519 leases, RustFS STS read-only credential minting, `license_gate.py`, CLI `app.cli key`, `test_license.py`)
- [x] Phase A2 — Separate Admin Keys Nuxt app (`admin-frontend/` at `/oraraksha/admin/` on port 8005, `env-admin` bearer token guard in `backend/app/api/admin.py`, `.env.admin` in Compose)
- [x] Phase B — Bundled rootfs + pinned `rclone` 1.76.0 + `fuse3` (`deploy/desktop/Dockerfile.wsl`, `tauri.conf.json`)
- [x] Phase C — Windows key gate, hidden in-WSL `rclone mount` (`credential_process`), `--headless`/`--status-file`, `dragDropEnabled: false` for FilePond, and in-app license status UI (`useLicenseStatus.ts`, `LicenseActivationModal.vue`, `layouts/default.vue`, `index.vue` launch gate, `/license/browser/*`)
- [ ] Phase D — Windows acceptance & automated verification:
  - [ ] Manually test `v0.3.0-dev.2` (or next dev `.exe`) on Windows: bundled rootfs import, key activation/rejection, hidden read-only WSL mount (no Windows drive letter), end-to-end analysis + quota decrement/block, background credential refresh
  - [ ] Rotate the admin-capable RustFS key shared in chat (keep `ora-minter` read-only)
  - [ ] Provision self-hosted Windows runner (`windows, wsl2, lan`) with `E2E_*` secrets/vars and run `tests/e2e/windows_e2e.ps1`
  - [ ] Restore `prod` + `local` matrix & E2E release gate in `.github/workflows/release-desktop.yml`
  - [ ] Deploy & verify prod license backend (`research.nibmg.ac.in/oraraksha/api`), STS on prod RustFS, `alembic upgrade head`, and set `ORARAKSHA_LICENSE_PUBKEY` repo variable
- [ ] Phase E — Linux bundle (only after Phase D passes): native `rclone` + `fuse3` private mount, reuse `license-core`, build & test AppImage + `.deb`
- [ ] Phase F — macOS bundle (only after Phase E passes): universal `rclone nfsmount` (or macFUSE), reuse `license-core`, Apple signing/notarization, build & test `.dmg`

## Next
_Queued, but not started._

## Someday / maybe

## Shipped
_Move completed plans here so the top stays about the future._
