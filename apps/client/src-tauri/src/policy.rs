pub fn valid_route(path: &str) -> bool {
    let route = path.split('?').next().unwrap_or_default();
    route.starts_with("/api/")
        && route[5..].split('/').all(|part| {
            !part.is_empty()
                && part
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
        })
        && !path.contains(['#', '\\'])
        && !path.chars().any(char::is_control)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn accepts_api_paths_and_queries() {
        assert!(valid_route("/api/session"));
        assert!(valid_route("/api/notifications?after=2026-11-24T00%3A00"));
    }
    #[test]
    fn confines_requests_to_api() {
        for path in [
            "https://example.org/api/session",
            "//example.org/api",
            "/api/../admin",
            "/api/%2e%2e/admin",
            "/api/tasks\\x",
            "/api/a#b",
            "/admin",
            "/api/x\ny",
        ] {
            assert!(!valid_route(path), "{path}");
        }
    }
}
