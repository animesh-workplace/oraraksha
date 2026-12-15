# #0039 GHCR build-core failed: /app/workflow/.pixi/envs/default/bin/pip not found in pixi env; Dockerfile.wsl & oraraksha-start.sh also lacked packages/oraraksha-workflow-core on PYTHONPATH

- 2026-12-15T00:52:16Z `issue`: GHCR build-core failed: /app/workflow/.pixi/envs/default/bin/pip not found in pixi env; Dockerfile.wsl & oraraksha-start.sh also lacked packages/oraraksha-workflow-core on PYTHONPATH [deploy/standalone/Dockerfile.api:27]
- 2026-12-15T00:52:16Z `fix`: Removed pip install from Dockerfile.api, copied packages/oraraksha-workflow-core into Dockerfile.wsl and windows.rs upgrade extract, and added /app/packages/oraraksha-workflow-core/src to PYTHONPATH across Dockerfile.api, Dockerfile.wsl, and oraraksha-start.sh [deploy/standalone/Dockerfile.api:10]
