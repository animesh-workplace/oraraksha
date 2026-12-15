# #0041 deploy/desktop/compose.yml: missing top-level 'name:' caused Docker Compose project name to default to 'oraraksha' (from .../OraRaksha/compose.yml), so 'compose down --remove-orphans' killed oraraksha-standalone-* services started via pixi

- 2026-12-15T05:56:43Z `issue`: deploy/desktop/compose.yml: missing top-level 'name:' caused Docker Compose project name to default to 'oraraksha' (from .../OraRaksha/compose.yml), so 'compose down --remove-orphans' killed oraraksha-standalone-* services started via pixi
- 2026-12-15T05:57:16Z `fix`: Set explicit top-level 'name: oraraksha-desktop-app' and OS-scoped container_name 'oraraksha-desktop-app-*' in deploy/desktop/compose.yml, passing ORARAKSHA_OS from unix_common/linux/macos
