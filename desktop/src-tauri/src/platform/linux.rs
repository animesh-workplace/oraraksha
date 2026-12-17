use std::fs;
use std::net::{TcpListener, TcpStream};
use std::path::Path;
use std::process::Stdio;
use tauri::{AppHandle, Manager};

use crate::{
    emit_log, emit_step, ensure_install_subdirs, http_health_ok, licensing, load_config,
    oraraksha_home, port_from_env, run_streaming, save_config, spawn_license_refresh, DriveInfo,
};

use super::{unix_common, PlatformOps};

fn pick_free_port(preferred: u16, fallback: u16) -> u16 {
    if TcpStream::connect(format!("127.0.0.1:{preferred}")).is_err()
        && TcpListener::bind(("127.0.0.1", preferred)).is_ok()
    {
        return preferred;
    }
    if TcpStream::connect(format!("127.0.0.1:{fallback}")).is_err()
        && TcpListener::bind(("127.0.0.1", fallback)).is_ok()
    {
        return fallback;
    }
    TcpListener::bind(("127.0.0.1", 0))
        .and_then(|l| l.local_addr())
        .map(|a| a.port())
        .unwrap_or(fallback)
}

fn ensure_app_extracted(app: &AppHandle, root: &Path) -> Result<(), String> {
    let app_dir = root.join("app");
    let tag = option_env!("ORARAKSHA_TAG")
        .filter(|s| !s.is_empty())
        .unwrap_or("dev");
    let ver_file = app_dir.join(".version");
    let current = fs::read_to_string(&ver_file).unwrap_or_default();
    if current.trim() == tag && app_dir.join("oraraksha-linux-start.sh").is_file() {
        return Ok(());
    }

    let res_dir = app.path().resource_dir().map_err(|e| e.to_string())?;
    let tarball = ["bin/oraraksha-app.tar.gz", "oraraksha-app.tar.gz"]
        .into_iter()
        .map(|rel| res_dir.join(rel))
        .find(|p| p.is_file())
        .ok_or_else(|| {
            format!(
                "Bundled app archive not found under '{}'.",
                res_dir.display()
            )
        })?;

    emit_log(app, format!("Extracting OraRaksha app bundle ({tag})..."));
    fs::create_dir_all(&app_dir).map_err(|e| e.to_string())?;
    let mut cmd = unix_common::host_command("tar");
    cmd.args([
        "-xzf",
        tarball.to_str().unwrap_or("oraraksha-app.tar.gz"),
        "-C",
        app_dir.to_str().unwrap_or("app"),
    ]);
    run_streaming(app, cmd).map_err(|e| format!("Failed to extract app bundle: {e}"))?;
    fs::write(&ver_file, tag).map_err(|e| e.to_string())?;
    Ok(())
}

const MIN_GLIBC: (u32, u32) = (2, 31);

fn parse_glibc_version(raw: &str) -> Option<(u32, u32)> {
    // Handles both `getconf GNU_LIBC_VERSION` ("glibc 2.39") and `ldd --version` ("ldd (Ubuntu GLIBC 2.35-0ubuntu3.8) 2.35")
    let first_line = raw.lines().next()?.trim();
    for tok in first_line.split_whitespace().rev() {
        let mut parts = tok.split('.');
        let (Some(maj_s), Some(min_s)) = (parts.next(), parts.next()) else {
            continue;
        };
        let min_digits: String = min_s.chars().take_while(|c| c.is_ascii_digit()).collect();
        if let (Ok(maj), Ok(min)) = (maj_s.parse::<u32>(), min_digits.parse::<u32>()) {
            return Some((maj, min));
        }
    }
    None
}

fn check_min_glibc() -> Result<(), String> {
    let out = unix_common::host_command("getconf")
        .arg("GNU_LIBC_VERSION")
        .output()
        .ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).to_string())
        .or_else(|| {
            unix_common::host_command("ldd")
                .arg("--version")
                .output()
                .ok()
                .map(|o| String::from_utf8_lossy(&o.stdout).to_string())
        });
    if let Some(raw) = out {
        if let Some((maj, min)) = parse_glibc_version(&raw) {
            if (maj, min) < MIN_GLIBC {
                return Err(format!(
                    "Unsupported Linux system: glibc {maj}.{min} detected, but OraRaksha requires glibc {}.{} or newer (e.g. Ubuntu 20.04+, Debian 11+, RHEL 9+, Fedora, or Arch).",
                    MIN_GLIBC.0, MIN_GLIBC.1
                ));
            }
        }
    }
    Ok(())
}

pub struct LinuxPlatform;

const MESA_EGL_VENDOR: &str = "/usr/share/glvnd/egl_vendor.d/50_mesa.json";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum GpuMode {
    Native,
    ForceMesaEgl,
    DisableDmabuf,
}

fn has_intel_or_amd(vendors: &[String]) -> bool {
    vendors
        .iter()
        .any(|v| matches!(v.trim().to_ascii_lowercase().as_str(), "0x8086" | "0x1002"))
}

fn is_open_source_gpu_vendors(vendors: &[String]) -> bool {
    !vendors.is_empty()
        && vendors.iter().all(|v| {
            matches!(
                v.trim().to_ascii_lowercase().as_str(),
                "0x8086" | "0x1002" | "0x10de"
            )
        })
}

fn select_gpu_mode(
    is_legacy_ubuntu: bool,
    is_ssh: bool,
    has_render_node: bool,
    has_nvidia_prop: bool,
    has_mesa_egl_json: bool,
    vendors: &[String],
) -> GpuMode {
    if is_legacy_ubuntu || is_ssh || !has_render_node {
        return GpuMode::DisableDmabuf;
    }
    if !has_nvidia_prop && is_open_source_gpu_vendors(vendors) {
        return GpuMode::Native;
    }
    if has_nvidia_prop && has_intel_or_amd(vendors) && has_mesa_egl_json {
        return GpuMode::ForceMesaEgl;
    }
    GpuMode::DisableDmabuf
}

fn read_drm_vendors() -> Vec<String> {
    let Ok(entries) = fs::read_dir("/sys/class/drm") else {
        return Vec::new();
    };
    let mut vendors = Vec::new();
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name = name.to_string_lossy();
        if !name.starts_with("card") || name.contains('-') {
            continue;
        }
        if let Ok(v) = fs::read_to_string(entry.path().join("device/vendor")) {
            let trimmed = v.trim().to_string();
            if !trimmed.is_empty() {
                vendors.push(trimmed);
            }
        }
    }
    vendors
}

impl PlatformOps for LinuxPlatform {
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
            let encoded = target
                .to_string_lossy()
                .replace('%', "%25")
                .replace(' ', "%20")
                .replace('#', "%23")
                .replace('?', "%3F");
            let file_uri = format!("file://{encoded}");
            let dbus_ok = unix_common::host_command("dbus-send")
                .args([
                    "--session",
                    "--print-reply",
                    "--reply-timeout=1500",
                    "--dest=org.freedesktop.FileManager1",
                    "--type=method_call",
                    "/org/freedesktop/FileManager1",
                    "org.freedesktop.FileManager1.ShowItems",
                    &format!("array:string:{file_uri}"),
                    "string:",
                ])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status()
                .map(|s| s.success())
                .unwrap_or(false);
            if dbus_ok {
                return Ok(());
            }
        }
        let open_arg = if target.exists() { target } else { existing_dir };
        for (fm, select_flag) in [
            ("thunar", None),
            ("nautilus", Some("--select")),
            ("dolphin", Some("--select")),
            ("nemo", None),
            ("pcmanfm", None),
        ] {
            let mut cmd = unix_common::host_command(fm);
            cmd.stdout(Stdio::null())
                .stderr(Stdio::null());
            if let Some(flag) = select_flag {
                if target.exists() {
                    cmd.args([flag, &target.to_string_lossy()]);
                } else {
                    cmd.arg(existing_dir);
                }
            } else {
                cmd.arg(if fm == "thunar" { open_arg } else { existing_dir });
            }
            if cmd.spawn().is_ok() {
                return Ok(());
            }
        }
        unix_common::host_command("xdg-open")
            .arg(existing_dir)
            .spawn()
            .map_err(|e| format!("Failed to open '{}' with xdg-open: {e}", existing_dir.display()))?;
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
        emit_step(app, 1, "active", "Checking system compatibility & access key...");
        if let Err(e) = check_min_glibc() {
            emit_step(app, 1, "error", &e);
            return Err(e);
        }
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
        emit_step(app, 1, "done", "Access key verified");

        emit_step(app, 2, "active", "Preparing OraRaksha runtime...");
        if let Err(e) = ensure_app_extracted(app, &root) {
            emit_step(app, 2, "error", &e);
            return Err(e);
        }
        let app_pixi = root.join("app/bin/pixi");
        let pixi_bin = if app_pixi.is_file() {
            app_pixi.to_string_lossy().to_string()
        } else {
            unix_common::resolve_bundled_bin(app, "pixi")
        };
        let bun_bin = unix_common::resolve_bundled_bin(app, "bun");
        let path_env = unix_common::augmented_path(&root);
        let rclone_bin = unix_common::resolve_rclone_bin(app, &path_env);
        emit_step(app, 2, "done", "OraRaksha runtime ready");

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
        let res_dir = match licensing::unix_mount(&rclone_bin, false) {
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

        emit_step(app, 4, "active", "Starting OraRaksha services...");
        let web_port = pick_free_port(port_from_env("STANDALONE_PORT", 8003), 18003);
        let api_port = pick_free_port(port_from_env("STANDALONE_API_PORT", 8004), 18004);
        let redis_port = pick_free_port(6379, 16379);
        let start_script = root.join("app/oraraksha-linux-start.sh");
        let mut cmd = unix_common::host_command("bash");
        cmd.args([
            start_script.to_str().unwrap_or("oraraksha-linux-start.sh"),
            root.to_str().unwrap_or("."),
            res_dir.to_str().unwrap_or("resources"),
            &web_port.to_string(),
            &api_port.to_string(),
            &redis_port.to_string(),
            &bun_bin,
            &pixi_bin,
        ]);
        if let Err(e) = run_streaming(app, cmd) {
            let msg = format!("Failed to start OraRaksha services: {e}");
            emit_step(app, 4, "error", &msg);
            return Err(msg);
        }
        if !http_health_ok(&format!("127.0.0.1:{api_port}"), "/api/health") {
            let msg = format!("OraRaksha API did not respond on 127.0.0.1:{api_port}/api/health.");
            emit_step(app, 4, "error", &msg);
            return Err(msg);
        }
        let mut cfg = load_config(app);
        if !cfg.install_completed {
            cfg.install_completed = true;
            let _ = save_config(app, &cfg);
        }
        emit_step(app, 4, "done", "OraRaksha services running");
        emit_step(app, 5, "done", "OraRaksha is ready");
        Ok(format!("http://127.0.0.1:{web_port}"))
    }

    fn status_flags(&self) -> (bool, bool) {
        (false, false)
    }

    fn pre_init(&self) {
        let os_release = fs::read_to_string("/etc/os-release").unwrap_or_default();
        let is_legacy_ubuntu = os_release.contains("VERSION_ID=\"20.04\"")
            || os_release.contains("VERSION_ID=\"18.04\"")
            || os_release.contains("UBUNTU_CODENAME=focal")
            || os_release.contains("UBUNTU_CODENAME=bionic");
        let has_nvidia_prop = Path::new("/proc/driver/nvidia/version").exists()
            || Path::new("/sys/module/nvidia").exists();
        let has_render_node = fs::read_dir("/dev/dri")
            .ok()
            .map(|entries| {
                entries
                    .flatten()
                    .any(|e| e.file_name().to_string_lossy().starts_with("renderD"))
            })
            .unwrap_or(false);
        let is_ssh = std::env::var_os("SSH_CONNECTION").is_some()
            || std::env::var_os("SSH_CLIENT").is_some();
        if is_ssh && std::env::var_os("LIBGL_ALWAYS_SOFTWARE").is_none() {
            std::env::set_var("LIBGL_ALWAYS_SOFTWARE", "1");
        }
        let vendors = read_drm_vendors();
        match select_gpu_mode(
            is_legacy_ubuntu,
            is_ssh,
            has_render_node,
            has_nvidia_prop,
            Path::new(MESA_EGL_VENDOR).is_file(),
            &vendors,
        ) {
            GpuMode::Native => {}
            GpuMode::ForceMesaEgl => {
                if std::env::var_os("__EGL_VENDOR_LIBRARY_FILENAMES").is_none() {
                    std::env::set_var("__EGL_VENDOR_LIBRARY_FILENAMES", MESA_EGL_VENDOR);
                }
            }
            GpuMode::DisableDmabuf => {
                if std::env::var_os("WEBKIT_DISABLE_DMABUF_RENDERER").is_none() {
                    std::env::set_var("WEBKIT_DISABLE_DMABUF_RENDERER", "1");
                }
            }
        }
        if Path::new("/usr/share/glib-2.0/schemas/gschemas.compiled").is_file() {
            std::env::set_var("GSETTINGS_SCHEMA_DIR", "/usr/share/glib-2.0/schemas");
        }
    }

    fn on_setup(&self, app: &AppHandle) {
        if let Some(settings) = gtk::Settings::default() {
            use gtk::prelude::ObjectExt;
            let layout = unix_common::host_command("gsettings")
                .args(["get", "org.gnome.desktop.wm.preferences", "button-layout"])
                .output()
                .ok()
                .filter(|o| o.status.success())
                .map(|o| {
                    String::from_utf8_lossy(&o.stdout)
                        .trim()
                        .trim_matches('\'')
                        .to_string()
                })
                .filter(|s| !s.is_empty() && s != "appmenu:close" && s != "menu:close")
                .unwrap_or_else(|| ":minimize,maximize,close".to_string());
            settings.set_property("gtk-decoration-layout", &layout);
        }
        if let (Some(w), Some(icon)) = (app.get_webview_window("main"), app.default_window_icon()) {
            let _ = w.set_icon(icon.clone());
        }
        if let Some(data_dir) = dirs::data_local_dir() {
            let icon_bytes = include_bytes!("../../icons/128x128@2x.png");
            let icon_dir = data_dir.join("icons/hicolor/256x256/apps");
            if fs::create_dir_all(&icon_dir).is_ok() {
                for name in ["org.nibmg.oraraksha.png", "oraraksha-desktop.png"] {
                    let dst = icon_dir.join(name);
                    if !dst.exists() {
                        let _ = fs::write(&dst, icon_bytes);
                    }
                }
                let _ = unix_common::host_command("gtk-update-icon-cache")
                    .args(["-q", "-t", "-f", data_dir.join("icons/hicolor").to_str().unwrap_or("")])
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .status();
            }
            if let Some(appimage) = std::env::var_os("APPIMAGE") {
                let apps_dir = data_dir.join("applications");
                if fs::create_dir_all(&apps_dir).is_ok() {
                    let desktop = format!(
                        "[Desktop Entry]\nType=Application\nName=OraRaksha\nComment=OraRaksha: Analysis Companion\nExec=\"{}\" %U\nIcon=org.nibmg.oraraksha\nTerminal=false\nCategories=Science;Biology;\nStartupWMClass=org.nibmg.oraraksha\n",
                        Path::new(&appimage).display()
                    );
                    let _ = fs::write(apps_dir.join("org.nibmg.oraraksha.desktop"), desktop);
                }
            }
        }
    }

    fn on_exit(&self, app: &AppHandle) {
        if let Ok(root) = oraraksha_home(app) {
            let stop_script = root.join("app/oraraksha-linux-stop.sh");
            if stop_script.is_file() {
                let _ = unix_common::host_command("bash")
                    .args([
                        stop_script.to_str().unwrap_or("oraraksha-linux-stop.sh"),
                        root.to_str().unwrap_or("."),
                    ])
                    .status();
            }
        }
        licensing::unix_unmount();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_getconf_and_ldd_glibc_versions() {
        assert_eq!(parse_glibc_version("glibc 2.39\n"), Some((2, 39)));
        assert_eq!(
            parse_glibc_version("ldd (Ubuntu GLIBC 2.31-0ubuntu9.16) 2.31\nCopyright..."),
            Some((2, 31))
        );
        assert_eq!(parse_glibc_version("ldd (GNU libc) 2.28\n"), Some((2, 28)));
        assert!(parse_glibc_version("2.28").map(|v| v < MIN_GLIBC).unwrap_or(false));
        assert!(!parse_glibc_version("2.31").map(|v| v < MIN_GLIBC).unwrap_or(true));
    }

    #[test]
    fn selects_gpu_mode_across_configurations() {
        let intel = vec!["0x8086".into()];
        let amd = vec!["0x1002".into()];
        let nouveau = vec!["0x10de".into()];
        let dual = vec!["0x8086".into(), "0x10de".into()];
        let vm = vec!["0x15ad".into()];

        assert_eq!(select_gpu_mode(false, false, true, false, true, &intel), GpuMode::Native);
        assert_eq!(select_gpu_mode(false, false, true, false, true, &amd), GpuMode::Native);
        assert_eq!(select_gpu_mode(false, false, true, false, true, &nouveau), GpuMode::Native);
        assert_eq!(select_gpu_mode(false, false, true, true, true, &dual), GpuMode::ForceMesaEgl);
        assert_eq!(select_gpu_mode(false, false, true, true, false, &dual), GpuMode::DisableDmabuf);
        assert_eq!(select_gpu_mode(false, false, true, true, true, &nouveau), GpuMode::DisableDmabuf);
        assert_eq!(select_gpu_mode(false, false, true, false, true, &vm), GpuMode::DisableDmabuf);
        assert_eq!(select_gpu_mode(true, false, true, false, true, &intel), GpuMode::DisableDmabuf);
        assert_eq!(select_gpu_mode(false, true, true, false, true, &intel), GpuMode::DisableDmabuf);
        assert_eq!(select_gpu_mode(false, false, false, false, true, &intel), GpuMode::DisableDmabuf);
    }
}
