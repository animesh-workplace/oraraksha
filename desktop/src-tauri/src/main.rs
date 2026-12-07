#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod runtime;

use std::sync::Mutex;
use tauri::Manager;

struct SidecarState(Mutex<Option<std::process::Child>>);

#[tauri::command]
fn get_runtime_capabilities() -> runtime::RuntimeCapabilities {
    runtime::probe_capabilities()
}

fn main() {
    let child = runtime::spawn_local_api(8004);
    let state = SidecarState(Mutex::new(child));

    tauri::Builder::default()
        .manage(state)
        .invoke_handler(tauri::generate_handler![get_runtime_capabilities])
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                let state = window.state::<SidecarState>();
                if let Ok(mut guard) = state.0.lock() {
                    if let Some(mut child) = guard.take() {
                        let _ = child.kill();
                    }
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running OraRaksha desktop application");
}
