use std::collections::{HashMap, HashSet};
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};
use axum::{
    body::Bytes,
    extract::{Query, Request, State},
    http::{HeaderMap, StatusCode},
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::{get, post},
    Json, Router,
};
use base64::Engine;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::browser::{session_pattern, BrowserManager, CreateWindowOpts};
use crate::cdp::{extract_eval_result, is_pre_send_error, CdpClient, CdpTabPool};
use crate::contract::{
    build_conflict_response, build_error_response, classify_error, generate_trace_id, OpClass,
    PageValidity, TRACE_HEADER,
};
use crate::dom::{self, ActParams};
use crate::evolve;
use crate::gemini;
use crate::healer::SupervisorHandle;
use crate::leases::{LeaseConflict, LeaseManager, LeaseOptions};
use crate::recipes;
use crate::safety;
use crate::telemetry::TelemetrySink;

#[derive(Clone)]
pub struct AppState {
    pub cdp: Arc<CdpClient>,
    pub browser_cdp: Arc<CdpClient>,
    pub tab_pool: Arc<CdpTabPool>,
    pub browser_mgr: Arc<BrowserManager>,
    pub leases: Arc<LeaseManager>,
    pub telemetry: TelemetrySink,
    pub supervisor: SupervisorHandle,
    pub recipes_dir: PathBuf,
    pub gold_eval_path: PathBuf,
    pub window_seq: Arc<AtomicU64>,
    pub port: u16,
    pub token: Arc<String>,
    /// Host of the URL the daemon was started on; its tab owns the primary auto-reconnecting socket.
    pub main_host: Arc<str>,
}

/// Optional HTTP header identifying the calling AI agent for window/tab lease ownership.
pub const AGENT_HEADER: &str = "X-Station-Agent";

pub enum TargetError {
    BadRequest(String),
    Conflict(LeaseConflict),
    PolicyDenied(String),
}

fn resolve_trace_id(headers: &HeaderMap) -> String {
    headers
        .get(TRACE_HEADER)
        .and_then(|v| v.to_str().ok())
        .map(str::trim)
        .filter(|s| !s.is_empty() && s.len() <= 64)
        .map(String::from)
        .unwrap_or_else(generate_trace_id)
}

impl TargetError {
    pub fn into_response(self, latency_ms: f64) -> (StatusCode, Json<Value>) {
        let tid = generate_trace_id();
        self.into_response_traced(&tid, latency_ms, OpClass::Mutating, false)
    }

    pub fn into_response_traced(
        self,
        trace_id: &str,
        latency_ms: f64,
        op_class: OpClass,
        sent_to_ws: bool,
    ) -> (StatusCode, Json<Value>) {
        match self {
            TargetError::BadRequest(msg) => {
                build_error_response(trace_id, latency_ms, &msg, op_class, sent_to_ws, PageValidity::Unknown)
            }
            TargetError::Conflict(conflict) => build_conflict_response(trace_id, latency_ms, conflict),
            TargetError::PolicyDenied(msg) => {
                build_error_response(trace_id, latency_ms, &msg, op_class, false, PageValidity::Unknown)
            }
        }
    }
}

fn resolve_agent_id<'a>(headers: &'a HeaderMap, body_agent: Option<&'a str>) -> Option<String> {
    body_agent
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(String::from)
        .or_else(|| {
            headers
                .get(AGENT_HEADER)
                .and_then(|v| v.to_str().ok())
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(String::from)
        })
}

/// True when a session pattern names the main tab's host ("linkedin.com" matches "www.linkedin.com").
fn is_main(main_host: &str, pat: &str) -> bool {
    !main_host.is_empty() && (main_host == pat || main_host.ends_with(&format!(".{}", pat)))
}

/// Resolves the persistent `CdpClient` AND its `target_id`, enforcing per-tab agent leases.
///
/// Routing priority:
/// 1. Explicit `target_id` -> exact tab.
/// 2. Explicit `session` -> prefers a matching tab leased by `agent_id`, then an unleased matching tab,
///    then the main tab (if `is_main`), then first matching tab (triggering `409 Conflict` if leased elsewhere).
/// 3. Caller `agent_id` (with neither `target_id` nor `session`) -> agent's most recently used leased tab!
/// 4. Fallback -> daemon's main tab (`state.cdp`).
pub async fn resolve_client(
    state: &AppState,
    target_id: Option<&str>,
    session: Option<&str>,
    agent_id: Option<&str>,
    exclusive: bool,
    force: bool,
) -> Result<(Option<String>, Arc<CdpClient>), TargetError> {
    let agent = agent_id.map(str::trim).filter(|s| !s.is_empty());

    // 1. Explicit target_id
    if let Some(tid) = target_id.map(str::trim).filter(|s| !s.is_empty()) {
        state
            .leases
            .check_access(tid, agent, exclusive, force)
            .await
            .map_err(TargetError::Conflict)?;
        let target = state
            .browser_mgr
            .resolve_strict_target(Some(tid), None)
            .await
            .map_err(TargetError::BadRequest)?;
        let ws = target
            .websocket_debugger_url
            .ok_or_else(|| TargetError::BadRequest("Tab has no debugger WebSocket URL".to_string()))?;
        let client = state
            .tab_pool
            .get_or_connect(&target.id, &ws)
            .await
            .map_err(TargetError::BadRequest)?;
        return Ok((Some(target.id), client));
    }

    // 2. Explicit session (agent-aware when multiple tabs share a domain)
    if let Some(s) = session.map(str::trim).filter(|s| !s.is_empty()) {
        let targets = state
            .browser_mgr
            .get_all_targets()
            .await
            .map_err(TargetError::BadRequest)?;

        // Allow passing an exact target_id inside `session`
        if let Some(exact) = targets
            .iter()
            .find(|t| t.id == s && t.websocket_debugger_url.is_some())
        {
            state
                .leases
                .check_access(&exact.id, agent, exclusive, force)
                .await
                .map_err(TargetError::Conflict)?;
            let ws = exact.websocket_debugger_url.as_deref().ok_or_else(|| {
                TargetError::BadRequest("Tab has no debugger WebSocket URL".to_string())
            })?;
            let client = state
                .tab_pool
                .get_or_connect(&exact.id, ws)
                .await
                .map_err(TargetError::BadRequest)?;
            return Ok((Some(exact.id.clone()), client));
        }

        let pat = session_pattern(s);
        let live_ids: Vec<String> = targets.iter().map(|t| t.id.clone()).collect();
        let lease_map = state.leases.snapshot_map(Some(&live_ids)).await;

        let matching: Vec<_> = targets
            .iter()
            .filter(|t| t.url.to_lowercase().contains(&pat) && t.websocket_debugger_url.is_some())
            .collect();

        // 2a. Prefer a matching tab leased by THIS agent (even if it matches main_host!)
        if let Some(a) = agent {
            if let Some(owned) = matching
                .iter()
                .find(|t| lease_map.get(&t.id).is_some_and(|l| l.agent_id == a))
            {
                state
                    .leases
                    .check_access(&owned.id, agent, exclusive, force)
                    .await
                    .map_err(TargetError::Conflict)?;
                let ws = owned.websocket_debugger_url.as_deref().ok_or_else(|| {
                    TargetError::BadRequest("Tab has no debugger WebSocket URL".to_string())
                })?;
                let client = state
                    .tab_pool
                    .get_or_connect(&owned.id, ws)
                    .await
                    .map_err(TargetError::BadRequest)?;
                return Ok((Some(owned.id.clone()), client));
            }
        }

        // 2b. Prefer an unleased matching tab
        if let Some(unleased) = matching.iter().find(|t| !lease_map.contains_key(&t.id)) {
            if is_main(&state.main_host, &pat) {
                return Ok((Some(unleased.id.clone()), Arc::clone(&state.cdp)));
            }
            let ws = unleased.websocket_debugger_url.as_deref().ok_or_else(|| {
                TargetError::BadRequest("Tab has no debugger WebSocket URL".to_string())
            })?;
            let client = state
                .tab_pool
                .get_or_connect(&unleased.id, ws)
                .await
                .map_err(TargetError::BadRequest)?;
            return Ok((Some(unleased.id.clone()), client));
        }

        // 2c. Only leased matching tab(s) exist -> check_access will surface clear 409 Conflict
        if let Some(first) = matching.first() {
            state
                .leases
                .check_access(&first.id, agent, exclusive, force)
                .await
                .map_err(TargetError::Conflict)?;
            let ws = first.websocket_debugger_url.as_deref().ok_or_else(|| {
                TargetError::BadRequest("Tab has no debugger WebSocket URL".to_string())
            })?;
            let client = state
                .tab_pool
                .get_or_connect(&first.id, ws)
                .await
                .map_err(TargetError::BadRequest)?;
            return Ok((Some(first.id.clone()), client));
        }

        if is_main(&state.main_host, &pat) {
            return Ok((None, Arc::clone(&state.cdp)));
        }

        return Err(TargetError::BadRequest(format!(
            "No tab open for session '{}'. Open one with POST /windows/new or POST /tabs/new",
            s
        )));
    }

    // 3. No target_id or session, but caller supplied agent_id -> auto-route to agent's own leased tab!
    if let Some(a) = agent {
        if let Ok(targets) = state.browser_mgr.get_all_targets().await {
            let live_ids: Vec<String> = targets.iter().map(|t| t.id.clone()).collect();
            if let Some(owned_tid) = state.leases.default_target_for_agent(a, &live_ids).await {
                if let Some(target) = targets
                    .into_iter()
                    .find(|t| t.id == owned_tid && t.websocket_debugger_url.is_some())
                {
                    state
                        .leases
                        .check_access(&target.id, agent, exclusive, force)
                        .await
                        .map_err(TargetError::Conflict)?;
                    let ws = target.websocket_debugger_url.ok_or_else(|| {
                        TargetError::BadRequest("Tab has no debugger WebSocket URL".to_string())
                    })?;
                    let client = state
                        .tab_pool
                        .get_or_connect(&target.id, &ws)
                        .await
                        .map_err(TargetError::BadRequest)?;
                    return Ok((Some(target.id), client));
                }
            }
        }
    }

    // 4. Fallback to main tab (still enforce lease if someone explicitly leased the main tab)
    if let Ok(targets) = state.browser_mgr.get_all_targets().await {
        let main_tab = targets
            .iter()
            .find(|t| !state.main_host.is_empty() && t.url.contains(state.main_host.as_ref()))
            .or_else(|| targets.first());
        if let Some(mt) = main_tab {
            state
                .leases
                .check_access(&mt.id, agent, exclusive, force)
                .await
                .map_err(TargetError::Conflict)?;
            return Ok((Some(mt.id.clone()), Arc::clone(&state.cdp)));
        }
    }

    Ok((None, Arc::clone(&state.cdp)))
}

/// Runs JS in the tab selected by `target_id` / `session` / `agent_id`, enforcing leases.
async fn eval_resolved(
    state: &AppState,
    target_id: Option<&str>,
    session: Option<&str>,
    agent_id: Option<&str>,
    exclusive: bool,
    force: bool,
    code: &str,
    timeout: u64,
) -> Result<Value, TargetError> {
    let (_, client) = resolve_client(state, target_id, session, agent_id, exclusive, force).await?;
    client
        .eval_js(code, timeout)
        .await
        .map_err(TargetError::BadRequest)
}

/// Runs any raw DevTools method on the tab selected by `target_id` / `session` / `agent_id`.
#[allow(dead_code)]
async fn raw_resolved(
    state: &AppState,
    target_id: Option<&str>,
    session: Option<&str>,
    agent_id: Option<&str>,
    force: bool,
    method: &str,
    params: Value,
    timeout: u64,
) -> Result<Value, TargetError> {
    let (_, client) = resolve_client(state, target_id, session, agent_id, true, force).await?;
    let resp = client
        .send_raw_command(method, params, timeout)
        .await
        .map_err(TargetError::BadRequest)?;
    if let Some(err) = resp.get("error") {
        Err(TargetError::BadRequest(
            err.get("message")
                .and_then(|m| m.as_str())
                .unwrap_or("CDP error")
                .to_string(),
        ))
    } else if method == "Runtime.evaluate" {
        extract_eval_result(&resp).map_err(TargetError::BadRequest)
    } else {
        Ok(resp.get("result").cloned().unwrap_or(resp))
    }
}

/// Closes a tab, removes its pooled socket, clears its lease, and disposes an isolated BrowserContext if unused.
pub(crate) async fn close_tab_and_cleanup(state: &AppState, target_id: &str) {
    state.tab_pool.remove(target_id).await;
    let _ = state.browser_mgr.close_tab(target_id).await;
    if let Some(lease) = state.leases.on_target_closed(target_id).await {
        if let Some(ctx_id) = lease.browser_context_id {
            if !state.leases.is_browser_context_in_use(&ctx_id).await {
                let _ = state
                    .browser_mgr
                    .dispose_browser_context(&state.browser_cdp, &ctx_id)
                    .await;
            }
        }
    }
}

/// url and title of a tab; on a Gemini tab also isGenerating, chars and isLoggedIn.
pub async fn page_status(cdp: &CdpClient) -> Result<Value, String> {
    let page = cdp.eval_js("({ url: location.href, title: document.title, readyState: document.readyState })", 5000).await?;
    if page.get("url").and_then(|u| u.as_str()).is_some_and(|u| u.contains(gemini::HOST)) {
        return cdp.eval_js(gemini::STATUS_JS, 5000).await;
    }
    Ok(page)
}

/// Every request except /ping must carry this header with the token from ~/.flossi/station.token.
pub const TOKEN_HEADER: &str = "X-Station-Token";

/// Reported by /ping; `--force` only replaces a process that answers with this (or the old name).
pub const DAEMON_NAME: &str = "station";
pub const OLD_DAEMON_NAME: &str = "gemini-station";

pub fn token_path() -> PathBuf {
    if let Ok(custom) = std::env::var("STATION_TOKEN_FILE") {
        if !custom.trim().is_empty() {
            return PathBuf::from(custom);
        }
    }
    let home = std::env::var("HOME")
        .or_else(|_| std::env::var("USERPROFILE"))
        .unwrap_or_else(|_| ".".to_string());
    PathBuf::from(home).join(".flossi").join("station.token")
}

/// Reuses the saved token so clients keep working across restarts; creates one (mode 600 on Unix) on first run.
pub fn load_or_create_token() -> std::io::Result<String> {
    let path = token_path();
    if let Ok(t) = std::fs::read_to_string(&path) {
        if t.trim().len() >= 32 {
            return Ok(t.trim().to_string());
        }
    }
    let token = generate_random_hex_token()?;
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        let mut f = std::fs::OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .mode(0o600)
            .open(&path)?;
        std::io::Write::write_all(&mut f, token.as_bytes())?;
    }
    #[cfg(not(unix))]
    {
        std::fs::write(&path, token.as_bytes())?;
    }
    Ok(token)
}

fn generate_random_hex_token() -> std::io::Result<String> {
    let mut bytes = [0u8; 32];
    #[cfg(unix)]
    {
        use std::io::Read;
        std::fs::File::open("/dev/urandom")?.read_exact(&mut bytes)?;
    }
    #[cfg(not(unix))]
    {
        use std::collections::hash_map::RandomState;
        use std::hash::{BuildHasher, Hasher};
        for chunk in bytes.chunks_mut(8) {
            let h = RandomState::new().build_hasher().finish().to_le_bytes();
            for (dst, src) in chunk.iter_mut().zip(h.iter()) {
                *dst = *src;
            }
        }
    }
    Ok(bytes.iter().map(|b| format!("{:02x}", b)).collect())
}

async fn require_token(State(state): State<AppState>, req: Request, next: Next) -> Response {
    let path = req.uri().path();
    if path == "/ping" || path == "/health" {
        return next.run(req).await;
    }
    let given = req.headers().get(TOKEN_HEADER).and_then(|v| v.to_str().ok()).unwrap_or("");
    let expected = state.token.as_bytes();
    let ok = given.len() == expected.len()
        && given.bytes().zip(expected).fold(0u8, |acc, (a, b)| acc | (a ^ b)) == 0;
    if !ok {
        let trace_id = resolve_trace_id(req.headers());
        return build_error_response(
            &trace_id,
            0.0,
            "missing or wrong X-Station-Token",
            OpClass::ReadOnly,
            false,
            PageValidity::Unknown,
        )
        .into_response();
    }
    next.run(req).await
}

/// Only plain web pages; blocks javascript:, file:, chrome: and data: URLs.
pub fn check_url(url: &str) -> Result<(), String> {
    let lower = url.trim().to_ascii_lowercase();
    if lower.starts_with("https://") || lower.starts_with("http://") {
        Ok(())
    } else {
        Err(format!(
            "Only http(s) URLs are allowed, got: {}",
            url.chars().take(40).collect::<String>()
        ))
    }
}

/// Allows http(s) URLs or `about:blank` (used when opening a blank isolated Chrome window).
pub fn check_url_or_blank(url: &str) -> Result<(), String> {
    if url.trim().eq_ignore_ascii_case("about:blank") {
        return Ok(());
    }
    check_url(url)
}

#[derive(Debug, Default, Deserialize)]
pub struct TargetQuery {
    pub session: Option<String>,
    pub target_id: Option<String>,
    pub agent_id: Option<String>,
}

#[derive(Debug, Deserialize)]
#[allow(dead_code)]
pub struct CommandRequest {
    pub id: Option<String>,
    pub action: Option<String>,
    pub code: Option<String>,
    pub method: Option<String>,
    pub params: Option<Value>,
    pub session: Option<String>,
    pub target_id: Option<String>,
    pub agent_id: Option<String>,
    pub force: Option<bool>,
    pub read_only: Option<bool>,
    #[serde(rename = "contextId")]
    pub context_id: Option<String>,
    pub timeout: Option<u64>,
}

#[derive(Debug, Serialize)]
#[allow(dead_code)]
pub struct CommandResponse {
    pub ok: bool,
    pub data: Option<Value>,
    pub error: Option<String>,
    pub latency_ms: f64,
}

#[derive(Debug, Deserialize)]
pub struct InjectRequest {
    pub prompt: String,
    pub auto_send: Option<bool>,
    pub session: Option<String>,
    pub target_id: Option<String>,
    pub agent_id: Option<String>,
    pub force: Option<bool>,
}

#[derive(Debug, Deserialize)]
pub struct NavigateRequest {
    pub url: String,
    pub new_tab: Option<bool>,
    pub new_window: Option<bool>,
    pub window_id: Option<i64>,
    pub background: Option<bool>,
    pub isolated: Option<bool>,
    pub width: Option<i64>,
    pub height: Option<i64>,
    pub left: Option<i64>,
    pub top: Option<i64>,
    pub state: Option<String>,
    pub session: Option<String>,
    pub target_id: Option<String>,
    pub agent_id: Option<String>,
    pub label: Option<String>,
    pub ttl_ms: Option<u64>,
    pub force: Option<bool>,
}

#[derive(Debug, Default, Deserialize)]
pub struct CreateWindowRequest {
    pub url: Option<String>,
    pub width: Option<i64>,
    pub height: Option<i64>,
    pub left: Option<i64>,
    pub top: Option<i64>,
    pub state: Option<String>,
    pub background: Option<bool>,
    pub isolated: Option<bool>,
    pub agent_id: Option<String>,
    pub label: Option<String>,
    pub ttl_ms: Option<u64>,
    pub read_only: Option<bool>,
    pub ephemeral: Option<bool>,
    pub auto_dismiss_dialogs: Option<bool>,
}

#[derive(Debug, Deserialize)]
pub struct CloseWindowRequest {
    pub window_id: i64,
    pub agent_id: Option<String>,
    pub force: Option<bool>,
}

#[derive(Debug, Deserialize)]
pub struct WindowBoundsRequest {
    pub window_id: i64,
    pub left: Option<i64>,
    pub top: Option<i64>,
    pub width: Option<i64>,
    pub height: Option<i64>,
    pub state: Option<String>,
    pub agent_id: Option<String>,
    pub force: Option<bool>,
}

#[derive(Debug, Default, Deserialize)]
pub struct AcquireLeaseRequest {
    pub agent_id: Option<String>,
    pub target_id: Option<String>,
    pub url: Option<String>,
    pub new_window: Option<bool>,
    pub window_id: Option<i64>,
    pub background: Option<bool>,
    pub isolated: Option<bool>,
    pub width: Option<i64>,
    pub height: Option<i64>,
    pub left: Option<i64>,
    pub top: Option<i64>,
    pub state: Option<String>,
    pub label: Option<String>,
    pub ttl_ms: Option<u64>,
    pub read_only: Option<bool>,
    pub ephemeral: Option<bool>,
    pub auto_dismiss_dialogs: Option<bool>,
}

#[derive(Debug, Default, Deserialize)]
pub struct RenewLeaseRequest {
    pub agent_id: Option<String>,
    pub target_id: Option<String>,
    pub lease_id: Option<String>,
    pub ttl_ms: Option<u64>,
}

#[derive(Debug, Default, Deserialize)]
pub struct ReleaseLeaseRequest {
    pub agent_id: Option<String>,
    pub target_id: Option<String>,
    pub lease_id: Option<String>,
    pub window_id: Option<i64>,
    pub close_tab: Option<bool>,
    pub close_window: Option<bool>,
    pub force: Option<bool>,
}

#[derive(Debug, Default, Deserialize)]
pub struct ScreenshotRequest {
    pub format: Option<String>,
    pub full_page: Option<bool>,
    pub session: Option<String>,
    pub target_id: Option<String>,
    pub agent_id: Option<String>,
}

#[derive(Debug, Default, Deserialize)]
pub struct SnapshotRequest {
    pub viewport_only: Option<bool>,
    pub max_elements: Option<usize>,
    pub session: Option<String>,
    pub target_id: Option<String>,
    pub agent_id: Option<String>,
    pub force: Option<bool>,
}

#[derive(Debug, Default, Deserialize)]
pub struct ReadRequest {
    pub url: Option<String>,
    pub max_chars: Option<usize>,
    pub wait_ms: Option<u64>,
    pub session: Option<String>,
    pub target_id: Option<String>,
    pub agent_id: Option<String>,
    pub window_id: Option<i64>,
}

#[derive(Debug, Deserialize)]
pub struct UploadRequest {
    pub files: Vec<String>,
    pub selector: Option<String>,
    pub session: Option<String>,
    pub target_id: Option<String>,
    pub agent_id: Option<String>,
    pub force: Option<bool>,
}

#[derive(Debug, Deserialize)]
pub struct TabActionRequest {
    pub target_id: String,
    pub agent_id: Option<String>,
    pub force: Option<bool>,
}

pub fn create_router(state: AppState) -> Router {
    // No CORS layer on purpose: web pages must not be able to read from or drive this daemon.
    Router::new()
        .route("/ping", get(ping_handler))
        .route("/health", get(health_handler))
        .route("/doctor", get(doctor_handler))
        .route("/status", get(status_handler))
        .route("/tabs", get(tabs_handler))
        .route("/windows", get(windows_handler))
        .route("/windows/new", post(new_window_handler))
        .route("/windows/close", post(close_window_handler))
        .route("/windows/bounds", post(window_bounds_handler))
        .route("/leases", get(leases_handler))
        .route("/leases/acquire", post(acquire_lease_handler))
        .route("/leases/renew", post(renew_lease_handler))
        .route("/leases/release", post(release_lease_handler))
        .route("/navigate", post(navigate_handler))
        .route("/screenshot", post(screenshot_handler))
        .route("/snapshot", post(snapshot_handler))
        .route("/act", post(act_handler))
        .route("/read", post(read_handler))
        .route("/upload", post(upload_handler))
        .route("/tabs/new", post(new_tab_handler))
        .route("/tabs/activate", post(activate_tab_handler))
        .route("/tabs/close", post(close_tab_handler))
        .route("/command", post(command_handler))
        .route("/inject", post(inject_handler))
        // Station v2 endpoints: telemetry lake, browser cookie export, site recipes & bounded evolution
        .route("/telemetry/summary", get(telemetry_summary_handler))
        .route("/telemetry/anomalies", get(telemetry_anomalies_handler))
        .route("/cookies/export", get(cookies_export_handler))
        .route("/recipes", get(recipes_list_handler))
        .route("/recipe/run", post(recipe_run_handler))
        .route("/evolve/ledger", get(evolve_ledger_handler))
        .route("/evolve/tune", post(evolve_tune_handler))
        .route("/evolve/rollback", post(evolve_rollback_handler))
        .layer(middleware::from_fn_with_state(state.clone(), require_token))
        .with_state(state)
}

fn arch_label() -> String {
    if cfg!(all(target_os = "macos", target_arch = "aarch64")) {
        "rust-native-apple-silicon".to_string()
    } else {
        format!("rust-native-{}-{}", std::env::consts::OS, std::env::consts::ARCH)
    }
}

async fn ping_handler() -> impl IntoResponse {
    let resp = json!({
        "ok": true,
        "daemon": DAEMON_NAME,
        "version": env!("CARGO_PKG_VERSION"),
        "arch": arch_label(),
        "capabilities": [
            "cdp-pool", "multi-window", "agent-leases", "monotonic-reaper",
            "dialog-healer", "chrome-supervisor", "telemetry-wal", "recipes", "evolve",
            "cookie-export", "read-only-policy", "snapshot", "act", "read", "upload", "mcp", "doctor"
        ],
    });
    (StatusCode::OK, Json(resp))
}

async fn doctor_handler(State(state): State<AppState>) -> impl IntoResponse {
    let start = Instant::now();
    let chrome_bin = BrowserManager::find_chrome_binary().ok().map(|p| p.display().to_string());
    let version = state.browser_mgr.version_info().await.ok();
    let tabs = state.browser_mgr.get_all_targets().await.unwrap_or_default();
    let live_ids: Vec<String> = tabs.iter().map(|t| t.id.clone()).collect();
    let windows = state.browser_mgr.list_windows(&state.browser_cdp).await.unwrap_or_default();
    let active_leases = state.leases.list(Some(&live_ids)).await;
    let pooled = state.tab_pool.active_count().await;
    let cdp_eval_start = Instant::now();
    let cdp_ok = state.cdp.eval_js("1 + 1", 2000).await.is_ok();
    let cdp_latency_ms = (cdp_eval_start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;

    let tok_path = token_path();
    let tok_exists = tok_path.exists();
    let sup = state.supervisor.snapshot().await;
    let stderr_tail = state.browser_mgr.stderr_tail(12);

    let all_healthy = version.is_some() && cdp_ok && tok_exists;
    let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;

    (
        StatusCode::OK,
        Json(json!({
            "ok": all_healthy,
            "daemon": {
                "name": DAEMON_NAME,
                "version": env!("CARGO_PKG_VERSION"),
                "arch": arch_label(),
                "http_port": state.port,
                "cdp_port": state.browser_mgr.cdp_port,
                "main_host": state.main_host.as_ref(),
            },
            "supervisor": sup,
            "telemetry": {
                "dropped_events": state.telemetry.dropped_count(),
                "db_path": state.telemetry.db_path.display().to_string(),
                "log_path": state.telemetry.log_path.display().to_string(),
            },
            "browser": {
                "connected": version.is_some(),
                "browser_cdp_connected": state.browser_cdp.is_alive(),
                "product": version.as_ref().map(|v| v.browser.clone()),
                "protocol": version.as_ref().map(|v| v.protocol_version.clone()),
                "binary": chrome_bin,
                "profile_dir": state.browser_mgr.profile_dir.display().to_string(),
                "open_windows": windows.len(),
                "stderr_tail": stderr_tail,
            },
            "cdp": {
                "main_socket_healthy": cdp_ok,
                "eval_latency_ms": cdp_latency_ms,
                "open_page_tabs": tabs.len(),
                "pooled_secondary_sockets": pooled,
                "dialogs_healed": state.cdp.dialogs_healed_count(),
            },
            "concurrency": {
                "multi_window": true,
                "agent_leases": true,
                "active_leases": active_leases.len(),
            },
            "auth": {
                "token_file": tok_path.display().to_string(),
                "token_present": tok_exists,
            },
            "mcp": {
                "stdio_supported": true,
                "command": "station mcp --auto-start",
                "tools": [
                    "station_status", "station_tabs", "station_windows", "station_leases",
                    "station_navigate", "station_snapshot", "station_act", "station_read",
                    "station_upload", "station_eval", "station_screenshot",
                    "station_inject", "station_doctor"
                ]
            },
            "latency_ms": elapsed
        })),
    )
}

async fn status_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Query(query): Query<TargetQuery>,
) -> impl IntoResponse {
    let start = Instant::now();
    let agent = resolve_agent_id(&headers, query.agent_id.as_deref());
    let (resolved_tid, cdp) = match resolve_client(
        &state,
        query.target_id.as_deref(),
        query.session.as_deref(),
        agent.as_deref(),
        false,
        false,
    )
    .await
    {
        Ok(c) => c,
        Err(e) => return e.into_response(0.0),
    };
    let status_val = page_status(&cdp).await;
    let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;

    match status_val {
        Ok(data) => (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "target_id": resolved_tid,
                "data": data,
                "latency_ms": elapsed,
            })),
        ),
        Err(e) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({
                "ok": false,
                "error": e,
                "latency_ms": elapsed,
            })),
        ),
    }
}

async fn tabs_handler(State(state): State<AppState>) -> impl IntoResponse {
    let pooled = state.tab_pool.active_count().await;
    let targets = match state.browser_mgr.get_all_targets().await {
        Ok(t) => t,
        Err(e) => {
            return (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "ok": false, "error": e })),
            );
        }
    };

    let live_ids: Vec<String> = targets.iter().map(|t| t.id.clone()).collect();
    let lease_map = state.leases.snapshot_map(Some(&live_ids)).await;

    // Best-effort map of target_id -> window_id over persistent browser CDP socket
    let mut target_windows: HashMap<String, i64> = HashMap::new();
    if let Ok(windows) = state.browser_mgr.list_windows(&state.browser_cdp).await {
        for (wid, _, wtabs) in windows {
            for t in wtabs {
                target_windows.insert(t.id, wid);
            }
        }
    }

    let enriched: Vec<Value> = targets
        .into_iter()
        .map(|t| {
            let wid = target_windows.get(&t.id).copied();
            let lease = lease_map.get(&t.id);
            json!({
                "id": t.id,
                "title": t.title,
                "type": t.target_type,
                "url": t.url,
                "webSocketDebuggerUrl": t.websocket_debugger_url,
                "window_id": wid,
                "lease": lease,
            })
        })
        .collect();

    (
        StatusCode::OK,
        Json(json!({
            "ok": true,
            "tabs": enriched,
            "main_host": state.main_host.as_ref(),
            "pooled_sockets": pooled,
            "active_leases": lease_map.len(),
        })),
    )
}

async fn windows_handler(State(state): State<AppState>) -> impl IntoResponse {
    let start = Instant::now();
    let windows = match state.browser_mgr.list_windows(&state.browser_cdp).await {
        Ok(w) => w,
        Err(e) => {
            return (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "ok": false, "error": e })),
            );
        }
    };

    let live_ids: Vec<String> = windows
        .iter()
        .flat_map(|(_, _, tabs)| tabs.iter().map(|t| t.id.clone()))
        .collect();
    let lease_map = state.leases.snapshot_map(Some(&live_ids)).await;

    let out: Vec<Value> = windows
        .into_iter()
        .map(|(wid, bounds, tabs)| {
            let mut owners: Vec<String> = Vec::new();
            let mut seen_owners: HashSet<String> = HashSet::new();
            let tab_vals: Vec<Value> = tabs
                .into_iter()
                .map(|t| {
                    let lease = lease_map.get(&t.id);
                    if let Some(l) = lease {
                        if seen_owners.insert(l.agent_id.clone()) {
                            owners.push(l.agent_id.clone());
                        }
                    }
                    json!({
                        "id": t.id,
                        "title": t.title,
                        "type": t.target_type,
                        "url": t.url,
                        "webSocketDebuggerUrl": t.websocket_debugger_url,
                        "window_id": wid,
                        "lease": lease,
                    })
                })
                .collect();
            json!({
                "window_id": wid,
                "bounds": bounds,
                "tab_count": tab_vals.len(),
                "owners": owners,
                "tabs": tab_vals,
            })
        })
        .collect();

    let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
    (
        StatusCode::OK,
        Json(json!({
            "ok": true,
            "window_count": out.len(),
            "windows": out,
            "active_leases": lease_map.len(),
            "latency_ms": elapsed,
        })),
    )
}

async fn new_window_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    body: Bytes,
) -> impl IntoResponse {
    let start = Instant::now();
    let req: CreateWindowRequest = if body.is_empty() {
        CreateWindowRequest::default()
    } else {
        match serde_json::from_slice(&body) {
            Ok(r) => r,
            Err(e) => {
                return (
                    StatusCode::BAD_REQUEST,
                    Json(json!({ "ok": false, "error": format!("Invalid JSON body: {}", e) })),
                );
            }
        }
    };

    let url = req
        .url
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or("about:blank");
    if let Err(e) = check_url_or_blank(url) {
        return (StatusCode::BAD_REQUEST, Json(json!({ "ok": false, "error": e })));
    }

    let agent = resolve_agent_id(&headers, req.agent_id.as_deref());
    let seq = state.window_seq.fetch_add(1, Ordering::Relaxed);
    let created = match state
        .browser_mgr
        .create_window(
            &state.browser_cdp,
            CreateWindowOpts {
                url: url.to_string(),
                width: req.width,
                height: req.height,
                left: req.left,
                top: req.top,
                state: req.state,
                background: req.background.unwrap_or(false),
                isolated: req.isolated.unwrap_or(false),
                cascade_index: seq,
            },
        )
        .await
    {
        Ok(c) => c,
        Err(e) => {
            return (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "ok": false, "error": e })),
            );
        }
    };

    let lease_opts = LeaseOptions {
        read_only: req.read_only.unwrap_or(false),
        ephemeral: req.ephemeral.unwrap_or(false),
        auto_dismiss_dialogs: req.auto_dismiss_dialogs.unwrap_or(true),
    };
    let lease = if let Some(ref a) = agent {
        state
            .leases
            .acquire_with_opts(
                a,
                &created.target.id,
                created.window_id,
                created.browser_context_id.clone(),
                req.label,
                req.ttl_ms,
                lease_opts,
            )
            .await
            .ok()
    } else {
        None
    };

    // Arm event-driven CDP JS dialog healer + beforeunload guard on the newly created window tab
    if lease_opts.auto_dismiss_dialogs {
        if let Some(ref ws_url) = created.target.websocket_debugger_url {
            if let Ok(client) = state.tab_pool.get_or_connect(&created.target.id, ws_url).await {
                client.enable_dialog_healer().await;
            }
        }
    }

    let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
    (
        StatusCode::OK,
        Json(json!({
            "ok": true,
            "window_id": created.window_id,
            "bounds": created.bounds,
            "browser_context_id": created.browser_context_id,
            "target": created.target,
            "tab": created.target,
            "lease": lease,
            "latency_ms": elapsed,
        })),
    )
}

async fn close_window_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<CloseWindowRequest>,
) -> impl IntoResponse {
    let start = Instant::now();
    let agent = resolve_agent_id(&headers, req.agent_id.as_deref());
    let force = req.force.unwrap_or(false);

    let windows = match state.browser_mgr.list_windows(&state.browser_cdp).await {
        Ok(w) => w,
        Err(e) => {
            return (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({ "ok": false, "error": e })),
            );
        }
    };

    let Some((_, _, tabs)) = windows.into_iter().find(|(wid, _, _)| *wid == req.window_id) else {
        return (
            StatusCode::NOT_FOUND,
            Json(json!({
                "ok": false,
                "error": format!("No open Chrome window with window_id {}", req.window_id),
            })),
        );
    };

    // Refuse to close a window containing tabs leased by another agent unless force=true
    if !force {
        for t in &tabs {
            if let Err(conflict) = state
                .leases
                .check_access(&t.id, agent.as_deref(), true, false)
                .await
            {
                let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
                return TargetError::Conflict(conflict).into_response(elapsed);
            }
        }
    }

    let closed_ids: Vec<String> = tabs.iter().map(|t| t.id.clone()).collect();
    for tid in &closed_ids {
        close_tab_and_cleanup(&state, tid).await;
    }

    let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
    (
        StatusCode::OK,
        Json(json!({
            "ok": true,
            "window_id": req.window_id,
            "closed_tabs": closed_ids,
            "latency_ms": elapsed,
        })),
    )
}

async fn window_bounds_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<WindowBoundsRequest>,
) -> impl IntoResponse {
    let start = Instant::now();
    let agent = resolve_agent_id(&headers, req.agent_id.as_deref());
    let force = req.force.unwrap_or(false);

    if !force {
        if let Ok(windows) = state.browser_mgr.list_windows(&state.browser_cdp).await {
            if let Some((_, _, tabs)) = windows.into_iter().find(|(wid, _, _)| *wid == req.window_id) {
                for t in &tabs {
                    if let Err(conflict) = state
                        .leases
                        .check_access(&t.id, agent.as_deref(), true, false)
                        .await
                    {
                        let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
                        return TargetError::Conflict(conflict).into_response(elapsed);
                    }
                }
            }
        }
    }

    match state
        .browser_mgr
        .set_window_bounds(
            &state.browser_cdp,
            req.window_id,
            req.left,
            req.top,
            req.width,
            req.height,
            req.state.as_deref(),
        )
        .await
    {
        Ok(bounds) => {
            let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
            (
                StatusCode::OK,
                Json(json!({
                    "ok": true,
                    "window_id": req.window_id,
                    "bounds": bounds,
                    "latency_ms": elapsed,
                })),
            )
        }
        Err(e) => (
            StatusCode::BAD_REQUEST,
            Json(json!({ "ok": false, "error": e })),
        ),
    }
}

async fn leases_handler(State(state): State<AppState>) -> impl IntoResponse {
    let live_ids: Option<Vec<String>> = state
        .browser_mgr
        .get_all_targets()
        .await
        .ok()
        .map(|ts| ts.into_iter().map(|t| t.id).collect());
    let leases = state.leases.list(live_ids.as_deref()).await;
    (
        StatusCode::OK,
        Json(json!({
            "ok": true,
            "count": leases.len(),
            "leases": leases,
        })),
    )
}

async fn acquire_lease_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<AcquireLeaseRequest>,
) -> impl IntoResponse {
    let start = Instant::now();
    let Some(agent) = resolve_agent_id(&headers, req.agent_id.as_deref()) else {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({
                "ok": false,
                "error": "agent_id is required (pass in JSON body or X-Station-Agent header)",
            })),
        );
    };

    let lease_opts = LeaseOptions {
        read_only: req.read_only.unwrap_or(false),
        ephemeral: req.ephemeral.unwrap_or(false),
        auto_dismiss_dialogs: req.auto_dismiss_dialogs.unwrap_or(true),
    };

    // Case 1: Lease an existing tab by target_id
    if let Some(tid) = req.target_id.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        let target = match state.browser_mgr.resolve_strict_target(Some(tid), None).await {
            Ok(t) => t,
            Err(e) => return (StatusCode::BAD_REQUEST, Json(json!({ "ok": false, "error": e }))),
        };
        let window_info = state
            .browser_mgr
            .get_window_for_target(&state.browser_cdp, &target.id)
            .await
            .ok();
        let wid = window_info.as_ref().map(|(w, _)| *w);
        let bounds = window_info.map(|(_, b)| b);

        match state
            .leases
            .acquire_with_opts(&agent, &target.id, wid, None, req.label, req.ttl_ms, lease_opts)
            .await
        {
            Ok(lease) => {
                if lease_opts.auto_dismiss_dialogs {
                    if let Some(ref ws_url) = target.websocket_debugger_url {
                        if let Ok(client) = state.tab_pool.get_or_connect(&target.id, ws_url).await {
                            client.enable_dialog_healer().await;
                        }
                    }
                }
                let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
                return (
                    StatusCode::OK,
                    Json(json!({
                        "ok": true,
                        "lease": lease,
                        "window_id": wid,
                        "bounds": bounds,
                        "tab": target,
                        "target": target,
                        "latency_ms": elapsed,
                    })),
                );
            }
            Err(conflict) => {
                let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
                return TargetError::Conflict(conflict).into_response(elapsed);
            }
        }
    }

    // Case 2: Spawn a dedicated new window (default) or tab and lease it atomically
    let url = req
        .url
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or("about:blank");
    if let Err(e) = check_url_or_blank(url) {
        return (StatusCode::BAD_REQUEST, Json(json!({ "ok": false, "error": e })));
    }

    if req.new_window.unwrap_or(true) && req.window_id.is_none() {
        let seq = state.window_seq.fetch_add(1, Ordering::Relaxed);
        let created = match state
            .browser_mgr
            .create_window(
                &state.browser_cdp,
                CreateWindowOpts {
                    url: url.to_string(),
                    width: req.width,
                    height: req.height,
                    left: req.left,
                    top: req.top,
                    state: req.state,
                    background: req.background.unwrap_or(false),
                    isolated: req.isolated.unwrap_or(false),
                    cascade_index: seq,
                },
            )
            .await
        {
            Ok(c) => c,
            Err(e) => {
                return (
                    StatusCode::INTERNAL_SERVER_ERROR,
                    Json(json!({ "ok": false, "error": e })),
                );
            }
        };

        let lease = match state
            .leases
            .acquire_with_opts(
                &agent,
                &created.target.id,
                created.window_id,
                created.browser_context_id.clone(),
                req.label,
                req.ttl_ms,
                lease_opts,
            )
            .await
        {
            Ok(l) => l,
            Err(conflict) => {
                let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
                return TargetError::Conflict(conflict).into_response(elapsed);
            }
        };
        if lease_opts.auto_dismiss_dialogs {
            if let Some(ref ws_url) = created.target.websocket_debugger_url {
                if let Ok(client) = state.tab_pool.get_or_connect(&created.target.id, ws_url).await {
                    client.enable_dialog_healer().await;
                }
            }
        }

        let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
        (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "lease": lease,
                "window_id": created.window_id,
                "bounds": created.bounds,
                "browser_context_id": created.browser_context_id,
                "tab": created.target,
                "target": created.target,
                "latency_ms": elapsed,
            })),
        )
    } else {
        let bg = req.background.unwrap_or(true);
        let target = if let Some(wid) = req.window_id {
            match state
                .browser_mgr
                .create_tab_in_window(&state.browser_cdp, wid, url, bg)
                .await
            {
                Ok(t) => t,
                Err(e) => {
                    return (
                        StatusCode::INTERNAL_SERVER_ERROR,
                        Json(json!({ "ok": false, "error": e })),
                    );
                }
            }
        } else {
            match state
                .browser_mgr
                .create_tab_opts(url, bg, Some(&state.browser_cdp))
                .await
            {
                Ok(t) => t,
                Err(e) => {
                    return (
                        StatusCode::INTERNAL_SERVER_ERROR,
                        Json(json!({ "ok": false, "error": e })),
                    );
                }
            }
        };

        let wid = req.window_id.or_else(|| None);
        let wid = match wid {
            Some(w) => Some(w),
            None => state
                .browser_mgr
                .get_window_for_target(&state.browser_cdp, &target.id)
                .await
                .ok()
                .map(|(w, _)| w),
        };
        let lease = match state
            .leases
            .acquire_with_opts(&agent, &target.id, wid, None, req.label, req.ttl_ms, lease_opts)
            .await
        {
            Ok(l) => l,
            Err(conflict) => {
                let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
                return TargetError::Conflict(conflict).into_response(elapsed);
            }
        };
        if lease_opts.auto_dismiss_dialogs {
            if let Some(ref ws_url) = target.websocket_debugger_url {
                if let Ok(client) = state.tab_pool.get_or_connect(&target.id, ws_url).await {
                    client.enable_dialog_healer().await;
                }
            }
        }

        let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
        (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "lease": lease,
                "window_id": wid,
                "tab": target,
                "target": target,
                "latency_ms": elapsed,
            })),
        )
    }
}

async fn renew_lease_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<RenewLeaseRequest>,
) -> impl IntoResponse {
    let Some(agent) = resolve_agent_id(&headers, req.agent_id.as_deref()) else {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({
                "ok": false,
                "error": "agent_id is required (pass in JSON body or X-Station-Agent header)",
            })),
        );
    };

    match state
        .leases
        .renew(
            &agent,
            req.target_id.as_deref(),
            req.lease_id.as_deref(),
            req.ttl_ms,
        )
        .await
    {
        Ok(lease) => (StatusCode::OK, Json(json!({ "ok": true, "lease": lease }))),
        Err(e) => (StatusCode::BAD_REQUEST, Json(json!({ "ok": false, "error": e }))),
    }
}

async fn release_lease_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    body: Bytes,
) -> impl IntoResponse {
    let start = Instant::now();
    let req: ReleaseLeaseRequest = if body.is_empty() {
        ReleaseLeaseRequest::default()
    } else {
        match serde_json::from_slice(&body) {
            Ok(r) => r,
            Err(e) => {
                return (
                    StatusCode::BAD_REQUEST,
                    Json(json!({ "ok": false, "error": format!("Invalid JSON body: {}", e) })),
                );
            }
        }
    };

    let agent = resolve_agent_id(&headers, req.agent_id.as_deref());
    let force = req.force.unwrap_or(false);

    let released = match state
        .leases
        .release(
            agent.as_deref(),
            req.target_id.as_deref(),
            req.lease_id.as_deref(),
            req.window_id,
            force,
        )
        .await
    {
        Ok(list) => list,
        Err(conflict) => {
            let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
            return TargetError::Conflict(conflict).into_response(elapsed);
        }
    };

    let mut closed_tabs: Vec<String> = Vec::new();
    let mut closed_windows: Vec<i64> = Vec::new();

    if req.close_window.unwrap_or(false) {
        let mut target_wids: HashSet<i64> = HashSet::new();
        if let Some(w) = req.window_id {
            target_wids.insert(w);
        }
        for l in &released {
            if let Some(w) = l.window_id {
                target_wids.insert(w);
            }
        }
        if let Ok(windows) = state.browser_mgr.list_windows(&state.browser_cdp).await {
            for (wid, _, tabs) in windows {
                if !target_wids.contains(&wid) {
                    continue;
                }
                // Only close window if no OTHER active agent holds a lease inside it
                let mut blocked = false;
                if !force {
                    for t in &tabs {
                        if state
                            .leases
                            .check_access(&t.id, agent.as_deref(), true, false)
                            .await
                            .is_err()
                        {
                            blocked = true;
                            break;
                        }
                    }
                }
                if !blocked {
                    for t in tabs {
                        close_tab_and_cleanup(&state, &t.id).await;
                        closed_tabs.push(t.id);
                    }
                    closed_windows.push(wid);
                }
            }
        }
        // Also dispose any isolated contexts from released leases
        for l in &released {
            if let Some(ref ctx_id) = l.browser_context_id {
                if !state.leases.is_browser_context_in_use(ctx_id).await {
                    let _ = state
                        .browser_mgr
                        .dispose_browser_context(&state.browser_cdp, ctx_id)
                        .await;
                }
            }
        }
    } else if req.close_tab.unwrap_or(false) {
        for l in &released {
            close_tab_and_cleanup(&state, &l.target_id).await;
            if let Some(ref ctx_id) = l.browser_context_id {
                if !state.leases.is_browser_context_in_use(ctx_id).await {
                    let _ = state
                        .browser_mgr
                        .dispose_browser_context(&state.browser_cdp, ctx_id)
                        .await;
                }
            }
            closed_tabs.push(l.target_id.clone());
        }
    }

    let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
    (
        StatusCode::OK,
        Json(json!({
            "ok": true,
            "released": released,
            "closed_tabs": closed_tabs,
            "closed_windows": closed_windows,
            "latency_ms": elapsed,
        })),
    )
}

async fn navigate_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(payload): Json<NavigateRequest>,
) -> impl IntoResponse {
    let start = Instant::now();
    let agent = resolve_agent_id(&headers, payload.agent_id.as_deref());
    let force = payload.force.unwrap_or(false);

    if payload.new_window.unwrap_or(false) {
        if let Err(e) = check_url_or_blank(&payload.url) {
            return (StatusCode::BAD_REQUEST, Json(json!({ "ok": false, "error": e })));
        }
        let seq = state.window_seq.fetch_add(1, Ordering::Relaxed);
        let created = match state
            .browser_mgr
            .create_window(
                &state.browser_cdp,
                CreateWindowOpts {
                    url: payload.url.clone(),
                    width: payload.width,
                    height: payload.height,
                    left: payload.left,
                    top: payload.top,
                    state: payload.state.clone(),
                    background: payload.background.unwrap_or(false),
                    isolated: payload.isolated.unwrap_or(false),
                    cascade_index: seq,
                },
            )
            .await
        {
            Ok(c) => c,
            Err(e) => {
                return (
                    StatusCode::INTERNAL_SERVER_ERROR,
                    Json(json!({ "ok": false, "error": e })),
                );
            }
        };

        let lease = if let Some(ref a) = agent {
            state
                .leases
                .acquire(
                    a,
                    &created.target.id,
                    created.window_id,
                    created.browser_context_id.clone(),
                    payload.label.clone(),
                    payload.ttl_ms,
                )
                .await
                .ok()
        } else {
            None
        };

        return (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "window_id": created.window_id,
                "bounds": created.bounds,
                "browser_context_id": created.browser_context_id,
                "target": created.target,
                "tab": created.target,
                "lease": lease,
                "latency_ms": (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0,
            })),
        );
    }

    if let Err(e) = check_url(&payload.url) {
        return (StatusCode::BAD_REQUEST, Json(json!({ "ok": false, "error": e })));
    }

    if payload.new_tab.unwrap_or(false) || payload.window_id.is_some() {
        let bg = payload.background.unwrap_or(false);
        let target = if let Some(wid) = payload.window_id {
            match state
                .browser_mgr
                .create_tab_in_window(&state.browser_cdp, wid, &payload.url, bg)
                .await
            {
                Ok(t) => t,
                Err(e) => {
                    return (
                        StatusCode::INTERNAL_SERVER_ERROR,
                        Json(json!({ "ok": false, "error": e })),
                    );
                }
            }
        } else {
            match state
                .browser_mgr
                .create_tab_opts(&payload.url, bg, Some(&state.browser_cdp))
                .await
            {
                Ok(t) => t,
                Err(e) => {
                    return (
                        StatusCode::INTERNAL_SERVER_ERROR,
                        Json(json!({ "ok": false, "error": e })),
                    );
                }
            }
        };

        let wid = match payload.window_id {
            Some(w) => Some(w),
            None => state
                .browser_mgr
                .get_window_for_target(&state.browser_cdp, &target.id)
                .await
                .ok()
                .map(|(w, _)| w),
        };

        let lease = if let Some(ref a) = agent {
            state
                .leases
                .acquire(a, &target.id, wid, None, payload.label.clone(), payload.ttl_ms)
                .await
                .ok()
        } else {
            None
        };

        return (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "window_id": wid,
                "target": target,
                "tab": target,
                "lease": lease,
                "latency_ms": (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0,
            })),
        );
    }

    let (resolved_tid, client) = match resolve_client(
        &state,
        payload.target_id.as_deref(),
        payload.session.as_deref(),
        agent.as_deref(),
        true,
        force,
    )
    .await
    {
        Ok(c) => c,
        Err(e) => {
            let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
            return e.into_response(elapsed);
        }
    };
    match client.navigate(&payload.url).await {
        Ok(val) => (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "target_id": resolved_tid,
                "result": val,
                "latency_ms": (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0,
            })),
        ),
        Err(e) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "ok": false, "error": e })),
        ),
    }
}

async fn screenshot_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    body: Bytes,
) -> impl IntoResponse {
    let start = Instant::now();
    let req: ScreenshotRequest = if body.is_empty() {
        ScreenshotRequest::default()
    } else {
        serde_json::from_slice(&body).unwrap_or_default()
    };
    let fmt = req.format.as_deref().unwrap_or("png");
    let full_page = req.full_page.unwrap_or(false);
    let agent = resolve_agent_id(&headers, req.agent_id.as_deref());

    let (resolved_tid, client) = match resolve_client(
        &state,
        req.target_id.as_deref(),
        req.session.as_deref(),
        agent.as_deref(),
        false,
        false,
    )
    .await
    {
        Ok(c) => c,
        Err(e) => {
            let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
            return e.into_response(elapsed);
        }
    };

    match client.capture_screenshot_opts(fmt, full_page).await {
        Ok(b64) => (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "target_id": resolved_tid,
                "format": if fmt.eq_ignore_ascii_case("jpg") || fmt.eq_ignore_ascii_case("jpeg") { "jpeg" } else if fmt.eq_ignore_ascii_case("webp") { "webp" } else { "png" },
                "image_base64": b64,
                "latency_ms": (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0,
            })),
        ),
        Err(e) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "ok": false, "error": e })),
        ),
    }
}

async fn snapshot_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    body: Bytes,
) -> impl IntoResponse {
    let start = Instant::now();
    let req: SnapshotRequest = if body.is_empty() {
        SnapshotRequest::default()
    } else {
        serde_json::from_slice(&body).unwrap_or_default()
    };
    let agent = resolve_agent_id(&headers, req.agent_id.as_deref());
    let force = req.force.unwrap_or(false);
    let js = dom::build_snapshot_js(req.viewport_only.unwrap_or(false), req.max_elements.unwrap_or(120));
    match eval_resolved(
        &state,
        req.target_id.as_deref(),
        req.session.as_deref(),
        agent.as_deref(),
        true,
        force,
        &js,
        15000,
    )
    .await
    {
        Ok(val) => (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "data": val,
                "latency_ms": (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0,
            })),
        ),
        Err(e) => {
            let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
            e.into_response(elapsed)
        }
    }
}

async fn act_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(params): Json<ActParams>,
) -> impl IntoResponse {
    let start = Instant::now();
    let trace_id = resolve_trace_id(&headers);
    let agent = resolve_agent_id(&headers, params.agent_id.as_deref());
    let force = params.force.unwrap_or(false);

    let (resolved_tid, client) = match resolve_client(
        &state,
        params.target_id.as_deref(),
        params.session.as_deref(),
        agent.as_deref(),
        true,
        force,
    )
    .await
    {
        Ok(pair) => pair,
        Err(e) => {
            let elapsed_us = start.elapsed().as_micros() as u64;
            let elapsed = (elapsed_us as f64 / 10.0).round() / 100.0;
            state.telemetry.record_request(
                &trace_id, "/act", agent.as_deref(), None, 409,
                Some("CONFLICT"), false, false, None, elapsed_us, None,
            );
            return e.into_response_traced(&trace_id, elapsed, OpClass::Mutating, false);
        }
    };

    if let Some(ref tid) = resolved_tid {
        if state.leases.is_read_only(tid).await {
            if let Err(msg) = safety::check_write_policy(true, OpClass::Mutating, None) {
                let elapsed_us = start.elapsed().as_micros() as u64;
                let elapsed = (elapsed_us as f64 / 10.0).round() / 100.0;
                state.telemetry.record_request(
                    &trace_id, "/act", agent.as_deref(), None, 403,
                    Some("POLICY_DENIED"), false, false, None, elapsed_us, None,
                );
                return TargetError::PolicyDenied(msg).into_response_traced(
                    &trace_id,
                    elapsed,
                    OpClass::Mutating,
                    false,
                );
            }
        }
    }

    let js = dom::build_act_js(&params);
    match client.eval_js(&js, 15000).await {
        Ok(val) => {
            let inner_ok = val.get("ok").and_then(|b| b.as_bool()).unwrap_or(true);
            let inner_err = val.get("error").and_then(|s| s.as_str()).map(String::from);
            let elapsed_us = start.elapsed().as_micros() as u64;
            let elapsed = (elapsed_us as f64 / 10.0).round() / 100.0;
            state.telemetry.record_request(
                &trace_id,
                "/act",
                agent.as_deref(),
                None,
                if inner_ok { 200 } else { 422 },
                if inner_ok { None } else { Some("SELECTOR_DRIFT") },
                false,
                false,
                None,
                elapsed_us,
                None,
            );
            (
                StatusCode::OK,
                Json(json!({
                    "ok": inner_ok,
                    "trace_id": trace_id,
                    "data": val,
                    "error": inner_err,
                    "latency_ms": elapsed,
                })),
            )
        }
        Err(err) => {
            let sent = !is_pre_send_error(&err);
            let cls = classify_error(&err, OpClass::Mutating, sent);
            let elapsed_us = start.elapsed().as_micros() as u64;
            let elapsed = (elapsed_us as f64 / 10.0).round() / 100.0;
            state.telemetry.record_request(
                &trace_id,
                "/act",
                agent.as_deref(),
                None,
                cls.http_status,
                Some(cls.fault_class.as_str()),
                cls.retryable,
                cls.side_effect_uncertain,
                None,
                elapsed_us,
                None,
            );
            build_error_response(&trace_id, elapsed, &err, OpClass::Mutating, sent, PageValidity::Unknown)
        }
    }
}

async fn read_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    body: Bytes,
) -> impl IntoResponse {
    let start = Instant::now();
    let req: ReadRequest = if body.is_empty() {
        ReadRequest::default()
    } else {
        serde_json::from_slice(&body).unwrap_or_default()
    };
    let agent = resolve_agent_id(&headers, req.agent_id.as_deref());
    let max_chars = req.max_chars.unwrap_or(40_000);
    let js = dom::build_read_js(max_chars);

    // Optional ephemeral background URL read: opens URL in background tab, waits for load, extracts Markdown, closes tab.
    if let Some(ref url) = req.url.as_ref().filter(|u| !u.trim().is_empty()) {
        if let Err(e) = check_url(url) {
            return (StatusCode::BAD_REQUEST, Json(json!({ "ok": false, "error": e })));
        }
        let created = if let Some(wid) = req.window_id {
            match state
                .browser_mgr
                .create_tab_in_window(&state.browser_cdp, wid, url, true)
                .await
            {
                Ok(t) => t,
                Err(e) => return (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e }))),
            }
        } else {
            match state
                .browser_mgr
                .create_tab_opts(url, true, Some(&state.browser_cdp))
                .await
            {
                Ok(t) => t,
                Err(e) => return (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e }))),
            }
        };
        let wait_budget = Duration::from_millis(req.wait_ms.unwrap_or(2200).clamp(200, 15000));
        let poll_start = Instant::now();
        while poll_start.elapsed() < wait_budget {
            tokio::time::sleep(Duration::from_millis(250)).await;
            if let Ok(state_val) = eval_resolved(&state, Some(&created.id), None, None, false, true, "document.readyState", 2000).await {
                if state_val.as_str() == Some("complete") {
                    // Brief settle window for SPA hydration
                    tokio::time::sleep(Duration::from_millis(350)).await;
                    break;
                }
            }
        }
        let read_res = eval_resolved(&state, Some(&created.id), None, None, false, true, &js, 15000).await;
        close_tab_and_cleanup(&state, &created.id).await;

        return match read_res {
            Ok(val) => (
                StatusCode::OK,
                Json(json!({
                    "ok": true,
                    "data": val,
                    "latency_ms": (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0,
                })),
            ),
            Err(e) => {
                let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
                e.into_response(elapsed)
            }
        };
    }

    match eval_resolved(
        &state,
        req.target_id.as_deref(),
        req.session.as_deref(),
        agent.as_deref(),
        false,
        false,
        &js,
        15000,
    )
    .await
    {
        Ok(val) => (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "data": val,
                "latency_ms": (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0,
            })),
        ),
        Err(e) => {
            let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
            e.into_response(elapsed)
        }
    }
}

async fn upload_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<UploadRequest>,
) -> impl IntoResponse {
    let start = Instant::now();
    if req.files.is_empty() {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({ "ok": false, "error": "files array cannot be empty" })),
        );
    }

    let agent = resolve_agent_id(&headers, req.agent_id.as_deref());
    let force = req.force.unwrap_or(false);

    let (resolved_tid, client) = match resolve_client(
        &state,
        req.target_id.as_deref(),
        req.session.as_deref(),
        agent.as_deref(),
        true,
        force,
    )
    .await
    {
        Ok(c) => c,
        Err(e) => {
            let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
            return e.into_response(elapsed);
        }
    };

    // Serialize multi-step chunked DataTransfer uploads per tab so window.__stationUploadFiles never races.
    let lock_key = resolved_tid.clone().unwrap_or_else(|| "__main__".to_string());
    let tab_mutex = state.leases.tab_lock(&lock_key).await;
    let _upload_guard = tab_mutex.lock().await;

    if let Err(e) = client.eval_js("window.__stationUploadFiles = []; true", 5000).await {
        return (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e })));
    }

    const CHUNK_SIZE: usize = 512 * 1024; // 512 KB binary -> ~683 KB base64 per CDP call
    for path_str in &req.files {
        let path = PathBuf::from(path_str);
        let meta = match std::fs::metadata(&path) {
            Ok(m) if m.is_file() => m,
            _ => {
                let _ = client.eval_js("window.__stationUploadFiles = null; true", 2000).await;
                return (
                    StatusCode::BAD_REQUEST,
                    Json(json!({ "ok": false, "error": format!("File not found or not a regular file: {}", path_str) })),
                );
            }
        };
        if meta.len() > 200 * 1024 * 1024 {
            let _ = client.eval_js("window.__stationUploadFiles = null; true", 2000).await;
            return (
                StatusCode::BAD_REQUEST,
                Json(json!({ "ok": false, "error": "File exceeds 200 MB safety cap" })),
            );
        }
        let bytes = match std::fs::read(&path) {
            Ok(b) => b,
            Err(e) => {
                let _ = client.eval_js("window.__stationUploadFiles = null; true", 2000).await;
                return (
                    StatusCode::BAD_REQUEST,
                    Json(json!({ "ok": false, "error": format!("Failed to read {}: {}", path_str, e) })),
                );
            }
        };

        let _ = client.eval_js("window.__stationUploadParts = []; true", 5000).await;
        for chunk in bytes.chunks(CHUNK_SIZE) {
            let b64 = base64::engine::general_purpose::STANDARD.encode(chunk);
            let b64_json = serde_json::to_string(&b64).unwrap_or_else(|_| "\"\"".into());
            let push_js = format!(
                "window.__stationUploadParts.push(Uint8Array.from(atob({}), c => c.charCodeAt(0))); true",
                b64_json
            );
            if let Err(e) = client.eval_js(&push_js, 15000).await {
                return (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e })));
            }
        }

        let filename = path.file_name().and_then(|n| n.to_str()).unwrap_or("upload.bin");
        let mime = dom::mime_for_filename(filename);
        let name_json = serde_json::to_string(filename).unwrap_or_else(|_| "\"upload.bin\"".into());
        let mime_json = serde_json::to_string(mime).unwrap_or_else(|_| "\"application/octet-stream\"".into());
        let finalize_js = format!(
            "window.__stationUploadFiles.push(new File(window.__stationUploadParts, {}, {{ type: {} }})); window.__stationUploadParts = null; true",
            name_json, mime_json
        );
        if let Err(e) = client.eval_js(&finalize_js, 10000).await {
            return (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e })));
        }
    }

    let attach_js = dom::build_upload_attach_js(req.selector.as_deref().unwrap_or("input[type=\"file\"]"));
    match client.eval_js(&attach_js, 10000).await {
        Ok(val) => {
            let ok = val.get("ok").and_then(|b| b.as_bool()).unwrap_or(false);
            let err = val.get("error").and_then(|s| s.as_str()).map(String::from);
            (
                StatusCode::OK,
                Json(json!({
                    "ok": ok,
                    "data": val,
                    "error": err,
                    "latency_ms": (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0,
                })),
            )
        }
        Err(e) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "ok": false, "error": e })),
        ),
    }
}

async fn new_tab_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(payload): Json<NavigateRequest>,
) -> impl IntoResponse {
    let agent = resolve_agent_id(&headers, payload.agent_id.as_deref());

    if payload.new_window.unwrap_or(false) {
        if let Err(e) = check_url_or_blank(&payload.url) {
            return (StatusCode::BAD_REQUEST, Json(json!({ "ok": false, "error": e })));
        }
        let seq = state.window_seq.fetch_add(1, Ordering::Relaxed);
        let created = match state
            .browser_mgr
            .create_window(
                &state.browser_cdp,
                CreateWindowOpts {
                    url: payload.url.clone(),
                    width: payload.width,
                    height: payload.height,
                    left: payload.left,
                    top: payload.top,
                    state: payload.state.clone(),
                    background: payload.background.unwrap_or(false),
                    isolated: payload.isolated.unwrap_or(false),
                    cascade_index: seq,
                },
            )
            .await
        {
            Ok(c) => c,
            Err(e) => return (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e }))),
        };
        let lease = if let Some(ref a) = agent {
            state
                .leases
                .acquire(
                    a,
                    &created.target.id,
                    created.window_id,
                    created.browser_context_id.clone(),
                    payload.label.clone(),
                    payload.ttl_ms,
                )
                .await
                .ok()
        } else {
            None
        };
        return (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "window_id": created.window_id,
                "bounds": created.bounds,
                "browser_context_id": created.browser_context_id,
                "tab": created.target,
                "target": created.target,
                "lease": lease,
            })),
        );
    }

    if let Err(e) = check_url(&payload.url) {
        return (StatusCode::BAD_REQUEST, Json(json!({ "ok": false, "error": e })));
    }
    let bg = payload.background.unwrap_or(false);
    let created = if let Some(wid) = payload.window_id {
        state
            .browser_mgr
            .create_tab_in_window(&state.browser_cdp, wid, &payload.url, bg)
            .await
    } else {
        state
            .browser_mgr
            .create_tab_opts(&payload.url, bg, Some(&state.browser_cdp))
            .await
    };
    match created {
        Ok(target) => {
            let wid = match payload.window_id {
                Some(w) => Some(w),
                None => state
                    .browser_mgr
                    .get_window_for_target(&state.browser_cdp, &target.id)
                    .await
                    .ok()
                    .map(|(w, _)| w),
            };
            let lease = if let Some(ref a) = agent {
                state
                    .leases
                    .acquire(a, &target.id, wid, None, payload.label.clone(), payload.ttl_ms)
                    .await
                    .ok()
            } else {
                None
            };
            (
                StatusCode::OK,
                Json(json!({
                    "ok": true,
                    "window_id": wid,
                    "tab": target,
                    "lease": lease,
                })),
            )
        }
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e }))),
    }
}

async fn activate_tab_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(payload): Json<TabActionRequest>,
) -> impl IntoResponse {
    let agent = resolve_agent_id(&headers, payload.agent_id.as_deref());
    let force = payload.force.unwrap_or(false);
    if let Err(conflict) = state
        .leases
        .check_access(&payload.target_id, agent.as_deref(), true, force)
        .await
    {
        return TargetError::Conflict(conflict).into_response(0.0);
    }
    let _ = state.browser_mgr.activate_tab(&payload.target_id).await;
    (StatusCode::OK, Json(json!({ "ok": true })))
}

async fn close_tab_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(payload): Json<TabActionRequest>,
) -> impl IntoResponse {
    let agent = resolve_agent_id(&headers, payload.agent_id.as_deref());
    let force = payload.force.unwrap_or(false);
    if let Err(conflict) = state
        .leases
        .check_access(&payload.target_id, agent.as_deref(), true, force)
        .await
    {
        return TargetError::Conflict(conflict).into_response(0.0);
    }
    close_tab_and_cleanup(&state, &payload.target_id).await;
    (StatusCode::OK, Json(json!({ "ok": true })))
}

async fn command_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(payload): Json<CommandRequest>,
) -> impl IntoResponse {
    let start = Instant::now();
    let trace_id = resolve_trace_id(&headers);
    let code = payload.code.unwrap_or_default();
    let timeout = payload.timeout.unwrap_or(30000);
    let action = payload.action.as_deref().unwrap_or("exec");
    let explicit_ro = payload.read_only.unwrap_or(false);
    let op_class = if explicit_ro { OpClass::ReadOnly } else { OpClass::Mutating };

    let session = payload.session.as_deref();
    let target_id = payload.target_id.as_deref();
    let agent = resolve_agent_id(&headers, payload.agent_id.as_deref());
    let force = payload.force.unwrap_or(false);

    let (resolved_tid, client) = match resolve_client(
        &state,
        target_id,
        session,
        agent.as_deref(),
        true,
        force,
    )
    .await
    {
        Ok(pair) => pair,
        Err(TargetError::Conflict(conflict)) => {
            let elapsed_us = start.elapsed().as_micros() as u64;
            let latency_rounded = (elapsed_us as f64 / 10.0).round() / 100.0;
            state.telemetry.record_request(
                &trace_id, "/command", agent.as_deref(), session, 409,
                Some("CONFLICT"), false, false, None, elapsed_us, None,
            );
            return build_conflict_response(&trace_id, latency_rounded, conflict);
        }
        Err(other) => {
            let elapsed_us = start.elapsed().as_micros() as u64;
            let latency_rounded = (elapsed_us as f64 / 10.0).round() / 100.0;
            let msg = match &other {
                TargetError::BadRequest(m) | TargetError::PolicyDenied(m) => m.clone(),
                TargetError::Conflict(c) => c.to_error_string(),
            };
            let cls = classify_error(&msg, op_class, false);
            state.telemetry.record_request(
                &trace_id, "/command", agent.as_deref(), session, cls.http_status,
                Some(cls.fault_class.as_str()), cls.retryable, false, None, elapsed_us, None,
            );
            // Keep HTTP 200 for legacy /command error callers, while embedding full v2 error contract fields!
            return (
                StatusCode::OK,
                Json(json!({
                    "ok": false,
                    "trace_id": trace_id,
                    "data": Value::Null,
                    "error": msg,
                    "code": cls.code,
                    "fault_class": cls.fault_class.as_str(),
                    "retryable": cls.retryable,
                    "side_effect_uncertain": false,
                    "page_validity": PageValidity::Unknown.as_str(),
                    "recovery_hint": cls.recovery_hint,
                    "latency_ms": latency_rounded,
                })),
            );
        }
    };

    // Enforce daemon-level read_only lease lock (rejects mutating /command unless caller declares read_only: true)
    if let Some(ref tid) = resolved_tid {
        if state.leases.is_read_only(tid).await && !explicit_ro {
            if let Err(msg) = safety::check_write_policy(true, OpClass::Mutating, None) {
                let elapsed_us = start.elapsed().as_micros() as u64;
                let latency_rounded = (elapsed_us as f64 / 10.0).round() / 100.0;
                state.telemetry.record_request(
                    &trace_id, "/command", agent.as_deref(), session, 403,
                    Some("POLICY_DENIED"), false, false, None, elapsed_us, None,
                );
                return build_error_response(
                    &trace_id, latency_rounded, &msg, OpClass::Mutating, false, PageValidity::Unknown,
                );
            }
        }
    }

    let res: Result<Value, String> = if action == "raw" {
        let method = payload.method.as_deref().unwrap_or("Runtime.evaluate");
        match client
            .send_raw_command(method, payload.params.unwrap_or_else(|| json!({})), timeout)
            .await
        {
            Ok(resp) => {
                if let Some(err) = resp.get("error") {
                    Err(err
                        .get("message")
                        .and_then(|m| m.as_str())
                        .unwrap_or("CDP error")
                        .to_string())
                } else if method == "Runtime.evaluate" {
                    extract_eval_result(&resp)
                } else {
                    Ok(resp.get("result").cloned().unwrap_or(resp))
                }
            }
            Err(e) => Err(e),
        }
    } else if explicit_ro {
        client.eval_js_readonly(&code, timeout).await
    } else {
        client.eval_js(&code, timeout).await
    };

    let elapsed_us = start.elapsed().as_micros() as u64;
    let latency_rounded = (elapsed_us as f64 / 10.0).round() / 100.0;

    match res {
        Ok(val) => {
            state.telemetry.record_request(
                &trace_id, "/command", agent.as_deref(), session, 200,
                None, false, false, None, elapsed_us, None,
            );
            (
                StatusCode::OK,
                Json(json!({
                    "ok": true,
                    "trace_id": trace_id,
                    "data": val,
                    "error": Value::Null,
                    "latency_ms": latency_rounded,
                })),
            )
        }
        Err(err) => {
            let sent = !is_pre_send_error(&err);
            let cls = classify_error(&err, op_class, sent);
            state.telemetry.record_request(
                &trace_id, "/command", agent.as_deref(), session, cls.http_status,
                Some(cls.fault_class.as_str()), cls.retryable, cls.side_effect_uncertain,
                None, elapsed_us, None,
            );
            // Preserves legacy HTTP 200 on /command JS errors while shipping the full v2 contract!
            (
                StatusCode::OK,
                Json(json!({
                    "ok": false,
                    "trace_id": trace_id,
                    "data": Value::Null,
                    "error": err,
                    "code": cls.code,
                    "fault_class": cls.fault_class.as_str(),
                    "retryable": cls.retryable,
                    "side_effect_uncertain": cls.side_effect_uncertain,
                    "page_validity": PageValidity::Unknown.as_str(),
                    "recovery_hint": cls.recovery_hint,
                    "latency_ms": latency_rounded,
                })),
            )
        }
    }
}

async fn inject_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(payload): Json<InjectRequest>,
) -> impl IntoResponse {
    let start = Instant::now();
    let auto_send = payload.auto_send.unwrap_or(true);
    let agent = resolve_agent_id(&headers, payload.agent_id.as_deref());
    let force = payload.force.unwrap_or(false);

    let (_, client) = match resolve_client(
        &state,
        payload.target_id.as_deref(),
        payload.session.as_deref(),
        agent.as_deref(),
        true,
        force,
    )
    .await
    {
        Ok(c) => c,
        Err(e) => {
            let elapsed = (start.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
            return e.into_response(elapsed);
        }
    };

    let res = gemini::inject_prompt(&client, &payload.prompt, auto_send).await;
    let elapsed = start.elapsed().as_secs_f64() * 1000.0;
    let latency_rounded = (elapsed * 100.0).round() / 100.0;

    match res {
        Ok(data) => (
            StatusCode::OK,
            Json(json!({
                "ok": true,
                "data": data,
                "latency_ms": latency_rounded,
            })),
        ),
        Err(e) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({
                "ok": false,
                "error": e,
                "latency_ms": latency_rounded,
            })),
        ),
    }
}

// ─────────────────────────────────────────────────────────────────────────────
// Station v2 Endpoints: /health, Telemetry Lake, Browser Cookie Export, Recipes, Evolve
// ─────────────────────────────────────────────────────────────────────────────

async fn health_handler(State(state): State<AppState>) -> impl IntoResponse {
    let sup = state.supervisor.snapshot().await;
    let cdp_alive = state.cdp.is_alive();
    let browser_cdp_alive = state.browser_cdp.is_alive();
    let active_leases = state.leases.list(None).await.len();
    let ok = browser_cdp_alive || cdp_alive;
    let status = if ok { StatusCode::OK } else { StatusCode::SERVICE_UNAVAILABLE };
    (
        status,
        Json(json!({
            "ok": ok,
            "daemon": DAEMON_NAME,
            "version": env!("CARGO_PKG_VERSION"),
            "pid": std::process::id(),
            "port": state.port,
            "cdp_alive": cdp_alive,
            "browser_cdp_alive": browser_cdp_alive,
            "supervisor": sup,
            "active_leases": active_leases,
            "dialogs_healed": state.cdp.dialogs_healed_count(),
            "telemetry_dropped": state.telemetry.dropped_count(),
        })),
    )
}

#[derive(Debug, Default, Deserialize)]
struct TelemetryQuery {
    hours: Option<i64>,
}

async fn telemetry_summary_handler(
    State(state): State<AppState>,
    Query(q): Query<TelemetryQuery>,
) -> impl IntoResponse {
    match state.telemetry.query_summary(q.hours.unwrap_or(24)) {
        Ok(v) => (StatusCode::OK, Json(json!({ "ok": true, "summary": v }))),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e }))),
    }
}

async fn telemetry_anomalies_handler(
    State(state): State<AppState>,
    Query(q): Query<TelemetryQuery>,
) -> impl IntoResponse {
    match state.telemetry.query_anomalies(q.hours.unwrap_or(24)) {
        Ok(v) => (StatusCode::OK, Json(json!({ "ok": true, "anomalies": v }))),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e }))),
    }
}

#[derive(Debug, Default, Deserialize)]
struct CookieExportQuery {
    domain: Option<String>,
    browser_context_id: Option<String>,
}

/// Spike 0A GO: Browser-level Storage.getCookies — requires ZERO open Gemini/domain tabs!
/// Authenticated by X-Station-Token; cookie values are NEVER written to logs or SQLite.
async fn cookies_export_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Query(q): Query<CookieExportQuery>,
) -> impl IntoResponse {
    let start = Instant::now();
    let trace_id = resolve_trace_id(&headers);
    let domain_filter = q
        .domain
        .as_deref()
        .map(|s| s.trim().to_ascii_lowercase())
        .filter(|s| !s.is_empty());

    match state
        .browser_cdp
        .get_cookies_browser(q.browser_context_id.as_deref())
        .await
    {
        Ok(res) => {
            let raw_cookies = res
                .get("cookies")
                .and_then(|c| c.as_array())
                .cloned()
                .unwrap_or_default();
            let filtered: Vec<Value> = if let Some(ref dom) = domain_filter {
                raw_cookies
                    .into_iter()
                    .filter(|c| {
                        c.get("domain")
                            .and_then(|d| d.as_str())
                            .map(|d| {
                                let dl = d.trim_start_matches('.').to_ascii_lowercase();
                                dl == *dom || dl.ends_with(&format!(".{}", dom))
                            })
                            .unwrap_or(false)
                    })
                    .collect()
            } else {
                raw_cookies
            };
            let elapsed_us = start.elapsed().as_micros() as u64;
            state.telemetry.record_request(
                &trace_id,
                "/cookies/export",
                None,
                domain_filter.as_deref(),
                200,
                None,
                false,
                false,
                None,
                elapsed_us,
                None,
            );
            (
                StatusCode::OK,
                Json(json!({
                    "ok": true,
                    "trace_id": trace_id,
                    "count": filtered.len(),
                    "cookies": filtered,
                    "latency_ms": (elapsed_us as f64 / 10.0).round() / 100.0,
                })),
            )
        }
        Err(e) => {
            let elapsed_us = start.elapsed().as_micros() as u64;
            let latency_ms = (elapsed_us as f64 / 10.0).round() / 100.0;
            build_error_response(
                &trace_id,
                latency_ms,
                &e,
                OpClass::ReadOnly,
                false,
                PageValidity::Unknown,
            )
        }
    }
}

async fn recipes_list_handler(State(state): State<AppState>) -> impl IntoResponse {
    let list = recipes::list_recipes(&state.recipes_dir);
    (
        StatusCode::OK,
        Json(json!({
            "ok": true,
            "recipes_dir": state.recipes_dir.display().to_string(),
            "count": list.len(),
            "recipes": list,
        })),
    )
}

#[derive(Debug, Deserialize)]
struct RecipeRunRequest {
    recipe_id: String,
    session: Option<String>,
    target_id: Option<String>,
    agent_id: Option<String>,
    force: Option<bool>,
}

async fn recipe_run_handler(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<RecipeRunRequest>,
) -> impl IntoResponse {
    let start = Instant::now();
    let trace_id = resolve_trace_id(&headers);
    let agent = resolve_agent_id(&headers, req.agent_id.as_deref());
    let recipe = match recipes::load_recipe(&state.recipes_dir, &req.recipe_id) {
        Ok(r) => r,
        Err(e) => {
            return build_error_response(&trace_id, 0.0, &e, OpClass::ReadOnly, false, PageValidity::Unknown);
        }
    };

    let (_, client) = match resolve_client(
        &state,
        req.target_id.as_deref(),
        req.session.as_deref().or(Some(recipe.domain.as_str())),
        agent.as_deref(),
        false,
        req.force.unwrap_or(false),
    )
    .await
    {
        Ok(pair) => pair,
        Err(e) => {
            let elapsed = (start.elapsed().as_micros() as f64 / 10.0).round() / 100.0;
            return e.into_response_traced(&trace_id, elapsed, OpClass::ReadOnly, false);
        }
    };

    let js = recipes::build_recipe_eval_js(&recipe);
    match client.eval_js_readonly(&js, recipe.timeout_ms).await {
        Ok(eval_val) => {
            let result = recipes::process_recipe_eval(
                &recipe,
                &eval_val,
                &trace_id,
                Some(&state.telemetry),
                Some(&state.gold_eval_path),
            );
            let elapsed_us = start.elapsed().as_micros() as u64;
            let latency_ms = (elapsed_us as f64 / 10.0).round() / 100.0;
            let (status, fault) = match result.page_validity {
                PageValidity::ChallengeCaptcha => (StatusCode::TOO_MANY_REQUESTS, Some("CHALLENGE_BLOCKED")),
                PageValidity::LoginWall => (StatusCode::UNAUTHORIZED, Some("AUTH_EXPIRED")),
                PageValidity::HttpError | PageValidity::EmptyLoad => (StatusCode::BAD_GATEWAY, Some("CHROME_OFFLINE")),
                _ if result.drift_detected => (StatusCode::UNPROCESSABLE_ENTITY, Some("SELECTOR_DRIFT")),
                _ => (StatusCode::OK, None),
            };
            state.telemetry.record_request(
                &trace_id,
                "/recipe/run",
                agent.as_deref(),
                Some(&recipe.domain),
                status.as_u16(),
                fault,
                false,
                false,
                Some(result.page_validity.as_str()),
                elapsed_us,
                if result.healed_via_fallback { Some("fallback_selector") } else { None },
            );
            (
                status,
                Json(json!({
                    "ok": result.ok,
                    "trace_id": trace_id,
                    "result": result,
                    "fault_class": fault,
                    "retryable": false,
                    "side_effect_uncertain": false,
                    "latency_ms": latency_ms,
                })),
            )
        }
        Err(e) => {
            let elapsed_us = start.elapsed().as_micros() as u64;
            let latency_ms = (elapsed_us as f64 / 10.0).round() / 100.0;
            build_error_response(&trace_id, latency_ms, &e, OpClass::ReadOnly, true, PageValidity::Unknown)
        }
    }
}

async fn evolve_ledger_handler(State(state): State<AppState>) -> impl IntoResponse {
    match evolve::list_ledger(&state.telemetry.db_path, 50) {
        Ok(rows) => (StatusCode::OK, Json(json!({ "ok": true, "entries": rows }))),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e }))),
    }
}

#[derive(Debug, Default, Deserialize)]
struct EvolveTuneRequest {
    dry_run: Option<bool>,
}

async fn evolve_tune_handler(
    State(state): State<AppState>,
    body: Bytes,
) -> impl IntoResponse {
    let req: EvolveTuneRequest = if body.is_empty() {
        EvolveTuneRequest::default()
    } else {
        serde_json::from_slice(&body).unwrap_or_default()
    };
    match evolve::run_tune(&state.telemetry.db_path, &state.recipes_dir, req.dry_run.unwrap_or(false)) {
        Ok(report) => (StatusCode::OK, Json(json!({ "ok": true, "report": report }))),
        Err(e) => (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({ "ok": false, "error": e }))),
    }
}

#[derive(Debug, Deserialize)]
struct EvolveRollbackRequest {
    ledger_id: i64,
}

async fn evolve_rollback_handler(
    State(state): State<AppState>,
    Json(req): Json<EvolveRollbackRequest>,
) -> impl IntoResponse {
    match evolve::rollback_tuning(&state.telemetry.db_path, &state.recipes_dir, req.ledger_id) {
        Ok(v) => (StatusCode::OK, Json(v)),
        Err(e) => (StatusCode::BAD_REQUEST, Json(json!({ "ok": false, "error": e }))),
    }
}

#[cfg(test)]
mod tests {
    use super::is_main;

    #[test]
    fn is_main_matches_host_and_subdomains_only() {
        assert!(is_main("gemini.google.com", "gemini.google.com"));
        assert!(is_main("www.linkedin.com", "linkedin.com"));
        assert!(!is_main("www.linkedin.com", "instagram.com"));
        assert!(!is_main("notlinkedin.com", "linkedin.com"));
        assert!(!is_main("about:blank", "x.com"));
    }
}
