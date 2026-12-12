//! A lease signed by the Python backend must verify in the Rust client.
use license_core::lease;

#[test]
fn python_signed_lease_verifies() {
    let v: serde_json::Value = serde_json::from_str(include_str!("python_lease.json")).unwrap();
    let l = lease::validate(v["lease"].as_str().unwrap(), v["public_key"].as_str().unwrap(), "fp-test", 2000).unwrap();
    assert_eq!(l.kid, 1);
    assert_eq!(l.remaining, Some(5));
}
