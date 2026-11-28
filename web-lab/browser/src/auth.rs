//! Access control for the loopback control API.
//!
//! Binding to 127.0.0.1 keeps other machines out, but not other web pages: any page
//! in any browser on this host (including one loaded inside a lab window) can send
//! requests to a loopback port, and DNS rebinding can let it read the answers.
//! Three checks close that: the `Host` header must name this machine, requests that
//! carry a browser `Origin` are refused, and everything except `/healthz` needs the
//! per-run token that only local processes able to read the data directory know.

use std::io::Write;
use std::path::{Path, PathBuf};

/// Token length in random bytes (sent as twice as many hex characters).
const TOKEN_BYTES: usize = 32;

/// Why a request was refused: the HTTP status and a message for the caller.
#[derive(Debug, PartialEq, Eq)]
pub struct Refusal {
    pub status: u16,
    pub message: &'static str,
}

/// Where the token of the engine listening on `port` is kept.
pub fn token_path(data_root: &Path, port: u16) -> PathBuf {
    data_root.join(format!("engine-{port}.token"))
}

pub fn generate_token() -> Result<String, String> {
    let mut bytes = [0u8; TOKEN_BYTES];
    getrandom::fill(&mut bytes).map_err(|error| format!("no system randomness: {error}"))?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

/// Write the token readable by the owner only. A previous file is removed first so
/// its permissions (or a symlink left in its place) are never reused.
pub fn write_token(path: &Path, token: &str) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    match std::fs::remove_file(path) {
        Ok(()) => {}
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
        Err(error) => return Err(error),
    }
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    options.open(path)?.write_all(token.as_bytes())
}

/// The headers the guard looks at, as received.
#[derive(Debug, Default)]
pub struct RequestHeaders<'a> {
    pub host: Option<&'a str>,
    pub origin: Option<&'a str>,
    pub authorization: Option<&'a str>,
}

/// Decide whether a request may reach the router.
pub fn authorize(
    path: &str,
    headers: &RequestHeaders<'_>,
    port: u16,
    token: &str,
) -> Result<(), Refusal> {
    let host_ok = headers.host.is_some_and(|host| {
        ["127.0.0.1", "localhost", "[::1]"]
            .iter()
            .any(|name| host.eq_ignore_ascii_case(&format!("{name}:{port}")))
    });
    if !host_ok {
        return Err(Refusal {
            status: 403,
            message: "forbidden host",
        });
    }
    // The console and the CLI are not browsers and never send an Origin.
    if headers.origin.is_some() {
        return Err(Refusal {
            status: 403,
            message: "browser requests are not accepted",
        });
    }
    if path == "/healthz" {
        return Ok(());
    }
    let presented = headers
        .authorization
        .and_then(|value| value.strip_prefix("Bearer "));
    if presented.is_some_and(|value| same_secret(value, token)) {
        Ok(())
    } else {
        Err(Refusal {
            status: 401,
            message: "missing or wrong engine token",
        })
    }
}

/// Compare without stopping at the first differing byte.
fn same_secret(left: &str, right: &str) -> bool {
    left.len() == right.len()
        && left
            .bytes()
            .zip(right.bytes())
            .fold(0u8, |difference, (a, b)| difference | (a ^ b))
            == 0
}

#[cfg(test)]
mod tests {
    use super::*;

    const TOKEN: &str = "secret-token";

    fn headers<'a>(
        host: Option<&'a str>,
        origin: Option<&'a str>,
        authorization: Option<&'a str>,
    ) -> RequestHeaders<'a> {
        RequestHeaders {
            host,
            origin,
            authorization,
        }
    }

    fn status(path: &str, request: RequestHeaders<'_>) -> u16 {
        authorize(path, &request, 5077, TOKEN).map_or_else(|refusal| refusal.status, |()| 200)
    }

    #[test]
    fn a_local_client_with_the_token_is_accepted() {
        for host in ["127.0.0.1:5077", "LocalHost:5077", "[::1]:5077"] {
            let request = headers(Some(host), None, Some("Bearer secret-token"));
            assert_eq!(status("/api/web/events", request), 200, "{host}");
        }
    }

    #[test]
    fn foreign_hosts_are_refused_even_with_the_token() {
        for host in [
            None,
            Some("evil.example:5077"),
            Some("127.0.0.1"),
            Some("127.0.0.1:80"),
            Some("127.0.0.1.evil.example:5077"),
        ] {
            let request = headers(host, None, Some("Bearer secret-token"));
            assert_eq!(status("/api/web/events", request), 403, "{host:?}");
        }
    }

    #[test]
    fn browser_origins_are_refused_even_with_the_token() {
        for origin in ["http://evil.example", "http://127.0.0.1:5077", "null"] {
            let request = headers(
                Some("127.0.0.1:5077"),
                Some(origin),
                Some("Bearer secret-token"),
            );
            assert_eq!(status("/api/web/injections", request), 403, "{origin}");
        }
    }

    #[test]
    fn the_api_needs_the_token_but_health_does_not() {
        for authorization in [None, Some("Bearer wrong"), Some("secret-token")] {
            let request = headers(Some("127.0.0.1:5077"), None, authorization);
            assert_eq!(status("/api/web/engine/stop", request), 401);
        }
        let request = headers(Some("127.0.0.1:5077"), None, None);
        assert_eq!(status("/healthz", request), 200);
    }

    #[test]
    fn tokens_are_random_and_private_on_disk() {
        let first = generate_token().unwrap();
        assert_eq!(first.len(), TOKEN_BYTES * 2);
        assert_ne!(first, generate_token().unwrap());
        let directory = std::env::temp_dir().join(format!("weblab-auth-{}", &first[..12]));
        let path = token_path(&directory, 5077);
        write_token(&path, "old").unwrap();
        write_token(&path, &first).unwrap();
        assert_eq!(std::fs::read_to_string(&path).unwrap(), first);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(&path).unwrap().permissions().mode();
            assert_eq!(mode & 0o777, 0o600);
        }
        std::fs::remove_dir_all(&directory).unwrap();
    }
}
