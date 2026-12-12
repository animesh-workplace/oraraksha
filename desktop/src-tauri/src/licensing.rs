#![cfg_attr(not(target_os = "windows"), allow(dead_code))]
//! Tauri-side glue for access-key licensing and the hidden RustFS bucket mount.
//!
//! * The activation key is never stored: only the signed lease (not secret) is persisted.
//! * Bucket credentials are short-lived and read-only; they live only in the WSL tmpfs
//!   (`/run/oraraksha`) and are refreshed in the background (rclone re-reads them through the
//!   AWS `credential_process` contract, so the mount survives refreshes without remounting).
use license_core::client::{self, ClientError, LicenseState};
use license_core::lease::{self, LeaseError};
use license_core::mount::{self, BucketCredentials, MountSpec};
use license_core::{fingerprint, Env};
use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const BUILD_ENV: Option<&str> = option_env!("ORARAKSHA_ENV");
const BUILD_PUBKEY: Option<&str> = option_env!("ORARAKSHA_LICENSE_PUBKEY");
pub const IDENTIFIER: &str = "org.nibmg.oraraksha";

/// WSL mount point of the bucket (ext4 inside the distro; invisible to Windows).
pub const MOUNT_POINT: &str = "/mnt/oraraksha-resources";
pub const CACHE_DIR: &str = "/app/data-local/rclone-cache";
pub const CACHE_MAX: &str = "50G";
const CRED_FILE: &str = "/run/oraraksha/cred.json";
const AWS_CONFIG: &str = "/run/oraraksha/aws-config";
const PROFILE: &str = "oraraksha";

#[derive(Clone, Serialize, Deserialize, Default, Debug)]
pub struct StoredLicense {
    pub lease: String,
    pub lease_expires_at: String,
    pub remaining: Option<i64>,
    pub expires_at: Option<String>,
    #[serde(default)]
    pub label: String,
}

impl From<&LicenseState> for StoredLicense {
    fn from(s: &LicenseState) -> Self {
        Self {
            lease: s.lease.clone(),
            lease_expires_at: s.lease_expires_at.clone(),
            remaining: s.remaining,
            expires_at: s.expires_at.clone(),
            label: s.label.clone(),
        }
    }
}

#[derive(Serialize, Clone, Debug)]
pub struct LicenseStatus {
    /// "none" | "valid" | "offline" | "exhausted" | "invalid"
    pub state: String,
    pub remaining: Option<i64>,
    pub expires_at: Option<String>,
    pub label: String,
    pub message: String,
}

pub fn env() -> Env {
    Env::resolve(BUILD_ENV, std::env::var("ORARAKSHA_ENV").ok().as_deref())
}

pub fn api_base() -> String {
    env().license_api()
}

fn now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}

pub fn machine_id() -> String {
    #[cfg(target_os = "windows")]
    {
        let out = std::process::Command::new("reg")
            .args(["query", r"HKLM\SOFTWARE\Microsoft\Cryptography", "/v", "MachineGuid"])
            .creation_flags_hidden()
            .output();
        if let Ok(o) = out {
            let s = String::from_utf8_lossy(&o.stdout);
            if let Some(g) = s.split_whitespace().last() {
                return g.to_string();
            }
        }
        "unknown-windows".into()
    }
    #[cfg(target_os = "macos")]
    {
        if let Ok(o) = std::process::Command::new("ioreg").args(["-rd1", "-c", "IOPlatformExpertDevice"]).output() {
            let s = String::from_utf8_lossy(&o.stdout);
            if let Some(l) = s.lines().find(|l| l.contains("IOPlatformUUID")) {
                return l.split('"').nth(3).unwrap_or("unknown-mac").to_string();
            }
        }
        "unknown-mac".into()
    }
    #[cfg(all(not(target_os = "windows"), not(target_os = "macos")))]
    {
        fs::read_to_string("/etc/machine-id").unwrap_or_else(|_| "unknown-linux".into())
    }
}

#[cfg(target_os = "windows")]
trait HiddenExt {
    fn creation_flags_hidden(&mut self) -> &mut Self;
}
#[cfg(target_os = "windows")]
impl HiddenExt for std::process::Command {
    fn creation_flags_hidden(&mut self) -> &mut Self {
        use std::os::windows::process::CommandExt;
        self.creation_flags(0x0800_0000)
    }
}

pub fn config_dir() -> PathBuf {
    dirs::config_dir().unwrap_or_else(|| PathBuf::from(".")).join(IDENTIFIER)
}

pub fn license_path() -> PathBuf {
    config_dir().join("license.json")
}

pub fn load_license() -> Option<StoredLicense> {
    fs::read_to_string(license_path()).ok().and_then(|s| serde_json::from_str(&s).ok())
}

pub fn save_license(l: &StoredLicense) -> Result<(), String> {
    fs::create_dir_all(config_dir()).map_err(|e| e.to_string())?;
    let body = serde_json::to_string_pretty(l).map_err(|e| e.to_string())?;
    fs::write(license_path(), body).map_err(|e| e.to_string())
}

pub fn public_key() -> Result<String, String> {
    if let Some(k) = BUILD_PUBKEY {
        return Ok(k.to_string());
    }
    if env() == Env::Local {
        return client::public_key(&api_base()).map_err(|e| e.to_string());
    }
    Err("This build has no embedded license public key (ORARAKSHA_LICENSE_PUBKEY).".into())
}

fn denied(e: ClientError) -> String {
    match e {
        ClientError::Denied { code, message } => format!("LICENSE_DENIED:{code}:{message}"),
        ClientError::Network(m) => format!("LICENSE_NETWORK:{m}"),
    }
}

/// Outcome of license verification at start-up.
pub struct Ensured {
    pub stored: StoredLicense,
    /// Fresh credentials (None when running on an offline lease).
    pub credentials: Option<BucketCredentials>,
    pub offline: bool,
}

/// Activate a new key on this machine.
pub fn activate(key: &str) -> Result<Ensured, String> {
    let fp = fingerprint(&machine_id());
    let st = client::activate(&api_base(), key.trim(), &fp, env!("CARGO_PKG_VERSION")).map_err(denied)?;
    let stored = StoredLicense::from(&st);
    save_license(&stored)?;
    Ok(Ensured { stored, credentials: st.credentials, offline: false })
}

/// Validate (and renew) the stored lease; fall back to `ORARAKSHA_ACCESS_KEY` for headless installs.
pub fn ensure() -> Result<Ensured, String> {
    let fp = fingerprint(&machine_id());
    let pk = public_key()?;
    if let Some(s) = load_license() {
        match lease::validate(&s.lease, &pk, &fp, now()) {
            Err(LeaseError::WrongMachine) | Err(LeaseError::BadSignature) | Err(LeaseError::Malformed) => {
                return Err("LICENSE_REQUIRED:Stored license is not valid for this machine. Enter your access key again.".into());
            }
            _ => {}
        }
        match client::refresh(&api_base(), &s.lease) {
            Ok(st) => {
                let stored = StoredLicense::from(&st);
                save_license(&stored)?;
                return Ok(Ensured { stored, credentials: st.credentials, offline: false });
            }
            Err(ClientError::Network(_)) => {
                return match lease::validate(&s.lease, &pk, &fp, now()) {
                    Ok(_) => Ok(Ensured { stored: s, credentials: None, offline: true }),
                    Err(e) => Err(format!("LICENSE_OFFLINE:{e}")),
                };
            }
            Err(e) => return Err(denied(e)),
        }
    }
    if let Ok(key) = std::env::var("ORARAKSHA_ACCESS_KEY") {
        if !key.trim().is_empty() {
            return activate(&key);
        }
    }
    Err("LICENSE_REQUIRED:Enter your access key to continue.".into())
}

pub fn status() -> LicenseStatus {
    let none = |m: &str| LicenseStatus { state: "none".into(), remaining: None, expires_at: None, label: String::new(), message: m.into() };
    let Some(s) = load_license() else { return none("No access key activated.") };
    let fp = fingerprint(&machine_id());
    let (state, msg) = match public_key().and_then(|pk| lease::validate(&s.lease, &pk, &fp, now()).map_err(|e| e.to_string())) {
        Ok(l) if !l.has_quota() => ("exhausted", "No analyses remaining.".to_string()),
        Ok(_) => ("valid", String::new()),
        Err(e) => ("invalid", e),
    };
    LicenseStatus { state: state.into(), remaining: s.remaining, expires_at: s.expires_at, label: s.label, message: msg }
}

/// Lease + verifier info consumed by the in-distro backend (`app/services/license_gate.py`).
pub fn write_backend_lease(root: &Path, s: &StoredLicense) -> Result<(), String> {
    let pk = public_key()?;
    let body = serde_json::json!({
        "server": api_base(),
        "public_key": pk,
        "lease": s.lease,
        "remaining": s.remaining,
        "expires_at": s.expires_at,
    });
    let dir = root.join("data").join(".tmp");
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let tmp = dir.join("license.json.tmp");
    fs::write(&tmp, body.to_string()).map_err(|e| e.to_string())?;
    fs::rename(&tmp, dir.join("license.json")).map_err(|e| e.to_string())
}

// ----- credential / mount scripts (pure string builders so they are unit-testable) -----

pub fn cred_install_script() -> String {
    // stdin: line1 = credential_process JSON; aws config is generated here.
    let cfg = mount::aws_config(PROFILE, CRED_FILE).replace('\'', "'\\''");
    format!(
        "set -e; umask 077; mkdir -p /run/oraraksha; cat > {CRED_FILE}.new; mv -f {CRED_FILE}.new {CRED_FILE}; \
         printf '%s' '{cfg}' > {AWS_CONFIG}"
    )
}

pub fn mount_script() -> String {
    let spec = MountSpec {
        env: env(),
        mount_point: MOUNT_POINT,
        cache_dir: CACHE_DIR,
        cache_max: CACHE_MAX,
        aws_config_file: AWS_CONFIG,
        profile: PROFILE,
    };
    let (args, envs) = mount::rclone_mount(&spec);
    let env_s: Vec<String> = envs.iter().map(|(k, v)| format!("{k}='{v}'")).collect();
    let args_s: Vec<String> = args.iter().map(|a| format!("'{a}'")).collect();
    format!(
        "set -e; mkdir -p '{MOUNT_POINT}' '{CACHE_DIR}'; \
         grep -q '^user_allow_other' /etc/fuse.conf 2>/dev/null || echo user_allow_other >> /etc/fuse.conf; \
         if mountpoint -q '{MOUNT_POINT}'; then echo already-mounted; else \
         env {} rclone {}; fi; \
         mountpoint -q '{MOUNT_POINT}' && ls '{MOUNT_POINT}' >/dev/null",
        env_s.join(" "),
        args_s.join(" ")
    )
}

pub fn unmount_script() -> String {
    format!("mountpoint -q '{MOUNT_POINT}' && (fusermount3 -uz '{MOUNT_POINT}' || umount -l '{MOUNT_POINT}') || true")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mount_script_is_read_only_and_secret_free() {
        let s = mount_script();
        assert!(s.contains("'--read-only'"));
        assert!(s.contains("RCLONE_S3_ENV_AUTH='true'"));
        assert!(s.contains(&format!(":s3:{}", env().bucket())));
        assert!(!s.contains("secret") && !s.to_lowercase().contains("sessiontoken"));
    }

    #[test]
    fn cred_script_writes_only_under_run() {
        let s = cred_install_script();
        assert!(s.contains("umask 077"));
        assert!(s.contains("/run/oraraksha/cred.json"));
    }

    #[test]
    fn prod_default_env() {
        // Without ORARAKSHA_ENV at build time the default must be prod.
        if BUILD_ENV.is_none() {
            assert_eq!(Env::resolve(BUILD_ENV, Some("local")), Env::Prod);
        }
    }
}
