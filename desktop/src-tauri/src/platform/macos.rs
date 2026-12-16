use std::path::Path;
use std::process::Command;
use tauri::AppHandle;

use crate::{emit_step, licensing, run_streaming, DriveInfo};

use super::{unix_common, PlatformOps};

pub struct MacosPlatform;

impl PlatformOps for MacosPlatform {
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
            Command::new("open")
                .args(["-R", &target.to_string_lossy()])
                .spawn()
                .map_err(|e| format!("Failed to reveal '{}' in Finder: {e}", target.display()))?;
        } else {
            Command::new("open")
                .arg(existing_dir)
                .spawn()
                .map_err(|e| format!("Failed to open '{}': {e}", existing_dir.display()))?;
        }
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
            false,
            |_app, _root, _path_env| Ok(()),
            |app, path_env| {
                if !unix_common::cmd_ok("podman", &["info"], path_env) {
                    emit_step(app, 2, "active", "Starting Podman VM...");
                    let mut c = Command::new("podman");
                    c.args(["machine", "start"]).env("PATH", path_env);
                    let _ = run_streaming(app, c);
                }
                Ok(())
            },
            |_runtime, _root| ("1000".to_string(), "1000".to_string()),
        )
    }

    fn status_flags(&self) -> (bool, bool) {
        (false, false)
    }

    fn on_exit(&self, app: &AppHandle) {
        unix_common::stop_unix_containers(app, "macos");
        licensing::unix_unmount();
    }
}
