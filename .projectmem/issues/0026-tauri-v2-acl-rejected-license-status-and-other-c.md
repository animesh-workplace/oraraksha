# #0026 Tauri v2 ACL rejected license_status (and other custom commands) from http://127.0.0.1:<port>/oraraksha/ because AppManifest::commands was not registered in build.rs and capabilities/default.json

- 2026-12-13T19:13:04Z `issue`: Tauri v2 ACL rejected license_status (and other custom commands) from http://127.0.0.1:<port>/oraraksha/ because AppManifest::commands was not registered in build.rs and capabilities/default.json
- 2026-12-13T19:13:04Z `fix`: Registered all 11 invoke_handler commands via AppManifest::commands in desktop/src-tauri/build.rs and added allow-* permissions to desktop/src-tauri/capabilities/default.json
