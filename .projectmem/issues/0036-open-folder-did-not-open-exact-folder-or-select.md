# #0036 Open Folder did not open exact folder or select file on Windows (quoted /select, arg) and Linux (AppImage LD_LIBRARY_PATH + xdg-open folder-only)

- 2026-12-14T21:58:14Z `issue`: Open Folder did not open exact folder or select file on Windows (quoted /select, arg) and Linux (AppImage LD_LIBRARY_PATH + xdg-open folder-only) [desktop/src-tauri/src/main.rs:495]
- 2026-12-14T21:58:14Z `fix`: Use explorer.exe raw_arg /select,"<path>" on Windows, FileManager1.ShowItems dbus-send (with LD_LIBRARY_PATH removed) + xdg-open fallback on Linux, and deepest existing parent fallback across OSes [desktop/src-tauri/src/main.rs:495]
