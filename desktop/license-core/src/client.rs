//! Blocking HTTP client for the license API.
use crate::mount::BucketCredentials;
use serde::Deserialize;
use std::time::Duration;

#[derive(Debug, Deserialize, Clone)]
pub struct LicenseState {
    pub lease: String,
    pub lease_expires_at: String,
    pub remaining: Option<i64>,
    pub expires_at: Option<String>,
    #[serde(default)]
    pub label: String,
    pub credentials: Option<BucketCredentials>,
    pub receipt: Option<String>,
}

#[derive(Debug)]
pub enum ClientError {
    /// Server answered with a refusal (code is one of: invalid_key, revoked, expired,
    /// quota_exhausted, activation_limit, invalid_lease, not_activated, storage_unconfigured).
    Denied { code: String, message: String },
    /// Could not reach the server (offline grace may apply).
    Network(String),
}

impl std::fmt::Display for ClientError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Denied { message, .. } => f.write_str(message),
            Self::Network(m) => write!(f, "cannot reach license server: {m}"),
        }
    }
}

fn call(base: &str, path: &str, body: serde_json::Value) -> Result<LicenseState, ClientError> {
    let agent = ureq::AgentBuilder::new().timeout(Duration::from_secs(20)).build();
    match agent.post(&format!("{base}/license/{path}")).send_json(body) {
        Ok(r) => r.into_json::<LicenseState>().map_err(|e| ClientError::Network(e.to_string())),
        Err(ureq::Error::Status(code, r)) => {
            let v: serde_json::Value = r.into_json().unwrap_or_default();
            let d = &v["detail"];
            Err(ClientError::Denied {
                code: d["code"].as_str().unwrap_or("denied").to_string(),
                message: d["message"].as_str().map(String::from).unwrap_or_else(|| format!("HTTP {code}")),
            })
        }
        Err(e) => Err(ClientError::Network(e.to_string())),
    }
}

pub fn activate(base: &str, key: &str, fingerprint: &str, app_version: &str) -> Result<LicenseState, ClientError> {
    call(base, "activate", serde_json::json!({"key": key, "fingerprint": fingerprint, "app_version": app_version}))
}

pub fn refresh(base: &str, lease: &str) -> Result<LicenseState, ClientError> {
    call(base, "refresh", serde_json::json!({"lease": lease}))
}

pub fn consume(base: &str, lease: &str, project_ref: &str) -> Result<LicenseState, ClientError> {
    call(base, "consume", serde_json::json!({"lease": lease, "project_ref": project_ref}))
}

/// Fetch the server's Ed25519 public key (base64). Only used by non-prod builds that did not
/// embed a key at compile time; prod builds embed `ORARAKSHA_LICENSE_PUBKEY`.
pub fn public_key(base: &str) -> Result<String, ClientError> {
    let agent = ureq::AgentBuilder::new().timeout(Duration::from_secs(15)).build();
    let v: serde_json::Value = agent
        .get(&format!("{base}/license/public-key"))
        .call()
        .map_err(|e| ClientError::Network(e.to_string()))?
        .into_json()
        .map_err(|e| ClientError::Network(e.to_string()))?;
    v["public_key"]
        .as_str()
        .map(String::from)
        .ok_or_else(|| ClientError::Network("no public_key in response".into()))
}
