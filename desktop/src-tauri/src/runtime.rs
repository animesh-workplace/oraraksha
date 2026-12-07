use serde::Serialize;
use std::process::{Child, Command, Stdio};

#[derive(Serialize)]
pub struct RuntimeCapabilities {
    pub os: &'static str,
    pub pixi_installed: bool,
    pub wsl2_installed: bool,
    pub docker_installed: bool,
    pub local_compute_ready: bool,
}

fn cmd_ok(bin: &str, args: &[&str]) -> bool {
    Command::new(bin)
        .args(args)
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

pub fn probe_capabilities() -> RuntimeCapabilities {
    let os = std::env::consts::OS;
    let pixi_installed = cmd_ok("pixi", &["--version"]);
    let wsl2_installed = if cfg!(target_os = "windows") {
        cmd_ok("wsl", &["--status"])
    } else {
        false
    };
    let docker_installed = cmd_ok("docker", &["info"]);
    let local_compute_ready = if cfg!(target_os = "linux") {
        pixi_installed || cmd_ok("snakemake", &["--version"])
    } else if cfg!(target_os = "windows") {
        wsl2_installed || docker_installed
    } else {
        pixi_installed
    };

    RuntimeCapabilities {
        os,
        pixi_installed,
        wsl2_installed,
        docker_installed,
        local_compute_ready,
    }
}

pub fn spawn_local_api(port: u16) -> Option<Child> {
    let port_str = port.to_string();
    let py = if cfg!(target_os = "windows") { "python" } else { "python3" };

    // Prefer bundled sidecar binary if available, else fall back to python/pixi uvicorn.
    if let Ok(exe_dir) = std::env::current_exe().map(|p| p.parent().map(|d| d.to_path_buf())) {
        if let Some(dir) = exe_dir {
            let sidecar = if cfg!(target_os = "windows") {
                dir.join("oraraksha-api.exe")
            } else {
                dir.join("oraraksha-api")
            };
            if sidecar.exists() {
                return Command::new(sidecar)
                    .env("API_PREFIX", "/api")
                    .env("COOKIE_SECURE", "false")
                    .env("RUNNER_MODE", "local")
                    .env("ORARAKSHA_PORT", &port_str)
                    .spawn()
                    .ok();
            }
        }
    }

    Command::new(py)
        .args([
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            &port_str,
        ])
        .env("API_PREFIX", "/api")
        .env("COOKIE_SECURE", "false")
        .env("RUNNER_MODE", "local")
        .spawn()
        .ok()
}
