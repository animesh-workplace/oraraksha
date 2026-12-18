use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::Command;
use tauri::AppHandle;

use crate::{emit_log, emit_step, licensing, oraraksha_home, run_streaming, DriveInfo};

use super::{unix_common, PlatformOps};

const PODMAN_PKG_URL: &str =
    "https://github.com/containers/podman/releases/download/v5.4.2/podman-installer-macos-universal.pkg";
const DOCKER_COMPOSE_ARM64_URL: &str =
    "https://github.com/docker/compose/releases/download/v2.32.4/docker-compose-darwin-aarch64";
const DOCKER_COMPOSE_X64_URL: &str =
    "https://github.com/docker/compose/releases/download/v2.32.4/docker-compose-darwin-x86_64";

fn is_apple_silicon() -> bool {
    Command::new("/usr/bin/uname")
        .arg("-m")
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim() == "arm64")
        .unwrap_or(cfg!(target_arch = "aarch64"))
}

fn ensure_macos_compose_provider(app: &AppHandle, root: &Path, path_env: &str) -> Result<(), String> {
    if unix_common::cmd_ok("docker-compose", &["version"], path_env)
        || unix_common::cmd_ok("podman-compose", &["--version"], path_env)
    {
        return Ok(());
    }
    let bin_dir = root.join("bin");
    fs::create_dir_all(&bin_dir).map_err(|e| format!("Failed to create bin dir: {e}"))?;
    let dest = bin_dir.join("docker-compose");
    let url = if is_apple_silicon() {
        DOCKER_COMPOSE_ARM64_URL
    } else {
        DOCKER_COMPOSE_X64_URL
    };
    emit_log(app, format!("Downloading standalone compose provider from {url}..."));
    let mut dl = unix_common::host_command("/usr/bin/curl");
    dl.args(["-fSL", "--retry", "3", "-o", &dest.to_string_lossy(), url]);
    run_streaming(app, dl).map_err(|e| format!("Failed to download compose provider: {e}"))?;
    fs::set_permissions(&dest, fs::Permissions::from_mode(0o755))
        .map_err(|e| format!("Failed to mark docker-compose executable: {e}"))?;
    Ok(())
}

fn ensure_rosetta_if_arm64(app: &AppHandle) {
    if !is_apple_silicon() {
        return;
    }
    if Path::new("/Library/Apple/usr/share/rosetta/rosetta").exists() {
        return;
    }
    emit_log(app, "Installing Rosetta 2 for x86_64 container compatibility on Apple Silicon...");
    let mut c = unix_common::host_command("/usr/sbin/softwareupdate");
    c.args(["--install-rosetta", "--agree-to-license"]);
    if let Err(e) = run_streaming(app, c) {
        emit_log(app, format!("Warning: Rosetta 2 install returned: {e}"));
    }
}

fn install_podman_macos(app: &AppHandle, root: &Path, path_env: &str) -> Result<(), String> {
    emit_step(app, 1, "active", "Downloading Podman installer for macOS...");
    let tmp_dir = root.join(".tmp");
    fs::create_dir_all(&tmp_dir).map_err(|e| format!("Failed to create temp dir: {e}"))?;
    let pkg_path = tmp_dir.join("podman-installer-macos-universal.pkg");

    let mut dl = unix_common::host_command("/usr/bin/curl");
    dl.args(["-fSL", "--retry", "3", "-o", &pkg_path.to_string_lossy(), PODMAN_PKG_URL]);
    run_streaming(app, dl).map_err(|e| format!("Failed to download Podman installer: {e}"))?;

    emit_step(app, 1, "active", "Installing Podman (approve the macOS administrator prompt)...");
    let escaped_pkg = pkg_path.to_string_lossy().replace('\\', "\\\\").replace('"', "\\\"");
    let script = format!(
        "do shell script \"/usr/sbin/installer -pkg \\\"{escaped_pkg}\\\" -target /\" with administrator privileges"
    );
    let mut inst = unix_common::host_command("/usr/bin/osascript");
    inst.args(["-e", &script]);
    let res = run_streaming(app, inst);
    let _ = fs::remove_file(&pkg_path);

    if let Err(e) = res {
        return Err(format!(
            "Podman installation did not complete ({e}). Approve the macOS administrator prompt or install Docker/Podman manually and click Retry."
        ));
    }

    ensure_macos_compose_provider(app, root, path_env)?;
    Ok(())
}

fn podman_has_machine(path_env: &str) -> bool {
    unix_common::host_command("podman")
        .args(["machine", "list", "--format", "{{.Name}}"])
        .env("PATH", path_env)
        .output()
        .map(|o| o.status.success() && !String::from_utf8_lossy(&o.stdout).trim().is_empty())
        .unwrap_or(false)
}

fn podman_vm_resources() -> (u64, u64) {
    let total_cpus = Command::new("/usr/sbin/sysctl")
        .args(["-n", "hw.ncpu"])
        .output()
        .ok()
        .and_then(|o| String::from_utf8_lossy(&o.stdout).trim().parse::<u64>().ok())
        .unwrap_or(4);
    let cpus = if total_cpus <= 4 {
        total_cpus.max(2)
    } else {
        total_cpus.saturating_sub(2).clamp(4, 6)
    };

    let total_mem_mb = Command::new("/usr/sbin/sysctl")
        .args(["-n", "hw.memsize"])
        .output()
        .ok()
        .and_then(|o| String::from_utf8_lossy(&o.stdout).trim().parse::<u64>().ok())
        .map(|bytes| bytes / (1024 * 1024))
        .unwrap_or(16384);
    // Reserve headroom for macOS; clamp VM RAM between 4 GB and 8 GB
    let mem_mb = (total_mem_mb / 2).clamp(4096, 8192);
    (cpus, mem_mb)
}

fn start_podman_macos(app: &AppHandle, path_env: &str) -> Result<(), String> {
    let root = oraraksha_home(app)?;
    ensure_macos_compose_provider(app, &root, path_env)?;
    ensure_rosetta_if_arm64(app);

    if unix_common::cmd_ok("podman", &["info"], path_env) {
        return Ok(());
    }

    if !podman_has_machine(path_env) {
        let (cpus, mem_mb) = podman_vm_resources();
        emit_step(app, 2, "active", "Initializing Podman Linux VM (first run)...");
        let mut init = unix_common::host_command("podman");
        init.args([
            "machine",
            "init",
            "--cpus",
            &cpus.to_string(),
            "--memory",
            &mem_mb.to_string(),
            "--disk-size",
            "60",
        ])
        .env("PATH", path_env);
        run_streaming(app, init).map_err(|e| format!("Failed to initialize Podman VM: {e}"))?;
    }

    emit_step(app, 2, "active", "Starting Podman VM...");
    let mut start = unix_common::host_command("podman");
    start.args(["machine", "start"]).env("PATH", path_env);
    run_streaming(app, start).map_err(|e| format!("Failed to start Podman VM: {e}"))?;

    if !unix_common::cmd_ok("podman", &["info"], path_env) {
        return Err("Podman VM started but container engine is not responding. Click Retry.".into());
    }
    Ok(())
}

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
            install_podman_macos,
            start_podman_macos,
            |runtime, _root| {
                if runtime == "podman" {
                    ("0".to_string(), "0".to_string())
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
        unix_common::stop_unix_containers(app, "macos");
        licensing::unix_unmount();
    }
}
