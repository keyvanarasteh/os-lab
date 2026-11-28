//! Main-thread application: owns the tao event loop, the wry windows and every
//! webview. Windows are only ever created or touched inside the event loop, while
//! the control HTTP thread talks to it through `EventLoopProxy` commands.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::mpsc::Sender;
use std::sync::{Arc, Mutex};

use serde_json::json;
use tao::event::WindowEvent;
use tao::event_loop::{ControlFlow, EventLoopWindowTarget};
use tao::window::{Window, WindowBuilder, WindowId};
use wry::{NewWindowResponse, PageLoadEvent, WebContext, WebView, WebViewBuilder};

use crate::bootstrap;
use crate::capture::{self, CaptureSlot};
use crate::protocol::{
    normalize_url, valid_profile_id, CookieImportRequest, CookieSpec, OpenWindowRequest,
    WindowAction,
};
use crate::state::{SharedState, WindowMeta};

/// A command from the control HTTP thread into the main-thread event loop.
#[derive(Debug)]
pub enum UserEvent {
    Open {
        request: OpenWindowRequest,
        reply: Sender<Result<u64, String>>,
    },
    Close {
        id: u64,
        reply: Sender<Result<bool, String>>,
    },
    Window {
        id: u64,
        action: WindowAction,
        argument: Option<String>,
        reply: Sender<Result<serde_json::Value, String>>,
    },
    /// Evaluate a newly registered injection in every open window.
    Inject {
        code: String,
    },
    Screenshot {
        id: u64,
        slot: CaptureSlot,
        done: Sender<()>,
    },
    Shutdown,
}

pub struct App {
    pub state: Arc<Mutex<SharedState>>,
    pub data_root: PathBuf,
    windows: HashMap<u64, WindowHandle>,
}

struct WindowHandle {
    #[allow(dead_code)]
    window: Window,
    webview: WebView,
    /// wry requires the web context to outlive the webview it built.
    _web_context: Option<WebContext>,
}

impl App {
    pub fn new(state: Arc<Mutex<SharedState>>, data_root: PathBuf) -> Self {
        Self {
            state,
            data_root,
            windows: HashMap::new(),
        }
    }

    fn log_event(&self, window_id: Option<u64>, kind: &str, payload: serde_json::Value) {
        self.state
            .lock()
            .expect("engine state poisoned")
            .push_event(window_id, kind, payload);
    }

    pub fn handle_user_event(
        &mut self,
        event: UserEvent,
        window_target: &EventLoopWindowTarget<UserEvent>,
        control_flow: &mut ControlFlow,
    ) {
        match event {
            UserEvent::Open { request, reply } => self.open_window(request, reply, window_target),
            UserEvent::Close { id, reply } => {
                let removed = self.remove_window(id, "closed by console");
                let _ = reply.send(if removed {
                    Ok(true)
                } else {
                    Err(format!("unknown window: {id}"))
                });
            }
            UserEvent::Window {
                id,
                action,
                argument,
                reply,
            } => {
                let _ = reply.send(self.run_window_action(id, &action, argument.as_deref()));
            }
            UserEvent::Inject { code } => self.inject_open_windows(&code),
            UserEvent::Screenshot { id, slot, done } => {
                self.begin_screenshot(id, slot, done);
            }
            UserEvent::Shutdown => {
                self.log_event(None, "engine", json!({ "message": "shutdown requested" }));
                *control_flow = ControlFlow::Exit;
            }
        }
    }

    pub fn handle_window_event(&mut self, window_id: WindowId, event: WindowEvent) {
        if let WindowEvent::CloseRequested = event {
            let id = self
                .windows
                .iter()
                .find(|(_, handle)| handle.window.id() == window_id)
                .map(|(id, _)| *id);
            if let Some(id) = id {
                self.remove_window(id, "user closed the window");
            }
            // Keep serving even when the last window is gone.
        }
    }

    fn remove_window(&mut self, id: u64, reason: &str) -> bool {
        let removed = self.windows.remove(&id).is_some();
        if removed {
            self.state
                .lock()
                .expect("engine state poisoned")
                .windows
                .remove(&id);
            self.log_event(Some(id), "window-closed", json!({ "reason": reason }));
        }
        removed
    }

    fn open_window(
        &mut self,
        request: OpenWindowRequest,
        reply: Sender<Result<u64, String>>,
        window_target: &EventLoopWindowTarget<UserEvent>,
    ) {
        let url = match normalize_url(&request.url) {
            Ok(url) => url,
            Err(error) => {
                let _ = reply.send(Err(error));
                return;
            }
        };
        if !valid_profile_id(&request.profile) {
            let _ = reply.send(Err(
                "profile id: 1-64 letters, digits, '-' or '_'".to_string()
            ));
            return;
        }
        let (id, injections, ephemeral) = {
            let mut state = self.state.lock().expect("engine state poisoned");
            let ephemeral = request.profile == "ephemeral"
                || state
                    .profiles
                    .iter()
                    .any(|profile| profile.id == request.profile && profile.ephemeral);
            let id = state.allocate_window_id();
            (id, state.enabled_injections(), ephemeral)
        };

        let (width, height) = request.viewport.logical_size();
        let window = match WindowBuilder::new()
            .with_title(format!("Web Lab — window {id}"))
            .with_inner_size(tao::dpi::LogicalSize::new(width, height))
            .build(window_target)
        {
            Ok(window) => window,
            Err(error) => {
                let _ = reply.send(Err(format!("failed to create window: {error}")));
                return;
            }
        };

        // Named persistent profiles get their own data directory (Linux, Windows) or
        // their own WebKit data store (macOS 14+). Ephemeral ones run incognito.
        let mut web_context = None;
        if !ephemeral {
            let directory = self.data_root.join("profiles").join(&request.profile);
            if let Err(error) = std::fs::create_dir_all(&directory) {
                let _ = reply.send(Err(format!("failed to create profile directory: {error}")));
                return;
            }
            web_context = Some(WebContext::new(Some(directory)));
        }

        let downloads = self.data_root.join("downloads");
        if let Err(error) = std::fs::create_dir_all(&downloads) {
            let _ = reply.send(Err(format!("failed to create downloads folder: {error}")));
            return;
        }
        let popup_state = Arc::clone(&self.state);
        let download_state = Arc::clone(&self.state);
        let downloaded_state = Arc::clone(&self.state);
        let state = Arc::clone(&self.state);
        let navigation_state = Arc::clone(&self.state);
        let page_load_state = Arc::clone(&self.state);
        let ipc_window_id = id;
        let nav_window_id = id;

        let mut builder = match web_context.as_mut() {
            Some(context) => WebViewBuilder::new_with_web_context(context),
            None => WebViewBuilder::new(),
        };
        builder = builder
            .with_url(&url)
            .with_incognito(ephemeral)
            .with_devtools(request.devtools)
            .with_initialization_script(bootstrap::bootstrap_script(request.capture_bodies))
            .with_new_window_req_handler(move |target, _features| {
                let allowed = popup_allowed(&target);
                popup_state
                    .lock()
                    .expect("engine state poisoned")
                    .push_event(Some(id), "popup", json!({ "url": target, "allowed": allowed }));
                // The platform opens the popup, which keeps `window.opener` working.
                if allowed {
                    NewWindowResponse::Allow
                } else {
                    NewWindowResponse::Deny
                }
            })
            .with_download_started_handler(move |url, destination| {
                let suggested = destination
                    .file_name()
                    .map(|name| name.to_string_lossy().into_owned())
                    .unwrap_or_default();
                *destination = downloads.join(download_name(crate::state::now_ms(), &suggested));
                download_state
                    .lock()
                    .expect("engine state poisoned")
                    .push_event(
                        Some(id),
                        "download",
                        json!({ "phase": "started", "url": url, "path": destination.display().to_string() }),
                    );
                true
            })
            .with_download_completed_handler(move |url, _path, success| {
                downloaded_state
                    .lock()
                    .expect("engine state poisoned")
                    .push_event(
                        Some(id),
                        "download",
                        json!({ "phase": "finished", "url": url, "success": success }),
                    );
            })
            .with_ipc_handler(move |request| {
                let body = request.into_body();
                let message = parse_bridge_message(&body);
                let mut state = state.lock().expect("engine state poisoned");
                match message {
                    Some((kind, payload)) => {
                        state.push_event(Some(ipc_window_id), &kind, payload);
                    }
                    None => {
                        state.push_event(Some(ipc_window_id), "bridge", json!({ "raw": body }));
                    }
                }
            })
            .with_navigation_handler(move |target| {
                navigation_state
                    .lock()
                    .expect("engine state poisoned")
                    .push_event(Some(nav_window_id), "navigation", json!({ "url": target }));
                true
            })
            .with_on_page_load_handler(move |event: PageLoadEvent, url: String| {
                let phase = match event {
                    PageLoadEvent::Started => "started",
                    PageLoadEvent::Finished => "finished",
                };
                let mut state = page_load_state.lock().expect("engine state poisoned");
                if let Some(meta) = state.windows.get_mut(&id) {
                    meta.url = url.clone();
                }
                state.push_event(Some(id), "page-load", json!({ "phase": phase, "url": url }));
            });

        // Registered injections run after the bootstrap and before any page script.
        for code in injections {
            builder = builder.with_initialization_script(code);
        }
        #[cfg(target_os = "macos")]
        if !ephemeral && request.profile != "default" {
            use wry::WebViewBuilderExtDarwin;
            builder = builder.with_data_store_identifier(data_store_identifier(&request.profile));
        }

        if let Some(user_agent) = request.user_agent.as_ref() {
            builder = builder.with_user_agent(user_agent.clone());
        }

        let webview = match builder.build(&window) {
            Ok(webview) => webview,
            Err(error) => {
                let _ = reply.send(Err(format!("failed to create webview: {error}")));
                return;
            }
        };

        let (meta_width, meta_height) = request.viewport.logical_size();
        let meta = WindowMeta {
            id,
            url,
            profile: request.profile,
            user_agent: request.user_agent,
            viewport: request.viewport.as_str().to_string(),
            size: [meta_width as u32, meta_height as u32],
            created_at: crate::state::now_ms(),
        };
        self.log_event(
            Some(id),
            "window-opened",
            json!({ "url": meta.url, "profile": meta.profile, "viewport": meta.viewport }),
        );
        self.state
            .lock()
            .expect("engine state poisoned")
            .windows
            .insert(id, meta);
        self.windows.insert(
            id,
            WindowHandle {
                window,
                webview,
                _web_context: web_context,
            },
        );
        let _ = reply.send(Ok(id));
    }

    /// Ask the platform webview for a snapshot. The completion fills `slot` and
    /// pings `done` later on this same loop, so this thread never blocks.
    fn begin_screenshot(&mut self, id: u64, slot: CaptureSlot, done: std::sync::mpsc::Sender<()>) {
        let Some(handle) = self.windows.get(&id) else {
            *slot.lock().expect("capture slot poisoned") =
                Some(Err(format!("unknown window: {id}")));
            let _ = done.send(());
            return;
        };
        capture::begin_webview_jpeg(&handle.webview, slot, done);
    }

    fn inject_open_windows(&self, code: &str) {
        for (id, handle) in &self.windows {
            if let Err(error) = handle.webview.evaluate_script(code) {
                self.log_event(
                    Some(*id),
                    "error",
                    json!({ "injection": error.to_string() }),
                );
            }
        }
    }

    fn run_window_action(
        &mut self,
        id: u64,
        action: &WindowAction,
        argument: Option<&str>,
    ) -> Result<serde_json::Value, String> {
        if let WindowAction::Resize = action {
            self.run_resize(id, argument)?;
            return Ok(json!({}));
        }
        let Some(handle) = self.windows.get(&id) else {
            return Err(format!("unknown window: {id}"));
        };
        let failed = |error: wry::Error| format!("window action failed: {error}");
        // Script results arrive later as events; the caller matches them by this id.
        let script = |prefix: &str, build: &dyn Fn(&str) -> String| {
            let eval_id = format!("{prefix}-{}", crate::state::now_ms());
            self.log_event(Some(id), "eval-request", json!({ "evalId": eval_id }));
            handle
                .webview
                .evaluate_script(&build(&eval_id))
                .map_err(failed)?;
            Ok(json!({ "evalId": eval_id }))
        };
        match (action, argument) {
            (WindowAction::Navigate, Some(url)) => {
                handle
                    .webview
                    .load_url(&normalize_url(url)?)
                    .map_err(failed)?;
            }
            (WindowAction::Navigate, None) => return Err("navigate needs a url".to_string()),
            (WindowAction::Eval, Some(code)) => {
                return script("ev", &|eval_id| bootstrap::eval_wrapper(eval_id, code));
            }
            (WindowAction::Eval, None) => return Err("eval needs code".to_string()),
            (WindowAction::Click, Some(point)) => {
                let [x, y]: [f64; 2] =
                    serde_json::from_str(point).map_err(|error| error.to_string())?;
                return script("cl", &|eval_id| bootstrap::click_script(eval_id, x, y));
            }
            (WindowAction::Click, None) => return Err("click needs a point".to_string()),
            (WindowAction::Cookies, _) => {
                // The native cookie store, so HttpOnly cookies are included.
                let cookies: Vec<serde_json::Value> = handle
                    .webview
                    .cookies()
                    .map_err(failed)?
                    .iter()
                    .map(cookie_json)
                    .collect();
                for cookie in &cookies {
                    self.log_event(Some(id), "cookie", cookie.clone());
                }
                return Ok(json!({ "cookies": cookies }));
            }
            (WindowAction::ImportCookies, Some(body)) => {
                let cookies = serde_json::from_str::<CookieImportRequest>(body)
                    .map_err(|error| error.to_string())?
                    .validate()?;
                for spec in &cookies {
                    handle
                        .webview
                        .set_cookie(&build_cookie(spec))
                        .map_err(failed)?;
                }
                self.log_event(
                    Some(id),
                    "cookies-imported",
                    json!({ "count": cookies.len() }),
                );
                return Ok(json!({ "imported": cookies.len() }));
            }
            (WindowAction::ImportCookies, None) => return Err("import needs cookies".to_string()),
            (WindowAction::Storage, _) => {
                return script("st", &|eval_id| bootstrap::storage_reader(eval_id));
            }
            (WindowAction::Reload, _) => {
                let url = self
                    .state
                    .lock()
                    .expect("engine state poisoned")
                    .windows
                    .get(&id)
                    .map(|meta| meta.url.clone());
                if let Some(url) = url {
                    handle.webview.load_url(&url).map_err(failed)?;
                }
            }
            (WindowAction::Back, _) => handle
                .webview
                .evaluate_script("history.back();")
                .map_err(failed)?,
            (WindowAction::Forward, _) => handle
                .webview
                .evaluate_script("history.forward();")
                .map_err(failed)?,
            // Resize is handled above with its own early return.
            (WindowAction::Resize, _) => {}
        }
        Ok(json!({}))
    }

    /// Resize the window and record the new logical size. The server already
    /// resolved and clamped the request; this only applies it.
    fn run_resize(&mut self, id: u64, argument: Option<&str>) -> Result<(), String> {
        let parsed: serde_json::Value = match argument.map(serde_json::from_str) {
            Some(Ok(value)) => value,
            _ => return Err("resize needs width and height".to_string()),
        };
        let (Some(width), Some(height)) = (
            parsed.get("width").and_then(|value| value.as_u64()),
            parsed.get("height").and_then(|value| value.as_u64()),
        ) else {
            return Err("resize needs width and height".to_string());
        };
        let (Ok(width), Ok(height)) = (u32::try_from(width), u32::try_from(height)) else {
            return Err("resize dimensions are out of range".to_string());
        };
        let label = parsed
            .get("viewport")
            .and_then(|value| value.as_str())
            .unwrap_or("custom")
            .to_string();
        let Some(handle) = self.windows.get(&id) else {
            return Err(format!("unknown window: {id}"));
        };
        handle.window.set_inner_size(tao::dpi::LogicalSize::new(
            f64::from(width),
            f64::from(height),
        ));
        {
            let mut state = self.state.lock().expect("engine state poisoned");
            if let Some(meta) = state.windows.get_mut(&id) {
                meta.size = [width, height];
                meta.viewport = label.clone();
            }
        }
        self.log_event(
            Some(id),
            "viewport-changed",
            json!({ "viewport": label, "size": [width, height] }),
        );
        Ok(())
    }
}

/// Bridge messages are `{type, payload}` JSON; page-visible kinds are passed through
/// as events.
fn parse_bridge_message(body: &str) -> Option<(String, serde_json::Value)> {
    let parsed: serde_json::Value = serde_json::from_str(body).ok()?;
    let kind = parsed.get("type")?.as_str()?.to_string();
    let payload = parsed
        .get("payload")
        .cloned()
        .unwrap_or(serde_json::Value::Null);
    Some((kind, payload))
}

/// Popups may load web pages and blank documents, never local or custom schemes.
fn popup_allowed(url: &str) -> bool {
    let lower = url.to_ascii_lowercase();
    ["http://", "https://", "about:"]
        .iter()
        .any(|scheme| lower.starts_with(scheme))
        || lower.is_empty()
}

/// A safe, unique file name for a download: the page chooses only a cleaned suffix.
fn download_name(now: u64, suggested: &str) -> String {
    let cleaned: String = suggested
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_') {
                c
            } else {
                '_'
            }
        })
        .take(100)
        .collect();
    let cleaned = cleaned.trim_start_matches('.');
    let cleaned = if cleaned.is_empty() {
        "download"
    } else {
        cleaned
    };
    format!("{now}-{cleaned}")
}

/// A stable 16-byte WebKit data store id for a profile (two FNV-1a hashes).
#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
fn data_store_identifier(profile: &str) -> [u8; 16] {
    let hash = |seed: u8| {
        std::iter::once(seed)
            .chain(profile.bytes())
            .fold(0xcbf2_9ce4_8422_2325_u64, |hash, byte| {
                (hash ^ u64::from(byte)).wrapping_mul(0x0100_0000_01b3)
            })
    };
    let mut identifier = [0u8; 16];
    identifier[..8].copy_from_slice(&hash(1).to_be_bytes());
    identifier[8..].copy_from_slice(&hash(2).to_be_bytes());
    identifier
}

fn cookie_json(cookie: &wry::cookie::Cookie<'_>) -> serde_json::Value {
    json!({
        "name": cookie.name(),
        "value": cookie.value(),
        "domain": cookie.domain(),
        "path": cookie.path(),
        "secure": cookie.secure().unwrap_or(false),
        "httpOnly": cookie.http_only().unwrap_or(false),
        "expires": cookie.expires_datetime().map(|time| time.unix_timestamp()),
    })
}

fn build_cookie(spec: &CookieSpec) -> wry::cookie::Cookie<'static> {
    let mut builder = wry::cookie::Cookie::build((spec.name.clone(), spec.value.clone()))
        .domain(spec.domain.clone())
        .path(spec.path.clone())
        .secure(spec.secure)
        .http_only(spec.http_only);
    if let Some(expiry) = spec.expires.and_then(|seconds| {
        wry::cookie::time::OffsetDateTime::from_unix_timestamp(seconds as i64).ok()
    }) {
        builder = builder.expires(expiry);
    }
    builder.build()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn popups_are_limited_to_web_schemes() {
        for url in ["https://a.lab/x", "HTTP://a.lab", "about:blank", ""] {
            assert!(popup_allowed(url), "{url}");
        }
        for url in ["file:///etc/passwd", "javascript:alert(1)", "oslab://x"] {
            assert!(!popup_allowed(url), "{url}");
        }
    }

    #[test]
    fn download_names_cannot_escape_the_folder() {
        assert_eq!(download_name(7, "../../.ssh/key"), "7-_.._.ssh_key");
        assert_eq!(download_name(7, ""), "7-download");
        assert_eq!(download_name(7, ".."), "7-download");
        assert!(!download_name(7, "a/b\\c").contains(['/', '\\']));
    }

    #[test]
    fn data_store_identifiers_are_stable_and_distinct() {
        assert_eq!(data_store_identifier("work"), data_store_identifier("work"));
        assert_ne!(data_store_identifier("work"), data_store_identifier("home"));
    }

    #[test]
    fn imported_cookies_keep_their_flags() {
        let cookie = build_cookie(&CookieSpec {
            name: "s".into(),
            value: "1".into(),
            domain: "a.lab".into(),
            path: "/".into(),
            secure: true,
            http_only: true,
            expires: Some(2_000_000_000.0),
        });
        let value = cookie_json(&cookie);
        assert_eq!(value["httpOnly"], true);
        assert_eq!(value["expires"], 2_000_000_000_i64);
    }
}
