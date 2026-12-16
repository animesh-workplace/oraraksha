use std::path::Path;
use tauri::AppHandle;

use crate::DriveInfo;

#[cfg(target_os = "windows")]
mod windows;

#[cfg(not(target_os = "windows"))]
mod unix_common;

#[cfg(target_os = "linux")]
mod linux;

#[cfg(target_os = "macos")]
mod macos;

pub trait PlatformOps: Send + Sync {
    fn list_drives_and_free_gb(&self) -> Vec<DriveInfo>;
    fn free_gb_for_path(&self, path: &Path) -> u64;
    fn validate_install_root(&self, path: &Path) -> Result<(), String>;
    fn is_install_root_intact(&self, root: &Path) -> bool;
    fn open_file_location(&self, target: &Path, existing_dir: &Path) -> Result<(), String>;
    fn prepare_install_root(&self, target: &Path, repair: bool, changing_root: bool);
    fn refresh_credentials(&self, creds: &license_core::mount::BucketCredentials) -> Result<(), String>;
    fn detach_references(&self);
    fn backup_database(&self, app: &AppHandle, root: &Path, dest: &Path) -> Result<String, String>;
    fn bootstrap(&self, app: &AppHandle) -> Result<String, String>;
    fn status_flags(&self) -> (bool, bool);
    fn pre_init(&self) {}
    fn on_setup(&self, _app: &AppHandle) {}
    fn on_exit(&self, app: &AppHandle);
}

#[cfg(target_os = "windows")]
pub fn current() -> &'static dyn PlatformOps {
    &windows::WindowsPlatform
}

#[cfg(target_os = "linux")]
pub fn current() -> &'static dyn PlatformOps {
    &linux::LinuxPlatform
}

#[cfg(target_os = "macos")]
pub fn current() -> &'static dyn PlatformOps {
    &macos::MacosPlatform
}
