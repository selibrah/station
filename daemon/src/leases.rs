//! Per-tab and per-window agent lease coordinator for multi-AI concurrency.
//!
//! Ensures concurrent AI agents driving the same Station daemon never clobber
//! each other's DOM `@eN` refs, active navigation, file uploads, or tabs.

use std::collections::{HashMap, HashSet};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{SystemTime, UNIX_EPOCH};
use serde::Serialize;
use tokio::sync::Mutex;

pub const DEFAULT_LEASE_TTL_MS: u64 = 300_000; // 5 minutes sliding TTL
pub const MIN_LEASE_TTL_MS: u64 = 5_000;
pub const MAX_LEASE_TTL_MS: u64 = 3_600_000; // 1 hour

fn now_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

pub fn clamp_ttl_ms(ttl_ms: Option<u64>) -> u64 {
    ttl_ms
        .unwrap_or(DEFAULT_LEASE_TTL_MS)
        .clamp(MIN_LEASE_TTL_MS, MAX_LEASE_TTL_MS)
}

#[derive(Debug, Clone, Serialize)]
pub struct Lease {
    pub lease_id: String,
    pub agent_id: String,
    pub target_id: String,
    pub window_id: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub browser_context_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub label: Option<String>,
    pub ttl_ms: u64,
    pub created_at_ms: u64,
    pub last_used_at_ms: u64,
    pub expires_at_ms: u64,
}

#[derive(Debug, Clone, Serialize)]
pub struct LeaseConflict {
    pub target_id: String,
    pub owner_agent_id: String,
    pub lease_id: String,
    pub window_id: Option<i64>,
    pub expires_in_ms: u64,
}

impl LeaseConflict {
    pub fn to_error_string(&self) -> String {
        let secs = (self.expires_in_ms + 999) / 1000;
        let win = self
            .window_id
            .map(|w| format!(" (window {})", w))
            .unwrap_or_default();
        format!(
            "Tab '{}'{} is leased by agent '{}' (lease '{}', expires in {}s). Open your own Chrome window with POST /windows/new or target another tab.",
            self.target_id, win, self.owner_agent_id, self.lease_id, secs
        )
    }
}

pub struct LeaseManager {
    entries: Mutex<HashMap<String, Lease>>,
    tab_locks: Mutex<HashMap<String, Arc<Mutex<()>>>>,
    next_id: AtomicU64,
}

impl LeaseManager {
    pub fn new() -> Self {
        Self {
            entries: Mutex::new(HashMap::new()),
            tab_locks: Mutex::new(HashMap::new()),
            next_id: AtomicU64::new(1),
        }
    }

    fn prune_expired_locked(map: &mut HashMap<String, Lease>, now: u64) {
        map.retain(|_, lease| lease.expires_at_ms > now);
    }

    /// Acquires (or idempotently renews) an exclusive lease for `agent_id` on `target_id`.
    pub async fn acquire(
        &self,
        agent_id: &str,
        target_id: &str,
        window_id: Option<i64>,
        browser_context_id: Option<String>,
        label: Option<String>,
        ttl_ms: Option<u64>,
    ) -> Result<Lease, LeaseConflict> {
        let agent = agent_id.trim();
        let ttl = clamp_ttl_ms(ttl_ms);
        let now = now_ms();

        let mut map = self.entries.lock().await;
        Self::prune_expired_locked(&mut map, now);

        if let Some(existing) = map.get_mut(target_id) {
            if existing.agent_id != agent {
                return Err(LeaseConflict {
                    target_id: existing.target_id.clone(),
                    owner_agent_id: existing.agent_id.clone(),
                    lease_id: existing.lease_id.clone(),
                    window_id: existing.window_id,
                    expires_in_ms: existing.expires_at_ms.saturating_sub(now),
                });
            }
            // Idempotent renewal by same agent
            existing.ttl_ms = ttl;
            existing.last_used_at_ms = now;
            existing.expires_at_ms = now.saturating_add(ttl);
            if window_id.is_some() {
                existing.window_id = window_id;
            }
            if browser_context_id.is_some() {
                existing.browser_context_id = browser_context_id;
            }
            if label.is_some() {
                existing.label = label;
            }
            return Ok(existing.clone());
        }

        let seq = self.next_id.fetch_add(1, Ordering::Relaxed);
        let lease = Lease {
            lease_id: format!("lease-{}", seq),
            agent_id: agent.to_string(),
            target_id: target_id.to_string(),
            window_id,
            browser_context_id,
            label,
            ttl_ms: ttl,
            created_at_ms: now,
            last_used_at_ms: now,
            expires_at_ms: now.saturating_add(ttl),
        };
        map.insert(target_id.to_string(), lease.clone());
        Ok(lease)
    }

    /// Checks whether `caller_agent_id` may operate on `target_id`.
    /// - Unleased tabs are open to everyone (backwards compatible).
    /// - If leased by the caller, slides the TTL forward and allows.
    /// - If leased by another agent and `exclusive && !force`, returns `Err(LeaseConflict)`.
    pub async fn check_access(
        &self,
        target_id: &str,
        caller_agent_id: Option<&str>,
        exclusive: bool,
        force: bool,
    ) -> Result<(), LeaseConflict> {
        let now = now_ms();
        let caller = caller_agent_id.map(str::trim).filter(|s| !s.is_empty());

        let mut map = self.entries.lock().await;
        Self::prune_expired_locked(&mut map, now);

        if let Some(lease) = map.get_mut(target_id) {
            if caller == Some(lease.agent_id.as_str()) {
                lease.last_used_at_ms = now;
                lease.expires_at_ms = now.saturating_add(lease.ttl_ms);
                return Ok(());
            }
            if exclusive && !force {
                return Err(LeaseConflict {
                    target_id: lease.target_id.clone(),
                    owner_agent_id: lease.agent_id.clone(),
                    lease_id: lease.lease_id.clone(),
                    window_id: lease.window_id,
                    expires_in_ms: lease.expires_at_ms.saturating_sub(now),
                });
            }
        }
        Ok(())
    }

    /// Renews a lease belonging to `agent_id` (selected by `target_id` or `lease_id`).
    pub async fn renew(
        &self,
        agent_id: &str,
        target_id: Option<&str>,
        lease_id: Option<&str>,
        ttl_ms: Option<u64>,
    ) -> Result<Lease, String> {
        let agent = agent_id.trim();
        let now = now_ms();
        let mut map = self.entries.lock().await;
        Self::prune_expired_locked(&mut map, now);

        let key = if let Some(tid) = target_id.filter(|s| !s.trim().is_empty()) {
            tid.to_string()
        } else if let Some(lid) = lease_id.filter(|s| !s.trim().is_empty()) {
            map.values()
                .find(|l| l.lease_id == lid)
                .map(|l| l.target_id.clone())
                .ok_or_else(|| format!("Lease '{}' not found or expired", lid))?
        } else {
            // Renew the most recently used lease for this agent
            map.values()
                .filter(|l| l.agent_id == agent)
                .max_by_key(|l| l.last_used_at_ms)
                .map(|l| l.target_id.clone())
                .ok_or_else(|| format!("No active lease found for agent '{}'", agent))?
        };

        let lease = map
            .get_mut(&key)
            .ok_or_else(|| format!("No active lease found for tab '{}'", key))?;
        if lease.agent_id != agent {
            return Err(format!(
                "Tab '{}' is leased by agent '{}', not '{}'",
                key, lease.agent_id, agent
            ));
        }

        let new_ttl = ttl_ms.map(|v| clamp_ttl_ms(Some(v))).unwrap_or(lease.ttl_ms);
        lease.ttl_ms = new_ttl;
        lease.last_used_at_ms = now;
        lease.expires_at_ms = now.saturating_add(new_ttl);
        Ok(lease.clone())
    }

    /// Releases matching lease(s). Refuses to release another agent's lease unless `force == true`.
    pub async fn release(
        &self,
        caller_agent_id: Option<&str>,
        target_id: Option<&str>,
        lease_id: Option<&str>,
        window_id: Option<i64>,
        force: bool,
    ) -> Result<Vec<Lease>, LeaseConflict> {
        let now = now_ms();
        let caller = caller_agent_id.map(str::trim).filter(|s| !s.is_empty());
        let mut map = self.entries.lock().await;
        Self::prune_expired_locked(&mut map, now);

        let matching_keys: Vec<String> = map
            .values()
            .filter(|l| {
                if let Some(tid) = target_id.filter(|s| !s.trim().is_empty()) {
                    return l.target_id == tid;
                }
                if let Some(lid) = lease_id.filter(|s| !s.trim().is_empty()) {
                    return l.lease_id == lid;
                }
                if let Some(wid) = window_id {
                    return l.window_id == Some(wid);
                }
                if let Some(agent) = caller {
                    return l.agent_id == agent;
                }
                false
            })
            .map(|l| l.target_id.clone())
            .collect();

        if !force {
            for k in &matching_keys {
                if let Some(l) = map.get(k) {
                    if caller != Some(l.agent_id.as_str()) {
                        return Err(LeaseConflict {
                            target_id: l.target_id.clone(),
                            owner_agent_id: l.agent_id.clone(),
                            lease_id: l.lease_id.clone(),
                            window_id: l.window_id,
                            expires_in_ms: l.expires_at_ms.saturating_sub(now),
                        });
                    }
                }
            }
        }

        let mut released = Vec::with_capacity(matching_keys.len());
        for k in matching_keys {
            if let Some(l) = map.remove(&k) {
                released.push(l);
            }
        }
        Ok(released)
    }

    /// Removes lease metadata when a tab is closed and cleans up its per-tab lock.
    pub async fn on_target_closed(&self, target_id: &str) -> Option<Lease> {
        let removed = self.entries.lock().await.remove(target_id);
        self.tab_locks.lock().await.remove(target_id);
        removed
    }

    /// Returns true if any active lease still references `browser_context_id`.
    pub async fn is_browser_context_in_use(&self, ctx_id: &str) -> bool {
        let now = now_ms();
        let mut map = self.entries.lock().await;
        Self::prune_expired_locked(&mut map, now);
        map.values()
            .any(|l| l.browser_context_id.as_deref() == Some(ctx_id))
    }

    /// Looks up the active lease for a specific tab, if any.
    #[allow(dead_code)]
    pub async fn lease_for_target(&self, target_id: &str) -> Option<Lease> {
        let now = now_ms();
        let mut map = self.entries.lock().await;
        Self::prune_expired_locked(&mut map, now);
        map.get(target_id).cloned()
    }

    /// Returns a snapshot map `target_id -> Lease`, pruning expired and optionally dead targets.
    pub async fn snapshot_map(&self, live_target_ids: Option<&[String]>) -> HashMap<String, Lease> {
        let now = now_ms();
        let mut map = self.entries.lock().await;
        Self::prune_expired_locked(&mut map, now);
        if let Some(live) = live_target_ids {
            let live_set: HashSet<&str> = live.iter().map(String::as_str).collect();
            map.retain(|tid, _| live_set.contains(tid.as_str()));
        }
        map.clone()
    }

    /// Lists all active leases sorted by creation time, pruning expired and optionally dead targets.
    pub async fn list(&self, live_target_ids: Option<&[String]>) -> Vec<Lease> {
        let mut list: Vec<Lease> = self.snapshot_map(live_target_ids).await.into_values().collect();
        list.sort_by_key(|l| l.created_at_ms);
        list
    }

    /// Returns the most recently used live leased `target_id` belonging to `agent_id`.
    pub async fn default_target_for_agent(
        &self,
        agent_id: &str,
        live_target_ids: &[String],
    ) -> Option<String> {
        let agent = agent_id.trim();
        let now = now_ms();
        let live_set: HashSet<&str> = live_target_ids.iter().map(String::as_str).collect();

        let mut map = self.entries.lock().await;
        Self::prune_expired_locked(&mut map, now);
        map.retain(|tid, _| live_set.contains(tid.as_str()));

        map.values()
            .filter(|l| l.agent_id == agent)
            .max_by_key(|l| (l.last_used_at_ms, l.created_at_ms))
            .map(|l| l.target_id.clone())
    }

    /// Returns the per-tab async mutex used to serialize multi-step DOM operations (e.g. `/upload`).
    pub async fn tab_lock(&self, target_id: &str) -> Arc<Mutex<()>> {
        let mut locks = self.tab_locks.lock().await;
        Arc::clone(
            locks
                .entry(target_id.to_string())
                .or_insert_with(|| Arc::new(Mutex::new(()))),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn acquire_conflict_and_owner_renewal() {
        let mgr = LeaseManager::new();
        let l1 = mgr
            .acquire("agent-a", "tab-1", Some(10), None, Some("Work".into()), Some(60_000))
            .await
            .unwrap();
        assert_eq!(l1.agent_id, "agent-a");
        assert_eq!(l1.window_id, Some(10));

        // Same agent renewing is idempotent
        let l1_again = mgr
            .acquire("agent-a", "tab-1", Some(10), None, None, Some(120_000))
            .await
            .unwrap();
        assert_eq!(l1_again.lease_id, l1.lease_id);
        assert_eq!(l1_again.ttl_ms, 120_000);

        // Different agent gets LeaseConflict
        let err = mgr
            .acquire("agent-b", "tab-1", Some(10), None, None, None)
            .await
            .unwrap_err();
        assert_eq!(err.owner_agent_id, "agent-a");
        assert!(err.to_error_string().contains("agent-a"));

        // Exclusive check blocks agent-b and unauthenticated callers, allows agent-a
        assert!(mgr.check_access("tab-1", Some("agent-a"), true, false).await.is_ok());
        assert!(mgr.check_access("tab-1", Some("agent-b"), true, false).await.is_err());
        assert!(mgr.check_access("tab-1", None, true, false).await.is_err());
        // Non-exclusive reads and force override succeed
        assert!(mgr.check_access("tab-1", Some("agent-b"), false, false).await.is_ok());
        assert!(mgr.check_access("tab-1", Some("agent-b"), true, true).await.is_ok());
        // Unleased tab stays open to everyone
        assert!(mgr.check_access("tab-unleased", None, true, false).await.is_ok());
    }

    #[tokio::test]
    async fn release_enforces_ownership_and_default_target_tracks_agent() {
        let mgr = LeaseManager::new();
        mgr.acquire("agent-a", "tab-1", Some(1), None, None, None).await.unwrap();
        mgr.acquire("agent-b", "tab-2", Some(2), None, None, None).await.unwrap();

        let live = vec!["tab-1".to_string(), "tab-2".to_string()];
        assert_eq!(
            mgr.default_target_for_agent("agent-a", &live).await.as_deref(),
            Some("tab-1")
        );
        assert_eq!(
            mgr.default_target_for_agent("agent-b", &live).await.as_deref(),
            Some("tab-2")
        );

        // Agent B cannot release Agent A's lease without force
        assert!(mgr.release(Some("agent-b"), Some("tab-1"), None, None, false).await.is_err());
        // Agent A can release its own lease
        let rel = mgr.release(Some("agent-a"), Some("tab-1"), None, None, false).await.unwrap();
        assert_eq!(rel.len(), 1);
        assert!(mgr.default_target_for_agent("agent-a", &live).await.is_none());
    }

    #[tokio::test]
    async fn prunes_dead_targets_on_list() {
        let mgr = LeaseManager::new();
        mgr.acquire("agent-a", "tab-alive", Some(1), None, None, None).await.unwrap();
        mgr.acquire("agent-b", "tab-dead", Some(2), None, None, None).await.unwrap();

        let live = vec!["tab-alive".to_string()];
        let active = mgr.list(Some(&live)).await;
        assert_eq!(active.len(), 1);
        assert_eq!(active[0].target_id, "tab-alive");
    }
}
