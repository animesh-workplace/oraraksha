#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;
use std::io::{BufRead, BufReader};
use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager};

const HF_BUCKET: &str = "hf://buckets/anime-sssh/oraraksha";

fn emit_log(app: &AppHandle, msg: impl Into<String>) {
    let _ = app.emit("bootstrap-log", msg.into());
}

fn oraraksha_home() -> Result<PathBuf, String> {
    let home = dirs::home_dir().ok_or("Could not resolve user home directory")?;
    let root = home.join(".oraraksha");
    for sub in ["data/db", "data/projects", "data/.tmp", "resources"] {
        fs::create_dir_all(root.join(sub)).map_err(|e| e.to_string())?;
    }
    Ok(root)
}

fn detect_compose_runtime() -> Option<(&'static str, Vec<&'static str>)> {
    if Command::new("podman").arg("--version").output().map(|o| o.status.success()).unwrap_or(false) {
        if Command::new("podman").args(["compose", "version"]).output().map(|o| o.status.success()).unwrap_or(false) {
            return Some(("podman", vec!["compose"]));
        }
        if Command::new("podman-compose").arg("--version").output().map(|o| o.status.success()).unwrap_or(false) {
            return Some(("podman-compose", vec![]));
        }
    }
    if Command::new("docker").args(["compose", "version"]).output().map(|o| o.status.success()).unwrap_or(false) {
        return Some(("docker", vec!["compose"]));
    }
    None
}

fn run_streaming(app: &AppHandle, mut cmd: Command) -> Result<(), String> {
    cmd.stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut child = cmd.spawn().map_err(|e| format!("Failed to launch process: {e}"))?;
    if let Some(stdout) = child.stdout.take() {
        let app_c = app.clone();
        thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                emit_log(&app_c, line);
            }
        });
    }
    if let Some(stderr) = child.stderr.take() {
        let app_c = app.clone();
        thread::spawn(move || {
            for line in BufReader::new(stderr).lines().map_while(Result::ok) {
                emit_log(&app_c, line);
            }
        });
    }
    let status = child.wait().map_err(|e| e.to_string())?;
    if !status.success() {
        return Err(format!("Command exited with status {status}"));
    }
    Ok(())
}

#[tauri::command]
async fn bootstrap_oraraksha(app: AppHandle) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = oraraksha_home()?;
        let data_dir = root.join("data");
        let res_dir = root.join("resources");
        let host_home = dirs::home_dir().ok_or("Missing home dir")?;

        emit_log(&app, "Checking container runtime (Podman / Docker)...");
        let (bin, prefix) = detect_compose_runtime().ok_or(
            "Podman or Docker Compose was not found. Please install Podman (https://podman.io) or Docker Desktop and click Retry.",
        )?;
        emit_log(&app, format!("Using container runtime: {bin}"));

        #[cfg(any(target_os = "macos", target_os = "windows"))]
        if bin == "podman" {
            emit_log(&app, "Ensuring Podman VM is running...");
            let _ = Command::new("podman").args(["machine", "start"]).status();
        }

        // Sync public Hugging Face bucket if reference genome is missing
        let ref_fa = res_dir.join("hg38/GRCh38.p14.genome.fa");
        if !ref_fa.exists() {
            emit_log(&app, format!("Syncing reference resources from {HF_BUCKET} (one-time ~47 GB download)..."));
            let mut sync_cmd = if Command::new("hf").arg("--version").output().map(|o| o.status.success()).unwrap_or(false) {
                let mut c = Command::new("hf");
                c.args(["buckets", "sync", HF_BUCKET]);
                c
            } else if Command::new("uvx").arg("--version").output().map(|o| o.status.success()).unwrap_or(false) {
                let mut c = Command::new("uvx");
                c.args(["--from", "huggingface_hub[cli]", "hf", "buckets", "sync", HF_BUCKET]);
                c
            } else {
                return Err("Hugging Face CLI ('hf' or 'uvx') not found. Install via: pip install huggingface_hub".into());
            };
            sync_cmd.arg(&res_dir);
            run_streaming(&app, sync_cmd)?;
        } else {
            emit_log(&app, "Reference resources already present in ~/.oraraksha/resources.");
        }

        let compose_path = app
            .path()
            .resource_dir()
            .map_err(|e| e.to_string())?
            .join("compose.yml");

        emit_log(&app, "Starting OraRaksha containers...");
        let mut up = Command::new(bin);
        for a in &prefix {
            up.arg(a);
        }
        up.args(["-f", compose_path.to_str().unwrap_or("compose.yml"), "up", "-d"])
            .env("HOST_HOME", &host_home)
            .env("ORARAKSHA_DATA_DIR", &data_dir)
            .env("ORARAKSHA_RESOURCES_DIR", &res_dir);
        run_streaming(&app, up)?;

        emit_log(&app, "Waiting for web interface on http://127.0.0.1:8088 ...");
        for _ in 0..90 {
            if TcpStream::connect("127.0.0.1:8088").is_ok() {
                emit_log(&app, "OraRaksha is ready.");
                return Ok("http://127.0.0.1:8088/".to_string());
            }
            thread::sleep(Duration::from_secs(1));
        }
        Err("Timed out waiting for http://127.0.0.1:8088 to respond.".into())
    })
    .await
    .map_err(|e| e.to_string())?
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![bootstrap_oraraksha])
        .run(tauri::generate_context!())
        .expect("error while running OraRaksha desktop");
}
