#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::{Deserialize, Serialize};
use std::env;
use std::fs;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, RunEvent};
use tauri_plugin_dialog::DialogExt;

mod licensing;

#[allow(dead_code)]
const HF_BUCKET: &str = "hf://buckets/anime-sssh/oraraksha";

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[cfg(target_os = "windows")]
const WSL_DISTRO: &str = "OraRaksha";

#[cfg(target_os = "windows")]
const APP_VERSION: &str = match option_env!("ORARAKSHA_TAG") {
    Some(v) if !v.is_empty() => v,
    _ => env!("CARGO_PKG_VERSION"),
};

/// Rootfs tarball bundled inside the installer (Tauri resource) — no network download.
#[cfg(target_os = "windows")]
const BUNDLED_ROOTFS: &str = "oraraksha-wsl-rootfs.tar.gz";

#[cfg(target_os = "windows")]
const EMBEDDED_START_SCRIPT: &str = include_str!("../../../deploy/desktop/oraraksha-start.sh");

struct WslKeepAlive(Mutex<Option<Child>>);
struct LogBuffer(Mutex<Vec<String>>);

const REQUIRED_RESOURCES_GB: u64 = 55;
const REQUIRED_HEADROOM_GB: u64 = 15;
const REQUIRED_TOTAL_GB: u64 = REQUIRED_RESOURCES_GB + REQUIRED_HEADROOM_GB; // 70 GB

#[derive(Clone, Serialize, Deserialize, Default)]
struct DesktopConfig {
    install_root: Option<String>,
    resources_dir: Option<String>,
    #[serde(default)]
    install_completed: bool,
}

#[derive(Clone, Serialize)]
struct DriveInfo {
    name: String,
    suggested_root: String,
    suggested_resources: String,
    free_gb: u64,
    enough_for_install: bool,
    enough_for_resources: bool,
}

#[derive(Clone, Serialize)]
struct InstallPreflight {
    install_root: Option<String>,
    suggested_root: String,
    resources_dir: String,
    custom_resources: bool,
    needs_install_root: bool,
    broken_install: bool,
    has_completed_install: bool,
    resources_present: bool,
    resources_free_gb: u64,
    needs_resources_picker: bool,
    required_total_gb: u64,
    required_resources_gb: u64,
    required_headroom_gb: u64,
    drives: Vec<DriveInfo>,
}

#[derive(Clone, Serialize)]
struct StepUpdate {
    step: u8,
    state: &'static str, // "pending" | "active" | "done" | "error"
    detail: String,
}

fn new_cmd(bin: &str) -> Command {
    #[allow(unused_mut)]
    let mut cmd = Command::new(bin);
    #[cfg(target_os = "windows")]
    {
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd
}

fn emit_log(app: &AppHandle, msg: impl Into<String>) {
    let line = msg.into();
    if let Some(buf) = app.try_state::<LogBuffer>() {
        if let Ok(mut guard) = buf.0.lock() {
            if guard.len() >= 5000 {
                let drain = guard.len() - 4500;
                guard.drain(0..drain);
            }
            guard.push(line.clone());
        }
    }
    let log_dir = licensing::config_dir();
    let _ = fs::create_dir_all(&log_dir);
    if let Ok(mut f) = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(log_dir.join("install.log"))
    {
        let _ = writeln!(f, "{line}");
    }
    let _ = app.emit("bootstrap-log", line);
}

#[tauri::command]
fn get_bootstrap_logs(app: AppHandle) -> Vec<String> {
    app.try_state::<LogBuffer>()
        .and_then(|b| b.0.lock().ok().map(|g| g.clone()))
        .unwrap_or_default()
}

/// Parse a port from an env var, falling back to `default` when unset or not a
/// valid u16. Values from the environment are interpolated into shell commands
/// (WSL path) and bound as localhost ports, so non-numeric or out-of-range
/// input must never reach either.
fn port_from_env(name: &str, default: u16) -> u16 {
    env::var(name)
        .ok()
        .and_then(|v| v.trim().parse::<u16>().ok())
        .unwrap_or(default)
}

fn emit_step(app: &AppHandle, step: u8, state: &'static str, detail: impl Into<String>) {
    let detail_str = detail.into();
    let _ = app.emit(
        "bootstrap-step",
        StepUpdate {
            step,
            state,
            detail: detail_str.clone(),
        },
    );
    emit_log(app, format!("[Step {step}/5] {detail_str}"));
}

fn config_file_path(app: &AppHandle) -> Result<PathBuf, String> {
    let cfg_dir = app
        .path()
        .app_config_dir()
        .map_err(|e| format!("Could not resolve app config directory: {e}"))?;
    fs::create_dir_all(&cfg_dir).map_err(|e| e.to_string())?;
    Ok(cfg_dir.join("config.json"))
}

fn load_config(app: &AppHandle) -> DesktopConfig {
    config_file_path(app)
        .ok()
        .and_then(|p| fs::read_to_string(p).ok())
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default()
}

fn save_config(app: &AppHandle, cfg: &DesktopConfig) -> Result<(), String> {
    let p = config_file_path(app)?;
    let body = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    fs::write(p, body).map_err(|e| e.to_string())
}

/// Reads the user-confirmed `install_root` from app config.
/// Never falls back to `dirs::home_dir()`.
fn oraraksha_home(app: &AppHandle) -> Result<PathBuf, String> {
    let cfg = load_config(app);
    let raw = cfg
        .install_root
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .ok_or_else(|| "Install location is not configured. Please choose an install folder first.".to_string())?;
    Ok(PathBuf::from(raw))
}

fn ensure_install_subdirs(root: &Path) -> Result<(), String> {
    for sub in ["bin", "wsl/distro", "data/db", "data/projects", "data/.tmp", "data/backups", "resources"] {
        fs::create_dir_all(root.join(sub))
            .map_err(|e| format!("Failed to create '{}': {e}", root.join(sub).display()))?;
    }
    Ok(())
}

fn resolve_resources_dir(app: &AppHandle, root: &Path) -> (PathBuf, bool) {
    let cfg = load_config(app);
    if let Some(custom) = cfg.resources_dir {
        let trimmed = custom.trim();
        if !trimmed.is_empty() {
            return (PathBuf::from(trimmed), true);
        }
    }
    (root.join("resources"), false)
}

#[cfg(target_os = "windows")]
fn list_drives_and_free_gb() -> Vec<DriveInfo> {
    // DriveType=3 => Local Fixed Disk only (excludes network drives and removable USB sticks)
    let ps = "Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Where-Object { $_.FreeSpace -ne $null } | ForEach-Object { \"$($_.DeviceID.TrimEnd(':'))|$([math]::Floor($_.FreeSpace / 1GB))\" }";
    let out = new_cmd("powershell.exe")
        .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps])
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).to_string())
        .unwrap_or_default();
    let mut drives = Vec::new();
    for line in out.lines() {
        let parts: Vec<&str> = line.trim().split('|').collect();
        if parts.len() == 2 {
            let letter = parts[0].trim();
            if let Ok(free_gb) = parts[1].trim().parse::<u64>() {
                drives.push(DriveInfo {
                    name: format!("{letter}:\\"),
                    suggested_root: format!("{letter}:\\OraRaksha"),
                    suggested_resources: format!("{letter}:\\OraRaksha\\resources"),
                    free_gb,
                    enough_for_install: free_gb >= REQUIRED_TOTAL_GB,
                    enough_for_resources: free_gb >= REQUIRED_RESOURCES_GB,
                });
            }
        }
    }
    drives.sort_by(|a, b| b.free_gb.cmp(&a.free_gb));
    drives
}

#[cfg(not(target_os = "windows"))]
fn list_drives_and_free_gb() -> Vec<DriveInfo> {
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

fn free_gb_for_path(path: &Path) -> u64 {
    #[cfg(target_os = "windows")]
    {
        let s = path.to_string_lossy();
        let bytes = s.as_bytes();
        let letter = if bytes.len() >= 2 && bytes[1] == b':' {
            (bytes[0] as char).to_ascii_uppercase().to_string()
        } else {
            return 0;
        };
        let ps = format!(
            "$d = Get-CimInstance Win32_LogicalDisk -Filter \"DeviceID='{letter}:'\" -ErrorAction SilentlyContinue; if ($d -and $d.FreeSpace -ne $null) {{ [math]::Floor($d.FreeSpace / 1GB) }}"
        );
        let out = new_cmd("powershell.exe")
            .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &ps])
            .output()
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            .unwrap_or_default();
        out.parse::<u64>().unwrap_or(0)
    }
    #[cfg(not(target_os = "windows"))]
    {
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
        let out = new_cmd("df")
            .args(["-BG", "--output=avail", probe.to_str().unwrap_or("/")])
            .output()
            .map(|o| String::from_utf8_lossy(&o.stdout).to_string())
            .unwrap_or_default();
        out.lines()
            .nth(1)
            .and_then(|s| s.trim().trim_end_matches('G').parse::<u64>().ok())
            .unwrap_or(0)
    }
}

#[cfg(target_os = "windows")]
fn validate_local_fixed_drive(path: &Path) -> Result<(), String> {
    let s = path.to_string_lossy();
    if s.starts_with("\\\\") {
        return Err("Network UNC paths cannot host the WSL2 install root. Pick a local fixed drive (e.g. D:\\OraRaksha).".into());
    }
    let bytes = s.as_bytes();
    if bytes.len() < 2 || bytes[1] != b':' {
        return Err("Install folder must be an absolute path on a local fixed drive (e.g. D:\\OraRaksha).".into());
    }
    let letter = (bytes[0] as char).to_ascii_uppercase();
    let ps = format!(
        "$d = Get-CimInstance Win32_LogicalDisk -Filter \"DeviceID='{letter}:'\" -ErrorAction SilentlyContinue; if ($d) {{ $d.DriveType }}"
    );
    let dtype = new_cmd("powershell.exe")
        .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &ps])
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_default();
    if dtype != "3" {
        return Err(format!(
            "Drive {letter}:\\ is not a local fixed disk (DriveType={dtype}). WSL2 requires a local internal drive for ext4.vhdx."
        ));
    }
    Ok(())
}

#[cfg(not(target_os = "windows"))]
fn validate_local_fixed_drive(path: &Path) -> Result<(), String> {
    if !path.is_absolute() {
        return Err("Install folder must be an absolute path.".into());
    }
    Ok(())
}

fn test_dir_writable(path: &Path) -> Result<(), String> {
    let existed = path.exists();
    fs::create_dir_all(path).map_err(|e| format!("Cannot create '{}': {e}", path.display()))?;
    let probe = path.join(".oraraksha_write_test");
    fs::write(&probe, b"ok").map_err(|e| format!("Folder '{}' is not writable: {e}", path.display()))?;
    let _ = fs::remove_file(&probe);
    if !existed {
        // Leave created folder ready once user confirmed
    }
    Ok(())
}

fn is_install_root_intact(root: &Path) -> bool {
    if !root.is_dir() {
        return false;
    }
    #[cfg(target_os = "windows")]
    {
        root.join("wsl/distro/ext4.vhdx").is_file()
    }
    #[cfg(not(target_os = "windows"))]
    {
        root.join("data").is_dir()
    }
}

/// Strip ANSI CSI/OSC escape sequences and NUL bytes (which `wsl.exe` emits in UTF-16LE).
fn clean_stream_line(raw: &[u8]) -> String {
    let filtered: Vec<u8> = raw.iter().copied().filter(|&b| b != 0).collect();
    let s = String::from_utf8_lossy(&filtered);
    let mut out = String::with_capacity(s.len());
    let mut chars = s.chars().peekable();
    while let Some(c) = chars.next() {
        if c == '\x1b' {
            if matches!(chars.peek(), Some('[')) {
                chars.next();
                while let Some(&nc) = chars.peek() {
                    chars.next();
                    if ('@'..='~').contains(&nc) {
                        break;
                    }
                }
            }
            continue;
        }
        out.push(c);
    }
    out.trim_end().to_string()
}

fn stream_pipe(app: AppHandle, mut pipe: impl Read + Send + 'static, tail_limit: usize) -> thread::JoinHandle<Vec<String>> {
    thread::spawn(move || {
        let mut tail: Vec<String> = Vec::new();
        let mut buf = [0u8; 4096];
        let mut pending: Vec<u8> = Vec::new();
        loop {
            match pipe.read(&mut buf) {
                Ok(0) => break,
                Ok(n) => {
                    for &b in &buf[..n] {
                        if b == b'\n' || b == b'\r' {
                            let line = clean_stream_line(&pending);
                            pending.clear();
                            if !line.trim().is_empty() {
                                emit_log(&app, &line);
                                tail.push(line);
                                if tail.len() > tail_limit {
                                    tail.remove(0);
                                }
                            }
                        } else {
                            pending.push(b);
                        }
                    }
                }
                Err(_) => break,
            }
        }
        if !pending.is_empty() {
            let line = clean_stream_line(&pending);
            if !line.trim().is_empty() {
                emit_log(&app, &line);
                tail.push(line);
                if tail.len() > tail_limit {
                    tail.remove(0);
                }
            }
        }
        tail
    })
}

fn run_streaming(app: &AppHandle, mut cmd: Command) -> Result<(), String> {
    cmd.stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut child = cmd.spawn().map_err(|e| format!("Failed to launch process: {e}"))?;
    let t_out = child.stdout.take().map(|stdout| stream_pipe(app.clone(), stdout, 30));
    let t_err = child.stderr.take().map(|stderr| stream_pipe(app.clone(), stderr, 30));
    let status = child.wait().map_err(|e| e.to_string())?;
    let out_tail = t_out.and_then(|t| t.join().ok()).unwrap_or_default();
    let err_tail = t_err.and_then(|t| t.join().ok()).unwrap_or_default();
    if !status.success() {
        let details = if !err_tail.is_empty() {
            err_tail.join("\n")
        } else if !out_tail.is_empty() {
            out_tail.join("\n")
        } else {
            "No output captured".to_string()
        };
        return Err(format!("Command failed ({status}):\n{details}"));
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Preflight & Folder Picker Tauri Commands (Step 0)
// ---------------------------------------------------------------------------
#[tauri::command]
async fn pick_folder(app: AppHandle, default_path: Option<String>) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let mut builder = app.dialog().file();
        if let Some(dp) = default_path {
            let p = PathBuf::from(dp.trim());
            if p.is_dir() {
                builder = builder.set_directory(p);
            } else if let Some(parent) = p.parent() {
                if parent.is_dir() {
                    builder = builder.set_directory(parent);
                }
            }
        }
        Ok(builder.blocking_pick_folder().map(|f| f.to_string()))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn open_file_location(app: AppHandle, project_dir: Option<String>, rel_path: String) -> Result<(), String> {
    let root = oraraksha_home(&app)?;
    let data_root = root.join("data");

    let mut target = data_root.clone();
    if let Some(pdir) = project_dir.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        let trimmed = pdir.strip_prefix("/app/data/").unwrap_or(pdir);
        let p = Path::new(trimmed);
        if p.is_relative() {
            for comp in trimmed.split(['/', '\\']).filter(|c| !c.is_empty() && *c != ".") {
                target.push(comp);
            }
        }
    } else {
        target.push("projects");
    }

    for comp in rel_path.trim().split(['/', '\\']).filter(|c| !c.is_empty() && *c != "." && *c != "..") {
        target.push(comp);
    }

    let mut existing_dir = target.parent().unwrap_or(&data_root).to_path_buf();
    while !existing_dir.exists() {
        let Some(parent) = existing_dir.parent() else {
            existing_dir = data_root.clone();
            break;
        };
        existing_dir = parent.to_path_buf();
    }

    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        if target.exists() {
            // explorer.exe requires /select, unquoted and only the path quoted.
            let raw = format!("/select,\"{}\"", target.to_string_lossy());
            Command::new("explorer.exe")
                .raw_arg(raw)
                .spawn()
                .map_err(|e| format!("Failed to open Explorer for '{}': {e}", target.display()))?;
        } else {
            Command::new("explorer.exe")
                .arg(existing_dir.to_string_lossy().to_string())
                .spawn()
                .map_err(|e| format!("Failed to open Explorer for '{}': {e}", existing_dir.display()))?;
        }
        return Ok(());
    }
    #[cfg(target_os = "macos")]
    {
        if target.exists() {
            Command::new("open")
                .args(["-R", &target.to_string_lossy()])
                .spawn()
                .map_err(|e| format!("Failed to reveal '{}' in Finder: {e}", target.display()))?;
        } else {
            Command::new("open")
                .arg(&existing_dir)
                .spawn()
                .map_err(|e| format!("Failed to open '{}': {e}", existing_dir.display()))?;
        }
        return Ok(());
    }
    #[cfg(target_os = "linux")]
    {
        // Clear AppImage LD_LIBRARY_PATH so host file manager / dbus tools use system libs.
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
            .arg(&existing_dir)
            .spawn()
            .map_err(|e| format!("Failed to open '{}' with xdg-open: {e}", existing_dir.display()))?;
        Ok(())
    }
}

#[tauri::command]
fn read_dropped_file(path: String) -> Result<tauri::ipc::Response, String> {
    const MAX_DROP_BYTES: u64 = 100 * 1024 * 1024;
    let p = PathBuf::from(path.trim());
    let meta = fs::metadata(&p).map_err(|e| format!("Cannot access '{}': {e}", p.display()))?;
    if !meta.is_file() {
        return Err(format!("'{}' is not a regular file", p.display()));
    }
    if meta.len() > MAX_DROP_BYTES {
        return Err("Dropped file exceeds 100 MB; please use Browse instead.".to_string());
    }
    let bytes = fs::read(&p).map_err(|e| format!("Failed to read '{}': {e}", p.display()))?;
    Ok(tauri::ipc::Response::new(bytes))
}

#[tauri::command]
async fn save_text_file(app: AppHandle, default_name: String, content: String) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let picked = app
            .dialog()
            .file()
            .set_file_name(&default_name)
            .blocking_save_file();
        let Some(file_path) = picked else {
            return Ok(None);
        };
        let path = PathBuf::from(file_path.to_string());
        fs::write(&path, content.as_bytes()).map_err(|e| format!("Failed to save file: {e}"))?;
        Ok(Some(path.to_string_lossy().to_string()))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn check_install_preflight(app: AppHandle) -> Result<InstallPreflight, String> {
    let cfg = load_config(&app);
    let drives = list_drives_and_free_gb();
    let suggested_root = drives
        .first()
        .map(|d| d.suggested_root.clone())
        .unwrap_or_else(|| {
            if cfg!(windows) {
                "D:\\OraRaksha".to_string()
            } else {
                "/tmp/OraRaksha".to_string()
            }
        });

    let install_root = cfg
        .install_root
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(|s| s.to_string());

    let needs_install_root = install_root.is_none();
    let (broken_install, has_completed_install, res_path, custom_resources) = match &install_root {
        Some(raw) => {
            let root_p = PathBuf::from(raw);
            let intact = is_install_root_intact(&root_p);
            let (rp, is_custom) = resolve_resources_dir(&app, &root_p);
            let broken = cfg.install_completed && !intact;
            (broken, cfg.install_completed && intact, rp, is_custom)
        }
        None => {
            let default_res = PathBuf::from(&suggested_root).join("resources");
            let custom = cfg
                .resources_dir
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty());
            match custom {
                Some(c) => (false, false, PathBuf::from(c), true),
                None => (false, false, default_res, false),
            }
        }
    };

    let resources_present = res_path.join("hg38/GRCh38.p14.genome.fa").exists();
    let resources_free_gb = free_gb_for_path(&res_path);
    // References are mounted from the RustFS bucket now; no separate resources drive is needed.
    let needs_resources_picker = false;

    Ok(InstallPreflight {
        install_root,
        suggested_root,
        resources_dir: res_path.to_string_lossy().to_string(),
        custom_resources,
        needs_install_root,
        broken_install,
        has_completed_install,
        resources_present,
        resources_free_gb,
        needs_resources_picker,
        required_total_gb: REQUIRED_TOTAL_GB,
        required_resources_gb: REQUIRED_RESOURCES_GB,
        required_headroom_gb: REQUIRED_HEADROOM_GB,
        drives,
    })
}

#[tauri::command]
fn confirm_install_root(app: AppHandle, path: String, repair: Option<bool>) -> Result<InstallPreflight, String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("Install folder path cannot be empty.".into());
    }
    let target = PathBuf::from(trimmed);
    validate_local_fixed_drive(&target)?;

    let mut cfg = load_config(&app);
    let prev_root = cfg.install_root.clone();
    let changing_root = prev_root
        .as_deref()
        .map(|p| !p.eq_ignore_ascii_case(trimmed))
        .unwrap_or(false);

    // Determine required space on install_root:
    // If references already exist (either at custom resources_dir or inside target/resources), only headroom is needed.
    let (res_check, _) = match cfg.resources_dir.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        Some(c) => (PathBuf::from(c), true),
        None => (target.join("resources"), false),
    };
    let refs_already_present = res_check.join("hg38/GRCh38.p14.genome.fa").exists();
    let required_gb = if refs_already_present || cfg.resources_dir.is_some() {
        REQUIRED_HEADROOM_GB
    } else {
        REQUIRED_TOTAL_GB
    };
    let free_gb = free_gb_for_path(&target);
    if free_gb < required_gb {
        return Err(format!(
            "Not enough free space on '{}': {} GB free, but at least {} GB is required ({} GB references + {} GB VHDX/project headroom).",
            target.display(),
            free_gb,
            required_gb,
            REQUIRED_RESOURCES_GB,
            REQUIRED_HEADROOM_GB
        ));
    }

    test_dir_writable(&target)?;

    // If repairing a deleted install (VHDX missing) or switching to a new install_root on Windows,
    // cleanly shut down and unregister the stale/old WSL distro. Never unregister a working VHDX during repair.
    #[cfg(target_os = "windows")]
    if wsl_has_distro(WSL_DISTRO)
        && (changing_root || (repair.unwrap_or(false) && !target.join("wsl/distro/ext4.vhdx").is_file()))
    {
        let _ = new_cmd("wsl.exe").arg("--shutdown").status();
        let _ = new_cmd("wsl.exe").args(["--unregister", WSL_DISTRO]).status();
    }
    #[cfg(not(target_os = "windows"))]
    let _ = (repair, changing_root);

    cfg.install_root = Some(target.to_string_lossy().to_string());
    if repair.unwrap_or(false) || changing_root {
        cfg.install_completed = false;
    }
    save_config(&app, &cfg)?;
    ensure_install_subdirs(&target)?;
    check_install_preflight(app)
}

#[tauri::command]
fn set_resources_dir(app: AppHandle, path: String) -> Result<InstallPreflight, String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("Resources folder path cannot be empty.".into());
    }
    let target = PathBuf::from(trimmed);
    fs::create_dir_all(&target).map_err(|e| format!("Cannot access or create '{}': {e}", target.display()))?;
    let mut cfg = load_config(&app);
    cfg.resources_dir = Some(target.to_string_lossy().to_string());
    save_config(&app, &cfg)?;
    check_install_preflight(app)
}

// ---------------------------------------------------------------------------
// Windows: Direct WSL2 backend (zero Podman, zero Docker, zero win-sshproxy)
// ---------------------------------------------------------------------------
#[cfg(target_os = "windows")]
fn win_to_wsl_path(p: &Path) -> String {
    let s = p.to_string_lossy().replace('\\', "/");
    let bytes = s.as_bytes();
    if bytes.len() >= 2 && bytes[1] == b':' {
        let drive = (bytes[0] as char).to_ascii_lowercase();
        return format!("/mnt/{drive}{}", &s[2..]);
    }
    s
}

#[cfg(target_os = "windows")]
fn wsl_has_distro(name: &str) -> bool {
    let out = match new_cmd("wsl.exe").args(["-l", "-q"]).output() {
        Ok(o) if o.status.success() => o.stdout,
        _ => return false,
    };
    let clean: String = out
        .into_iter()
        .filter(|&b| b != 0)
        .map(|b| b as char)
        .collect();
    clean.lines().any(|ln| ln.trim().eq_ignore_ascii_case(name))
}

/// Resolve the rootfs tarball bundled in the installer (strip the `\\?\` verbatim prefix for wsl.exe).
#[cfg(target_os = "windows")]
fn bundled_rootfs_path(app: &AppHandle) -> Result<PathBuf, String> {
    use tauri::path::BaseDirectory;
    let p = app
        .path()
        .resolve(BUNDLED_ROOTFS, BaseDirectory::Resource)
        .map_err(|e| format!("Cannot locate bundled runtime: {e}"))?;
    let cleaned = PathBuf::from(p.to_string_lossy().trim_start_matches(r"\\?\").to_string());
    if !cleaned.is_file() {
        return Err(format!("Bundled runtime missing at {} — reinstall OraRaksha.", cleaned.display()));
    }
    Ok(cleaned)
}

/// Run a root bash script inside the distro, feeding `input` on stdin.
#[cfg(target_os = "windows")]
fn wsl_root_script(script: &str, input: &str) -> Result<(), String> {
    let mut child = new_cmd("wsl.exe")
        .args(["-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", script])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("wsl.exe failed to start: {e}"))?;
    if let Some(mut stdin) = child.stdin.take() {
        let _ = stdin.write_all(input.as_bytes());
    }
    let out = child.wait_with_output().map_err(|e| e.to_string())?;
    if out.status.success() {
        Ok(())
    } else {
        Err(format!(
            "{} {}",
            String::from_utf8_lossy(&out.stdout).trim(),
            String::from_utf8_lossy(&out.stderr).trim()
        ))
    }
}

#[cfg(target_os = "windows")]
fn wsl_root_script_logged(app: &AppHandle, script: &str, input: &str) -> Result<(), String> {
    let mut cmd = new_cmd("wsl.exe");
    cmd.args(["-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", script]);
    if input.is_empty() {
        return run_streaming(app, cmd);
    }
    wsl_root_script(script, input)
}

#[cfg(target_os = "windows")]
fn push_credentials(creds: &license_core::mount::BucketCredentials) -> Result<(), String> {
    wsl_root_script(&licensing::cred_install_script(), &license_core::mount::credential_process_json(creds))
}

#[cfg(target_os = "windows")]
fn mount_references(app: &AppHandle, _root: &Path, lic: &licensing::Ensured) -> Result<(), String> {
    match &lic.credentials {
        Some(c) => push_credentials(c)?,
        None => emit_log(app, "Offline: using previously issued bucket credentials if still valid."),
    }
    match wsl_root_script_logged(app, &licensing::mount_script(), "") {
        Ok(()) => Ok(()),
        // Offline with a valid lease: let the user open existing results; analyses need the mount.
        Err(e) if lic.offline => {
            emit_log(app, format!("Reference data not mounted while offline: {e}"));
            Ok(())
        }
        Err(e) => Err(format!("Could not mount reference data: {e}")),
    }
}

/// Renew lease + bucket credentials in the background (half-way through the lease/credential life).
fn spawn_license_refresh(app: AppHandle, root: PathBuf) {
    use std::sync::atomic::{AtomicBool, Ordering};
    static STARTED: AtomicBool = AtomicBool::new(false);
    if STARTED.swap(true, Ordering::SeqCst) {
        return;
    }
    thread::spawn(move || loop {
        thread::sleep(Duration::from_secs(20 * 60));
        match licensing::ensure() {
            Ok(l) => {
                if let Some(c) = &l.credentials {
                    #[cfg(target_os = "windows")]
                    if let Err(e) = push_credentials(c) {
                        emit_log(&app, format!("Credential refresh failed: {e}"));
                    }
                    #[cfg(not(target_os = "windows"))]
                    if let Err(e) = licensing::unix_install_creds(c) {
                        emit_log(&app, format!("Credential refresh failed: {e}"));
                    }
                }
                let _ = licensing::write_backend_lease(&root, &l.stored);
                let _ = app.emit("license-status", licensing::status());
            }
            Err(e) if e.starts_with("LICENSE_DENIED") => {
                // Revoked/expired: detach the bucket; running analyses finish from cache or fail,
                // new ones are blocked by the backend gate.
                emit_log(&app, format!("License no longer valid: {e}. Detaching reference data."));
                #[cfg(target_os = "windows")]
                let _ = wsl_root_script(&licensing::unmount_script(), "");
                #[cfg(not(target_os = "windows"))]
                licensing::unix_unmount();
                let _ = app.emit("license-status", licensing::status());
            }
            Err(e) => emit_log(&app, format!("License refresh skipped: {e}")),
        }
    });
}

#[tauri::command]
fn license_status() -> licensing::LicenseStatus {
    licensing::status()
}

#[tauri::command]
async fn activate_license(key: String) -> Result<licensing::LicenseStatus, String> {
    tauri::async_runtime::spawn_blocking(move || licensing::activate(&key).map(|_| licensing::status()))
        .await
        .map_err(|e| e.to_string())?
}

#[cfg(target_os = "windows")]
fn bootstrap_windows_wsl(app: &AppHandle) -> Result<String, String> {
    let root = oraraksha_home(app)?;
    ensure_install_subdirs(&root)?;
    let wsl_dir = root.join("wsl");
    let distro_dir = wsl_dir.join("distro");
    // Access key gate: nothing else happens without a valid license.
    emit_log(app, "Checking access key...");
    let lic = match licensing::ensure() {
        Ok(l) => l,
        Err(e) => {
            emit_step(app, 1, "error", &e);
            return Err(e);
        }
    };
    if let Err(e) = licensing::write_backend_lease(&root, &lic.stored) {
        emit_log(app, format!("Warning: could not write license for backend: {e}"));
    }
    let wsl_root = win_to_wsl_path(&root);
    let wsl_res = licensing::MOUNT_POINT.to_string();

    // Problem 1: Detect & self-heal stale WSL registration BEFORE `wsl --status`
    // Never unregister if ext4.vhdx still exists on disk!
    let vhdx_path = distro_dir.join("ext4.vhdx");
    if wsl_has_distro(WSL_DISTRO) {
        if !vhdx_path.is_file() {
            emit_log(
                app,
                "Previous OraRaksha WSL environment was incomplete/damaged — recreating it. Data in data/ on disk is preserved.",
            );
            let _ = new_cmd("wsl.exe").arg("--shutdown").status();
            let _ = new_cmd("wsl.exe").args(["--unregister", WSL_DISTRO]).status();
        } else {
            let probe_ok = new_cmd("wsl.exe")
                .args(["-d", WSL_DISTRO, "--", "true"])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status()
                .map(|s| s.success())
                .unwrap_or(false);
            if !probe_ok {
                emit_log(app, "WSL2 distro probe failed with intact VHDX; restarting WSL2 service cleanly...");
                let _ = new_cmd("wsl.exe").arg("--shutdown").status();
            }
        }
    }

    // Step 1: Ensure WSL2 is enabled
    emit_step(app, 1, "active", "Checking Windows Subsystem for Linux (WSL2)...");
    let wsl_ok = new_cmd("wsl.exe")
        .arg("--status")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false);
    if !wsl_ok {
        emit_step(app, 1, "active", "Enabling WSL2 (approve Windows UAC prompt)...");
        let mut install = new_cmd("powershell.exe");
        install.args([
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            "Start-Process wsl.exe -ArgumentList '--install','--no-distribution' -Verb RunAs -Wait",
        ]);
        if let Err(e) = run_streaming(app, install) {
            emit_step(app, 1, "error", &e);
            return Err(e);
        }
        let msg = "WSL2 was just enabled. Please restart Windows once, then reopen OraRaksha.".to_string();
        emit_step(app, 1, "error", &msg);
        return Err(msg);
    }
    emit_step(app, 1, "done", "WSL2 is ready");

    // Step 2: Import OraRaksha Linux rootfs into chosen install_root\wsl\distro + Pixi install
    if !wsl_has_distro(WSL_DISTRO) {
        emit_step(app, 2, "active", "Locating bundled OraRaksha Linux runtime...");
        let rootfs_tar = match bundled_rootfs_path(app) {
            Ok(p) => p,
            Err(e) => {
                emit_step(app, 2, "error", &e);
                return Err(e);
            }
        };

        emit_step(
            app,
            2,
            "active",
            format!("Importing OraRaksha WSL2 environment into {}...", distro_dir.display()),
        );
        let mut imp = new_cmd("wsl.exe");
        imp.args([
            "--import",
            WSL_DISTRO,
            distro_dir.to_str().unwrap_or("distro"),
            rootfs_tar.to_str().unwrap_or("oraraksha-wsl-rootfs.tar.gz"),
            "--version",
            "2",
        ]);
        if let Err(e) = run_streaming(app, imp) {
            emit_step(app, 2, "error", &e);
            return Err(e);
        }
        let mark = format!("echo '{APP_VERSION}' > /app/.oraraksha-version");
        let _ = new_cmd("wsl.exe")
            .args(["-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", &mark])
            .status();
    } else {
        // Refresh app code inside an already-imported WSL2 distro when desktop version upgrades (keeps Pixi, DB & resources intact)
        let ver_ok = new_cmd("wsl.exe")
            .args([
                "-d",
                WSL_DISTRO,
                "--",
                "bash",
                "-lc",
                &format!("grep -qxF '{APP_VERSION}' /app/.oraraksha-version 2>/dev/null"),
            ])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|s| s.success())
            .unwrap_or(false);
        if !ver_ok {
            emit_step(
                app,
                2,
                "active",
                format!("Updating OraRaksha app code to v{APP_VERSION} inside WSL2..."),
            );
            let rootfs_tar = match bundled_rootfs_path(app) {
                Ok(p) => p,
                Err(e) => {
                    emit_step(app, 2, "error", &e);
                    return Err(e);
                }
            };
            let wsl_tar = win_to_wsl_path(&rootfs_tar);
            // Bracketed first chars prevent pkill -f from matching its own bash -lc argv; -9 ensures uvicorn/WS don't linger in graceful shutdown
            let extract_cmd = format!(
                "COLUMNS=120 pkill -9 -f '[u]vicorn app.main:app' || true; \
                 pkill -9 -f '[c]elery.*celery_app' || true; \
                 pkill -9 -f '[/]app/frontend/.output/server/index.mjs' || true; \
                 sleep 1; \
                 tar -xzf '{wsl_tar}' -C / app/backend app/frontend/.output usr/local/bin/oraraksha-start.sh && \
                 chmod +x /usr/local/bin/oraraksha-start.sh && \
                 echo '{APP_VERSION}' > /app/.oraraksha-version"
            );
            let mut ext = new_cmd("wsl.exe");
            ext.args(["-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", &extract_cmd]);
            if let Err(e) = run_streaming(app, ext) {
                emit_step(app, 2, "error", &e);
                return Err(e);
            }
        }
    }

    // Problem 2: Check .install-complete marker (not just bin/python), wipe partial envs, COLUMNS=120, copy-link fallback
    let pixi_ready = new_cmd("wsl.exe")
        .args([
            "-d",
            WSL_DISTRO,
            "--",
            "test",
            "-f",
            "/app/workflow/.pixi/envs/default/.install-complete",
        ])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false);
    if !pixi_ready {
        emit_step(app, 2, "active", "Installing bioinformatics tools via Pixi inside WSL2 (one-time, ~2 min)...");
        let mut pixi = new_cmd("wsl.exe");
        pixi.args([
            "-d",
            WSL_DISTRO,
            "--",
            "bash",
            "-lc",
            "COLUMNS=120 rm -rf /app/workflow/.pixi/envs && cd /app/workflow && COLUMNS=120 pixi install -v -e default && touch /app/workflow/.pixi/envs/default/.install-complete",
        ]);
        if let Err(first_err) = run_streaming(app, pixi) {
            emit_log(
                app,
                format!("Pixi hardlink install failed; retrying once with --link-mode copy...\n{first_err}"),
            );
            emit_step(app, 2, "active", "Retrying Pixi install with copy-linking...");
            let mut pixi_copy = new_cmd("wsl.exe");
            pixi_copy.args([
                "-d",
                WSL_DISTRO,
                "--",
                "bash",
                "-lc",
                "COLUMNS=120 rm -rf /app/workflow/.pixi/envs && cd /app/workflow && COLUMNS=120 pixi install -v -e default --link-mode copy && touch /app/workflow/.pixi/envs/default/.install-complete",
            ]);
            if let Err(e) = run_streaming(app, pixi_copy) {
                emit_step(app, 2, "error", &e);
                return Err(e);
            }
        }
    }
    emit_step(app, 2, "done", format!("WSL2 environment ready at {}", distro_dir.display()));
    let mut cfg = load_config(app);
    if !cfg.install_completed {
        cfg.install_completed = true;
        let _ = save_config(app, &cfg);
    }

    // Step 3: reference data = RustFS bucket mounted read-only INSIDE the distro (never a Windows drive).
    emit_step(app, 3, "active", "Verifying access key and mounting reference data...");
    if let Err(e) = mount_references(app, &root, &lic) {
        emit_step(app, 3, "error", &e);
        return Err(e);
    }
    emit_step(app, 3, "done", "Reference data mounted (read-only)");
    spawn_license_refresh(app.clone(), root.clone());

    // Step 4: Keep a persistent WSL2 foreground session alive (prevents WSL2 8s idle shutdown killing services),
    // sync the latest embedded oraraksha-start.sh into the distro, and launch services cleanly.
    // Read ports from environment (set by .env or compose) with defaults matching .env.example.
    // Validated as u16 before interpolation into the root bash -lc command below.
    let web_port = port_from_env("STANDALONE_PORT", 8003);
    let api_port = port_from_env("STANDALONE_API_PORT", 8004);
    emit_step(app, 4, "active", "Starting OraRaksha services inside WSL2...");

    if let Some(state) = app.try_state::<WslKeepAlive>() {
        if let Ok(mut guard) = state.0.lock() {
            let needs_spawn = match guard.as_mut() {
                Some(child) => child.try_wait().ok().flatten().is_some(),
                None => true,
            };
            if needs_spawn {
                let child = new_cmd("wsl.exe")
                    .args(["-d", WSL_DISTRO, "--", "sleep", "infinity"])
                    .stdin(Stdio::null())
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .spawn()
                    .map_err(|e| format!("Failed to start WSL2 keep-alive session: {e}"))?;
                *guard = Some(child);
                emit_log(app, "Started persistent WSL2 keep-alive session.");
            }
        }
    }

    // Write the latest embedded oraraksha-start.sh (strips CRLF just in case) so existing distros auto-update
    {
        let mut writer = new_cmd("wsl.exe")
            .args([
                "-d",
                WSL_DISTRO,
                "-u",
                "root",
                "--",
                "bash",
                "-lc",
                "cat > /usr/local/bin/oraraksha-start.sh && sed -i 's/\\r$//' /usr/local/bin/oraraksha-start.sh && chmod +x /usr/local/bin/oraraksha-start.sh",
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| format!("Failed to update oraraksha-start.sh inside WSL2: {e}"))?;
        if let Some(mut stdin) = writer.stdin.take() {
            stdin
                .write_all(EMBEDDED_START_SCRIPT.as_bytes())
                .map_err(|e| format!("Failed to write oraraksha-start.sh: {e}"))?;
        }
        let status = writer.wait().map_err(|e| e.to_string())?;
        if !status.success() {
            return Err(format!("Failed to update /usr/local/bin/oraraksha-start.sh ({status})"));
        }
    }

    let start_cmd = format!(
        // web_port/api_port are validated u16s (port_from_env), so interpolation
        // here cannot inject shell metacharacters; wsl_root/wsl_res are quoted.
        "COLUMNS=120 /usr/local/bin/oraraksha-start.sh '{wsl_root}' '{wsl_res}' '{web_port}' '{api_port}'"
    );
    let mut start = new_cmd("wsl.exe");
    start.args(["-d", WSL_DISTRO, "--", "bash", "-lc", &start_cmd]);
    if let Err(e) = run_streaming(app, start) {
        emit_step(app, 4, "error", &e);
        return Err(e);
    }
    emit_step(app, 4, "done", "OraRaksha services running");

    // Step 5: Wait for the web port (default 8003)
    let addr = format!("127.0.0.1:{web_port}");
    let target_url = format!("http://{addr}/");
    emit_step(app, 5, "active", format!("Connecting to {target_url}..."));
    for _ in 0..90 {
        if TcpStream::connect(&addr).is_ok() {
            emit_step(app, 5, "done", "Opening OraRaksha workspace...");
            return Ok(target_url);
        }
        thread::sleep(Duration::from_secs(1));
    }
    let timeout_msg = format!(
        "Timed out waiting for {target_url}. Check {}\\data\\.tmp\\web.log",
        root.display()
    );
    emit_step(app, 5, "error", &timeout_msg);
    Err(timeout_msg)
}

// ---------------------------------------------------------------------------
// macOS & Linux: Podman / Docker Compose backend
// ---------------------------------------------------------------------------
#[cfg(not(target_os = "windows"))]
fn augmented_path(bin_dir: &Path) -> String {
    let mut parts: Vec<String> = vec![bin_dir.to_string_lossy().to_string()];
    if let Some(home) = dirs::home_dir() {
        parts.push(home.join(".local/bin").to_string_lossy().to_string());
        parts.push(home.join(".pixi/bin").to_string_lossy().to_string());
    }
    #[cfg(target_os = "macos")]
    {
        parts.push("/opt/homebrew/bin".into());
        parts.push("/usr/local/bin".into());
        parts.push("/opt/podman/bin".into());
    }
    if let Ok(existing) = env::var("PATH") {
        parts.push(existing);
    }
    parts.join(":")
}

#[cfg(not(target_os = "windows"))]
fn cmd_ok(bin: &str, args: &[&str], path_env: &str) -> bool {
    new_cmd(bin)
        .args(args)
        .env("PATH", path_env)
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

#[cfg(not(target_os = "windows"))]
fn resolve_rclone_bin(app: &AppHandle, path_env: &str) -> String {
    if let Ok(res_dir) = app.path().resource_dir() {
        for cand in [res_dir.join("bin").join("rclone"), res_dir.join("rclone")] {
            if cand.is_file() {
                return cand.to_string_lossy().to_string();
            }
        }
    }
    if cmd_ok("rclone", &["version"], path_env) {
        return "rclone".to_string();
    }
    "rclone".to_string()
}

#[cfg(not(target_os = "windows"))]
fn detect_unix_runtime(path_env: &str) -> Option<&'static str> {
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

#[cfg(not(target_os = "windows"))]
fn stop_unix_containers(app: &AppHandle) {
    let Ok(root) = oraraksha_home(app) else { return };
    let path_env = augmented_path(&root.join("bin"));
    let Some(runtime) = detect_unix_runtime(&path_env) else { return };
    let Ok(res) = app.path().resource_dir() else { return };
    let compose_path = res.join("compose.yml");
    if !compose_path.exists() {
        return;
    }
    let data_dir = root.join("data");
    let res_dir = licensing::unix_mount_point();
    let host_home = dirs::home_dir().unwrap_or_else(|| root.clone());
    let _ = new_cmd(runtime)
        .args(["compose", "-f", compose_path.to_str().unwrap_or("compose.yml"), "down", "--remove-orphans"])
        .env("PATH", &path_env)
        .env("ORARAKSHA_IMAGE_TAG", option_env!("ORARAKSHA_TAG").filter(|s| !s.is_empty()).unwrap_or("latest"))
        .env("ORARAKSHA_DATA_DIR", &data_dir)
        .env("ORARAKSHA_RESOURCES_DIR", &res_dir)
        .env("HOST_HOME", &host_home)
        .status();
}

#[cfg(not(target_os = "windows"))]
fn http_health_ok(host_port: &str, path: &str) -> bool {
    let Ok(addr) = host_port.parse() else { return false };
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_secs(2)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let req = format!("GET {path} HTTP/1.1\r\nHost: {host_port}\r\nConnection: close\r\n\r\n");
    if std::io::Write::write_all(&mut stream, req.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 64];
    let n = std::io::Read::read(&mut stream, &mut buf).unwrap_or(0);
    let head = std::str::from_utf8(&buf[..n]).unwrap_or("");
    head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")
}

#[cfg(not(target_os = "windows"))]
fn bootstrap_unix_containers(app: &AppHandle) -> Result<String, String> {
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
    let bin_dir = root.join("bin");
    let data_dir = root.join("data");
    let host_home = dirs::home_dir().ok_or("Missing home dir")?;
    let path_env = augmented_path(&bin_dir);

    emit_step(app, 1, "active", "Checking for Docker or Podman...");
    let Some(runtime) = detect_unix_runtime(&path_env) else {
        let msg = "Docker or Podman not found. Install Docker or Podman and click Retry.".to_string();
        emit_step(app, 1, "error", &msg);
        return Err(msg);
    };
    // Ensure any leftover containers from an unclean exit release ports & FUSE mounts first.
    stop_unix_containers(app);
    emit_step(app, 1, "done", format!("Container runtime ready ({runtime})"));

    if runtime == "podman" {
        #[cfg(target_os = "linux")]
        {
            emit_step(app, 2, "active", "Starting rootless Podman socket...");
            let _ = new_cmd("systemctl")
                .args(["--user", "start", "podman.socket"])
                .env("PATH", &path_env)
                .status();
        }
        #[cfg(target_os = "macos")]
        {
            if !cmd_ok("podman", &["info"], &path_env) {
                emit_step(app, 2, "active", "Starting Podman VM...");
                let _ = run_streaming(app, {
                    let mut c = new_cmd("podman");
                    c.args(["machine", "start"]).env("PATH", &path_env);
                    c
                });
            }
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
    let need_allow_other = cfg!(target_os = "linux") && runtime == "docker";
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
    let compose_path = app
        .path()
        .resource_dir()
        .map_err(|e| e.to_string())?
        .join("compose.yml");

    // Read ports from environment with defaults matching .env.example (validated u16)
    let web_port = port_from_env("STANDALONE_PORT", 8003);
    let api_port = port_from_env("STANDALONE_API_PORT", 8004);
    // If default ports are occupied, fall back to alternate ports (e.g. for parallel instances)
    let (web_port, api_port) = if TcpStream::connect(format!("127.0.0.1:{}", web_port)).is_ok()
        || TcpStream::connect(format!("127.0.0.1:{}", api_port)).is_ok()
    {
        // Calculate alternates by adding 10000; checked so a huge env override
        // can't wrap/panic — it just falls back to the default alt range.
        let web_alt = web_port.checked_add(10_000).unwrap_or(18003);
        let api_alt = api_port.checked_add(10_000).unwrap_or(18004);
        (web_alt, api_alt)
    } else {
        (web_port, api_port)
    };

    let image_tag = option_env!("ORARAKSHA_TAG")
        .filter(|s| !s.is_empty())
        .unwrap_or("latest");
    // On Linux Docker Engine, run api/worker as the host user's UID:GID so bind-mounted
    // data/db and data/projects are writable even when the host user is not UID 1000.
    // On rootless Podman, UID 0 inside the container maps to the host user.
    let (container_uid, container_gid) = {
        #[cfg(target_os = "linux")]
        {
            use std::os::unix::fs::MetadataExt;
            if runtime == "podman" {
                ("0".to_string(), "0".to_string())
            } else if let Ok(meta) = fs::metadata(&root) {
                (meta.uid().to_string(), meta.gid().to_string())
            } else {
                ("1000".to_string(), "1000".to_string())
            }
        }
        #[cfg(not(target_os = "linux"))]
        {
            ("1000".to_string(), "1000".to_string())
        }
    };
    let mut up = new_cmd(runtime);
    up.args(["compose", "-f", compose_path.to_str().unwrap_or("compose.yml"), "up", "-d"])
        .env("PATH", &path_env)
        .env("ORARAKSHA_IMAGE_TAG", image_tag)
        .env("CONTAINER_UID", &container_uid)
        .env("CONTAINER_GID", &container_gid)
        .env("STANDALONE_PORT", web_port.to_string())
        .env("STANDALONE_API_PORT", api_port.to_string())
        .env("HOST_HOME", &host_home)
        .env("HOST_HOME_TARGET", host_home.to_string_lossy().to_string())
        .env("ORARAKSHA_DATA_DIR", &data_dir)
        .env("ORARAKSHA_RESOURCES_DIR", &res_dir);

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

#[tauri::command]
async fn backup_database(app: AppHandle) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = oraraksha_home(&app)?;
        let backups_dir = root.join("data/backups");
        fs::create_dir_all(&backups_dir).map_err(|e| e.to_string())?;
        let ts = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let dest = backups_dir.join(format!("standalone_{ts}.db"));

        #[cfg(target_os = "windows")]
        {
            if !wsl_has_distro(WSL_DISTRO) {
                return Err("OraRaksha WSL2 environment is not installed yet.".into());
            }
            let wsl_dest = win_to_wsl_path(&dest);
            let script = format!(
                "COLUMNS=120 python3 -c \"import os, sqlite3; src='/app/data-local/db/standalone.db'; dst='{wsl_dest}'; \
                 assert os.path.isfile(src), 'Database file not found yet at ' + src; \
                 s=sqlite3.connect(src); d=sqlite3.connect(dst); s.backup(d); d.close(); s.close()\""
            );
            let mut cmd = new_cmd("wsl.exe");
            cmd.args(["-d", WSL_DISTRO, "--", "bash", "-lc", &script]);
            run_streaming(&app, cmd)?;
            emit_log(&app, format!("Database backed up to {}", dest.display()));
            Ok(dest.to_string_lossy().to_string())
        }
        #[cfg(not(target_os = "windows"))]
        {
            let src = root.join("data/db/standalone.db");
            if !src.is_file() {
                return Err(format!("Database file not found at {}", src.display()));
            }
            fs::copy(&src, &dest).map_err(|e| format!("Backup failed: {e}"))?;
            emit_log(&app, format!("Database backed up to {}", dest.display()));
            Ok(dest.to_string_lossy().to_string())
        }
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn bootstrap_oraraksha(app: AppHandle) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        #[cfg(target_os = "windows")]
        {
            bootstrap_windows_wsl(&app)
        }
        #[cfg(not(target_os = "windows"))]
        {
            bootstrap_unix_containers(&app)
        }
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Machine-readable status for automation (`oraraksha-desktop --status-file <path>`).
/// Works without a GUI, so CI can poll it after a silent install.
fn status_json() -> serde_json::Value {
    let cfg: DesktopConfig = fs::read_to_string(licensing::config_dir().join("config.json"))
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default();
    let web_port = port_from_env("STANDALONE_PORT", 8003);
    let services_up = TcpStream::connect_timeout(
        &std::net::SocketAddr::from(([127, 0, 0, 1], web_port)),
        Duration::from_secs(2),
    )
    .is_ok();
    #[cfg(target_os = "windows")]
    let (distro, mounted) = (
        wsl_has_distro(WSL_DISTRO),
        new_cmd("wsl.exe")
            .args(["-d", WSL_DISTRO, "--", "mountpoint", "-q", licensing::MOUNT_POINT])
            .status()
            .map(|s| s.success())
            .unwrap_or(false),
    );
    #[cfg(not(target_os = "windows"))]
    let (distro, mounted) = (false, false);
    let res = fs::read_to_string(licensing::config_dir().join("headless-result.json"))
        .ok()
        .and_then(|s| serde_json::from_str::<serde_json::Value>(&s).ok());
    serde_json::json!({
        "version": env!("CARGO_PKG_VERSION"),
        "env": format!("{:?}", licensing::env()).to_lowercase(),
        "install_root": cfg.install_root,
        "install_completed": cfg.install_completed,
        "license": licensing::status(),
        "wsl_distro_present": distro,
        "bucket_mounted": mounted,
        "services_up": services_up,
        "last_bootstrap": res,
    })
}

/// `--headless`: no clicking. Install root from ORARAKSHA_INSTALL_ROOT, key from
/// ORARAKSHA_ACCESS_KEY (only needed on first run). Result goes to headless-result.json.
fn run_headless(app: AppHandle) {
    thread::spawn(move || {
        let outcome: Result<String, String> = (|| {
            let root = env::var("ORARAKSHA_INSTALL_ROOT")
                .map_err(|_| "ORARAKSHA_INSTALL_ROOT is required for --headless".to_string())?;
            confirm_install_root(app.clone(), root, Some(false))?;
            #[cfg(target_os = "windows")]
            {
                bootstrap_windows_wsl(&app)
            }
            #[cfg(not(target_os = "windows"))]
            {
                bootstrap_unix_containers(&app)
            }
        })();
        let body = match &outcome {
            Ok(url) => serde_json::json!({"ok": true, "url": url}),
            Err(e) => serde_json::json!({"ok": false, "error": e}),
        };
        let _ = fs::create_dir_all(licensing::config_dir());
        let _ = fs::write(licensing::config_dir().join("headless-result.json"), body.to_string());
    });
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if let Some(i) = args.iter().position(|a| a == "--status-file") {
        if let Some(path) = args.get(i + 1) {
            let _ = fs::write(path, status_json().to_string());
            return;
        }
    }
    let headless = args.iter().any(|a| a == "--headless");
    let _ = fs::remove_file(licensing::config_dir().join("headless-result.json"));

    let app = tauri::Builder::default()
        .manage(WslKeepAlive(Mutex::new(None)))
        .manage(LogBuffer(Mutex::new(Vec::new())))
        .plugin(tauri_plugin_dialog::init())
        .setup(move |app| {
            if headless {
                if let Some(w) = app.get_webview_window("main") {
                    let _ = w.hide();
                }
                run_headless(app.handle().clone());
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            pick_folder,
            open_file_location,
            save_text_file,
            check_install_preflight,
            confirm_install_root,
            set_resources_dir,
            backup_database,
            bootstrap_oraraksha,
            license_status,
            activate_license,
            get_bootstrap_logs,
            read_dropped_file
        ])
        .build(tauri::generate_context!())
        .expect("error while building OraRaksha desktop");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<WslKeepAlive>() {
                if let Ok(mut guard) = state.0.lock() {
                    if let Some(mut child) = guard.take() {
                        let _ = child.kill();
                    }
                }
            }
            #[cfg(not(target_os = "windows"))]
            {
                stop_unix_containers(app_handle);
                licensing::unix_unmount();
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::clean_stream_line;

    #[test]
    fn clean_stream_line_strips_ansi_and_nuls() {
        let raw = b"\x1b[32mI\x1b[0m Installing \x00pixi\x00 env   \x1b[K";
        assert_eq!(clean_stream_line(raw), "I Installing pixi env");
    }
}
