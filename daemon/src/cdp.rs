//! Persistent Chrome DevTools Protocol WebSocket transport, tab socket pool,
//! and native event-driven JS dialog healer.
//!
//! v2 fixes:
//! - Fixes `alive_bg.store(false)` on main-tab disconnect so `/health` & `/status` never lie.
//! - Reuses a shared `OnceLock<reqwest::Client>` (zero per-call connection pool churn).
//! - Routes CDP `Page.javascriptDialogOpening` events directly in the WebSocket reader,
//!   auto-dismissing dialogs on leased tabs without client polling (`2,959x` error storm eliminated).
//! - Separates `NOT_SENT` (pre-write transport failure) from post-write timeout/close so
//!   mutating calls are never blindly retried after dispatch.

use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, OnceLock};
use std::time::Duration;
use futures_util::{SinkExt, StreamExt};
use serde_json::{json, Value};
use tokio::sync::{mpsc, oneshot, Mutex};
use tokio_tungstenite::connect_async;
use tokio_tungstenite::tungstenite::Message;

use crate::telemetry::TelemetrySink;

/// Shared lightweight HTTP client for local `:9222/json*` target queries.
fn cdp_http_client() -> &'static reqwest::Client {
    static CLIENT: OnceLock<reqwest::Client> = OnceLock::new();
    CLIENT.get_or_init(|| {
        reqwest::Client::builder()
            .timeout(Duration::from_millis(500))
            .build()
            .unwrap_or_else(|_| reqwest::Client::new())
    })
}

/// Idempotent script registered via `Page.addScriptToEvaluateOnNewDocument` to prevent
/// Facebook/Meta/SaaS `beforeunload` modal traps from blocking navigation or tab close.
pub const SUPPRESS_BEFOREUNLOAD_INIT_JS: &str = r#"(() => {
  if (window.__stationBeforeUnloadGuard) return;
  window.__stationBeforeUnloadGuard = true;
  const origAdd = window.addEventListener;
  window.addEventListener = function(type, listener, opts) {
    if (String(type || '').toLowerCase() === 'beforeunload') return;
    return origAdd.call(this, type, listener, opts);
  };
  try {
    Object.defineProperty(window, 'onbeforeunload', {
      configurable: true,
      get() { return null; },
      set() { /* suppressed by Station dialog healer */ }
    });
  } catch (_) {}
})();"#;

pub struct CdpClient {
    next_id: AtomicU64,
    cmd_tx: mpsc::Sender<(Value, oneshot::Sender<Result<Value, String>>)>,
    alive: Arc<AtomicBool>,
    auto_dismiss_dialogs: Arc<AtomicBool>,
    dialogs_healed: Arc<AtomicU64>,
}

/// Persistent pool of CDP WebSocket clients keyed by Chrome `target_id`.
/// Gives background/secondary tabs the same sub-ms persistent WebSocket latency as the main tab.
pub struct CdpTabPool {
    entries: Mutex<HashMap<String, (String, Arc<CdpClient>)>>,
    telemetry: Option<TelemetrySink>,
}

impl CdpTabPool {
    #[allow(dead_code)]
    pub fn new() -> Self {
        Self {
            entries: Mutex::new(HashMap::new()),
            telemetry: None,
        }
    }

    pub fn with_telemetry(telemetry: TelemetrySink) -> Self {
        Self {
            entries: Mutex::new(HashMap::new()),
            telemetry: Some(telemetry),
        }
    }

    pub async fn get_or_connect(&self, target_id: &str, ws_url: &str) -> Result<Arc<CdpClient>, String> {
        {
            let mut map = self.entries.lock().await;
            if let Some((saved_url, client)) = map.get(target_id) {
                if saved_url == ws_url && client.is_alive() {
                    return Ok(Arc::clone(client));
                }
                map.remove(target_id);
            }
            map.retain(|_, (_, c)| c.is_alive());
        }

        let client = Arc::new(
            CdpClient::connect_pinned_with_telemetry(ws_url.to_string(), self.telemetry.clone()).await?,
        );
        let mut map = self.entries.lock().await;
        map.insert(target_id.to_string(), (ws_url.to_string(), Arc::clone(&client)));
        Ok(client)
    }

    pub async fn remove(&self, target_id: &str) {
        self.entries.lock().await.remove(target_id);
    }

    pub async fn active_count(&self) -> usize {
        let mut map = self.entries.lock().await;
        map.retain(|_, (_, c)| c.is_alive());
        map.len()
    }
}

/// Picks the tab whose URL contains `prefer_host` (the host the daemon was started on); falls back to the first page.
async fn resolve_active_ws_url(cdp_port: u16, prefer_host: &str) -> Option<String> {
    let url = format!("http://127.0.0.1:{}/json", cdp_port);
    let resp = cdp_http_client().get(&url).send().await.ok()?;
    let targets: Vec<Value> = resp.json().await.ok()?;
    let pages: Vec<(&str, &str)> = targets
        .iter()
        .filter(|t| t.get("type").and_then(|s| s.as_str()) == Some("page"))
        .filter_map(|t| {
            Some((
                t.get("url").and_then(|s| s.as_str()).unwrap_or(""),
                t.get("webSocketDebuggerUrl").and_then(|s| s.as_str())?,
            ))
        })
        .collect();
    pages
        .iter()
        .find(|(url, _)| !prefer_host.is_empty() && url.contains(prefer_host))
        .or_else(|| pages.first())
        .map(|(_, ws)| ws.to_string())
}

/// Fetches Chrome's browser-level DevTools WebSocket URL from `/json/version`.
async fn resolve_browser_ws_url(cdp_port: u16) -> Option<String> {
    let url = format!("http://127.0.0.1:{}/json/version", cdp_port);
    let resp = cdp_http_client().get(&url).send().await.ok()?;
    let info: Value = resp.json().await.ok()?;
    info.get("webSocketDebuggerUrl")
        .and_then(|s| s.as_str())
        .map(String::from)
}

pub const NOT_SENT: &str = "WebSocket send error";
const NO_TAB: &str = "No browser tab to talk to: the browser window is closed or the browser is not running. Open a tab and try again";
const NO_BROWSER: &str = "Browser-level CDP endpoint is offline: Chrome is not running or CDP port is closed";
const RECONNECT_GRACE: Duration = Duration::from_secs(3);

/// Returns true iff the error occurred strictly BEFORE the CDP frame left the socket.
pub fn is_pre_send_error(err: &str) -> bool {
    err.starts_with(NOT_SENT)
        || err.starts_with("Failed to dispatch command to CDP channel")
        || err.starts_with("Failed to connect to tab WebSocket")
        || err == NO_TAB
        || err == NO_BROWSER
}

fn is_context_reset_error(err: &str) -> bool {
    let low = err.to_ascii_lowercase();
    low.contains("cannot find default execution context")
        || low.contains("execution context was destroyed")
        || low.contains("inspected target navigated")
}

/// Inspects an incoming CDP event frame (`method` without `id`) and auto-dismisses
/// blocking JS dialogs (`alert`/`confirm`/`prompt`/`beforeunload`) when enabled.
fn handle_cdp_event_frame(
    v: &Value,
    auto_dismiss: &AtomicBool,
    dialogs_healed: &AtomicU64,
    event_cmd_tx: &mpsc::Sender<(Value, oneshot::Sender<Result<Value, String>>)>,
    telemetry: Option<&TelemetrySink>,
) {
    let Some(method) = v.get("method").and_then(|m| m.as_str()) else {
        return;
    };
    if method == "Page.javascriptDialogOpening" && auto_dismiss.load(Ordering::Relaxed) {
        let dialog_type = v
            .get("params")
            .and_then(|p| p.get("type"))
            .and_then(|t| t.as_str())
            .unwrap_or("unknown");
        let (tx, _rx) = oneshot::channel();
        // Must stay within Chrome CDP's signed int32 max (2_147_483_647) while avoiding caller IDs
        let heal_id = 1_000_000_000u64 + (dialogs_healed.fetch_add(1, Ordering::Relaxed) % 1_000_000_000);
        let dismiss_req = json!({
            "id": heal_id,
            "method": "Page.handleJavaScriptDialog",
            "params": { "accept": true },
        });
        let sent = event_cmd_tx.try_send((dismiss_req, tx)).is_ok();
        if let Some(sink) = telemetry {
            sink.record_heal(
                "cdp",
                &format!("js_dialog:{}", dialog_type),
                "event_auto_dismiss",
                Some(1),
                sent,
            );
        }
    }
}

impl CdpClient {
    pub fn is_alive(&self) -> bool {
        self.alive.load(Ordering::Relaxed)
    }

    #[allow(dead_code)]
    pub fn set_auto_dismiss_dialogs(&self, enabled: bool) {
        self.auto_dismiss_dialogs.store(enabled, Ordering::Relaxed);
    }

    pub fn dialogs_healed_count(&self) -> u64 {
        self.dialogs_healed.load(Ordering::Relaxed)
    }

    /// Enables CDP `Page` domain events and injects `beforeunload` disarm on both the
    /// current document and all future navigations.
    pub async fn enable_dialog_healer(&self) {
        self.auto_dismiss_dialogs.store(true, Ordering::Relaxed);
        let _ = self.send_cdp("Page.enable", json!({}), 2000).await;
        let _ = self
            .send_cdp(
                "Page.addScriptToEvaluateOnNewDocument",
                json!({ "source": SUPPRESS_BEFOREUNLOAD_INIT_JS }),
                2000,
            )
            .await;
        let _ = self.eval_js(SUPPRESS_BEFOREUNLOAD_INIT_JS, 1500).await;
    }

    /// Persistent auto-reconnecting socket for the daemon's main tab.
    #[allow(dead_code)]
    pub async fn connect(cdp_port: u16, ws_url: String, prefer_host: String) -> Result<Self, String> {
        Self::connect_with_telemetry(cdp_port, ws_url, prefer_host, None).await
    }

    pub async fn connect_with_telemetry(
        cdp_port: u16,
        ws_url: String,
        prefer_host: String,
        telemetry: Option<TelemetrySink>,
    ) -> Result<Self, String> {
        let (cmd_tx, mut cmd_rx) =
            mpsc::channel::<(Value, oneshot::Sender<Result<Value, String>>)>(64);
        let event_cmd_tx = cmd_tx.clone();
        let alive = Arc::new(AtomicBool::new(false));
        let alive_bg = Arc::clone(&alive);
        let auto_dismiss_dialogs = Arc::new(AtomicBool::new(true));
        let auto_dismiss_bg = Arc::clone(&auto_dismiss_dialogs);
        let dialogs_healed = Arc::new(AtomicU64::new(0));
        let dialogs_healed_bg = Arc::clone(&dialogs_healed);
        let mut target_ws_url = ws_url;

        tokio::spawn(async move {
            let pending: Arc<Mutex<HashMap<u64, oneshot::Sender<Result<Value, String>>>>> =
                Arc::new(Mutex::new(HashMap::new()));

            let mut down_since: Option<std::time::Instant> = None;
            loop {
                if let Some(fresh_ws) = resolve_active_ws_url(cdp_port, &prefer_host).await {
                    target_ws_url = fresh_ws;
                }

                let connect_res = if target_ws_url.is_empty() {
                    Err("missing page websocket url".to_string())
                } else {
                    connect_async(&target_ws_url)
                        .await
                        .map_err(|e| e.to_string())
                };

                match connect_res {
                    Ok((ws_stream, _)) => {
                        alive_bg.store(true, Ordering::Relaxed);
                        down_since = None;
                        let (mut write, mut read) = ws_stream.split();
                        let pending_for_read = Arc::clone(&pending);
                        let ad_read = Arc::clone(&auto_dismiss_bg);
                        let dh_read = Arc::clone(&dialogs_healed_bg);
                        let ev_tx_read = event_cmd_tx.clone();
                        let tel_read = telemetry.clone();

                        let mut reader_handle = tokio::spawn(async move {
                            while let Some(msg_res) = read.next().await {
                                match msg_res {
                                    Ok(Message::Text(text)) => {
                                        if let Ok(v) = serde_json::from_str::<Value>(&text) {
                                            if let Some(id) = v.get("id").and_then(|i| i.as_u64()) {
                                                let mut map = pending_for_read.lock().await;
                                                if let Some(tx) = map.remove(&id) {
                                                    let _ = tx.send(Ok(v));
                                                }
                                            } else {
                                                handle_cdp_event_frame(
                                                    &v,
                                                    &ad_read,
                                                    &dh_read,
                                                    &ev_tx_read,
                                                    tel_read.as_ref(),
                                                );
                                            }
                                        }
                                    }
                                    Ok(Message::Close(_)) | Err(_) => break,
                                    _ => {}
                                }
                            }
                        });

                        let mut keep_running = true;
                        while keep_running {
                            tokio::select! {
                                maybe_cmd = cmd_rx.recv() => {
                                    match maybe_cmd {
                                        Some((msg, resp_tx)) => {
                                            let id = msg.get("id").and_then(|i| i.as_u64()).unwrap_or(0);
                                            {
                                                let mut map = pending.lock().await;
                                                map.insert(id, resp_tx);
                                            }
                                            if let Err(e) = write.send(Message::Text(msg.to_string())).await {
                                                let mut map = pending.lock().await;
                                                if let Some(tx) = map.remove(&id) {
                                                    let _ = tx.send(Err(format!("{}: {}", NOT_SENT, e)));
                                                }
                                                keep_running = false;
                                            }
                                        }
                                        None => return,
                                    }
                                }
                                _ = &mut reader_handle => { keep_running = false; }
                            }
                        }

                        // v2 FIX: immediately mark dead on socket close so /health & /status never lie!
                        alive_bg.store(false, Ordering::Relaxed);
                        reader_handle.abort();
                        for (_, tx) in pending.lock().await.drain() {
                            let _ = tx.send(Err("CDP connection closed before a reply".to_string()));
                        }
                    }
                    Err(_) => {
                        alive_bg.store(false, Ordering::Relaxed);
                        let since = *down_since.get_or_insert_with(std::time::Instant::now);
                        let retry = tokio::time::sleep(Duration::from_millis(400));
                        tokio::pin!(retry);
                        loop {
                            tokio::select! {
                                _ = &mut retry => break,
                                maybe_cmd = cmd_rx.recv(), if since.elapsed() >= RECONNECT_GRACE => {
                                    match maybe_cmd {
                                        Some((_, tx)) => { let _ = tx.send(Err(NO_TAB.to_string())); }
                                        None => return,
                                    }
                                }
                            }
                        }
                    }
                }
            }
        });

        Ok(Self {
            next_id: AtomicU64::new(1),
            cmd_tx,
            alive,
            auto_dismiss_dialogs,
            dialogs_healed,
        })
    }

    /// Persistent socket pinned to a single secondary tab (`CdpTabPool`). Marks itself dead when the tab closes.
    #[allow(dead_code)]
    pub async fn connect_pinned(ws_url: String) -> Result<Self, String> {
        Self::connect_pinned_with_telemetry(ws_url, None).await
    }

    pub async fn connect_pinned_with_telemetry(
        ws_url: String,
        telemetry: Option<TelemetrySink>,
    ) -> Result<Self, String> {
        let (ws_stream, _) = connect_async(&ws_url)
            .await
            .map_err(|e| format!("Failed to connect to tab WebSocket: {}", e))?;

        let (cmd_tx, mut cmd_rx) =
            mpsc::channel::<(Value, oneshot::Sender<Result<Value, String>>)>(32);
        let event_cmd_tx = cmd_tx.clone();
        let alive = Arc::new(AtomicBool::new(true));
        let alive_bg = Arc::clone(&alive);
        let auto_dismiss_dialogs = Arc::new(AtomicBool::new(true));
        let auto_dismiss_bg = Arc::clone(&auto_dismiss_dialogs);
        let dialogs_healed = Arc::new(AtomicU64::new(0));
        let dialogs_healed_bg = Arc::clone(&dialogs_healed);

        tokio::spawn(async move {
            let pending: Arc<Mutex<HashMap<u64, oneshot::Sender<Result<Value, String>>>>> =
                Arc::new(Mutex::new(HashMap::new()));
            let (mut write, mut read) = ws_stream.split();
            let pending_for_read = Arc::clone(&pending);

            let mut reader_handle = tokio::spawn(async move {
                while let Some(msg_res) = read.next().await {
                    match msg_res {
                        Ok(Message::Text(text)) => {
                            if let Ok(v) = serde_json::from_str::<Value>(&text) {
                                if let Some(id) = v.get("id").and_then(|i| i.as_u64()) {
                                    let mut map = pending_for_read.lock().await;
                                    if let Some(tx) = map.remove(&id) {
                                        let _ = tx.send(Ok(v));
                                    }
                                } else {
                                    handle_cdp_event_frame(
                                        &v,
                                        &auto_dismiss_bg,
                                        &dialogs_healed_bg,
                                        &event_cmd_tx,
                                        telemetry.as_ref(),
                                    );
                                }
                            }
                        }
                        Ok(Message::Close(_)) | Err(_) => break,
                        _ => {}
                    }
                }
            });

            loop {
                tokio::select! {
                    maybe_cmd = cmd_rx.recv() => {
                        match maybe_cmd {
                            Some((msg, resp_tx)) => {
                                let id = msg.get("id").and_then(|i| i.as_u64()).unwrap_or(0);
                                {
                                    let mut map = pending.lock().await;
                                    map.insert(id, resp_tx);
                                }
                                if let Err(e) = write.send(Message::Text(msg.to_string())).await {
                                    let mut map = pending.lock().await;
                                    if let Some(tx) = map.remove(&id) {
                                        let _ = tx.send(Err(format!("{}: {}", NOT_SENT, e)));
                                    }
                                    break;
                                }
                            }
                            None => break,
                        }
                    }
                    _ = &mut reader_handle => break,
                }
            }

            alive_bg.store(false, Ordering::Relaxed);
            reader_handle.abort();
            for (_, tx) in pending.lock().await.drain() {
                let _ = tx.send(Err("Tab closed before a reply".to_string()));
            }
        });

        Ok(Self {
            next_id: AtomicU64::new(1),
            cmd_tx,
            alive,
            auto_dismiss_dialogs,
            dialogs_healed,
        })
    }

    /// Persistent auto-reconnecting socket to Chrome's browser-level DevTools endpoint (`/json/version`).
    pub async fn connect_browser(cdp_port: u16) -> Result<Self, String> {
        let (cmd_tx, mut cmd_rx) =
            mpsc::channel::<(Value, oneshot::Sender<Result<Value, String>>)>(64);
        let alive = Arc::new(AtomicBool::new(false));
        let alive_bg = Arc::clone(&alive);

        let initial_ws = resolve_browser_ws_url(cdp_port).await;
        let (ready_tx, ready_rx) = oneshot::channel::<()>();

        tokio::spawn(async move {
            let pending: Arc<Mutex<HashMap<u64, oneshot::Sender<Result<Value, String>>>>> =
                Arc::new(Mutex::new(HashMap::new()));
            let mut target_ws_url = initial_ws.unwrap_or_default();
            let mut ready_tx = Some(ready_tx);
            let mut down_since: Option<std::time::Instant> = None;

            loop {
                if let Some(fresh_ws) = resolve_browser_ws_url(cdp_port).await {
                    target_ws_url = fresh_ws;
                }

                let connect_res = if target_ws_url.is_empty() {
                    Err("missing browser websocket url".to_string())
                } else {
                    connect_async(&target_ws_url).await.map_err(|e| e.to_string())
                };

                match connect_res {
                    Ok((ws_stream, _)) => {
                        alive_bg.store(true, Ordering::Relaxed);
                        down_since = None;
                        if let Some(tx) = ready_tx.take() {
                            let _ = tx.send(());
                        }
                        let (mut write, mut read) = ws_stream.split();
                        let pending_for_read = Arc::clone(&pending);

                        let mut reader_handle = tokio::spawn(async move {
                            while let Some(msg_res) = read.next().await {
                                match msg_res {
                                    Ok(Message::Text(text)) => {
                                        if let Ok(v) = serde_json::from_str::<Value>(&text) {
                                            if let Some(id) = v.get("id").and_then(|i| i.as_u64()) {
                                                let mut map = pending_for_read.lock().await;
                                                if let Some(tx) = map.remove(&id) {
                                                    let _ = tx.send(Ok(v));
                                                }
                                            }
                                        }
                                    }
                                    Ok(Message::Close(_)) | Err(_) => break,
                                    _ => {}
                                }
                            }
                        });

                        let mut keep_running = true;
                        while keep_running {
                            tokio::select! {
                                maybe_cmd = cmd_rx.recv() => {
                                    match maybe_cmd {
                                        Some((msg, resp_tx)) => {
                                            let id = msg.get("id").and_then(|i| i.as_u64()).unwrap_or(0);
                                            {
                                                let mut map = pending.lock().await;
                                                map.insert(id, resp_tx);
                                            }
                                            if let Err(e) = write.send(Message::Text(msg.to_string())).await {
                                                let mut map = pending.lock().await;
                                                if let Some(tx) = map.remove(&id) {
                                                    let _ = tx.send(Err(format!("{}: {}", NOT_SENT, e)));
                                                }
                                                keep_running = false;
                                            }
                                        }
                                        None => return,
                                    }
                                }
                                _ = &mut reader_handle => { keep_running = false; }
                            }
                        }

                        alive_bg.store(false, Ordering::Relaxed);
                        reader_handle.abort();
                        for (_, tx) in pending.lock().await.drain() {
                            let _ = tx.send(Err("Browser CDP connection closed before a reply".to_string()));
                        }
                    }
                    Err(_) => {
                        alive_bg.store(false, Ordering::Relaxed);
                        if let Some(tx) = ready_tx.take() {
                            let _ = tx.send(());
                        }
                        let since = *down_since.get_or_insert_with(std::time::Instant::now);
                        let retry = tokio::time::sleep(Duration::from_millis(400));
                        tokio::pin!(retry);
                        loop {
                            tokio::select! {
                                _ = &mut retry => break,
                                maybe_cmd = cmd_rx.recv(), if since.elapsed() >= RECONNECT_GRACE => {
                                    match maybe_cmd {
                                        Some((_, tx)) => { let _ = tx.send(Err(NO_BROWSER.to_string())); }
                                        None => return,
                                    }
                                }
                            }
                        }
                    }
                }
            }
        });

        let _ = tokio::time::timeout(Duration::from_millis(1200), ready_rx).await;

        Ok(Self {
            next_id: AtomicU64::new(1),
            cmd_tx,
            alive,
            auto_dismiss_dialogs: Arc::new(AtomicBool::new(false)),
            dialogs_healed: Arc::new(AtomicU64::new(0)),
        })
    }

    /// Reads browser-level cookies via `Storage.getCookies` with zero open tabs required (Spike 0A GO).
    pub async fn get_cookies_browser(&self, browser_context_id: Option<&str>) -> Result<Value, String> {
        let mut params = json!({});
        if let Some(ctx) = browser_context_id {
            params["browserContextId"] = json!(ctx);
        }
        self.send_cdp("Storage.getCookies", params, 5000).await
    }

    /// Execute raw Chrome DevTools Protocol method and unwrap `result` or CDP `error.message`.
    pub async fn send_cdp(
        &self,
        method: &str,
        params: Value,
        timeout_ms: u64,
    ) -> Result<Value, String> {
        let resp = self.send_raw_command(method, params, timeout_ms).await?;
        if let Some(err) = resp.get("error") {
            let msg = err
                .get("message")
                .and_then(|m| m.as_str())
                .unwrap_or("Unknown CDP error");
            return Err(format!("{}: {}", method, msg));
        }
        Ok(resp.get("result").cloned().unwrap_or(Value::Null))
    }

    /// Execute raw Chrome DevTools Protocol method. Retries ONCE strictly if failed BEFORE send (`NOT_SENT`).
    pub async fn send_raw_command(
        &self,
        method: &str,
        params: Value,
        timeout_ms: u64,
    ) -> Result<Value, String> {
        match self.send_once(method, params.clone(), timeout_ms).await {
            Err(e) if e.starts_with(NOT_SENT) => {
                tokio::time::sleep(Duration::from_millis(250)).await;
                self.send_once(method, params, timeout_ms).await
            }
            other => other,
        }
    }

    async fn send_once(&self, method: &str, params: Value, timeout_ms: u64) -> Result<Value, String> {
        let id = self.next_id.fetch_add(1, Ordering::SeqCst);
        let req = json!({
            "id": id,
            "method": method,
            "params": params,
        });

        let (tx, rx) = oneshot::channel();
        let exchange = async {
            self.cmd_tx
                .send((req, tx))
                .await
                .map_err(|e| format!("Failed to dispatch command to CDP channel: {}", e))?;
            rx.await.map_err(|_| "CDP channel sender dropped".to_string())?
        };
        tokio::time::timeout(Duration::from_millis(timeout_ms), exchange)
            .await
            .unwrap_or_else(|_| Err(format!("CDP command timed out after {}ms", timeout_ms)))
    }

    /// Evaluates JavaScript expression via Runtime.evaluate (no blind retry for mutating JS).
    pub async fn eval_js(&self, code: &str, timeout_ms: u64) -> Result<Value, String> {
        let params = json!({
            "expression": code,
            "returnByValue": true,
            "awaitPromise": true,
            "userGesture": true,
        });

        let resp = self.send_raw_command("Runtime.evaluate", params, timeout_ms).await?;
        extract_eval_result(&resp)
    }

    /// Evaluates strictly READ-ONLY JavaScript with 1 automatic recovery retry on mid-navigation context reset.
    pub async fn eval_js_readonly(&self, code: &str, timeout_ms: u64) -> Result<Value, String> {
        match self.eval_js(code, timeout_ms).await {
            Err(e) if is_context_reset_error(&e) => {
                tokio::time::sleep(Duration::from_millis(400)).await;
                self.eval_js(code, timeout_ms).await
            }
            other => other,
        }
    }

    /// Navigate tab to a new URL reliably via window.location.href
    pub async fn navigate(&self, url: &str) -> Result<Value, String> {
        if !url.trim().to_ascii_lowercase().starts_with("http") {
            return Err("Only http(s) URLs are allowed".to_string());
        }
        let escaped = serde_json::to_string(url).unwrap_or_else(|_| "\"\"".to_string());
        let js = format!("window.location.href = {}; 'navigating'", escaped);
        self.eval_js(&js, 10000).await
    }

    #[allow(dead_code)]
    pub async fn capture_screenshot(&self) -> Result<String, String> {
        self.capture_screenshot_opts("png", false).await
    }

    pub async fn capture_screenshot_opts(&self, format: &str, full_page: bool) -> Result<String, String> {
        let fmt = match format.to_ascii_lowercase().as_str() {
            "jpg" | "jpeg" => "jpeg",
            "webp" => "webp",
            _ => "png",
        };
        let mut params = json!({
            "format": fmt,
            "fromSurface": true,
            "captureBeyondViewport": full_page,
        });
        if fmt != "png" {
            params["quality"] = json!(85);
        }
        let resp = self.send_raw_command("Page.captureScreenshot", params, 15000).await?;
        if let Some(data) = resp.get("result").and_then(|r| r.get("data")).and_then(|d| d.as_str()) {
            Ok(data.to_string())
        } else if let Some(err) = resp.get("error").and_then(|e| e.get("message")).and_then(|m| m.as_str()) {
            Err(err.to_string())
        } else {
            Err("Failed to capture screenshot data from CDP".to_string())
        }
    }
}

/// Turns a Runtime.evaluate reply into the JS value, or the CDP error / thrown exception.
pub fn extract_eval_result(resp: &Value) -> Result<Value, String> {
    if let Some(err) = resp.get("error") {
        let msg = err.get("message").and_then(|m| m.as_str()).unwrap_or("Unknown CDP error");
        return Err(msg.to_string());
    }

    let result_obj = resp.get("result").ok_or_else(|| "Missing result in CDP response".to_string())?;
    if let Some(ex) = result_obj.get("exceptionDetails") {
        let desc = ex
            .get("exception")
            .and_then(|e| e.get("description"))
            .and_then(|d| d.as_str())
            .unwrap_or("JavaScript exception thrown");
        return Err(desc.to_string());
    }

    if let Some(inner) = result_obj.get("result") {
        if let Some(val) = inner.get("value") {
            return Ok(val.clone());
        }
        if let Some(t) = inner.get("type").and_then(|s| s.as_str()) {
            if t == "undefined" {
                return Ok(Value::Null);
            }
        }
    }

    Ok(Value::Null)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn no_tab_fails_fast_and_reports_alive_false() {
        let cdp = Arc::new(
            CdpClient::connect(1, "ws://127.0.0.1:1/devtools/page/gone".to_string(), String::new())
                .await
                .unwrap(),
        );
        assert!(!cdp.is_alive(), "Offline CDP socket MUST report is_alive() == false");
        let started = std::time::Instant::now();
        let calls: Vec<_> = (0..100)
            .map(|_| {
                let cdp = Arc::clone(&cdp);
                tokio::spawn(async move { cdp.send_raw_command("Runtime.evaluate", json!({}), 60_000).await })
            })
            .collect();
        for call in calls {
            assert_eq!(call.await.unwrap(), Err(NO_TAB.to_string()));
        }
        assert!(!cdp.is_alive());
        assert!(started.elapsed() < Duration::from_secs(10), "took {:?}", started.elapsed());
    }

    #[tokio::test]
    async fn event_frame_auto_dismisses_javascript_dialog() {
        let (tx, mut rx) = mpsc::channel(8);
        let ad = AtomicBool::new(true);
        let dh = AtomicU64::new(0);
        let ev = json!({
            "method": "Page.javascriptDialogOpening",
            "params": { "type": "beforeunload", "message": "Leave site?" }
        });
        handle_cdp_event_frame(&ev, &ad, &dh, &tx, None);
        let (sent_msg, _) = rx.try_recv().expect("auto-dismiss frame should be enqueued");
        assert_eq!(sent_msg["method"], "Page.handleJavaScriptDialog");
        assert_eq!(sent_msg["params"]["accept"], true);
        assert_eq!(dh.load(Ordering::Relaxed), 1);
    }
}
