fn main() {
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["api_request", "api_stream", "notify_reminder", "diagnostic_event", "diagnostic_read", "diagnostic_export"]),
    ))
    .expect("generate desktop manifest");
}
