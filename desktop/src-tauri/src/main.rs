#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::{Deserialize, Serialize};
use std::env;
use std::fs;
use std::io::{BufRead, BufReader};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Emitter};

#[cfg(not(target_os = "windows"))]
use tauri::Manager;

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const HF_BUCKET: &str = "hf://buckets/anime-sssh/oraraksha";

#[cfg(target_os = "windows")]
const WSL_DISTRO: &str = "OraRaksha";

#[cfg(target_os = "windows")]
const WSL_ROOTFS_URL: &str =
    "https://github.com/animesh-workplace/oraraksha/releases/download/v0.2.1/oraraksha-wsl-rootfs.tar.gz";

const REQUIRED_RESOURCES_GB: u64 = 55;

#[derive(Clone, Serialize, Deserialize, Default)]
struct DesktopConfig {
    resources_dir: Option<String>,
}

#[derive(Clone, Serialize)]
struct DriveInfo {
    name: String,
    suggested_path: String,
    free_gb: u64,
    enough_space: bool,
}

#[derive(Clone, Serialize)]
struct StorageCheck {
    current_path: String,
    free_gb: u64,
    required_gb: u64,
    already_present: bool,
    needs_selection: bool,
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
    let _ = app.emit("bootstrap-log", msg.into());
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

fn oraraksha_home() -> Result<PathBuf, String> {
    let home = dirs::home_dir().ok_or("Could not resolve user home directory")?;
    let root = home.join("OraRaksha");
    for sub in ["bin", "wsl/distro", "data/db", "data/projects", "data/.tmp", "resources"] {
        fs::create_dir_all(root.join(sub)).map_err(|e| e.to_string())?;
    }
    Ok(root)
}

fn load_config(root: &Path) -> DesktopConfig {
    let p = root.join("config.json");
    fs::read_to_string(p)
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default()
}

fn save_config(root: &Path, cfg: &DesktopConfig) -> Result<(), String> {
    let p = root.join("config.json");
    let body = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    fs::write(p, body).map_err(|e| e.to_string())
}

fn resolve_resources_dir(root: &Path) -> PathBuf {
    let cfg = load_config(root);
    if let Some(custom) = cfg.resources_dir {
        let trimmed = custom.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
    }
    root.join("resources")
}

#[cfg(target_os = "windows")]
fn list_drives_and_free_gb() -> Vec<DriveInfo> {
    let ps = "Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Free -ne $null } | ForEach-Object { \"$($_.Name)|$([math]::Floor($_.Free / 1GB))\" }";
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
                    suggested_path: format!("{letter}:\\OraRaksha\\resources"),
                    free_gb,
                    enough_space: free_gb >= REQUIRED_RESOURCES_GB,
                });
            }
        }
    }
    drives
}

#[cfg(not(target_os = "windows"))]
fn list_drives_and_free_gb() -> Vec<DriveInfo> {
    let home = dirs::home_dir().unwrap_or_else(|| PathBuf::from("/tmp"));
    let free_gb = free_gb_for_path(&home);
    vec![DriveInfo {
        name: home.to_string_lossy().to_string(),
        suggested_path: home.join("OraRaksha/resources").to_string_lossy().to_string(),
        free_gb,
        enough_space: free_gb >= REQUIRED_RESOURCES_GB,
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
            "C".to_string()
        };
        let ps = format!("$d = Get-PSDrive -Name '{letter}' -ErrorAction SilentlyContinue; if ($d) {{ [math]::Floor($d.Free / 1GB) }}");
        let out = new_cmd("powershell.exe")
            .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &ps])
            .output()
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            .unwrap_or_default();
        out.parse::<u64>().unwrap_or(0)
    }
    #[cfg(not(target_os = "windows"))]
    {
        let probe = if path.exists() {
            path.to_path_buf()
        } else {
            path.parent().unwrap_or(Path::new("/")).to_path_buf()
        };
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

#[tauri::command]
fn check_storage_preflight() -> Result<StorageCheck, String> {
    let root = oraraksha_home()?;
    let res_dir = resolve_resources_dir(&root);
    let already_present = res_dir.join("hg38/GRCh38.p14.genome.fa").exists();
    let free_gb = free_gb_for_path(&res_dir);
    let drives = list_drives_and_free_gb();
    let needs_selection = !already_present && free_gb < REQUIRED_RESOURCES_GB;
    Ok(StorageCheck {
        current_path: res_dir.to_string_lossy().to_string(),
        free_gb,
        required_gb: REQUIRED_RESOURCES_GB,
        already_present,
        needs_selection,
        drives,
    })
}

#[tauri::command]
fn set_resources_dir(path: String) -> Result<StorageCheck, String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("Resources folder path cannot be empty.".into());
    }
    let target = PathBuf::from(trimmed);
    fs::create_dir_all(&target).map_err(|e| format!("Cannot access or create '{}': {e}", target.display()))?;
    let root = oraraksha_home()?;
    let mut cfg = load_config(&root);
    cfg.resources_dir = Some(target.to_string_lossy().to_string());
    save_config(&root, &cfg)?;
    check_storage_preflight()
}

fn run_streaming(app: &AppHandle, mut cmd: Command) -> Result<(), String> {
    cmd.stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut child = cmd.spawn().map_err(|e| format!("Failed to launch process: {e}"))?;
    let t_out = child.stdout.take().map(|stdout| {
        let app_c = app.clone();
        thread::spawn(move || {
            let mut tail: Vec<String> = Vec::new();
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                emit_log(&app_c, &line);
                tail.push(line);
                if tail.len() > 8 {
                    tail.remove(0);
                }
            }
            tail
        })
    });
    let t_err = child.stderr.take().map(|stderr| {
        let app_c = app.clone();
        thread::spawn(move || {
            let mut tail: Vec<String> = Vec::new();
            for line in BufReader::new(stderr).lines().map_while(Result::ok) {
                emit_log(&app_c, &line);
                tail.push(line);
                if tail.len() > 10 {
                    tail.remove(0);
                }
            }
            tail
        })
    });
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
    // wsl.exe -l -q outputs UTF-16LE on Windows; strip NUL bytes cleanly
    let clean: String = out
        .into_iter()
        .filter(|&b| b != 0)
        .map(|b| b as char)
        .collect();
    clean.lines().any(|ln| ln.trim().eq_ignore_ascii_case(name))
}

#[cfg(target_os = "windows")]
fn bootstrap_windows_wsl(app: &AppHandle) -> Result<String, String> {
    let root = oraraksha_home()?;
    let wsl_dir = root.join("wsl");
    let distro_dir = wsl_dir.join("distro");
    let rootfs_tar = wsl_dir.join("oraraksha-wsl-rootfs.tar.gz");
    let res_dir = resolve_resources_dir(&root);
    fs::create_dir_all(&res_dir).map_err(|e| format!("Cannot create resources folder '{}': {e}", res_dir.display()))?;
    let wsl_root = win_to_wsl_path(&root);
    let wsl_res = win_to_wsl_path(&res_dir);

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

    // Step 2: Import OraRaksha Linux rootfs + one-time Pixi toolchain install
    if !wsl_has_distro(WSL_DISTRO) {
        emit_step(app, 2, "active", "Downloading OraRaksha Linux runtime (~160 MB)...");
        let mut dl = new_cmd("curl.exe");
        dl.args([
            "-fL",
            "-C",
            "-",
            "-o",
            rootfs_tar.to_str().unwrap_or("oraraksha-wsl-rootfs.tar.gz"),
            WSL_ROOTFS_URL,
        ]);
        if let Err(e) = run_streaming(app, dl) {
            emit_step(app, 2, "error", &e);
            return Err(e);
        }

        emit_step(app, 2, "active", "Importing OraRaksha WSL2 environment...");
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
        let _ = fs::remove_file(&rootfs_tar);
    }

    // Ensure Pixi bioinformatics environment is installed inside WSL2
    let pixi_ready = new_cmd("wsl.exe")
        .args(["-d", WSL_DISTRO, "--", "test", "-x", "/app/workflow/.pixi/envs/default/bin/python"])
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
            "cd /app/workflow && pixi install -e default",
        ]);
        if let Err(e) = run_streaming(app, pixi) {
            emit_step(app, 2, "error", &e);
            return Err(e);
        }
    }
    emit_step(app, 2, "done", "OraRaksha WSL2 Linux environment ready");

    // Step 3: Sync public Hugging Face bucket using pre-installed `hf` inside WSL2
    let ref_fa = res_dir.join("hg38/GRCh38.p14.genome.fa");
    if !ref_fa.exists() {
        emit_step(
            app,
            3,
            "active",
            format!("Syncing hg38 + ANNOVAR to {} (one-time)...", res_dir.display()),
        );
        // Keep HF download & xet cache on the chosen target drive so C: never fills up
        let sync_shell = format!(
            "mkdir -p '{wsl_res}/.hf_cache' && HF_HOME='{wsl_res}/.hf_cache' HF_XET_CACHE='{wsl_res}/.hf_cache/xet' hf buckets sync '{HF_BUCKET}' '{wsl_res}' && rm -rf '{wsl_res}/.hf_cache'"
        );
        let mut sync = new_cmd("wsl.exe");
        sync.args(["-d", WSL_DISTRO, "--", "bash", "-lc", &sync_shell]);
        if let Err(e) = run_streaming(app, sync) {
            emit_step(app, 3, "error", &e);
            return Err(e);
        }
        emit_step(app, 3, "done", format!("Reference genomes synced to {}", res_dir.display()));
    } else {
        emit_step(app, 3, "done", format!("Using existing references at {}", res_dir.display()));
    }

    // Step 4: Start Redis, FastAPI, Celery Worker & Nuxt Web inside WSL2
    // Update /app/resources symlink directly too so already-imported v0.2.0 WSL2 distros pick up the custom path
    let (web_port, api_port) = ("8088", "8089");
    emit_step(app, 4, "active", "Starting OraRaksha services inside WSL2...");
    let start_cmd = format!(
        "mkdir -p '{wsl_res}' && ln -sfn '{wsl_res}' /app/resources && /usr/local/bin/oraraksha-start.sh '{wsl_root}' '{wsl_res}' '{web_port}' '{api_port}'"
    );
    let mut start = new_cmd("wsl.exe");
    start.args(["-d", WSL_DISTRO, "--", "bash", "-lc", &start_cmd]);
    if let Err(e) = run_streaming(app, start) {
        emit_step(app, 4, "error", &e);
        return Err(e);
    }
    emit_step(app, 4, "done", "OraRaksha services running");

    // Step 5: Wait for localhost:8088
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
    let timeout_msg = format!("Timed out waiting for {target_url}. Check {}\\data\\.tmp\\web.log", root.display());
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
fn bootstrap_unix_containers(app: &AppHandle) -> Result<String, String> {
    let root = oraraksha_home()?;
    let bin_dir = root.join("bin");
    let data_dir = root.join("data");
    let res_dir = resolve_resources_dir(&root);
    fs::create_dir_all(&res_dir).map_err(|e| format!("Cannot create resources folder '{}': {e}", res_dir.display()))?;
    let host_home = dirs::home_dir().ok_or("Missing home dir")?;
    let path_env = augmented_path(&bin_dir);

    emit_step(app, 1, "active", "Checking for Podman or Docker...");
    let runtime = if cmd_ok("podman", &["--version"], &path_env) {
        "podman"
    } else if cmd_ok("docker", &["--version"], &path_env) {
        "docker"
    } else {
        let msg = "Podman or Docker not found. Install Podman (https://podman.io) or Docker and click Retry.".to_string();
        emit_step(app, 1, "error", &msg);
        return Err(msg);
    };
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

    let ref_fa = res_dir.join("hg38/GRCh38.p14.genome.fa");
    if !ref_fa.exists() {
        emit_step(app, 3, "active", format!("Downloading hg38 + ANNOVAR to {}...", res_dir.display()));
        let mut sync_cmd = if cmd_ok("hf", &["--version"], &path_env) {
            let mut c = new_cmd("hf");
            c.args(["buckets", "sync", HF_BUCKET]);
            c
        } else {
            let mut c = new_cmd("uvx");
            c.args(["--from", "huggingface_hub[cli]", "hf", "buckets", "sync", HF_BUCKET]);
            c
        };
        sync_cmd.arg(&res_dir).env("PATH", &path_env);
        if let Err(e) = run_streaming(app, sync_cmd) {
            emit_step(app, 3, "error", &e);
            return Err(e);
        }
        emit_step(app, 3, "done", "Reference genomes & ANNOVAR synced");
    } else {
        emit_step(app, 3, "done", "Reference genomes already installed locally");
    }

    emit_step(app, 4, "active", "Pulling & starting OraRaksha services...");
    let compose_path = app
        .path()
        .resource_dir()
        .map_err(|e| e.to_string())?
        .join("compose.yml");

    let (web_port, api_port) = if TcpStream::connect("127.0.0.1:8088").is_ok()
        || TcpStream::connect("127.0.0.1:8089").is_ok()
    {
        ("18088", "18089")
    } else {
        ("8088", "8089")
    };

    let mut up = new_cmd(runtime);
    up.args(["compose", "-f", compose_path.to_str().unwrap_or("compose.yml"), "up", "-d"])
        .env("PATH", &path_env)
        .env("STANDALONE_PORT", web_port)
        .env("STANDALONE_API_PORT", api_port)
        .env("HOST_HOME", &host_home)
        .env("HOST_HOME_TARGET", host_home.to_string_lossy().to_string())
        .env("ORARAKSHA_DATA_DIR", &data_dir)
        .env("ORARAKSHA_RESOURCES_DIR", &res_dir);

    if let Err(e) = run_streaming(app, up) {
        emit_step(app, 4, "error", &e);
        return Err(e);
    }
    emit_step(app, 4, "done", "OraRaksha containers started");

    let addr = format!("127.0.0.1:{web_port}");
    let target_url = format!("http://{addr}/");
    emit_step(app, 5, "active", format!("Connecting to {target_url}..."));
    for _ in 0..120 {
        if TcpStream::connect(&addr).is_ok() {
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

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            check_storage_preflight,
            set_resources_dir,
            bootstrap_oraraksha
        ])
        .run(tauri::generate_context!())
        .expect("error while running OraRaksha desktop");
}
