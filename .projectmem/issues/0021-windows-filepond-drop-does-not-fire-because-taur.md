# #0021 Windows FilePond drop does not fire because Tauri native drag/drop handler is enabled by default and replaces WebView2 HTML5 drop handling; FilePond listens for HTML5 events.

- 2026-12-13T14:21:47Z `issue`: Windows FilePond drop does not fire because Tauri native drag/drop handler is enabled by default and replaces WebView2 HTML5 drop handling; FilePond listens for HTML5 events. [desktop/src-tauri/tauri.conf.json]
- 2026-12-13T14:22:15Z `attempt`: Set app.windows[0].dragDropEnabled=false so HTML5 file drops reach FilePond in Windows WebView2. JSON parse and diff checks pass. [desktop/src-tauri/tauri.conf.json] (worked)
- 2026-12-13T14:22:18Z `fix`: Disabled Tauri native file-drop handling for the desktop window so Windows WebView2 can deliver HTML5 drag-and-drop events to FilePond. JSON validation passed. [desktop/src-tauri/tauri.conf.json]
