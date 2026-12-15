# #0040 desktop/src-tauri/src/licensing.rs: v0.4.0-dev.3 license check loops because empty ORARAKSHA_LICENSE_PUBKEY='' in CI shadows Env::Local public_key() lookup

- 2026-12-15T05:20:33Z `issue`: desktop/src-tauri/src/licensing.rs: v0.4.0-dev.3 license check loops because empty ORARAKSHA_LICENSE_PUBKEY='' in CI shadows Env::Local public_key() lookup
- 2026-12-15T05:21:00Z `fix`: Ignore empty/whitespace ORARAKSHA_LICENSE_PUBKEY in licensing::public_key() so Env::Local builds fetch the server public key instead of returning Some(""); separate WrongMachine vs BadSignature/Malformed messages
