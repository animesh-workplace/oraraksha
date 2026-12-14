# #0034 OPEN (Linux): RunEvent::Exit unmounts rclone without stopping Docker/Podman compose stack, leaving stale FUSE mounts and forcing 18003/18004 port fallback on relaunch

- 2026-12-14T21:54:50Z `issue`: OPEN (Linux): RunEvent::Exit unmounts rclone without stopping Docker/Podman compose stack, leaving stale FUSE mounts and forcing 18003/18004 port fallback on relaunch [desktop/src-tauri/src/main.rs:1543]
- 2026-12-14T22:01:03Z `fix`: Added stop_unix_containers() using compose down --remove-orphans on RunEvent::Exit before unix_unmount() and at start of bootstrap_unix_containers() [desktop/src-tauri/src/main.rs]
