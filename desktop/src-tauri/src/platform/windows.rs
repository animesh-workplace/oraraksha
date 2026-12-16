use std::io::Write;
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::Duration;
use tauri::{AppHandle, Manager};

use crate::{
    emit_log, emit_step, ensure_install_subdirs, http_health_ok, licensing, load_config,
    oraraksha_home, port_from_env, run_streaming, save_config, spawn_license_refresh, DriveInfo,
    WslKeepAlive, REQUIRED_RESOURCES_GB, REQUIRED_TOTAL_GB,
};

use super::PlatformOps;

const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const WSL_DISTRO: &str = "OraRaksha";
const BUNDLED_ROOTFS: &str = "oraraksha-wsl-rootfs.tar.gz";
const EMBEDDED_START_SCRIPT: &str = include_str!("../../../../deploy/desktop/oraraksha-start.sh");
const APP_VERSION: &str = match option_env!("ORARAKSHA_TAG") {
    Some(v) if !v.is_empty() => v,
    _ => env!("CARGO_PKG_VERSION"),
};

pub struct WindowsPlatform;

fn win_cmd(bin: &str) -> Command {
    let mut cmd = Command::new(bin);
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd
}

fn win_to_wsl_path(p: &Path) -> String {
    let s = p.to_string_lossy().replace('\\', "/");
    let bytes = s.as_bytes();
    if bytes.len() >= 2 && bytes[1] == b':' {
        let drive = (bytes[0] as char).to_ascii_lowercase();
        return format!("/mnt/{drive}{}", &s[2..]);
    }
    s
}

fn wsl_has_distro(name: &str) -> bool {
    let out = match win_cmd("wsl.exe").args(["-l", "-q"]).output() {
        Ok(o) if o.status.success() => o.stdout,
        _ => return false,
    };
    let clean: String = out.into_iter().filter(|&b| b != 0).map(|b| b as char).collect();
    clean.lines().any(|ln| ln.trim().eq_ignore_ascii_case(name))
}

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

fn wsl_root_script(script: &str, input: &str) -> Result<(), String> {
    let mut child = win_cmd("wsl.exe")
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

fn wsl_root_script_logged(app: &AppHandle, script: &str, input: &str) -> Result<(), String> {
    let mut cmd = win_cmd("wsl.exe");
    cmd.args(["-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", script]);
    if input.is_empty() {
        return run_streaming(app, cmd);
    }
    wsl_root_script(script, input)
}

fn mount_references(app: &AppHandle, lic: &licensing::Ensured) -> Result<(), String> {
    match &lic.credentials {
        Some(c) => wsl_root_script(
            &licensing::cred_install_script(),
            &license_core::mount::credential_process_json(c),
        )?,
        None => emit_log(app, "Offline: using previously issued bucket credentials if still valid."),
    }
    match wsl_root_script_logged(app, &licensing::mount_script(), "") {
        Ok(()) => Ok(()),
        Err(e) if lic.offline => {
            emit_log(app, format!("Reference data not mounted while offline: {e}"));
            Ok(())
        }
        Err(e) => Err(format!("Could not mount reference data: {e}")),
    }
}

impl PlatformOps for WindowsPlatform {
    fn list_drives_and_free_gb(&self) -> Vec<DriveInfo> {
        let ps = "Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Where-Object { $_.FreeSpace -ne $null } | ForEach-Object { \"$($_.DeviceID.TrimEnd(':'))|$([math]::Floor($_.FreeSpace / 1GB))\" }";
        let out = win_cmd("powershell.exe")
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

    fn free_gb_for_path(&self, path: &Path) -> u64 {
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
        let out = win_cmd("powershell.exe")
            .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", &ps])
            .output()
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            .unwrap_or_default();
        out.parse::<u64>().unwrap_or(0)
    }

    fn validate_install_root(&self, path: &Path) -> Result<(), String> {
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
        let dtype = win_cmd("powershell.exe")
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

    fn is_install_root_intact(&self, root: &Path) -> bool {
        root.is_dir() && root.join("wsl/distro/ext4.vhdx").is_file()
    }

    fn open_file_location(&self, target: &Path, existing_dir: &Path) -> Result<(), String> {
        if target.exists() {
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
        Ok(())
    }

    fn prepare_install_root(&self, target: &Path, repair: bool, changing_root: bool) {
        if wsl_has_distro(WSL_DISTRO)
            && (changing_root || (repair && !target.join("wsl/distro/ext4.vhdx").is_file()))
        {
            let _ = win_cmd("wsl.exe").arg("--shutdown").status();
            let _ = win_cmd("wsl.exe").args(["--unregister", WSL_DISTRO]).status();
        }
    }

    fn refresh_credentials(&self, creds: &license_core::mount::BucketCredentials) -> Result<(), String> {
        wsl_root_script(
            &licensing::cred_install_script(),
            &license_core::mount::credential_process_json(creds),
        )
    }

    fn detach_references(&self) {
        let _ = wsl_root_script(&licensing::unmount_script(), "");
    }

    fn backup_database(&self, app: &AppHandle, _root: &Path, dest: &Path) -> Result<String, String> {
        if !wsl_has_distro(WSL_DISTRO) {
            return Err("OraRaksha WSL2 environment is not installed yet.".into());
        }
        let wsl_dest = win_to_wsl_path(dest);
        let script = format!(
            "COLUMNS=120 python3 -c \"import os, sqlite3; src='/app/data-local/db/standalone.db'; dst='{wsl_dest}'; \
             assert os.path.isfile(src), 'Database file not found yet at ' + src; \
             s=sqlite3.connect(src); d=sqlite3.connect(dst); s.backup(d); d.close(); s.close()\""
        );
        let mut cmd = win_cmd("wsl.exe");
        cmd.args(["-d", WSL_DISTRO, "--", "bash", "-lc", &script]);
        run_streaming(app, cmd)?;
        emit_log(app, format!("Database backed up to {}", dest.display()));
        Ok(dest.to_string_lossy().to_string())
    }

    fn bootstrap(&self, app: &AppHandle) -> Result<String, String> {
        let root = oraraksha_home(app)?;
        ensure_install_subdirs(&root)?;
        let wsl_dir = root.join("wsl");
        let distro_dir = wsl_dir.join("distro");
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

        let vhdx_path = distro_dir.join("ext4.vhdx");
        if wsl_has_distro(WSL_DISTRO) {
            if !vhdx_path.is_file() {
                emit_log(
                    app,
                    "Previous OraRaksha WSL environment was incomplete/damaged — recreating it. Data in data/ on disk is preserved.",
                );
                let _ = win_cmd("wsl.exe").arg("--shutdown").status();
                let _ = win_cmd("wsl.exe").args(["--unregister", WSL_DISTRO]).status();
            } else {
                let probe_ok = win_cmd("wsl.exe")
                    .args(["-d", WSL_DISTRO, "--", "true"])
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .status()
                    .map(|s| s.success())
                    .unwrap_or(false);
                if !probe_ok {
                    emit_log(app, "WSL2 distro probe failed with intact VHDX; restarting WSL2 service cleanly...");
                    let _ = win_cmd("wsl.exe").arg("--shutdown").status();
                }
            }
        }

        emit_step(app, 1, "active", "Checking Windows Subsystem for Linux (WSL2)...");
        let wsl_ok = win_cmd("wsl.exe")
            .arg("--status")
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|s| s.success())
            .unwrap_or(false);
        if !wsl_ok {
            emit_step(app, 1, "active", "Enabling WSL2 (approve Windows UAC prompt)...");
            let mut install = win_cmd("powershell.exe");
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
            let mut imp = win_cmd("wsl.exe");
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
            let _ = win_cmd("wsl.exe")
                .args(["-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", &mark])
                .status();
        } else {
            let ver_ok = win_cmd("wsl.exe")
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
                    format!("Updating OraRaksha app code to {APP_VERSION} inside WSL2..."),
                );
                let rootfs_tar = match bundled_rootfs_path(app) {
                    Ok(p) => p,
                    Err(e) => {
                        emit_step(app, 2, "error", &e);
                        return Err(e);
                    }
                };
                let wsl_tar = win_to_wsl_path(&rootfs_tar);
                let extract_cmd = format!(
                    "COLUMNS=120 pkill -9 -f '[u]vicorn app.main:app' || true; \
                     pkill -9 -f '[c]elery.*celery_app' || true; \
                     pkill -9 -f '[/]app/frontend/.output/server/index.mjs' || true; \
                     sleep 1; \
                     tar -xzf '{wsl_tar}' -C / app/workflow app/packages/oraraksha-workflow-core app/backend app/frontend/.output usr/local/bin/oraraksha-start.sh && \
                     chmod +x /usr/local/bin/oraraksha-start.sh && \
                     echo '{APP_VERSION}' > /app/.oraraksha-version"
                );
                let mut ext = win_cmd("wsl.exe");
                ext.args(["-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", &extract_cmd]);
                if let Err(e) = run_streaming(app, ext) {
                    emit_step(app, 2, "error", &e);
                    return Err(e);
                }
            }
        }

        let pixi_ready = win_cmd("wsl.exe")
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
            let mut pixi = win_cmd("wsl.exe");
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
                let mut pixi_copy = win_cmd("wsl.exe");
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

        emit_step(app, 3, "active", "Verifying access key and mounting reference data...");
        if let Err(e) = mount_references(app, &lic) {
            emit_step(app, 3, "error", &e);
            return Err(e);
        }
        emit_step(app, 3, "done", "Reference data mounted (read-only)");
        spawn_license_refresh(app.clone(), root.clone());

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
                    let child = win_cmd("wsl.exe")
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

        {
            let mut writer = win_cmd("wsl.exe")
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
            "COLUMNS=120 /usr/local/bin/oraraksha-start.sh '{wsl_root}' '{wsl_res}' '{web_port}' '{api_port}'"
        );
        let mut start = win_cmd("wsl.exe");
        start.args(["-d", WSL_DISTRO, "--", "bash", "-lc", &start_cmd]);
        if let Err(e) = run_streaming(app, start) {
            emit_step(app, 4, "error", &e);
            return Err(e);
        }
        emit_step(app, 4, "done", "OraRaksha services running");

        let web_addr = format!("127.0.0.1:{web_port}");
        let api_addr = format!("127.0.0.1:{api_port}");
        let target_url = format!("http://{web_addr}/");
        emit_step(app, 5, "active", format!("Waiting for OraRaksha API & UI at {target_url}..."));
        for _ in 0..90 {
            if http_health_ok(&api_addr, "/api/health") && http_health_ok(&web_addr, "/") {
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

    fn status_flags(&self) -> (bool, bool) {
        (
            wsl_has_distro(WSL_DISTRO),
            win_cmd("wsl.exe")
                .args(["-d", WSL_DISTRO, "--", "mountpoint", "-q", licensing::MOUNT_POINT])
                .status()
                .map(|s| s.success())
                .unwrap_or(false),
        )
    }

    fn on_exit(&self, app: &AppHandle) {
        if let Some(state) = app.try_state::<WslKeepAlive>() {
            if let Ok(mut guard) = state.0.lock() {
                if let Some(mut child) = guard.take() {
                    let _ = child.kill();
                }
            }
        }
    }
}
