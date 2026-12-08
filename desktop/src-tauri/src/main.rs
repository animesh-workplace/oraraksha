#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::Serialize;
use std::env;
use std::fs;
use std::io::{BufRead, BufReader};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager};

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const HF_BUCKET: &str = "hf://buckets/anime-sssh/oraraksha";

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
    // Visible, user-writable folder (C:\Users\<you>\OraRaksha on Windows, ~/OraRaksha on macOS/Linux)
    // Kept outside Program Files so app upgrades never wipe the 47 GB reference data or projects.
    let root = home.join("OraRaksha");
    for sub in ["bin", "data/db", "data/projects", "data/.tmp", "resources"] {
        fs::create_dir_all(root.join(sub)).map_err(|e| e.to_string())?;
    }
    Ok(root)
}

fn augmented_path(bin_dir: &Path) -> String {
    let sep = if cfg!(windows) { ";" } else { ":" };
    let mut parts: Vec<String> = vec![bin_dir.to_string_lossy().to_string()];
    if let Some(home) = dirs::home_dir() {
        parts.push(home.join(".local/bin").to_string_lossy().to_string());
        parts.push(home.join(".pixi/bin").to_string_lossy().to_string());
    }
    #[cfg(target_os = "windows")]
    {
        parts.push(r"C:\Program Files\RedHat\Podman".into());
        parts.push(r"C:\Program Files\Docker\Docker\resources\bin".into());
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
    parts.join(sep)
}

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

fn detect_runtime(path_env: &str) -> Option<&'static str> {
    if cmd_ok("podman", &["--version"], path_env) {
        return Some("podman");
    }
    if cmd_ok("docker", &["--version"], path_env) {
        return Some("docker");
    }
    None
}

#[cfg(target_os = "windows")]
fn install_podman(app: &AppHandle, path_env: &str) -> Result<(), String> {
    emit_step(app, 1, "active", "Installing Red Hat Podman (approve UAC prompt if shown)...");
    if cmd_ok("winget", &["--version"], path_env) {
        let mut c = new_cmd("winget");
        c.args([
            "install",
            "-e",
            "--id",
            "RedHat.Podman",
            "--accept-source-agreements",
            "--accept-package-agreements",
            "--silent",
        ])
        .env("PATH", path_env);
        if run_streaming(app, c).is_ok() && detect_runtime(path_env).is_some() {
            return Ok(());
        }
        emit_step(app, 1, "active", "Downloading official Podman installer from GitHub...");
    }

    let ps_script = r#"
$ErrorActionPreference = 'Stop'
$rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/containers/podman/releases/latest' -Headers @{ 'User-Agent' = 'OraRaksha' }
$asset = $rel.assets | Where-Object { $_.name -match 'podman-.*-setup\.exe$' } | Select-Object -First 1
if (-not $asset) { throw 'Could not locate Podman Windows setup.exe in latest release' }
$out = Join-Path $env:TEMP $asset.name
Write-Host "Downloading $($asset.name)..."
Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $out -UseBasicParsing
Write-Host "Running Podman installer (approve Windows UAC prompt)..."
$proc = Start-Process -FilePath $out -ArgumentList '/install', '/passive', '/norestart' -Wait -PassThru
if ($proc.ExitCode -ne 0 -and $proc.ExitCode -ne 3010) { throw "Podman installer exited with code $($proc.ExitCode)" }
"#;
    let mut ps = new_cmd("powershell");
    ps.args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script])
        .env("PATH", path_env);
    run_streaming(app, ps)
}

#[cfg(target_os = "macos")]
fn install_podman(app: &AppHandle, path_env: &str) -> Result<(), String> {
    emit_step(app, 1, "active", "Installing Podman for macOS...");
    if cmd_ok("brew", &["--version"], path_env) {
        let mut c = new_cmd("brew");
        c.args(["install", "podman"]).env("PATH", path_env);
        return run_streaming(app, c);
    }
    let sh_script = r#"
set -e
ARCH=$(uname -m)
ASSET_PAT="podman-installer-macos-amd64.pkg"
[ "$ARCH" = "arm64" ] && ASSET_PAT="podman-installer-macos-arm64.pkg"
URL=$(curl -fsSL https://api.github.com/repos/containers/podman/releases/latest | grep -o "https://[^\"]*${ASSET_PAT}" | head -n 1)
TMP_PKG="/tmp/${ASSET_PAT}"
echo "Downloading ${ASSET_PAT}..."
curl -fL "$URL" -o "$TMP_PKG"
echo "Launching macOS installer (enter admin password when prompted)..."
osascript -e "do shell script \"installer -pkg '${TMP_PKG}' -target /\" with administrator privileges"
rm -f "$TMP_PKG"
"#;
    let mut sh = new_cmd("sh");
    sh.args(["-c", sh_script]).env("PATH", path_env);
    run_streaming(app, sh)
}

#[cfg(target_os = "linux")]
fn install_podman(app: &AppHandle, path_env: &str) -> Result<(), String> {
    emit_step(app, 1, "active", "Installing Podman via system package manager...");
    if cmd_ok("apt-get", &["--version"], path_env) && cmd_ok("pkexec", &["--version"], path_env) {
        let mut c = new_cmd("pkexec");
        c.args(["sh", "-c", "apt-get update && apt-get install -y podman podman-compose"])
            .env("PATH", path_env);
        return run_streaming(app, c);
    }
    Err("Podman or Docker not found. Install via your package manager (e.g. sudo apt install podman podman-compose) and click Retry.".into())
}

fn ensure_compose_provider(app: &AppHandle, bin_dir: &Path, path_env: &str) -> Result<Option<PathBuf>, String> {
    if cmd_ok("docker-compose", &["version"], path_env) || cmd_ok("podman-compose", &["--version"], path_env) {
        return Ok(None);
    }
    #[cfg(target_os = "windows")]
    {
        let target = bin_dir.join("docker-compose.exe");
        if !target.exists() {
            emit_step(app, 2, "active", "Downloading standalone Docker Compose helper...");
            let script = format!(
                "Invoke-WebRequest -Uri 'https://github.com/docker/compose/releases/latest/download/docker-compose-windows-x86_64.exe' -OutFile '{}' -UseBasicParsing",
                target.to_string_lossy()
            );
            let mut ps = new_cmd("powershell");
            ps.args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &script]);
            run_streaming(app, ps)?;
        }
        return Ok(Some(target));
    }
    #[cfg(target_os = "macos")]
    {
        let target = bin_dir.join("docker-compose");
        if !target.exists() {
            emit_step(app, 2, "active", "Downloading standalone Docker Compose helper...");
            let arch = if cfg!(target_arch = "aarch64") { "aarch64" } else { "x86_64" };
            let url = format!("https://github.com/docker/compose/releases/latest/download/docker-compose-darwin-{arch}");
            let mut sh = new_cmd("sh");
            sh.args(["-c", &format!("curl -fL '{url}' -o '{}' && chmod +x '{}'", target.display(), target.display())]);
            run_streaming(app, sh)?;
        }
        return Ok(Some(target));
    }
    #[cfg(target_os = "linux")]
    {
        let _ = (app, bin_dir);
        Ok(None)
    }
}

#[cfg(target_os = "windows")]
fn run_windows_hidden_console(app: &AppHandle, exe: &str, args: &[&str], tmp_dir: &Path, path_env: &str) -> Result<(), String> {
    // Podman's win-sshproxy.exe & WSL PTY fail under CREATE_NO_WINDOW ("131072x1 screen size is bogus").
    // PowerShell Start-Process -WindowStyle Hidden allocates a real hidden console (SW_HIDE) with zero visible window.
    let out_file = tmp_dir.join("podman_step_out.log");
    let err_file = tmp_dir.join("podman_step_err.log");
    let _ = fs::remove_file(&out_file);
    let _ = fs::remove_file(&err_file);

    let arg_list = args
        .iter()
        .map(|a| format!("'{}'", a.replace('\'', "''")))
        .collect::<Vec<_>>()
        .join(", ");
    let ps_script = format!(
        "$p = Start-Process -FilePath '{}' -ArgumentList @({}) -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput '{}' -RedirectStandardError '{}'; exit $p.ExitCode",
        exe.replace('\'', "''"),
        arg_list,
        out_file.to_string_lossy().replace('\'', "''"),
        err_file.to_string_lossy().replace('\'', "''"),
    );
    let mut ps = new_cmd("powershell");
    ps.args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &ps_script])
        .env("PATH", path_env);
    let status = ps.status().map_err(|e| format!("Failed to launch PowerShell helper: {e}"))?;

    let stdout_txt = fs::read_to_string(&out_file).unwrap_or_default();
    let stderr_txt = fs::read_to_string(&err_file).unwrap_or_default();
    for line in stdout_txt.lines() {
        emit_log(app, line);
    }
    for line in stderr_txt.lines() {
        emit_log(app, line);
    }

    if !status.success() {
        let details = if !stderr_txt.trim().is_empty() {
            stderr_txt.trim().to_string()
        } else if !stdout_txt.trim().is_empty() {
            stdout_txt.trim().to_string()
        } else {
            "No output captured".to_string()
        };
        return Err(format!("Command failed ({status}):\n{details}"));
    }
    Ok(())
}

fn ensure_podman_machine(app: &AppHandle, tmp_dir: &Path, path_env: &str) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    {
        if cmd_ok("podman", &["info"], path_env) {
            emit_step(app, 2, "active", "Podman Linux VM is already running.");
            return Ok(());
        }
        emit_step(app, 2, "active", "Checking Podman Linux VM...");
        let list_out = new_cmd("podman")
            .args(["machine", "list", "--quiet"])
            .env("PATH", path_env)
            .output()
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            .unwrap_or_default();
        if list_out.is_empty() {
            emit_step(app, 2, "active", "Creating Podman Linux VM (first run, 1–2 min)...");
            run_windows_hidden_console(app, "podman.exe", &["machine", "init"], tmp_dir, path_env)?;
        }
        emit_step(app, 2, "active", "Starting Podman Linux VM...");
        if let Err(first_err) = run_windows_hidden_console(app, "podman.exe", &["machine", "start"], tmp_dir, path_env) {
            if !first_err.to_lowercase().contains("already running") {
                emit_log(app, "Podman VM start reported an issue; resetting VM state and retrying once...");
                let _ = run_windows_hidden_console(app, "podman.exe", &["machine", "stop"], tmp_dir, path_env);
                run_windows_hidden_console(app, "podman.exe", &["machine", "start"], tmp_dir, path_env)?;
            }
        }
        if !cmd_ok("podman", &["info"], path_env) {
            return Err("Podman VM started, but 'podman info' is still unreachable. Try restarting Windows if WSL2 was just enabled.".into());
        }
    }
    #[cfg(target_os = "macos")]
    {
        let _ = tmp_dir;
        if cmd_ok("podman", &["info"], path_env) {
            return Ok(());
        }
        emit_step(app, 2, "active", "Checking Podman Linux VM...");
        let list_out = new_cmd("podman")
            .args(["machine", "list", "--quiet"])
            .env("PATH", path_env)
            .output()
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            .unwrap_or_default();
        if list_out.is_empty() {
            emit_step(app, 2, "active", "Creating Podman Linux VM (first run, 1–2 min)...");
            let mut init = new_cmd("podman");
            init.args(["machine", "init"]).env("PATH", path_env);
            run_streaming(app, init)?;
        }
        emit_step(app, 2, "active", "Starting Podman Linux VM...");
        let mut start = new_cmd("podman");
        start.args(["machine", "start"]).env("PATH", path_env);
        if let Err(e) = run_streaming(app, start) {
            if !e.to_lowercase().contains("already running") {
                return Err(e);
            }
        }
    }
    #[cfg(target_os = "linux")]
    {
        let _ = tmp_dir;
        emit_step(app, 2, "active", "Starting rootless Podman socket...");
        let _ = new_cmd("systemctl")
            .args(["--user", "start", "podman.socket"])
            .env("PATH", path_env)
            .status();
    }
    Ok(())
}

fn ensure_uvx(app: &AppHandle, path_env: &str) -> Result<(), String> {
    if cmd_ok("hf", &["--version"], path_env) || cmd_ok("uvx", &["--version"], path_env) {
        return Ok(());
    }
    emit_step(app, 3, "active", "Installing lightweight uv helper for Hugging Face sync...");
    #[cfg(target_os = "windows")]
    {
        let mut ps = new_cmd("powershell");
        ps.args([
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            "irm https://astral.sh/uv/install.ps1 | iex",
        ])
        .env("PATH", path_env);
        return run_streaming(app, ps);
    }
    #[cfg(not(target_os = "windows"))]
    {
        let mut sh = new_cmd("sh");
        sh.args(["-c", "curl -LsSf https://astral.sh/uv/install.sh | sh"])
            .env("PATH", path_env);
        run_streaming(app, sh)
    }
}

#[tauri::command]
async fn bootstrap_oraraksha(app: AppHandle) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = oraraksha_home()?;
        let bin_dir = root.join("bin");
        let data_dir = root.join("data");
        let res_dir = root.join("resources");
        let host_home = dirs::home_dir().ok_or("Missing home dir")?;
        let path_env = augmented_path(&bin_dir);

        // Step 1: Container Runtime
        emit_step(&app, 1, "active", "Checking for Podman or Docker...");
        let runtime = match detect_runtime(&path_env) {
            Some(r) => r,
            None => {
                if let Err(e) = install_podman(&app, &path_env) {
                    emit_step(&app, 1, "error", &e);
                    return Err(e);
                }
                match detect_runtime(&path_env) {
                    Some(r) => r,
                    None => {
                        let msg = "Podman was installed. Please restart Windows (to finish enabling WSL2), then reopen OraRaksha.".to_string();
                        emit_step(&app, 1, "error", &msg);
                        return Err(msg);
                    }
                }
            }
        };
        emit_step(&app, 1, "done", format!("Container runtime ready ({runtime})"));

        // Step 2: Linux VM & Compose helper
        let tmp_dir = data_dir.join(".tmp");
        let compose_provider = if runtime == "podman" {
            if let Err(e) = ensure_podman_machine(&app, &tmp_dir, &path_env) {
                emit_step(&app, 2, "error", &e);
                return Err(e);
            }
            match ensure_compose_provider(&app, &bin_dir, &path_env) {
                Ok(p) => p,
                Err(e) => {
                    emit_step(&app, 2, "error", &e);
                    return Err(e);
                }
            }
        } else {
            None
        };
        emit_step(&app, 2, "done", "Linux container engine & Compose ready");

        // Step 3: Genomic Reference Data (Hugging Face Bucket)
        let ref_fa = res_dir.join("hg38/GRCh38.p14.genome.fa");
        if !ref_fa.exists() {
            if let Err(e) = ensure_uvx(&app, &path_env) {
                emit_step(&app, 3, "error", &e);
                return Err(e);
            }
            emit_step(
                &app,
                3,
                "active",
                format!("Downloading hg38 + ANNOVAR to {} (one-time)...", res_dir.display()),
            );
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
            if let Err(e) = run_streaming(&app, sync_cmd) {
                emit_step(&app, 3, "error", &e);
                return Err(e);
            }
            emit_step(&app, 3, "done", "Reference genomes & ANNOVAR synced");
        } else {
            emit_step(&app, 3, "done", "Reference genomes already installed locally");
        }

        // Step 4: Pull & Start Containers
        emit_step(&app, 4, "active", "Pulling & starting OraRaksha services (API, Worker, Web)...");
        let compose_path = app
            .path()
            .resource_dir()
            .map_err(|e| e.to_string())?
            .join("compose.yml");

        let host_home_target = if cfg!(windows) {
            "/host_home".to_string()
        } else {
            host_home.to_string_lossy().to_string()
        };

        let mut up = if runtime == "podman"
            && !cmd_ok("podman", &["compose", "version"], &path_env)
            && cmd_ok("podman-compose", &["--version"], &path_env)
        {
            new_cmd("podman-compose")
        } else {
            let mut c = new_cmd(runtime);
            c.arg("compose");
            c
        };
        if let Some(prov) = compose_provider {
            up.env("PODMAN_COMPOSE_PROVIDER", prov);
        }

        let (web_port, api_port) = if TcpStream::connect("127.0.0.1:8088").is_ok()
            || TcpStream::connect("127.0.0.1:8089").is_ok()
        {
            emit_log(&app, "Ports 8088/8089 are already in use; using desktop ports 18088/18089.");
            ("18088", "18089")
        } else {
            ("8088", "8089")
        };

        up.args(["-f", compose_path.to_str().unwrap_or("compose.yml"), "up", "-d"])
            .env("PATH", &path_env)
            .env("STANDALONE_PORT", web_port)
            .env("STANDALONE_API_PORT", api_port)
            .env("HOST_HOME", &host_home)
            .env("HOST_HOME_TARGET", &host_home_target)
            .env("ORARAKSHA_DATA_DIR", &data_dir)
            .env("ORARAKSHA_RESOURCES_DIR", &res_dir);

        if let Err(e) = run_streaming(&app, up) {
            emit_step(&app, 4, "error", &e);
            return Err(e);
        }
        emit_step(&app, 4, "done", "OraRaksha containers started");

        // Step 5: Wait for Web UI
        let addr = format!("127.0.0.1:{web_port}");
        let target_url = format!("http://{addr}/");
        emit_step(&app, 5, "active", format!("Connecting to {target_url}..."));
        for _ in 0..120 {
            if TcpStream::connect(&addr).is_ok() {
                emit_step(&app, 5, "done", "Opening OraRaksha workspace...");
                return Ok(target_url);
            }
            thread::sleep(Duration::from_secs(1));
        }
        let timeout_msg = format!("Timed out waiting for {target_url} to respond.");
        emit_step(&app, 5, "error", &timeout_msg);
        Err(timeout_msg)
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
