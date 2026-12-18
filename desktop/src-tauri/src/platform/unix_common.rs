use std::env;
use std::fs;
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Manager};

use crate::{
    emit_log, emit_step, ensure_install_subdirs, http_health_ok, licensing, load_config,
    oraraksha_home, port_from_env, run_streaming, save_config, spawn_license_refresh, DriveInfo,
    REQUIRED_RESOURCES_GB, REQUIRED_TOTAL_GB,
};

pub fn augmented_path(root: &Path) -> String {
    let extra_bin = root.join("bin");
    let pixi_podman_bin = root.join("podman-env/.pixi/envs/default/bin");
    let sys_path = env::var("PATH").unwrap_or_default();
    let mut parts = vec![
        extra_bin.to_string_lossy().to_string(),
        pixi_podman_bin.to_string_lossy().to_string(),
        "/opt/podman/bin".to_string(),
        "/opt/homebrew/bin".to_string(),
        "/usr/local/bin".to_string(),
    ];
    if !sys_path.is_empty() {
        parts.push(sys_path);
    }
    parts.join(":")
}

#[allow(dead_code)]
pub fn podman_socket_path() -> PathBuf {
    env::var_os("XDG_RUNTIME_DIR")
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("/tmp"))
        .join("podman/podman.sock")
}

/// Build a `Command` for a host binary with `LD_LIBRARY_PATH` scrubbed so
/// AppImage-bundled libraries do not break host binaries like `curl` or `podman`.
pub fn host_command(bin: &str) -> Command {
    let mut cmd = Command::new(bin);
    for var in [
        "LD_LIBRARY_PATH",
        "LD_PRELOAD",
        "PYTHONHOME",
        "PYTHONPATH",
        "PERLLIB",
        "PERL5LIB",
        "APPDIR",
        "APPIMAGE",
        "OWD",
        "GSETTINGS_SCHEMA_DIR",
        "GI_TYPELIB_PATH",
        "GIO_MODULE_DIR",
        "GTK_DATA_PREFIX",
        "GTK_THEME",
        "GTK_EXE_PREFIX",
        "GTK_PATH",
        "GTK_IM_MODULE_FILE",
        "GDK_PIXBUF_MODULE_FILE",
        "QT_PLUGIN_PATH",
        "GST_PLUGIN_SYSTEM_PATH",
    ] {
        cmd.env_remove(var);
    }
    cmd
}

#[allow(dead_code)]
pub fn cmd_ok(bin: &str, args: &[&str], path_env: &str) -> bool {
    host_command(bin)
        .args(args)
        .env("PATH", path_env)
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

#[allow(dead_code)]
pub fn detect_unix_runtime(path_env: &str) -> Option<&'static str> {
    if cmd_ok("docker", &["info"], path_env) {
        Some("docker")
    } else if cmd_ok("podman", &["--version"], path_env) {
        Some("podman")
    } else if cmd_ok("docker", &["--version"], path_env) {
        Some("docker")
    } else {
        None
    }
}

fn compose_file_args(res_dir: &Path, runtime: &str) -> Vec<String> {
    let base = res_dir.join("compose.yml");
    let mut args = vec!["-f".to_string(), base.to_string_lossy().to_string()];
    if runtime == "podman" {
        let podman_overlay = res_dir.join("compose.podman.yml");
        if podman_overlay.exists() {
            args.push("-f".to_string());
            args.push(podman_overlay.to_string_lossy().to_string());
        }
    }
    args
}

#[allow(dead_code)]
pub fn stop_unix_containers(app: &AppHandle, os_tag: &str) {
    let Ok(root) = oraraksha_home(app) else { return };
    let path_env = augmented_path(&root);
    let Some(runtime) = detect_unix_runtime(&path_env) else { return };
    let Ok(res) = app.path().resource_dir() else { return };
    let compose_path = res.join("compose.yml");
    if !compose_path.exists() {
        return;
    }
    let data_dir = root.join("data");
    let res_dir = licensing::unix_mount_point();
    let host_home = dirs::home_dir().unwrap_or_else(|| root.clone());
    let mut cmd = host_command(runtime);
    cmd.arg("compose")
        .args(compose_file_args(&res, runtime))
        .args(["down", "--remove-orphans", "-t", "2"])
        .env("PATH", &path_env)
        .env("ORARAKSHA_OS", os_tag)
        .env("ORARAKSHA_IMAGE_TAG", option_env!("ORARAKSHA_TAG").filter(|s| !s.is_empty()).unwrap_or("latest"))
        .env("ORARAKSHA_DATA_DIR", &data_dir)
        .env("ORARAKSHA_RESOURCES_DIR", &res_dir)
        .env("HOST_HOME", &host_home);
    if runtime == "podman" && env::var_os("DOCKER_HOST").is_none() {
        let sock = podman_socket_path();
        if sock.exists() {
            cmd.env("DOCKER_HOST", format!("unix://{}", sock.display()));
        }
    }
    let _ = cmd.status();
}

pub fn resolve_bundled_bin(app: &AppHandle, name: &str) -> String {
    if let Ok(res_dir) = app.path().resource_dir() {
        for rel in [format!("bin/{name}"), name.to_string()] {
            let p = res_dir.join(rel);
            if p.is_file() {
                return p.to_string_lossy().to_string();
            }
        }
    }
    name.to_string()
}

pub fn resolve_rclone_bin(app: &AppHandle, _path_env: &str) -> String {
    resolve_bundled_bin(app, "rclone")
}

fn parse_df_pk_avail_gb(stdout: &str) -> u64 {
    let Some(line) = stdout.lines().nth(1) else {
        return 0;
    };
    let cols: Vec<&str> = line.split_whitespace().collect();
    // In POSIX `df -Pk`, the Capacity column ends with `%` (or `-` on pseudo-fs)
    // and the column immediately before it is always Available 1K blocks, even if
    // the filesystem name or mount point contains spaces.
    let cap_idx = cols.iter().position(|c| c.ends_with('%'));
    let avail_kb = cap_idx
        .and_then(|i| i.checked_sub(1))
        .and_then(|i| cols.get(i))
        .or_else(|| cols.get(3))
        .and_then(|s| s.parse::<u64>().ok())
        .unwrap_or(0);
    avail_kb / (1024 * 1024)
}

pub fn free_gb_for_path(path: &Path) -> u64 {
    let mut probe = path.to_path_buf();
    while !probe.exists() {
        match probe.parent() {
            Some(p) if p != probe => probe = p.to_path_buf(),
            _ => {
                probe = PathBuf::from("/");
                break;
            }
        }
    }
    let out = host_command("df")
        .args(["-Pk", probe.to_str().unwrap_or("/")])
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).to_string())
        .unwrap_or_default();
    parse_df_pk_avail_gb(&out)
}

pub fn list_drives_and_free_gb() -> Vec<DriveInfo> {
    let home = dirs::home_dir().unwrap_or_else(|| PathBuf::from("/tmp"));
    let free_gb = free_gb_for_path(&home);
    let suggested_root = home.join("OraRaksha");
    let suggested_resources = suggested_root.join("resources");
    vec![DriveInfo {
        name: home.to_string_lossy().to_string(),
        suggested_root: suggested_root.to_string_lossy().to_string(),
        suggested_resources: suggested_resources.to_string_lossy().to_string(),
        free_gb,
        enough_for_install: free_gb >= REQUIRED_TOTAL_GB,
        enough_for_resources: free_gb >= REQUIRED_RESOURCES_GB,
    }]
}

pub fn backup_database(app: &AppHandle, root: &Path, dest: &Path) -> Result<String, String> {
    let src = root.join("data/db/standalone.db");
    if !src.is_file() {
        return Err(format!("Database file not found at {}", src.display()));
    }
    fs::copy(&src, dest).map_err(|e| format!("Backup failed: {e}"))?;
    emit_log(app, format!("Database backed up to {}", dest.display()));
    Ok(dest.to_string_lossy().to_string())
}

#[allow(dead_code)]
pub fn bootstrap_containers<FInstall, FStartPodman, FIds>(
    app: &AppHandle,
    is_linux: bool,
    install_runtime_fn: FInstall,
    start_podman_fn: FStartPodman,
    uid_gid_fn: FIds,
) -> Result<String, String>
where
    FInstall: FnOnce(&AppHandle, &Path, &str) -> Result<(), String>,
    FStartPodman: FnOnce(&AppHandle, &str) -> Result<(), String>,
    FIds: FnOnce(&str, &Path) -> (String, String),
{
    emit_step(app, 1, "active", "Checking access key...");
    let lic = match licensing::ensure() {
        Ok(l) => l,
        Err(e) => {
            emit_step(app, 1, "error", &e);
            return Err(e);
        }
    };
    let root = oraraksha_home(app)?;
    ensure_install_subdirs(&root)?;
    if let Err(e) = licensing::write_backend_lease(&root, &lic.stored) {
        emit_log(app, format!("Warning: could not persist backend lease: {e}"));
    }
    let data_dir = root.join("data");
    let host_home = dirs::home_dir().ok_or("Missing home dir")?;
    let path_env = augmented_path(&root);

    emit_step(app, 1, "active", "Checking for Docker or Podman...");
    let runtime = match detect_unix_runtime(&path_env) {
        Some(rt) => rt,
        None => {
            if let Err(e) = install_runtime_fn(app, &root, &path_env) {
                emit_step(app, 1, "error", &e);
                return Err(e);
            }
            let Some(rt) = detect_unix_runtime(&path_env) else {
                let msg = "Docker or Podman not found. Install Docker or Podman and click Retry.".to_string();
                emit_step(app, 1, "error", &msg);
                return Err(msg);
            };
            rt
        }
    };
    let os_tag = if is_linux { "linux" } else { "macos" };
    stop_unix_containers(app, os_tag);
    emit_step(app, 1, "done", format!("Container runtime ready ({runtime})"));

    if runtime == "podman" {
        if let Err(e) = start_podman_fn(app, &path_env) {
            emit_step(app, 2, "error", &e);
            return Err(e);
        }
    }
    emit_step(app, 2, "done", "Container engine ready");
    let mut cfg = load_config(app);
    if !cfg.install_completed {
        cfg.install_completed = true;
        let _ = save_config(app, &cfg);
    }

    emit_step(app, 3, "active", "Verifying access key and mounting reference data...");
    match &lic.credentials {
        Some(c) => {
            if let Err(e) = licensing::unix_install_creds(c) {
                emit_step(app, 3, "error", &e);
                return Err(e);
            }
        }
        None => emit_log(app, "Offline: using previously issued bucket credentials if still valid."),
    }
    let rclone_bin = resolve_rclone_bin(app, &path_env);
    let need_allow_other = is_linux && runtime == "docker";
    let res_dir = match licensing::unix_mount(&rclone_bin, need_allow_other) {
        Ok(mp) => mp,
        Err(e) if lic.offline => {
            emit_log(app, format!("Reference data not mounted while offline: {e}"));
            licensing::unix_mount_point()
        }
        Err(e) => {
            let msg = format!("Could not mount reference data: {e}");
            emit_step(app, 3, "error", &msg);
            return Err(msg);
        }
    };
    emit_step(app, 3, "done", "Reference data mounted (read-only)");
    spawn_license_refresh(app.clone(), root.clone());

    emit_step(app, 4, "active", "Pulling & starting OraRaksha services...");
    let resource_dir = app.path().resource_dir().map_err(|e| e.to_string())?;

    let web_port = port_from_env("STANDALONE_PORT", 8003);
    let api_port = port_from_env("STANDALONE_API_PORT", 8004);
    let (web_port, api_port) = if TcpStream::connect(format!("127.0.0.1:{web_port}")).is_ok()
        || TcpStream::connect(format!("127.0.0.1:{api_port}")).is_ok()
    {
        let web_alt = web_port.checked_add(10_000).unwrap_or(18003);
        let api_alt = api_port.checked_add(10_000).unwrap_or(18004);
        (web_alt, api_alt)
    } else {
        (web_port, api_port)
    };

    let image_tag = option_env!("ORARAKSHA_TAG")
        .filter(|s| !s.is_empty())
        .unwrap_or("latest");
    let (container_uid, container_gid) = uid_gid_fn(runtime, &root);
    let mut up = host_command(runtime);
    up.arg("compose")
        .args(compose_file_args(&resource_dir, runtime))
        .args(["up", "-d"])
        .env("PATH", &path_env)
        .env("ORARAKSHA_OS", os_tag)
        .env("ORARAKSHA_IMAGE_TAG", image_tag)
        .env("CONTAINER_UID", &container_uid)
        .env("CONTAINER_GID", &container_gid)
        .env("STANDALONE_PORT", web_port.to_string())
        .env("STANDALONE_API_PORT", api_port.to_string())
        .env("HOST_HOME", &host_home)
        .env("HOST_HOME_TARGET", host_home.to_string_lossy().to_string())
        .env("ORARAKSHA_DATA_DIR", &data_dir)
        .env("ORARAKSHA_RESOURCES_DIR", &res_dir);
    if runtime == "podman" && env::var_os("DOCKER_HOST").is_none() {
        let sock = podman_socket_path();
        if sock.exists() {
            up.env("DOCKER_HOST", format!("unix://{}", sock.display()));
        }
    }

    if let Err(e) = run_streaming(app, up) {
        emit_step(app, 4, "error", &e);
        return Err(e);
    }
    emit_step(app, 4, "done", "OraRaksha containers started");

    let web_addr = format!("127.0.0.1:{web_port}");
    let api_addr = format!("127.0.0.1:{api_port}");
    let target_url = format!("http://{web_addr}/");
    emit_step(app, 5, "active", format!("Waiting for OraRaksha API & UI at {target_url}..."));
    for _ in 0..120 {
        if http_health_ok(&api_addr, "/api/health") && http_health_ok(&web_addr, "/") {
            emit_step(app, 5, "done", "Opening OraRaksha workspace...");
            return Ok(target_url);
        }
        thread::sleep(Duration::from_secs(1));
    }
    let timeout_msg = format!("Timed out waiting for {target_url} to respond.");
    emit_step(app, 5, "error", &timeout_msg);
    Err(timeout_msg)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_macos_bsd_df_pk_output() {
        let out = "Filesystem 1024-blocks Used Available Capacity Mounted on\n\
                   /dev/disk3s5 239412340 114294784 99614720 54% /System/Volumes/Data\n";
        assert_eq!(parse_df_pk_avail_gb(out), 95);
    }

    #[test]
    fn parses_macos_df_pk_with_spaces_in_mountpoint() {
        let out = "Filesystem 1024-blocks Used Available Capacity Mounted on\n\
                   /dev/disk4s1 239412340 114294784 99614720 54% /Volumes/Macintosh HD\n";
        assert_eq!(parse_df_pk_avail_gb(out), 95);
    }

    #[test]
    fn parses_linux_gnu_df_pk_output() {
        let out = "Filesystem 1024-blocks Used Available Capacity Mounted on\n\
                   /dev/nvme0n1p2 487652312 123456789 339281440 27% /\n";
        assert_eq!(parse_df_pk_avail_gb(out), 323);
    }

    #[test]
    fn free_gb_for_root_is_nonzero_on_host() {
        assert!(free_gb_for_path(Path::new("/")) > 0);
    }
}
