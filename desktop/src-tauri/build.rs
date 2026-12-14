fn main() {
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&[
                "pick_folder",
                "open_file_location",
                "save_text_file",
                "check_install_preflight",
                "confirm_install_root",
                "set_resources_dir",
                "backup_database",
                "bootstrap_oraraksha",
                "license_status",
                "activate_license",
                "get_bootstrap_logs",
                "read_dropped_file",
            ]),
        ),
    )
    .expect("failed to run tauri-build");
}
