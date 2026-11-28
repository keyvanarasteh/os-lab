//! Control API request/response types and routing helpers.
//!
//! The HTTP surface is deliberately small and JSON-only; `protocol` is kept free of
//! runtime dependencies so it can be unit tested without opening windows.

use serde::{Deserialize, Serialize};

pub const DEFAULT_PORT: u16 = 5077;

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "lowercase")]
pub enum Viewport {
    #[default]
    Responsive,
    Mobile,
    Tablet,
    Desktop,
}

impl Viewport {
    pub fn as_str(self) -> &'static str {
        match self {
            Viewport::Responsive => "responsive",
            Viewport::Mobile => "mobile",
            Viewport::Tablet => "tablet",
            Viewport::Desktop => "desktop",
        }
    }

    /// Logical size presets, mirroring common emulation targets.
    pub fn logical_size(self) -> (f64, f64) {
        match self {
            Viewport::Responsive => (1024.0, 720.0),
            Viewport::Mobile => (390.0, 844.0),
            Viewport::Tablet => (820.0, 1180.0),
            Viewport::Desktop => (1440.0, 900.0),
        }
    }
}

#[derive(Debug, Clone, Deserialize)]
pub struct OpenWindowRequest {
    pub url: String,
    #[serde(default = "default_profile")]
    pub profile: String,
    pub user_agent: Option<String>,
    #[serde(default)]
    pub viewport: Viewport,
    /// Record fetch/XHR request and response bodies (clipped) in this window.
    #[serde(default)]
    pub capture_bodies: bool,
    /// Enable the platform web inspector for this window.
    #[serde(default)]
    pub devtools: bool,
}

fn default_profile() -> String {
    "default".to_string()
}

#[derive(Debug, Clone, Deserialize)]
pub struct NavigateRequest {
    pub url: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct EvalRequest {
    pub code: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct InjectionRequest {
    pub name: String,
    pub code: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct ProfileRequest {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub ephemeral: bool,
}

/// A click forwarded from the preview, as fractions of the page's viewport.
#[derive(Debug, Clone, Copy, Deserialize)]
pub struct ClickRequest {
    pub x: f64,
    pub y: f64,
}

impl ClickRequest {
    pub fn validate(self) -> Result<Self, String> {
        let inside = |value: f64| (0.0..=1.0).contains(&value);
        if inside(self.x) && inside(self.y) {
            Ok(self)
        } else {
            Err("click x and y must be between 0 and 1".to_string())
        }
    }
}

#[derive(Debug, Clone, Deserialize)]
pub struct ToggleRequest {
    pub enabled: bool,
}

/// Upper bound on cookies accepted by one import.
pub const MAX_IMPORT_COOKIES: usize = 500;

/// One cookie from a user-exported file. Both `httpOnly` and `http_only` are read.
#[derive(Debug, Clone, Deserialize)]
pub struct CookieSpec {
    pub name: String,
    pub value: String,
    pub domain: String,
    #[serde(default = "default_cookie_path")]
    pub path: String,
    #[serde(default)]
    pub secure: bool,
    #[serde(default, alias = "httpOnly")]
    pub http_only: bool,
    /// Expiry in seconds since the epoch; absent means a session cookie.
    #[serde(default, alias = "expirationDate")]
    pub expires: Option<f64>,
}

fn default_cookie_path() -> String {
    "/".to_string()
}

#[derive(Debug, Clone, Deserialize)]
pub struct CookieImportRequest {
    pub cookies: Vec<CookieSpec>,
}

impl CookieImportRequest {
    pub fn validate(self) -> Result<Vec<CookieSpec>, String> {
        if self.cookies.is_empty() || self.cookies.len() > MAX_IMPORT_COOKIES {
            return Err(format!("import between 1 and {MAX_IMPORT_COOKIES} cookies"));
        }
        if self
            .cookies
            .iter()
            .any(|cookie| cookie.name.is_empty() || cookie.domain.is_empty())
        {
            return Err("every cookie needs a name and a domain".to_string());
        }
        Ok(self.cookies)
    }
}

/// Profile ids name a folder on disk, so only a safe alphabet is accepted.
pub fn valid_profile_id(id: &str) -> bool {
    (1..=64).contains(&id.len())
        && id
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

/// Logical viewport bounds: tiny windows break pages, huge ones break the host.
pub const MIN_VIEWPORT: u32 = 200;
pub const MAX_VIEWPORT: u32 = 4000;

#[derive(Debug, Clone, Deserialize, Default)]
pub struct ViewportRequest {
    pub viewport: Option<Viewport>,
    pub width: Option<u32>,
    pub height: Option<u32>,
}

impl ViewportRequest {
    /// Resolve to `(label, width, height)`. An explicit width+height pair wins
    /// over the preset; half a pair is refused instead of guessed.
    pub fn resolve(self) -> Result<(String, f64, f64), String> {
        match (self.width, self.height) {
            (Some(width), Some(height)) => {
                let width = width.clamp(MIN_VIEWPORT, MAX_VIEWPORT);
                let height = height.clamp(MIN_VIEWPORT, MAX_VIEWPORT);
                Ok(("custom".to_string(), width as f64, height as f64))
            }
            (Some(_), None) | (None, Some(_)) => {
                Err("resize needs both width and height".to_string())
            }
            (None, None) => {
                let preset = self.viewport.unwrap_or_default();
                let (width, height) = preset.logical_size();
                Ok((preset.as_str().to_string(), width, height))
            }
        }
    }
}

/// A parsed control-API route. `parse_route` is the single place that maps
/// `METHOD /path` onto an action, so handlers stay thin.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Route {
    Health,
    Overview,
    Windows,
    WindowAction { id: u64, action: WindowAction },
    WindowViewport { id: u64 },
    WindowScreenshot { id: u64 },
    WindowDelete { id: u64 },
    Injections,
    InjectionDelete { id: String },
    InjectionToggle { id: String },
    Events,
    Profiles,
    ProfileDelete { id: String },
    EngineStop,
    Unknown,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum WindowAction {
    Navigate,
    Eval,
    Click,
    Cookies,
    ImportCookies,
    Storage,
    Reload,
    Back,
    Forward,
    Resize,
}

pub fn parse_route(method: &str, path: &str) -> Route {
    let segments: Vec<&str> = path.trim_matches('/').split('/').collect();
    match (method, segments.as_slice()) {
        ("GET", ["healthz"]) => Route::Health,
        ("GET", ["api", "web", "overview"]) => Route::Overview,
        ("GET", ["api", "web", "windows"]) => Route::Windows,
        ("POST", ["api", "web", "windows"]) => Route::Windows,
        ("DELETE", ["api", "web", "windows", id]) => id
            .parse()
            .map(|id| Route::WindowDelete { id })
            .unwrap_or(Route::Unknown),
        ("POST", ["api", "web", "windows", id, "viewport"]) => id
            .parse()
            .ok()
            .map(|id| Route::WindowViewport { id })
            .unwrap_or(Route::Unknown),
        ("GET", ["api", "web", "windows", id, "screenshot"]) => id
            .parse()
            .ok()
            .map(|id| Route::WindowScreenshot { id })
            .unwrap_or(Route::Unknown),
        ("POST", ["api", "web", "windows", id, "cookies", "import"]) => id
            .parse()
            .map(|id| Route::WindowAction {
                id,
                action: WindowAction::ImportCookies,
            })
            .unwrap_or(Route::Unknown),
        ("POST", ["api", "web", "windows", id, action]) => {
            let Some(id) = id.parse().ok() else {
                return Route::Unknown;
            };
            let action = match *action {
                "navigate" => WindowAction::Navigate,
                "eval" => WindowAction::Eval,
                "click" => WindowAction::Click,
                "cookies" => WindowAction::Cookies,
                "storage" => WindowAction::Storage,
                "reload" => WindowAction::Reload,
                "back" => WindowAction::Back,
                "forward" => WindowAction::Forward,
                _ => return Route::Unknown,
            };
            Route::WindowAction { id, action }
        }
        ("GET", ["api", "web", "injections"]) | ("POST", ["api", "web", "injections"]) => {
            Route::Injections
        }
        ("DELETE", ["api", "web", "injections", id]) => Route::InjectionDelete {
            id: (*id).to_string(),
        },
        ("POST", ["api", "web", "injections", id, "toggle"]) => Route::InjectionToggle {
            id: (*id).to_string(),
        },
        ("DELETE", ["api", "web", "profiles", id]) => Route::ProfileDelete {
            id: (*id).to_string(),
        },
        ("GET", ["api", "web", "events"]) => Route::Events,
        ("GET", ["api", "web", "profiles"]) | ("POST", ["api", "web", "profiles"]) => {
            Route::Profiles
        }
        ("POST", ["api", "web", "engine", "stop"]) => Route::EngineStop,
        _ => Route::Unknown,
    }
}

/// Normalises a user-supplied address into a loadable URL, mirroring the console's
/// behaviour: bare hosts get `https://`.
pub fn normalize_url(input: &str) -> Result<String, String> {
    let trimmed = input.trim();
    if trimmed.is_empty() {
        return Err("url must not be empty".to_string());
    }
    if trimmed.contains("://") {
        return Ok(trimmed.to_string());
    }
    if trimmed.starts_with("about:") || trimmed.starts_with("data:") || trimmed.starts_with("file:")
    {
        return Ok(trimmed.to_string());
    }
    Ok(format!("https://{trimmed}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn new_routes_parse() {
        assert_eq!(
            parse_route("POST", "/api/web/windows/2/cookies/import"),
            Route::WindowAction {
                id: 2,
                action: WindowAction::ImportCookies
            }
        );
        assert_eq!(
            parse_route("POST", "/api/web/windows/2/click"),
            Route::WindowAction {
                id: 2,
                action: WindowAction::Click
            }
        );
        assert_eq!(
            parse_route("POST", "/api/web/injections/inj-1/toggle"),
            Route::InjectionToggle { id: "inj-1".into() }
        );
        assert_eq!(
            parse_route("DELETE", "/api/web/profiles/work"),
            Route::ProfileDelete { id: "work".into() }
        );
    }

    #[test]
    fn clicks_profiles_and_imports_are_validated() {
        assert!(ClickRequest { x: 0.0, y: 1.0 }.validate().is_ok());
        for (x, y) in [(-0.1, 0.5), (0.5, 1.1), (f64::NAN, 0.5)] {
            assert!(ClickRequest { x, y }.validate().is_err());
        }
        assert!(valid_profile_id("work-2_a"));
        for id in ["", "a.b", "../x", "a b", &"a".repeat(65)] {
            assert!(!valid_profile_id(id), "{id}");
        }
        let request: CookieImportRequest = serde_json::from_str(
            r#"{"cookies":[{"name":"s","value":"1","domain":"a.lab","httpOnly":true,"expirationDate":10.5}]}"#,
        )
        .unwrap();
        let cookies = request.validate().unwrap();
        assert!(cookies[0].http_only);
        assert_eq!(cookies[0].path, "/");
        assert_eq!(cookies[0].expires, Some(10.5));
        assert!(CookieImportRequest { cookies: vec![] }.validate().is_err());
    }

    #[test]
    fn routes_map_to_actions() {
        assert_eq!(parse_route("GET", "/healthz"), Route::Health);
        assert_eq!(parse_route("GET", "/api/web/overview"), Route::Overview);
        assert_eq!(parse_route("POST", "/api/web/windows"), Route::Windows);
        assert_eq!(
            parse_route("DELETE", "/api/web/windows/3"),
            Route::WindowDelete { id: 3 }
        );
        assert_eq!(
            parse_route("POST", "/api/web/windows/3/eval"),
            Route::WindowAction {
                id: 3,
                action: WindowAction::Eval
            }
        );
        assert_eq!(parse_route("GET", "/api/web/events"), Route::Events);
        assert_eq!(parse_route("GET", "/nope"), Route::Unknown);
        assert_eq!(
            parse_route("POST", "/api/web/windows/x/eval"),
            Route::Unknown
        );
    }

    #[test]
    fn normalization_adds_scheme() {
        assert_eq!(normalize_url("example.com").unwrap(), "https://example.com");
        assert_eq!(
            normalize_url("http://example.com").unwrap(),
            "http://example.com"
        );
        assert_eq!(normalize_url("about:blank").unwrap(), "about:blank");
        assert!(normalize_url("   ").is_err());
    }

    #[test]
    fn viewport_presets_have_sizes() {
        assert_eq!(Viewport::Mobile.logical_size(), (390.0, 844.0));
        assert_eq!(Viewport::default(), Viewport::Responsive);
    }

    #[test]
    fn open_request_defaults() {
        let request: OpenWindowRequest = serde_json::from_str(r#"{"url":"example.com"}"#).unwrap();
        assert_eq!(request.profile, "default");
        assert_eq!(request.viewport, Viewport::Responsive);
        assert!(request.user_agent.is_none());
    }

    #[test]
    fn preview_routes_map_to_actions() {
        assert_eq!(
            parse_route("GET", "/api/web/windows/7/screenshot"),
            Route::WindowScreenshot { id: 7 }
        );
        assert_eq!(
            parse_route("POST", "/api/web/windows/7/viewport"),
            Route::WindowViewport { id: 7 }
        );
        assert_eq!(
            parse_route("GET", "/api/web/windows/x/screenshot"),
            Route::Unknown
        );
        assert_eq!(
            parse_route("POST", "/api/web/windows/7/resize"),
            Route::Unknown
        );
    }

    #[test]
    fn viewport_requests_resolve_labels_and_sizes() {
        let (label, width, height) = ViewportRequest::default().resolve().unwrap();
        assert_eq!(
            (label.as_str(), width, height),
            ("responsive", 1024.0, 720.0)
        );
        let (label, width, height) = ViewportRequest {
            viewport: Some(Viewport::Mobile),
            width: None,
            height: None,
        }
        .resolve()
        .unwrap();
        assert_eq!((label.as_str(), width, height), ("mobile", 390.0, 844.0));
        let (label, width, height) = ViewportRequest {
            viewport: None,
            width: Some(10_000),
            height: Some(390),
        }
        .resolve()
        .unwrap();
        assert_eq!((label.as_str(), width, height), ("custom", 4000.0, 390.0));
        let error = ViewportRequest {
            viewport: None,
            width: Some(390),
            height: None,
        }
        .resolve()
        .unwrap_err();
        assert_eq!(error, "resize needs both width and height");
    }
}
