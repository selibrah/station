//! FSM 2 — Bounded Chrome CDP Supervisor & Circuit Breaker.
//!
//! Eliminates zombie-daemon loops after Chrome crashes or macOS Clamshell Sleep:
//! - States: `Healthy -> Probing -> Recovering -> CircuitOpen`.
//! - Enforces a strict token-bucket restart budget: max 3 Chrome respawns per 5 minutes.
//! - Inspects Chrome `SingletonLock`: removes stale lock when owning PID is dead,
//!   but NEVER kills an active user Chrome process lacking `:9222` (transitions to
//!   `CircuitOpen` with `ROGUE_CHROME_NO_CDP` diagnostic instead).
//! - Passive 30s probe while `CircuitOpen` auto-recovers the instant Chrome returns.

use std::collections::VecDeque;
use std::path::Path;
use std::sync::Arc;
use tokio::sync::RwLock;
use tokio::time::{Duration, Instant};
use serde::Serialize;

pub const MAX_RESTARTS_WINDOW: usize = 3;
pub const RESTART_WINDOW: Duration = Duration::from_secs(300); // 5 minutes
pub const CIRCUIT_COOLDOWN: Duration = Duration::from_secs(300); // 5 minutes
pub const PROBE_MISS_THRESHOLD: u32 = 2;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum SupervisorState {
    Healthy,
    Probing,
    Recovering,
    CircuitOpen,
}

#[derive(Debug, Clone, Serialize)]
pub struct SupervisorSnapshot {
    pub state: SupervisorState,
    pub consecutive_misses: u32,
    pub restarts_in_window: usize,
    pub max_restarts_in_window: usize,
    pub last_diagnostic: Option<String>,
    pub circuit_remaining_secs: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProbeAction {
    None,
    AttemptRelaunch { backoff: Duration },
    CircuitOpened,
}

/// Pure deterministic FSM core (uses `tokio::time::Instant` so `tokio::time::pause()`
/// can test every backoff, budget exhaustion, and cooldown transition in <10ms!).
pub struct ChromeSupervisorFsm {
    state: SupervisorState,
    consecutive_misses: u32,
    restart_timestamps: VecDeque<Instant>,
    circuit_opened_at: Option<Instant>,
    last_diagnostic: Option<String>,
}

impl ChromeSupervisorFsm {
    pub fn new() -> Self {
        Self {
            state: SupervisorState::Healthy,
            consecutive_misses: 0,
            restart_timestamps: VecDeque::new(),
            circuit_opened_at: None,
            last_diagnostic: None,
        }
    }

    #[allow(dead_code)]
    pub fn state(&self) -> SupervisorState {
        self.state
    }

    fn prune_window(&mut self, now: Instant) {
        while let Some(&ts) = self.restart_timestamps.front() {
            if now.saturating_duration_since(ts) >= RESTART_WINDOW {
                self.restart_timestamps.pop_front();
            } else {
                break;
            }
        }
    }

    /// Record a successful `/json/version` probe (works from ANY state, including passive recovery from `CircuitOpen`).
    pub fn on_probe_ok(&mut self) {
        self.state = SupervisorState::Healthy;
        self.consecutive_misses = 0;
        self.circuit_opened_at = None;
        self.last_diagnostic = None;
    }

    /// Record a failed `/json/version` probe and compute the bounded recovery action.
    pub fn on_probe_fail(&mut self, reason: String, rogue_chrome_holding_lock: bool) -> ProbeAction {
        let now = Instant::now();
        self.prune_window(now);
        self.last_diagnostic = Some(reason);

        // If circuit is already open, stay halted until cooldown expires.
        if self.state == SupervisorState::CircuitOpen {
            if let Some(opened) = self.circuit_opened_at {
                if now.saturating_duration_since(opened) < CIRCUIT_COOLDOWN {
                    return ProbeAction::None;
                }
            }
            // Cooldown elapsed: allow a single half-open probe cycle.
            self.consecutive_misses = 0;
            self.circuit_opened_at = None;
            self.state = SupervisorState::Probing;
        }

        // Never kill an active user Chrome running without --remote-debugging-port.
        if rogue_chrome_holding_lock {
            self.state = SupervisorState::CircuitOpen;
            self.circuit_opened_at = Some(now);
            self.last_diagnostic = Some(
                "ROGUE_CHROME_NO_CDP: profile SingletonLock held by live Chrome process without CDP port"
                    .to_string(),
            );
            return ProbeAction::CircuitOpened;
        }

        self.consecutive_misses = self.consecutive_misses.saturating_add(1);
        if self.consecutive_misses < PROBE_MISS_THRESHOLD {
            self.state = SupervisorState::Probing;
            return ProbeAction::None;
        }

        // Hysteresis threshold reached: check restart token bucket
        if self.restart_timestamps.len() >= MAX_RESTARTS_WINDOW {
            self.state = SupervisorState::CircuitOpen;
            self.circuit_opened_at = Some(now);
            return ProbeAction::CircuitOpened;
        }

        let attempt = self.restart_timestamps.len();
        self.restart_timestamps.push_back(now);
        self.state = SupervisorState::Recovering;
        let backoff = match attempt {
            0 => Duration::from_secs(2),
            1 => Duration::from_secs(6),
            _ => Duration::from_secs(15),
        };
        ProbeAction::AttemptRelaunch { backoff }
    }

    pub fn snapshot(&mut self) -> SupervisorSnapshot {
        let now = Instant::now();
        self.prune_window(now);
        let remaining = if self.state == SupervisorState::CircuitOpen {
            self.circuit_opened_at
                .map(|t| CIRCUIT_COOLDOWN.saturating_sub(now.saturating_duration_since(t)).as_secs())
                .unwrap_or(0)
        } else {
            0
        };
        SupervisorSnapshot {
            state: self.state,
            consecutive_misses: self.consecutive_misses,
            restarts_in_window: self.restart_timestamps.len(),
            max_restarts_in_window: MAX_RESTARTS_WINDOW,
            last_diagnostic: self.last_diagnostic.clone(),
            circuit_remaining_secs: remaining,
        }
    }
}

/// Inspects Chrome's `SingletonLock` symlink (`<host>-<pid>`).
/// - If lock does not exist -> `Ok(false)` (safe to spawn).
/// - If lock points to a dead PID -> removes stale symlink and returns `Ok(false)`.
/// - If lock points to a live PID -> returns `Ok(true)` (rogue live Chrome holding profile).
pub fn inspect_and_clean_singleton_lock(profile_dir: &Path) -> bool {
    let lock_path = profile_dir.join("SingletonLock");
    let target = match std::fs::read_link(&lock_path) {
        Ok(p) => p.to_string_lossy().to_string(),
        Err(_) => return false,
    };
    let pid = target
        .rsplit('-')
        .next()
        .and_then(|s| s.parse::<i32>().ok());
    match pid {
        Some(p) if p > 1 => {
            let alive = unsafe { libc::kill(p, 0) } == 0;
            if alive {
                true
            } else {
                let _ = std::fs::remove_file(&lock_path);
                let _ = std::fs::remove_file(profile_dir.join("SingletonCookie"));
                let _ = std::fs::remove_file(profile_dir.join("SingletonSocket"));
                false
            }
        }
        _ => false,
    }
}

/// Thread-safe handle shared with `/health`, `/doctor`, and background watchdog task.
#[derive(Clone)]
pub struct SupervisorHandle {
    inner: Arc<RwLock<ChromeSupervisorFsm>>,
}

impl SupervisorHandle {
    pub fn new() -> Self {
        Self {
            inner: Arc::new(RwLock::new(ChromeSupervisorFsm::new())),
        }
    }

    pub async fn on_probe_ok(&self) {
        self.inner.write().await.on_probe_ok();
    }

    pub async fn on_probe_fail(&self, reason: String, rogue: bool) -> ProbeAction {
        self.inner.write().await.on_probe_fail(reason, rogue)
    }

    pub async fn snapshot(&self) -> SupervisorSnapshot {
        self.inner.write().await.snapshot()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test(start_paused = true)]
    async fn supervisor_enforces_3_restarts_per_5min_circuit_breaker() {
        let mut fsm = ChromeSupervisorFsm::new();
        assert_eq!(fsm.state(), SupervisorState::Healthy);

        // 1st miss -> Probing (hysteresis prevents flapping on single transient blip)
        assert_eq!(fsm.on_probe_fail("err1".into(), false), ProbeAction::None);
        assert_eq!(fsm.state(), SupervisorState::Probing);

        // 2nd miss -> Attempt 1 (2s backoff)
        assert_eq!(
            fsm.on_probe_fail("err2".into(), false),
            ProbeAction::AttemptRelaunch { backoff: Duration::from_secs(2) }
        );
        assert_eq!(fsm.state(), SupervisorState::Recovering);

        // Attempt 2 (6s backoff) & Attempt 3 (15s backoff)
        assert_eq!(
            fsm.on_probe_fail("err3".into(), false),
            ProbeAction::AttemptRelaunch { backoff: Duration::from_secs(6) }
        );
        assert_eq!(
            fsm.on_probe_fail("err4".into(), false),
            ProbeAction::AttemptRelaunch { backoff: Duration::from_secs(15) }
        );

        // 4th failure inside 5m window MUST open circuit (bounded restart budget!)
        assert_eq!(fsm.on_probe_fail("err5".into(), false), ProbeAction::CircuitOpened);
        assert_eq!(fsm.state(), SupervisorState::CircuitOpen);

        // While circuit is open, subsequent misses do NOT respawn
        tokio::time::advance(Duration::from_secs(60)).await;
        assert_eq!(fsm.on_probe_fail("err6".into(), false), ProbeAction::None);
        assert_eq!(fsm.state(), SupervisorState::CircuitOpen);

        // Passive recovery works immediately if Chrome comes back online
        fsm.on_probe_ok();
        assert_eq!(fsm.state(), SupervisorState::Healthy);
    }

    #[tokio::test(start_paused = true)]
    async fn rogue_chrome_immediately_opens_circuit_without_killing() {
        let mut fsm = ChromeSupervisorFsm::new();
        assert_eq!(fsm.on_probe_fail("cdp closed".into(), true), ProbeAction::CircuitOpened);
        assert_eq!(fsm.state(), SupervisorState::CircuitOpen);
        assert!(fsm.snapshot().last_diagnostic.unwrap().contains("ROGUE_CHROME_NO_CDP"));
    }

    #[tokio::test(start_paused = true)]
    async fn circuit_cooldown_allows_half_open_retry_after_5min() {
        let mut fsm = ChromeSupervisorFsm::new();
        let _ = fsm.on_probe_fail("e".into(), false);
        let _ = fsm.on_probe_fail("e".into(), false);
        let _ = fsm.on_probe_fail("e".into(), false);
        let _ = fsm.on_probe_fail("e".into(), false);
        assert_eq!(fsm.on_probe_fail("e".into(), false), ProbeAction::CircuitOpened);

        // Advance past 5m cooldown & 5m window
        tokio::time::advance(Duration::from_secs(301)).await;
        // 1st probe after cooldown enters Probing, 2nd triggers fresh Attempt 1
        assert_eq!(fsm.on_probe_fail("e".into(), false), ProbeAction::None);
        assert_eq!(
            fsm.on_probe_fail("e".into(), false),
            ProbeAction::AttemptRelaunch { backoff: Duration::from_secs(2) }
        );
    }
}
