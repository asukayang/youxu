#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
mod policy;
mod diagnostics;
use reqwest::{Client, Method};
use serde::Serialize;
use serde_json::{json, Value};
use std::{collections::VecDeque, sync::Mutex, time::{Duration,Instant}};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_notification::NotificationExt;

const SERVER: &str = "http://127.0.0.1:18765";
const SESSION: &str = "/api/session";
struct Desktop {
    client: Client,
    shown: Mutex<VecDeque<String>>,
}
#[derive(Serialize)]
struct Reply {
    status: u16,
    body: Value,
}
fn credential() -> Result<keyring::Entry, String> {
    keyring::Entry::new("app.youxu.desktop.loopback.18765", "session")
        .map_err(|_| "无法打开 Windows 凭据管理器".into())
}
#[tauri::command]
async fn api_request(
    app: tauri::AppHandle,
    state: tauri::State<'_, Desktop>,
    method: String,
    path: String,
    body: Option<Value>,
    idempotency_key: Option<String>,
    trace_id: Option<String>,
) -> Result<Reply, String> {
    let started=Instant::now();
    let trace=trace_id.unwrap_or_default();
    diagnostics::write(&app,"native.started",json!({"trace_id":trace,"path":path,"method":method}));
    if !policy::valid_route(&path) {
        return Err("请求不在本地 API 范围内".into());
    }
    let method = match method.as_str() {
        "GET" => Method::GET,
        "POST" => Method::POST,
        "PATCH" => Method::PATCH,
        "PUT" => Method::PUT,
        "DELETE" => Method::DELETE,
        _ => return Err("不支持的请求方式".into()),
    };
    let login = method == Method::POST && path == SESSION;
    let logout = method == Method::DELETE && path == SESSION;
    let mut req = state.client.request(method, format!("{SERVER}{path}"));
    if !trace.is_empty() {req=req.header("X-Trace-ID",&trace);}
    if let Some(key) = idempotency_key {
        req = req.header("Idempotency-Key", key);
    }
    let entry = credential()?;
    if login {
        let data = body.unwrap_or(Value::Null);
        req = req.json(&json!({"username": data["username"], "password": data["password"], "client":"desktop"}));
    } else {
        match entry.get_password() {
            Ok(token) => {
                req = req.bearer_auth(token);
            }
            Err(keyring::Error::NoEntry) => (),
            Err(_) => return Err("无法读取 Windows 登录凭据".into()),
        }
        if let Some(value) = body {
            req = req.json(&value);
        }
    }
    let response = req
        .send()
        .await
        .map_err(|_| {diagnostics::write(&app,"native.failed",json!({"level":"ERROR","trace_id":trace,"path":path,"code":"request_failed","source":concat!(file!(),":",line!()),"duration_ms":started.elapsed().as_millis()})); "连接本地服务失败，请确认 127.0.0.1:18765 的服务已启动"})?;
    let status = response.status();
    let request_id=response.headers().get("X-Request-ID").and_then(|v|v.to_str().ok()).unwrap_or_default().to_string();
    if status.is_redirection() {
        return Err("已拒绝服务重定向".into());
    }
    let bytes = response.bytes().await.map_err(|_| {diagnostics::write(&app,"native.failed",json!({"level":"ERROR","trace_id":trace,"path":path,"code":"response_read","source":concat!(file!(),":",line!())})); "读取响应失败"})?;
    let mut data = if bytes.is_empty() {
        Value::Null
    } else {
        serde_json::from_slice(&bytes).map_err(|_| {diagnostics::write(&app,"native.failed",json!({"level":"ERROR","trace_id":trace,"path":path,"code":"invalid_response_json","source":concat!(file!(),":",line!())})); "本地服务未返回 JSON"})?
    };
    let token = data.as_object_mut().and_then(|m| m.remove("access_token"));
    if login && status.is_success() {
        let token = token
            .as_ref()
            .and_then(Value::as_str)
            .filter(|t| !t.is_empty())
            .ok_or("未收到桌面登录凭据")?;
        entry
            .set_password(token)
            .map_err(|_| "Windows 凭据保存失败")?;
    }
    if logout && (status.is_success() || status.as_u16() == 401) {
        match entry.delete_credential() {
            Ok(_) | Err(keyring::Error::NoEntry) => (),
            Err(_) => return Err("Windows 凭据清理失败".into()),
        }
        state.shown.lock().map_err(|_| "通知记录不可用")?.clear();
    }
    diagnostics::write(&app,"native.completed",json!({"level":if status.as_u16()>=500 {"ERROR"} else if status.as_u16()>=400 {"WARNING"} else {"INFO"},"trace_id":trace,"http_request_id":request_id,"path":path,"status":status.as_u16(),"duration_ms":started.elapsed().as_millis()}));
    Ok(Reply {
        status: status.as_u16(),
        body: data,
    })
}
#[tauri::command]
async fn api_stream(
    app: tauri::AppHandle,
    state: tauri::State<'_, Desktop>,
    method: String,
    path: String,
    body: Option<Value>,
    on_chunk: tauri::ipc::Channel<Vec<u8>>,
    trace_id: Option<String>,
) -> Result<Reply, String> {
    let started=Instant::now(); let trace=trace_id.unwrap_or_default();
    diagnostics::write(&app,"native.started",json!({"trace_id":trace,"path":path,"stage":"stream"}));
    let route = path.split('?').next().unwrap_or_default();
    let valid = (method == "POST" && route == "/api/chat/messages/stream")
        || (method == "GET" && route.starts_with("/api/chat/runs/") && route.ends_with("/events"));
    if !valid || !policy::valid_route(&path) {
        return Err("请求不在流式对话 API 范围内".into());
    }
    let token = credential()?.get_password().map_err(|_| "请重新登录")?;
    let mut req = state.client
        .request(if method == "POST" { Method::POST } else { Method::GET }, format!("{SERVER}{path}"))
        .bearer_auth(token)
        .header("X-Trace-ID",&trace)
        .header("Accept", "text/event-stream")
        .timeout(Duration::from_secs(300));
    if method == "POST" { req = req.json(&body.unwrap_or(Value::Null)); }
    let mut response = req.send().await.map_err(|_| {diagnostics::write(&app,"native.failed",json!({"level":"ERROR","trace_id":trace,"path":path,"code":"stream_connect","source":concat!(file!(),":",line!())})); "连接本地流式服务失败"})?;
    let status = response.status();
    if status.is_redirection() { return Err("已拒绝服务重定向".into()); }
    if !status.is_success() {
        diagnostics::write(&app,"native.failed",json!({"level":"ERROR","trace_id":trace,"path":path,"status":status.as_u16(),"code":"stream_http_status","source":concat!(file!(),":",line!())}));
        let data = response.json::<Value>().await.unwrap_or(Value::Null);
        return Ok(Reply { status: status.as_u16(), body: data });
    }
    if !response.headers().get("content-type").and_then(|v| v.to_str().ok())
        .unwrap_or_default().starts_with("text/event-stream") {
        diagnostics::write(&app,"native.failed",json!({"level":"ERROR","trace_id":trace,"path":path,"code":"invalid_stream_type","source":concat!(file!(),":",line!())}));
        return Err("本地服务未返回流式对话，请更新后端".into());
    }
    let mut count=0;
    while let Some(bytes) = response.chunk().await.map_err(|_| {diagnostics::write(&app,"native.failed",json!({"level":"ERROR","trace_id":trace,"path":path,"code":"stream_read","source":concat!(file!(),":",line!())})); "对话连接已中断，可恢复处理结果"})? {
        count+=bytes.len();
        if on_chunk.send(bytes.to_vec()).is_err() { break; }
    }
    let _ = on_chunk.send(Vec::new());
    diagnostics::write(&app,"native.completed",json!({"trace_id":trace,"path":path,"bytes":count,"status":status.as_u16(),"duration_ms":started.elapsed().as_millis()}));
    Ok(Reply { status: status.as_u16(), body: Value::Null })
}
#[tauri::command]
fn notify_reminder(
    app: tauri::AppHandle,
    state: tauri::State<'_, Desktop>,
    id: String,
    title: String,
    body: String,
) -> Result<(), String> {
    if id.is_empty()
        || id.len() > 256
        || title.trim().is_empty()
        || title.len() > 1024
        || body.len() > 8192
    {
        return Err("通知参数无效".into());
    }
    let mut shown = state.shown.lock().map_err(|_| "通知记录不可用")?;
    if shown.contains(&id) {
        return Ok(());
    }
    app.notification()
        .builder()
        .title(title)
        .body(body)
        .show()
        .map_err(|_| "未能向 Windows 提交通知")?;
    if shown.len() >= 512 {
        shown.pop_front();
    }
    shown.push_back(id);
    Ok(())
}
fn show(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}
fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| show(app)))
        .plugin(tauri_plugin_notification::init())
        .manage(Desktop {
            client: Client::builder()
                .no_proxy()
                .redirect(reqwest::redirect::Policy::none())
                .timeout(Duration::from_secs(90))
                .build()
                .expect("local client"),
            shown: Default::default(),
        })
        .invoke_handler(tauri::generate_handler![api_request, api_stream, notify_reminder, diagnostics::diagnostic_event, diagnostics::diagnostic_read, diagnostics::diagnostic_export])
        .setup(|app| {
            diagnostics::write(app.handle(),"native.started",json!({"stage":"startup"}));
            let main = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("有序 · 个人工作台")
                .visible(false)
                .inner_size(1400., 900.)
                .min_inner_size(800., 540.)
                .on_navigation(|url| {
                    matches!(url.scheme(), "http" | "https")
                        && url.host_str() == Some("tauri.localhost")
                        && url.port().is_none()
                })
                .on_new_window(|_, _| tauri::webview::NewWindowResponse::Deny)
                .build()?;
            let win = main.clone();
            main.on_window_event(move |event| {
                if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                    if win.hide().is_ok() {
                        api.prevent_close();
                    }
                }
            });
            let open = MenuItem::with_id(app, "open", "打开有序", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "完全退出", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &quit])?;
            TrayIconBuilder::with_id("youxu")
                .tooltip("有序 · 关闭窗口后仍在托盘运行")
                .icon(app.default_window_icon().expect("bundled icon").clone())
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => show(app),
                    "quit" => app.exit(0),
                    _ => (),
                })
                .on_tray_icon_event(|tray, event| {
                    if matches!(
                        event,
                        TrayIconEvent::Click {
                            button: MouseButton::Left,
                            button_state: MouseButtonState::Up,
                            ..
                        }
                    ) {
                        show(tray.app_handle())
                    }
                })
                .build(app)?;
            main.show()?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("run desktop client");
}
