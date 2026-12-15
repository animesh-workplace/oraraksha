use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::process::Command;
use tauri::AppHandle;

use crate::{emit_step, licensing, DriveInfo};

use super::{unix_common, PlatformOps};

pub struct LinuxPlatform;

impl PlatformOps for LinuxPlatform {
    fn list_drives_and_free_gb(&self) -> Vec<DriveInfo> {
        unix_common::list_drives_and_free_gb()
    }

    fn free_gb_for_path(&self, path: &Path) -> u64 {
        unix_common::free_gb_for_path(path)
    }

    fn validate_install_root(&self, path: &Path) -> Result<(), String> {
        if !path.is_absolute() {
            return Err("Install folder must be an absolute path.".into());
        }
        Ok(())
    }

    fn is_install_root_intact(&self, root: &Path) -> bool {
        root.is_dir() && root.join("data").is_dir()
    }

    fn open_file_location(&self, target: &Path, existing_dir: &Path) -> Result<(), String> {
        if target.exists() {
            let file_uri = format!("file://{}", target.to_string_lossy());
            let dbus_ok = Command::new("dbus-send")
                .env_remove("LD_LIBRARY_PATH")
                .env_remove("LD_PRELOAD")
                .args([
                    "--session",
                    "--dest=org.freedesktop.FileManager1",
                    "--type=method_call",
                    "/org/freedesktop/FileManager1",
                    "org.freedesktop.FileManager1.ShowItems",
                    &format!("array:string:{file_uri}"),
                    "string:",
                ])
                .status()
                .map(|s| s.success())
                .unwrap_or(false);
            if dbus_ok {
                return Ok(());
            }
        }
        Command::new("xdg-open")
            .env_remove("LD_LIBRARY_PATH")
            .env_remove("LD_PRELOAD")
            .arg(existing_dir)
            .spawn()
            .map_err(|e| format!("Failed to open '{}' with xdg-open: {e}", existing_dir.display()))?;
        Ok(())
    }

    fn prepare_install_root(&self, _target: &Path, _repair: bool, _changing_root: bool) {}

    fn refresh_credentials(&self, creds: &license_core::mount::BucketCredentials) -> Result<(), String> {
        licensing::unix_install_creds(creds)
    }

    fn detach_references(&self) {
        licensing::unix_unmount();
    }

    fn backup_database(&self, app: &AppHandle, root: &Path, dest: &Path) -> Result<String, String> {
        unix_common::backup_database(app, root, dest)
    }

    fn bootstrap(&self, app: &AppHandle) -> Result<String, String> {
        unix_common::bootstrap_containers(
            app,
            true,
            |app, path_env| {
                emit_step(app, 2, "active", "Starting rootless Podman socket...");
                let _ = Command::new("systemctl")
                    .args(["--user", "start", "podman.socket"])
                    .env("PATH", path_env)
                    .status();
            },
            |runtime, root| {
                if runtime == "podman" {
                    ("0".to_string(), "0".to_string())
                } else if let Ok(meta) = fs::metadata(root) {
                    (meta.uid().to_string(), meta.gid().to_string())
                } else {
                    ("1000".to_string(), "1000".to_string())
                }
            },
        )
    }

    fn status_flags(&self) -> (bool, bool) {
        (false, false)
    }

    fn on_exit(&self, app: &AppHandle) {
        unix_common::stop_unix_containers(app, "linux");
        licensing::unix_unmount();
    }
}
