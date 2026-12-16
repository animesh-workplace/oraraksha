#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::{Deserialize, Serialize};
use std::env;
use std::fs;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager, RunEvent, WindowEvent};
use tauri_plugin_dialog::DialogExt;

mod licensing;
mod platform;

#[allow(dead_code)]
pub(crate) struct WslKeepAlive(Mutex<Option<Child>>);
struct LogBuffer(Mutex<Vec<String>>);

pub(crate) const REQUIRED_RESOURCES_GB: u64 = 0;
pub(crate) const REQUIRED_HEADROOM_GB: u64 = 10;
pub(crate) const REQUIRED_TOTAL_GB: u64 = REQUIRED_RESOURCES_GB + REQUIRED_HEADROOM_GB; // 10 GB

#[derive(Clone, Serialize, Deserialize, Default)]
pub(crate) struct DesktopConfig {
    pub install_root: Option<String>,
    pub resources_dir: Option<String>,
    #[serde(default)]
    pub install_completed: bool,
}

#[derive(Clone, Serialize)]
pub struct DriveInfo {
    pub name: String,
    pub suggested_root: String,
    pub suggested_resources: String,
    pub free_gb: u64,
    pub enough_for_install: bool,
    pub enough_for_resources: bool,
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

pub(crate) fn emit_log(app: &AppHandle, msg: impl Into<String>) {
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

pub(crate) fn port_from_env(name: &str, default: u16) -> u16 {
    env::var(name)
        .ok()
        .and_then(|v| v.trim().parse::<u16>().ok())
        .unwrap_or(default)
}

pub(crate) fn emit_step(app: &AppHandle, step: u8, state: &'static str, detail: impl Into<String>) {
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

pub(crate) fn load_config(app: &AppHandle) -> DesktopConfig {
    config_file_path(app)
        .ok()
        .and_then(|p| fs::read_to_string(p).ok())
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default()
}

pub(crate) fn save_config(app: &AppHandle, cfg: &DesktopConfig) -> Result<(), String> {
    let p = config_file_path(app)?;
    let body = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    fs::write(p, body).map_err(|e| e.to_string())
}

pub(crate) fn oraraksha_home(app: &AppHandle) -> Result<PathBuf, String> {
    let cfg = load_config(app);
    let raw = cfg
        .install_root
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .ok_or_else(|| "Install location is not configured. Please choose an install folder first.".to_string())?;
    Ok(PathBuf::from(raw))
}

pub(crate) fn ensure_install_subdirs(root: &Path) -> Result<(), String> {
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

fn test_dir_writable(path: &Path) -> Result<(), String> {
    fs::create_dir_all(path).map_err(|e| format!("Cannot create '{}': {e}", path.display()))?;
    let probe = path.join(".oraraksha_write_test");
    fs::write(&probe, b"ok").map_err(|e| format!("Folder '{}' is not writable: {e}", path.display()))?;
    let _ = fs::remove_file(&probe);
    Ok(())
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

pub(crate) fn http_health_ok(host_port: &str, path: &str) -> bool {
    let Ok(addr) = host_port.parse() else { return false };
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_secs(2)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let req = format!("GET {path} HTTP/1.1\r\nHost: {host_port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 64];
    let n = stream.read(&mut buf).unwrap_or(0);
    let head = std::str::from_utf8(&buf[..n]).unwrap_or("");
    head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")
}

pub(crate) fn run_streaming(app: &AppHandle, mut cmd: Command) -> Result<(), String> {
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

pub(crate) fn spawn_license_refresh(app: AppHandle, root: PathBuf) {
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
                    if let Err(e) = platform::current().refresh_credentials(c) {
                        emit_log(&app, format!("Credential refresh failed: {e}"));
                    }
                }
                let _ = licensing::write_backend_lease(&root, &l.stored);
                let _ = app.emit("license-status", licensing::status());
            }
            Err(e) if e.starts_with("LICENSE_DENIED") => {
                emit_log(&app, format!("License no longer valid: {e}. Detaching reference data."));
                platform::current().detach_references();
                let _ = app.emit("license-status", licensing::status());
            }
            Err(e) => emit_log(&app, format!("License refresh skipped: {e}")),
        }
    });
}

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
        let host_p = Path::new(pdir);
        if host_p.is_absolute() && host_p.exists() {
            target = host_p.to_path_buf();
        } else {
            let norm = pdir.replace('\\', "/");
            let trimmed = norm
                .strip_prefix("/app/data/")
                .or_else(|| norm.find("/projects/").map(|idx| &norm[idx + 1..]))
                .unwrap_or(&norm);
            let p = Path::new(trimmed);
            if p.is_relative() {
                for comp in trimmed.split('/').filter(|c| !c.is_empty() && *c != ".") {
                    target.push(comp);
                }
            } else {
                target.push("projects");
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

    platform::current().open_file_location(&target, &existing_dir)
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
    let ops = platform::current();
    let cfg = load_config(&app);
    let drives = ops.list_drives_and_free_gb();
    let suggested_root = drives
        .first()
        .map(|d| d.suggested_root.clone())
        .unwrap_or_else(|| "/tmp/OraRaksha".to_string());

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
            let intact = ops.is_install_root_intact(&root_p);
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
    let resources_free_gb = ops.free_gb_for_path(&res_path);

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
        needs_resources_picker: false,
        required_total_gb: REQUIRED_TOTAL_GB,
        required_resources_gb: REQUIRED_RESOURCES_GB,
        required_headroom_gb: REQUIRED_HEADROOM_GB,
        drives,
    })
}

#[tauri::command]
fn confirm_install_root(app: AppHandle, path: String, repair: Option<bool>) -> Result<InstallPreflight, String> {
    let ops = platform::current();
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("Install folder path cannot be empty.".into());
    }
    let target = PathBuf::from(trimmed);
    ops.validate_install_root(&target)?;

    let mut cfg = load_config(&app);
    let prev_root = cfg.install_root.clone();
    let changing_root = prev_root
        .as_deref()
        .map(|p| !p.eq_ignore_ascii_case(trimmed))
        .unwrap_or(false);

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
    let free_gb = ops.free_gb_for_path(&target);
    if free_gb < required_gb {
        return Err(format!(
            "Not enough free space on '{}': {} GB free, but at least {} GB is required for the OraRaksha runtime and project workspace.",
            target.display(),
            free_gb,
            required_gb
        ));
    }

    test_dir_writable(&target)?;
    ops.prepare_install_root(&target, repair.unwrap_or(false), changing_root);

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
        platform::current().backup_database(&app, &root, &dest)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn bootstrap_oraraksha(app: AppHandle) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || platform::current().bootstrap(&app))
        .await
        .map_err(|e| e.to_string())?
}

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
    let (distro, mounted) = platform::current().status_flags();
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

fn run_headless(app: AppHandle) {
    thread::spawn(move || {
        let outcome: Result<String, String> = (|| {
            let root = env::var("ORARAKSHA_INSTALL_ROOT")
                .map_err(|_| "ORARAKSHA_INSTALL_ROOT is required for --headless".to_string())?;
            confirm_install_root(app.clone(), root, Some(false))?;
            platform::current().bootstrap(&app)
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
    platform::current().pre_init();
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
            platform::current().on_setup(&app.handle().clone());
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

    static SHUTTING_DOWN: AtomicBool = AtomicBool::new(false);
    static EXIT_CLEANED: AtomicBool = AtomicBool::new(false);

    app.run(|app_handle, event| match event {
        RunEvent::WindowEvent {
            label,
            event: WindowEvent::CloseRequested { api, .. },
            ..
        } if label == "main" => {
            api.prevent_close();
            if let Some(w) = app_handle.get_webview_window(&label) {
                let _ = w.hide();
            }
            if !SHUTTING_DOWN.swap(true, Ordering::SeqCst) {
                let handle = app_handle.clone();
                thread::spawn(move || {
                    if !EXIT_CLEANED.swap(true, Ordering::SeqCst) {
                        platform::current().on_exit(&handle);
                    }
                    handle.exit(0);
                });
            }
        }
        RunEvent::Exit => {
            if !EXIT_CLEANED.swap(true, Ordering::SeqCst) {
                platform::current().on_exit(app_handle);
            }
        }
        _ => {}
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
