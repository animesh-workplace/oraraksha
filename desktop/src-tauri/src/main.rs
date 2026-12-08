#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::env;
use std::fs;
use std::io::{BufRead, BufReader};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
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
    Command::new(bin)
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
    emit_log(app, "Podman/Docker not found. Installing Red Hat Podman automatically...");
    if cmd_ok("winget", &["--version"], path_env) {
        emit_log(app, "Running winget install RedHat.Podman (approve UAC prompt if shown)...");
        let mut c = Command::new("winget");
        c.args([
            "install", "-e", "--id", "RedHat.Podman",
            "--accept-source-agreements", "--accept-package-agreements", "--silent",
        ])
        .env("PATH", path_env);
        if run_streaming(app, c).is_ok() && detect_runtime(path_env).is_some() {
            return Ok(());
        }
        emit_log(app, "winget did not complete; falling back to direct Podman GitHub release installer...");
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
    let mut ps = Command::new("powershell");
    ps.args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script])
        .env("PATH", path_env);
    run_streaming(app, ps)
}

#[cfg(target_os = "macos")]
fn install_podman(app: &AppHandle, path_env: &str) -> Result<(), String> {
    emit_log(app, "Podman/Docker not found. Installing Podman...");
    if cmd_ok("brew", &["--version"], path_env) {
        let mut c = Command::new("brew");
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
    let mut sh = Command::new("sh");
    sh.args(["-c", sh_script]).env("PATH", path_env);
    run_streaming(app, sh)
}

#[cfg(target_os = "linux")]
fn install_podman(app: &AppHandle, path_env: &str) -> Result<(), String> {
    emit_log(app, "Podman/Docker not found. Attempting automatic Podman install...");
    if cmd_ok("apt-get", &["--version"], path_env) && cmd_ok("pkexec", &["--version"], path_env) {
        let mut c = Command::new("pkexec");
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
            emit_log(app, "Downloading standalone docker-compose.exe for Podman Compose...");
            let script = format!(
                "Invoke-WebRequest -Uri 'https://github.com/docker/compose/releases/latest/download/docker-compose-windows-x86_64.exe' -OutFile '{}' -UseBasicParsing",
                target.to_string_lossy()
            );
            let mut ps = Command::new("powershell");
            ps.args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &script]);
            run_streaming(app, ps)?;
        }
        return Ok(Some(target));
    }
    #[cfg(target_os = "macos")]
    {
        let target = bin_dir.join("docker-compose");
        if !target.exists() {
            emit_log(app, "Downloading standalone docker-compose for Podman Compose...");
            let arch = if cfg!(target_arch = "aarch64") { "aarch64" } else { "x86_64" };
            let url = format!("https://github.com/docker/compose/releases/latest/download/docker-compose-darwin-{arch}");
            let mut sh = Command::new("sh");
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

fn ensure_podman_machine(app: &AppHandle, path_env: &str) -> Result<(), String> {
    #[cfg(any(target_os = "macos", target_os = "windows"))]
    {
        emit_log(app, "Checking Podman Linux VM...");
        let list_out = Command::new("podman")
            .args(["machine", "list", "--quiet"])
            .env("PATH", path_env)
            .output()
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            .unwrap_or_default();
        if list_out.is_empty() {
            emit_log(app, "Initializing Podman VM (first run, may take 1-2 minutes)...");
            let mut init = Command::new("podman");
            init.args(["machine", "init", "--cpus", "4", "--memory", "8192"])
                .env("PATH", path_env);
            run_streaming(app, init)?;
        }
        emit_log(app, "Starting Podman VM...");
        let mut start = Command::new("podman");
        start.args(["machine", "start"]).env("PATH", path_env);
        let _ = run_streaming(app, start);
    }
    #[cfg(target_os = "linux")]
    {
        emit_log(app, "Ensuring rootless podman.socket is active...");
        let _ = Command::new("systemctl")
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
    emit_log(app, "Installing lightweight uv tool to sync Hugging Face resources...");
    #[cfg(target_os = "windows")]
    {
        let mut ps = Command::new("powershell");
        ps.args([
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
            "irm https://astral.sh/uv/install.ps1 | iex",
        ])
        .env("PATH", path_env);
        return run_streaming(app, ps);
    }
    #[cfg(not(target_os = "windows"))]
    {
        let mut sh = Command::new("sh");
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

        emit_log(&app, "Checking container runtime (Podman / Docker)...");
        let runtime = match detect_runtime(&path_env) {
            Some(r) => r,
            None => {
                install_podman(&app, &path_env)?;
                detect_runtime(&path_env).ok_or(
                    "Podman was installed, but a Windows reboot (for WSL2) or app restart may be required. Restart your PC if prompted, then reopen OraRaksha.",
                )?
            }
        };
        emit_log(&app, format!("Using container runtime: {runtime}"));

        let compose_provider = if runtime == "podman" {
            ensure_podman_machine(&app, &path_env)?;
            ensure_compose_provider(&app, &bin_dir, &path_env)?
        } else {
            None
        };

        // Sync public Hugging Face bucket if reference genome is missing
        let ref_fa = res_dir.join("hg38/GRCh38.p14.genome.fa");
        if !ref_fa.exists() {
            ensure_uvx(&app, &path_env)?;
            emit_log(&app, format!("Syncing reference resources from {HF_BUCKET} (one-time download)..."));
            let mut sync_cmd = if cmd_ok("hf", &["--version"], &path_env) {
                let mut c = Command::new("hf");
                c.args(["buckets", "sync", HF_BUCKET]);
                c
            } else {
                let mut c = Command::new("uvx");
                c.args(["--from", "huggingface_hub[cli]", "hf", "buckets", "sync", HF_BUCKET]);
                c
            };
            sync_cmd.arg(&res_dir).env("PATH", &path_env);
            run_streaming(&app, sync_cmd)?;
        } else {
            emit_log(&app, "Reference resources already present in ~/.oraraksha/resources.");
        }

        let compose_path = app
            .path()
            .resource_dir()
            .map_err(|e| e.to_string())?
            .join("compose.yml");

        emit_log(&app, "Pulling & starting OraRaksha containers...");
        let host_home_target = if cfg!(windows) {
            "/host_home".to_string()
        } else {
            host_home.to_string_lossy().to_string()
        };

        let mut up = if runtime == "podman" && !cmd_ok("podman", &["compose", "version"], &path_env) && cmd_ok("podman-compose", &["--version"], &path_env) {
            Command::new("podman-compose")
        } else {
            let mut c = Command::new(runtime);
            c.arg("compose");
            c
        };
        if let Some(prov) = compose_provider {
            up.env("PODMAN_COMPOSE_PROVIDER", prov);
        }
        let (web_port, api_port) = if TcpStream::connect("127.0.0.1:8088").is_ok() || TcpStream::connect("127.0.0.1:8089").is_ok() {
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
        run_streaming(&app, up)?;

        let addr = format!("127.0.0.1:{web_port}");
        let target_url = format!("http://{addr}/");
        emit_log(&app, format!("Waiting for web interface on {target_url} ..."));
        for _ in 0..120 {
            if TcpStream::connect(&addr).is_ok() {
                emit_log(&app, "OraRaksha is ready.");
                return Ok(target_url);
            }
            thread::sleep(Duration::from_secs(1));
        }
        Err(format!("Timed out waiting for {target_url} to respond."))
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
