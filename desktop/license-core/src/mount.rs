//! Builds the rclone mount / credential-process configuration (pure; no process spawning).
use crate::Env;
use serde::{Deserialize, Serialize};

/// Credentials returned by the license server (short-lived, read-only).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BucketCredentials {
    pub endpoint: String,
    pub bucket: String,
    #[serde(default)]
    pub region: String,
    pub access_key_id: String,
    pub secret_access_key: String,
    pub session_token: String,
    pub expires_at: String,
}

/// JSON understood by the AWS SDK `credential_process` contract.
pub fn credential_process_json(c: &BucketCredentials) -> String {
    serde_json::json!({
        "Version": 1,
        "AccessKeyId": c.access_key_id,
        "SecretAccessKey": c.secret_access_key,
        "SessionToken": c.session_token,
        "Expiration": c.expires_at,
    })
    .to_string()
}

/// AWS config file contents: the SDK re-runs `cat <cred_file>` whenever credentials expire,
/// so the mount keeps working while the app atomically rewrites the file on refresh.
pub fn aws_config(profile: &str, cred_file: &str) -> String {
    format!("[profile {profile}]\ncredential_process = cat {cred_file}\n")
}

pub struct MountSpec<'a> {
    pub env: Env,
    pub mount_point: &'a str,
    pub cache_dir: &'a str,
    pub cache_max: &'a str, // e.g. "20G"
    pub aws_config_file: &'a str,
    pub profile: &'a str,
}

/// `(args, env)` for `rclone mount`. Read-only; 0555 perms so bundled tools (e.g. mapinsights) stay executable.
pub fn rclone_mount(s: &MountSpec<'_>) -> (Vec<String>, Vec<(String, String)>) {
    rclone_mount_opts(s, true, false)
}

/// Platform-aware rclone mount builder (`nfsmount` for macOS without macFUSE; optional `--allow-other` on Linux).
pub fn rclone_mount_opts(
    s: &MountSpec<'_>,
    allow_other: bool,
    use_nfsmount: bool,
) -> (Vec<String>, Vec<(String, String)>) {
    let mut args = vec![
        if use_nfsmount { "nfsmount" } else { "mount" }.to_string(),
        format!(":s3:{}", s.env.bucket()),
        s.mount_point.to_string(),
        "--read-only".into(),
    ];
    if !use_nfsmount {
        if allow_other {
            args.push("--allow-other".into());
        }
        args.extend([
            "--file-perms".into(),
            "0555".into(),
            "--dir-perms".into(),
            "0555".into(),
            "--attr-timeout".into(),
            "1h".into(),
        ]);
    }
    args.extend([
        "--no-checksum".into(),
        "--no-modtime".into(),
        "--vfs-cache-mode".into(),
        "full".into(),
        "--vfs-cache-max-size".into(),
        s.cache_max.to_string(),
        "--vfs-cache-max-age".into(),
        "8760h".into(),
        "--vfs-cache-min-free-space".into(),
        "5G".into(),
        "--dir-cache-time".into(),
        "24h".into(),
        "--vfs-read-chunk-size".into(),
        "32M".into(),
        "--vfs-read-chunk-streams".into(),
        "4".into(),
        "--vfs-read-ahead".into(),
        "128M".into(),
        "--cache-dir".into(),
        s.cache_dir.to_string(),
        "--daemon".into(),
        "--daemon-wait".into(),
        "30s".into(),
    ]);
    let env = vec![
        ("RCLONE_S3_PROVIDER".into(), "Other".into()),
        ("RCLONE_S3_ENDPOINT".into(), s.env.origin().to_string()),
        ("RCLONE_S3_ENV_AUTH".into(), "true".into()),
        ("RCLONE_S3_REGION".into(), "us-east-1".into()),
        ("AWS_SDK_LOAD_CONFIG".into(), "1".into()),
        ("AWS_CONFIG_FILE".into(), s.aws_config_file.to_string()),
        ("AWS_PROFILE".into(), s.profile.to_string()),
    ];
    (args, env)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn creds() -> BucketCredentials {
        BucketCredentials {
            endpoint: "http://x".into(),
            bucket: "b".into(),
            region: "".into(),
            access_key_id: "AK".into(),
            secret_access_key: "SK".into(),
            session_token: "TK".into(),
            expires_at: "2099-01-01T00:00:00+00:00".into(),
        }
    }

    #[test]
    fn credential_process_contract() {
        let v: serde_json::Value = serde_json::from_str(&credential_process_json(&creds())).unwrap();
        assert_eq!(v["Version"], 1);
        assert_eq!(v["SessionToken"], "TK");
        assert_eq!(v["Expiration"], "2099-01-01T00:00:00+00:00");
    }

    #[test]
    fn mount_is_read_only_and_keeps_secrets_out_of_args() {
        let spec = MountSpec { env: Env::Local, mount_point: "/m", cache_dir: "/c", cache_max: "20G", aws_config_file: "/run/a", profile: "ora" };
        let (args, env) = rclone_mount(&spec);
        assert!(args.contains(&"--read-only".to_string()));
        assert_eq!(args[1], ":s3:oraraksha-bucket");
        assert!(!args.iter().any(|a| a.contains("AK") || a.contains("SK") || a.contains("TK")));
        assert!(env.iter().any(|(k, v)| k == "RCLONE_S3_ENDPOINT" && v == "http://10.10.6.80"));
        assert!(aws_config("ora", "/run/c.json").contains("credential_process = cat /run/c.json"));
    }
}
