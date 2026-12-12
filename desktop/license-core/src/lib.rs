//! Pure, platform-independent licensing logic for the OraRaksha desktop shell.
pub mod client;
pub mod env;
pub mod lease;
pub mod mount;

pub use env::Env;
pub use lease::{Lease, LeaseError};

use sha2::{Digest, Sha256};

/// Stable machine fingerprint: SHA-256 of the OS machine id (hex). The raw id is never sent.
pub fn fingerprint(machine_id: &str) -> String {
    let mut h = Sha256::new();
    h.update(b"oraraksha-fp|");
    h.update(machine_id.trim().to_lowercase().as_bytes());
    h.finalize().iter().map(|b| format!("{b:02x}")).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fingerprint_is_stable_and_hex() {
        let a = fingerprint("ABC-123 ");
        assert_eq!(a, fingerprint("abc-123"));
        assert_eq!(a.len(), 64);
        assert_ne!(a, fingerprint("abc-124"));
    }
}
