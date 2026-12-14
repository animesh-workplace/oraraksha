# #0035 OPEN (Linux): Startup only polls TCP connect on web_port (8003) instead of api/health (8004), and config.py allowed_origins lacks fallback port 18003, causing Verify/CORS failures until page refresh

- 2026-12-14T21:54:50Z `issue`: OPEN (Linux): Startup only polls TCP connect on web_port (8003) instead of api/health (8004), and config.py allowed_origins lacks fallback port 18003, causing Verify/CORS failures until page refresh [desktop/src-tauri/src/main.rs:1343]
- 2026-12-14T22:01:03Z `fix`: Added http_health_ok() polling both /api/health and / before opening UI, plus 18003 origins in backend/app/config.py [desktop/src-tauri/src/main.rs]
