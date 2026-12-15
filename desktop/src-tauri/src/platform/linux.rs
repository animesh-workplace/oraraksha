use std::fs;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::Path;
use std::process::{Command, Stdio};
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Manager};

use crate::{emit_log, emit_step, licensing, run_streaming, DriveInfo};

use super::{unix_common, PlatformOps};

const PIXI_VERSION: &str = "v0.41.4";
const PODMAN_PIXI_TOML: &str = r#"[workspace]
name = "oraraksha-podman"
channels = ["conda-forge"]
platforms = ["linux-64"]

[dependencies]
podman = "*"
crun = "*"
conmon = "*"
fuse-overlayfs = "*"
slirp4netns = "*"
netavark = "*"
docker-compose = "*"
"#;

fn install_pixi_podman(app: &AppHandle, root: &Path, path_env: &str) -> Result<(), String> {
    emit_step(app, 1, "active", "Docker/Podman not found — installing Podman via Pixi (one-time)...");
    let bin_dir = root.join("bin");
    let env_dir = root.join("podman-env");
    fs::create_dir_all(&bin_dir).map_err(|e| e.to_string())?;
    fs::create_dir_all(&env_dir).map_err(|e| e.to_string())?;

    let pixi_bin = bin_dir.join("pixi");
    if !pixi_bin.is_file() {
        let url = format!(
            "https://github.com/prefix-dev/pixi/releases/download/{PIXI_VERSION}/pixi-x86_64-unknown-linux-musl.tar.gz"
        );
        emit_log(app, format!("Downloading Pixi {PIXI_VERSION}..."));
        let dl_cmd = format!(
            "curl -fsSL '{url}' | tar -xz -C '{}' pixi",
            bin_dir.display()
        );
        let mut c = Command::new("sh");
        c.args(["-c", &dl_cmd]).env("PATH", path_env);
        run_streaming(app, c).map_err(|e| format!("Failed to download Pixi for Podman install: {e}"))?;
        let mut perms = fs::metadata(&pixi_bin).map_err(|e| e.to_string())?.permissions();
        perms.set_mode(0o755);
        fs::set_permissions(&pixi_bin, perms).map_err(|e| e.to_string())?;
    }

    let manifest = env_dir.join("pixi.toml");
    fs::write(&manifest, PODMAN_PIXI_TOML).map_err(|e| e.to_string())?;

    let mut install = Command::new(&pixi_bin);
    install
        .args(["install", "--manifest-path", manifest.to_str().unwrap_or("pixi.toml")])
        .env("PATH", path_env);
    run_streaming(app, install).map_err(|e| format!("Failed to install Podman via Pixi: {e}"))?;

    let env_bin = env_dir.join(".pixi/envs/default/bin");
    for tool in ["podman", "docker-compose"] {
        let src = env_bin.join(tool);
        let dst = bin_dir.join(tool);
        if src.is_file() && !dst.exists() {
            let _ = std::os::unix::fs::symlink(&src, &dst);
        }
    }
    emit_log(app, "Podman + Compose installed via Pixi.");
    Ok(())
}

fn ensure_podman_socket(app: &AppHandle, path_env: &str) {
    emit_step(app, 2, "active", "Starting rootless Podman socket...");
    let _ = Command::new("systemctl")
        .args(["--user", "start", "podman.socket"])
        .env("PATH", path_env)
        .status();

    let sock = unix_common::podman_socket_path();
    if sock.exists() {
        return;
    }
    if let Some(parent) = sock.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let uri = format!("unix://{}", sock.display());
    if Command::new("podman")
        .args(["system", "service", "--time=0", &uri])
        .env("PATH", path_env)
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .is_ok()
    {
        for _ in 0..25 {
            if sock.exists() {
                break;
            }
            thread::sleep(Duration::from_millis(200));
        }
    }
}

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
            let encoded = target
                .to_string_lossy()
                .replace('%', "%25")
                .replace(' ', "%20")
                .replace('#', "%23")
                .replace('?', "%3F");
            let file_uri = format!("file://{encoded}");
            let dbus_ok = Command::new("dbus-send")
                .env_remove("LD_LIBRARY_PATH")
                .env_remove("LD_PRELOAD")
                .args([
                    "--session",
                    "--print-reply",
                    "--reply-timeout=1500",
                    "--dest=org.freedesktop.FileManager1",
                    "--type=method_call",
                    "/org/freedesktop/FileManager1",
                    "org.freedesktop.FileManager1.ShowItems",
                    &format!("array:string:{file_uri}"),
                    "string:",
                ])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status()
                .map(|s| s.success())
                .unwrap_or(false);
            if dbus_ok {
                return Ok(());
            }
        }
        let open_arg = if target.exists() { target } else { existing_dir };
        for (fm, select_flag) in [
            ("thunar", None),
            ("nautilus", Some("--select")),
            ("dolphin", Some("--select")),
            ("nemo", None),
            ("pcmanfm", None),
        ] {
            let mut cmd = Command::new(fm);
            cmd.env_remove("LD_LIBRARY_PATH")
                .env_remove("LD_PRELOAD")
                .stdout(Stdio::null())
                .stderr(Stdio::null());
            if let Some(flag) = select_flag {
                if target.exists() {
                    cmd.args([flag, &target.to_string_lossy()]);
                } else {
                    cmd.arg(existing_dir);
                }
            } else {
                cmd.arg(if fm == "thunar" { open_arg } else { existing_dir });
            }
            if cmd.spawn().is_ok() {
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
            install_pixi_podman,
            ensure_podman_socket,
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

    fn on_setup(&self, app: &AppHandle) {
        if let (Some(w), Some(icon)) = (app.get_webview_window("main"), app.default_window_icon()) {
            let _ = w.set_icon(icon.clone());
        }
        if let Some(data_dir) = dirs::data_local_dir() {
            let icon_dir = data_dir.join("icons/hicolor/256x256/apps");
            let icon_dst = icon_dir.join("oraraksha-desktop.png");
            if !icon_dst.exists() {
                if fs::create_dir_all(&icon_dir).is_ok() {
                    let _ = fs::write(&icon_dst, include_bytes!("../../icons/128x128@2x.png"));
                }
            }
        }
    }

    fn on_exit(&self, app: &AppHandle) {
        unix_common::stop_unix_containers(app, "linux");
        licensing::unix_unmount();
    }
}
