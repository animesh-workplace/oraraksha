//! Ed25519-signed license lease: `base64url(json).base64url(sig over the base64url body)`.
use base64::{engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD}, Engine};
use ed25519_dalek::{Signature, Verifier, VerifyingKey};
use serde::Deserialize;

#[derive(Debug, Clone, Deserialize, PartialEq)]
pub struct Lease {
    pub kid: i64,
    pub fp: String,
    pub iat: i64,
    pub exp: i64,
    pub remaining: Option<i64>,
    pub key_expires: Option<String>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum LeaseError {
    Malformed,
    BadSignature,
    WrongMachine,
    Expired,
    Exhausted,
}

impl std::fmt::Display for LeaseError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Self::Malformed => "malformed license lease",
            Self::BadSignature => "license lease signature is invalid",
            Self::WrongMachine => "license lease belongs to a different machine",
            Self::Expired => "license lease has expired; connect to the internet to renew it",
            Self::Exhausted => "no analyses remaining on this license",
        })
    }
}

/// Verify signature + structure only (no time / machine checks).
pub fn verify(token: &str, public_key_b64: &str) -> Result<Lease, LeaseError> {
    let (body, sig) = token.split_once('.').ok_or(LeaseError::Malformed)?;
    let pk: [u8; 32] = STANDARD
        .decode(public_key_b64.trim())
        .map_err(|_| LeaseError::Malformed)?
        .try_into()
        .map_err(|_| LeaseError::Malformed)?;
    let vk = VerifyingKey::from_bytes(&pk).map_err(|_| LeaseError::Malformed)?;
    let sig_bytes: [u8; 64] = URL_SAFE_NO_PAD
        .decode(sig)
        .map_err(|_| LeaseError::Malformed)?
        .try_into()
        .map_err(|_| LeaseError::Malformed)?;
    vk.verify(body.as_bytes(), &Signature::from_bytes(&sig_bytes))
        .map_err(|_| LeaseError::BadSignature)?;
    let json = URL_SAFE_NO_PAD.decode(body).map_err(|_| LeaseError::Malformed)?;
    serde_json::from_slice(&json).map_err(|_| LeaseError::Malformed)
}

/// Full validation used before allowing offline work.
pub fn validate(token: &str, public_key_b64: &str, fingerprint: &str, now: i64) -> Result<Lease, LeaseError> {
    let l = verify(token, public_key_b64)?;
    if l.fp != fingerprint {
        return Err(LeaseError::WrongMachine);
    }
    if l.exp <= now {
        return Err(LeaseError::Expired);
    }
    Ok(l)
}

impl Lease {
    pub fn has_quota(&self) -> bool {
        self.remaining.map_or(true, |r| r > 0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ed25519_dalek::{Signer, SigningKey};

    fn make(sk: &SigningKey, json: &str) -> String {
        let body = URL_SAFE_NO_PAD.encode(json);
        let sig = sk.sign(body.as_bytes());
        format!("{body}.{}", URL_SAFE_NO_PAD.encode(sig.to_bytes()))
    }
    fn keys() -> (SigningKey, String) {
        let sk = SigningKey::from_bytes(&[7u8; 32]);
        let pk = STANDARD.encode(sk.verifying_key().to_bytes());
        (sk, pk)
    }
    const J: &str = r#"{"exp":2000,"fp":"abc","iat":1000,"kid":1,"key_expires":null,"remaining":3}"#;

    #[test]
    fn valid_lease() {
        let (sk, pk) = keys();
        let l = validate(&make(&sk, J), &pk, "abc", 1500).unwrap();
        assert_eq!(l.remaining, Some(3));
        assert!(l.has_quota());
    }

    #[test]
    fn rejects_wrong_machine_expired_and_tampered() {
        let (sk, pk) = keys();
        let t = make(&sk, J);
        assert_eq!(validate(&t, &pk, "zzz", 1500), Err(LeaseError::WrongMachine));
        assert_eq!(validate(&t, &pk, "abc", 2000), Err(LeaseError::Expired));
        let (body, sig) = t.split_once('.').unwrap();
        let forged = format!("{}.{sig}", URL_SAFE_NO_PAD.encode(J.replace("3", "999")));
        assert_eq!(verify(&forged, &pk), Err(LeaseError::BadSignature));
        assert_eq!(verify(body, &pk), Err(LeaseError::Malformed));
        let other = SigningKey::from_bytes(&[9u8; 32]);
        assert_eq!(verify(&make(&other, J), &pk), Err(LeaseError::BadSignature));
    }

    #[test]
    fn exhausted_quota() {
        let (sk, pk) = keys();
        let l = validate(&make(&sk, &J.replace("\"remaining\":3", "\"remaining\":0")), &pk, "abc", 1).unwrap();
        assert!(!l.has_quota());
    }
}
