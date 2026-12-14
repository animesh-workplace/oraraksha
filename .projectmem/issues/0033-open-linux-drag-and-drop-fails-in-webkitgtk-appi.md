# #0033 OPEN (Linux): Drag and drop fails in WebKitGTK AppImage because tauri.conf.json sets dragDropEnabled=false for Windows WebView2

- 2026-12-14T21:54:50Z `issue`: OPEN (Linux): Drag and drop fails in WebKitGTK AppImage because tauri.conf.json sets dragDropEnabled=false for Windows WebView2 [desktop/src-tauri/tauri.linux.conf.json]
- 2026-12-14T22:01:02Z `fix`: Enabled dragDropEnabled=true in tauri.linux.conf.json, added read_dropped_file IPC command, and handled tauri://drag-drop in FilePondField.vue [frontend/app/components/FilePondField.vue]
