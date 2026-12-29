use crate::sidecar::{allowed_origins, LaunchMode};
use tauri::Url;

// Compare the authority as well as the scheme. The tauri: scheme has an opaque
// URL origin, so comparing origin() alone would also admit unrelated hosts.
pub fn allowed(url: &Url, mode: LaunchMode) -> bool {
    url.username().is_empty()
        && url.password().is_none()
        && allowed_origins(mode).iter().any(|origin| {
            Url::parse(origin).is_ok_and(|expected| {
                url.scheme() == expected.scheme()
                    && url.host() == expected.host()
                    && url.port() == expected.port()
            })
        })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn navigation_uses_only_the_desktop_origin_for_this_mode() {
        for mode in [LaunchMode::Development, LaunchMode::Packaged] {
            let origin = allowed_origins(mode)[0];
            assert!(allowed(
                &Url::parse(&format!("{origin}/laboratory?view=1")).unwrap(),
                mode
            ));
            for target in [
                "http://localhost:5174/",
                "http://localhost:5173.example.org/",
                "http://127.0.0.1:49152",
                "https://example.org",
                "tauri://other/",
                "file:///local",
                "data:text/plain,hello",
                "http://user@localhost:5173/",
            ] {
                if let Ok(url) = Url::parse(target) {
                    assert!(!allowed(&url, mode));
                }
            }
        }
        assert!(!allowed(
            &Url::parse("http://localhost:5173").unwrap(),
            LaunchMode::Packaged
        ));
    }
}
