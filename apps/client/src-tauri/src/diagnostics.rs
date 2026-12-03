use serde_json::{json, Value};
use std::{fs::{self, OpenOptions}, io::{Read, Seek, SeekFrom, Write}, path::Path, sync::Mutex, time::{SystemTime, UNIX_EPOCH}};
use tauri::Manager;

static LOCK: Mutex<()> = Mutex::new(());

fn timestamp() -> String {
    // RFC3339 UTC, without another runtime dependency.
    let elapsed = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    let days = (elapsed.as_secs() / 86400) as i64;
    let z = days + 719468;
    let era = z / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe/1460 + doe/36524 - doe/146096) / 365;
    let mut year = yoe + era * 400;
    let doy = doe - (365*yoe + yoe/4 - yoe/100);
    let mp = (5*doy + 2) / 153;
    let day = doy - (153*mp+2)/5 + 1;
    let month = mp + if mp < 10 { 3 } else { -9 };
    year += if month <= 2 { 1 } else { 0 };
    let seconds = elapsed.as_secs() % 86400;
    format!("{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}.{:03}Z", seconds/3600, seconds/60%60, seconds%60, elapsed.subsec_millis())
}

fn opaque(value: &Value) -> Value {
    match value.as_str() {
        Some(s) if s.len()<=160 && !s.to_ascii_lowercase().starts_with("sk-") && s.bytes().all(|b| b.is_ascii_alphanumeric() || b"_-.:/\\".contains(&b)) => json!(s),
        _ => Value::Null,
    }
}

pub fn entry(event: &str, data: &Value) -> Value {
    let mut fields = serde_json::Map::new();
    for key in ["code", "stage", "method", "status", "duration_ms", "bytes", "source"] {
        if let Some(value) = data.get(key) {
            fields.insert(key.into(), if value.is_number() { value.clone() } else { opaque(value) });
        }
    }
    if let Some(path) = data.get("path").and_then(Value::as_str) {
        if path.starts_with("/api/") && !path.contains(['\n','\r']) {
            fields.insert("path".into(), json!(path.split('?').next().unwrap_or_default().chars().take(250).collect::<String>()));
        }
    }
    let stamp = timestamp();
    json!({"id":format!("{}-{:?}", SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_nanos(), std::thread::current().id()),
        "timestamp":stamp, "version":env!("CARGO_PKG_VERSION"), "module":"desktop", "event":event,
        "level": if data["level"]=="ERROR" {"ERROR"} else if data["level"]=="WARNING" {"WARNING"} else {"INFO"},
        "trace_id":opaque(&data["trace_id"]), "http_request_id":opaque(&data["http_request_id"]), "fields":fields})
}

fn append(directory: &Path, value: &Value) -> std::io::Result<()> {
    fs::create_dir_all(directory)?;
    let file = directory.join("desktop-events.jsonl");
    if file.metadata().map(|m|m.len()).unwrap_or(0) >= 2*1024*1024 {
        let oldest = directory.join("desktop-events.jsonl.3");
        if oldest.exists() { fs::remove_file(oldest)?; }
        for n in (1..=2).rev() {
            let from = directory.join(format!("desktop-events.jsonl.{n}"));
            if from.exists() { fs::rename(from, directory.join(format!("desktop-events.jsonl.{}",n+1)))?; }
        }
        fs::rename(&file,directory.join("desktop-events.jsonl.1"))?;
    }
    let mut output = OpenOptions::new().create(true).append(true).open(file)?;
    writeln!(output,"{}",value)
}

pub fn write(app: &tauri::AppHandle, event: &str, data: Value) {
    if let (Ok(directory), Ok(_guard)) = (app.path().app_log_dir(), LOCK.lock()) {
        let _ = append(&directory, &entry(event, &data));
    }
}

#[tauri::command]
pub fn diagnostic_event(app: tauri::AppHandle, data: Value) -> Result<(), String> {
    let event = data["event"].as_str().unwrap_or("client.error");
    if !["client.error","http.failed","chat.submitted","chat.stream_open","chat.first_event","chat.stream_closed","chat.disconnected","chat.recovered","native.failed"].contains(&event) {
        return Err("Unsupported diagnostic event".into());
    }
    write(&app,event,data.clone());
    Ok(())
}

#[tauri::command]
pub fn diagnostic_read(app: tauri::AppHandle) -> Result<Value,String> {
    let directory = app.path().app_log_dir().map_err(|_|"无法读取本机日志目录")?;
    fs::create_dir_all(&directory).map_err(|_|"本机日志目录不可写")?;
    let _guard = LOCK.lock().map_err(|_|"本机日志暂不可用")?;
    let mut items = Vec::new();
    for suffix in ["", ".1", ".2", ".3"] {
        let path=directory.join(format!("desktop-events.jsonl{suffix}"));
        if !path.exists() {continue;}
        let mut file=fs::File::open(path).map_err(|_|"无法读取本机日志")?;
        let size=file.metadata().map_err(|_|"无法读取本机日志")?.len();
        let start=size.saturating_sub(2*1024*1024);
        file.seek(SeekFrom::Start(start)).map_err(|_|"无法读取本机日志")?;
        let mut bytes=Vec::new(); file.read_to_end(&mut bytes).map_err(|_|"无法读取本机日志")?;
        for (n,line) in String::from_utf8_lossy(&bytes).lines().enumerate() {
            if start>0 && n==0 {continue;}
            if let Ok(value)=serde_json::from_str::<Value>(line) {
                if value["timestamp"].is_string() && value["event"].is_string() && value["fields"].is_object() && value["level"].is_string() {
                    items.push(value);
                }
            }
        }
    }
    items.sort_by(|a,b|b["timestamp"].as_str().cmp(&a["timestamp"].as_str()));
    let truncated=items.len()>500; items.truncate(500);
    Ok(json!({"items":items,"truncated":truncated,"storage_available":true,"storage_error":null}))
}

#[tauri::command]
pub fn diagnostic_export(app: tauri::AppHandle, items: Vec<Value>) -> Result<String,String> {
    if items.len()>500 {return Err("最多导出 500 条日志".into());}
    let directory=app.path().app_log_dir().map_err(|_|"无法读取本机日志目录")?;
    fs::create_dir_all(&directory).map_err(|_|"日志目录不可写")?;
    let name=format!("diagnostics-export-{}.json",SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis());
    let path=directory.join(name);
    let bytes=serde_json::to_vec_pretty(&json!({"exported_at":timestamp(),"items":items})).map_err(|_|"导出内容无效")?;
    if bytes.len()>8*1024*1024 {return Err("导出内容过大，请缩小范围".into());}
    fs::write(&path,bytes).map_err(|_|"无法保存导出文件")?;
    Ok(path.to_string_lossy().into_owned())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn sensitive_fields_and_query_strings_are_never_written() {
        let e=entry("native.failed",&json!({"trace_id":"abc-123","status":503,"path":"/api/tasks?secret=abc","api_key":"sk-private","body":{"password":"private"}}));
        let s=e.to_string();
        assert!(!s.contains("sk-private") && !s.contains("password") && !s.contains("secret="));
        assert_eq!(e["fields"]["path"],"/api/tasks");
        assert_eq!(e["trace_id"],"abc-123");
    }
    #[test]
    fn timestamp_is_rfc3339_utc_shape() {
        let s=timestamp();assert_eq!(s.len(),24);assert!(s.ends_with('Z'));assert_eq!(&s[10..11],"T");
    }
}
