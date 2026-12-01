//! Disk guard: bring the app forward on a clean-up view before a full disk takes the
//! system down.
//!
//! The console's `GET /api/cleanup/disk-alert` measures the watched volumes (the
//! user's monitor thresholds, or a small floor on the home disk when the monitor is
//! off). This module only decides *when* that answer is worth interrupting the user:
//! once when a disk becomes low, again when it becomes critical, and every few minutes
//! while it stays critical. It opens a page; it never scans, deletes or confirms.

// @lat: [[cleanup-lab#Cleaner Pro (CLNP)#Disk guard]]

use std::time::{Duration, Instant};

/// How often the app asks the console.
pub const POLL: Duration = Duration::from_secs(15);
/// How long a still-critical disk waits before the app comes forward again.
pub const REPEAT_CRITICAL: Duration = Duration::from_secs(600);
/// The console endpoint; a constant, never assembled from input.
pub const ENDPOINT: &str = "/api/cleanup/disk-alert";

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Level {
    Warning,
    Critical,
}

impl Level {
    pub fn name(self) -> &'static str {
        match self {
            Level::Warning => "warning",
            Level::Critical => "critical",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Alert {
    pub level: Level,
    pub free_bytes: u64,
}

/// One reading: `Ok(None)` is a healthy disk (or a user who turned the window off),
/// `Err` an answer that says nothing, such as an older console.
pub fn parse(body: &str) -> Result<Option<Alert>, ()> {
    let value: serde_json::Value = serde_json::from_str(body).map_err(|_| ())?;
    let show = value.get("showApp").and_then(|v| v.as_bool()).ok_or(())?;
    let alert = value.get("alert").ok_or(())?;
    if !show || alert.is_null() {
        return Ok(None);
    }
    let level = match alert.get("level").and_then(|v| v.as_str()) {
        Some("critical") => Level::Critical,
        Some("warning") => Level::Warning,
        _ => return Err(()),
    };
    let free_bytes = alert.get("freeBytes").and_then(|v| v.as_u64()).ok_or(())?;
    Ok(Some(Alert { level, free_bytes }))
}

/// What the app has already interrupted the user for.
#[derive(Default)]
pub struct Guard {
    raised: Option<(Level, Instant)>,
    healthy_readings: u8,
}

impl Guard {
    /// Healthy readings in a row that end an episode, so a disk hovering at the
    /// threshold does not raise the window again and again.
    const SETTLED: u8 = 4;

    /// Whether this reading should bring the app forward.
    pub fn observe(&mut self, reading: Option<&Alert>, now: Instant) -> bool {
        let Some(alert) = reading else {
            self.healthy_readings = self.healthy_readings.saturating_add(1);
            if self.healthy_readings >= Self::SETTLED {
                self.raised = None;
            }
            return false;
        };
        self.healthy_readings = 0;
        let raise = match self.raised {
            None => true,
            Some((level, at)) => {
                alert.level > level
                    || (alert.level == Level::Critical && now.duration_since(at) >= REPEAT_CRITICAL)
            }
        };
        if raise {
            self.raised = Some((alert.level, now));
        }
        raise
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn alert(level: Level) -> Alert {
        Alert { level, free_bytes: 1 }
    }

    #[test]
    fn parses_the_console_answer() {
        let body = r#"{"showApp":true,"alert":{"level":"critical","freeBytes":42}}"#;
        assert_eq!(parse(body), Ok(Some(Alert { level: Level::Critical, free_bytes: 42 })));
        assert_eq!(parse(r#"{"showApp":true,"alert":null}"#), Ok(None));
        assert_eq!(parse(r#"{"showApp":false,"alert":{"level":"critical","freeBytes":1}}"#), Ok(None));
        for unusable in ["", "{}", r#"{"error":"not found"}"#, r#"{"showApp":true,"alert":{"level":"?"}}"#] {
            assert_eq!(parse(unusable), Err(()), "{unusable}");
        }
    }

    #[test]
    fn raises_once_per_level_and_repeats_only_while_critical() {
        let start = Instant::now();
        let mut guard = Guard::default();
        assert!(guard.observe(Some(&alert(Level::Warning)), start));
        assert!(!guard.observe(Some(&alert(Level::Warning)), start + REPEAT_CRITICAL * 2));
        assert!(guard.observe(Some(&alert(Level::Critical)), start + REPEAT_CRITICAL * 2));
        assert!(!guard.observe(Some(&alert(Level::Critical)), start + REPEAT_CRITICAL * 2 + POLL));
        assert!(guard.observe(Some(&alert(Level::Critical)), start + REPEAT_CRITICAL * 3));
        // Dropping back to a warning is not news.
        assert!(!guard.observe(Some(&alert(Level::Warning)), start + REPEAT_CRITICAL * 5));
    }

    #[test]
    fn a_new_episode_needs_the_disk_to_stay_healthy() {
        let start = Instant::now();
        let mut guard = Guard::default();
        assert!(guard.observe(Some(&alert(Level::Warning)), start));
        assert!(!guard.observe(None, start));
        assert!(!guard.observe(Some(&alert(Level::Warning)), start));
        for _ in 0..Guard::SETTLED {
            assert!(!guard.observe(None, start));
        }
        assert!(guard.observe(Some(&alert(Level::Warning)), start));
    }
}
