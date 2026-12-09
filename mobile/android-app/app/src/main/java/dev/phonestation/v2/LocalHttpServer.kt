package dev.phonestation.v2

import android.content.Context
import android.content.pm.PackageManager
import android.os.Debug
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.File
import java.io.IOException
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong

/**
 * Shared command dispatcher + zero-dependency loopback HTTP server (127.0.0.1:19827).
 * Both ADB-forwarded HTTP calls and remote WSS gateway commands execute through `dispatchRpc`.
 */
class LocalHttpServer(
    private val context: Context,
    private val wsClient: GatewayWsClient,
    private val port: Int = 19827
) {
    companion object {
        private const val TAG = "LocalHttpServer"

        internal fun readHttpLine(inp: BufferedInputStream): String? {
            val sb = StringBuilder()
            while (true) {
                val b = inp.read()
                if (b == -1) return if (sb.isEmpty()) null else sb.toString()
                if (b == '\n'.code) break
                if (b != '\r'.code) sb.append(b.toChar())
            }
            return sb.toString()
        }

        /**
         * Writes an HTTP/1.1 JSON response without ever propagating SocketException (Broken pipe /
         * Connection reset) when a caller closes its socket early on timeout.
         * Returns true if flushed cleanly, false if the peer disconnected.
         */
        internal fun writeJsonSafe(out: OutputStream, status: Int, body: String): Boolean {
            val bytes = body.toByteArray(Charsets.UTF_8)
            val reason = when (status) {
                200 -> "OK"; 400 -> "Bad Request"; 403 -> "Forbidden"; 404 -> "Not Found"
                409 -> "Conflict"; 422 -> "Unprocessable Entity"; 429 -> "Too Many Requests"
                500 -> "Internal Server Error"; 503 -> "Service Unavailable"; else -> "Error"
            }
            val hdr = "HTTP/1.1 $status $reason\r\n" +
                "Content-Type: application/json; charset=utf-8\r\n" +
                "Content-Length: ${bytes.size}\r\n" +
                "Connection: close\r\n\r\n"
            return try {
                out.write(hdr.toByteArray(Charsets.US_ASCII))
                out.write(bytes)
                out.flush()
                true
            } catch (_: IOException) {
                // Client timed out or closed socket before response write finished — normal on loopback.
                false
            } catch (_: Throwable) {
                false
            }
        }

        /**
         * Serves a single HTTP client socket with full IOException + Throwable shielding so no
         * aborted connection or handler failure can ever escape and kill the host process.
         * Returns true if response was delivered cleanly, false on peer disconnect or error.
         */
        internal fun serveClientSocket(
            sock: Socket,
            onDroppedPipe: () -> Unit = {},
            onHandlerError: (Throwable) -> Unit = {},
            router: (method: String, path: String, bodyStr: String) -> Pair<Int, String>
        ): Boolean {
            return try {
                sock.soTimeout = 50_000
                sock.use { s ->
                    val inp = BufferedInputStream(s.getInputStream())
                    val out = s.getOutputStream()

                    val requestLine = readHttpLine(inp) ?: return false
                    val parts = requestLine.split(" ")
                    if (parts.size < 2) return false
                    val method = parts[0].uppercase()
                    val path = parts[1].substringBefore("?")

                    var contentLength = 0
                    while (true) {
                        val line = readHttpLine(inp) ?: break
                        if (line.isEmpty()) break
                        val colon = line.indexOf(':')
                        if (colon > 0) {
                            val k = line.substring(0, colon).trim().lowercase()
                            val v = line.substring(colon + 1).trim()
                            if (k == "content-length") contentLength = v.toIntOrNull() ?: 0
                        }
                    }

                    val bodyStr = if (contentLength > 0 && contentLength < 512_000) {
                        val buf = ByteArray(contentLength)
                        var read = 0
                        while (read < contentLength) {
                            val n = inp.read(buf, read, contentLength - read)
                            if (n <= 0) break
                            read += n
                        }
                        String(buf, 0, read, Charsets.UTF_8)
                    } else ""

                    val (status, respBody) = try {
                        router(method, path, bodyStr)
                    } catch (t: Throwable) {
                        onHandlerError(t)
                        val msg = (t.message ?: t.javaClass.simpleName).replace("\"", "'")
                        500 to "{\"ok\":false,\"error_code\":\"ERR_INTERNAL\",\"error\":\"$msg\"}"
                    }

                    val written = writeJsonSafe(out, status, respBody)
                    if (!written) onDroppedPipe()
                    written
                }
            } catch (_: IOException) {
                onDroppedPipe()
                false
            } catch (t: Throwable) {
                onHandlerError(t)
                false
            } finally {
                try { if (!sock.isClosed) sock.close() } catch (_: Throwable) {}
            }
        }
    }

    private val running = AtomicBoolean(false)
    private val pool = Executors.newCachedThreadPool()
    @Volatile
    private var serverSocket: ServerSocket? = null
    private val startedAtMs = System.currentTimeMillis()
    private val droppedPipes = AtomicLong(0L)
    private val handlerErrors = AtomicLong(0L)

    fun isListening(): Boolean {
        val ss = serverSocket
        return running.get() && ss != null && !ss.isClosed && ss.isBound
    }

    fun ensureRunning() {
        if (!isListening()) {
            stop()
            start()
        }
    }

    fun start() {
        if (!running.compareAndSet(false, true)) return
        pool.execute {
            try {
                val ss = ServerSocket().apply {
                    reuseAddress = true
                    bind(InetSocketAddress(InetAddress.getByName("127.0.0.1"), port), 32)
                }
                serverSocket = ss
                while (running.get()) {
                    val sock = try {
                        ss.accept()
                    } catch (_: Throwable) {
                        if (!running.get() || ss.isClosed) break
                        continue
                    }
                    pool.execute {
                        try {
                            handleClient(sock)
                        } catch (_: IOException) {
                            droppedPipes.incrementAndGet()
                        } catch (t: Throwable) {
                            handlerErrors.incrementAndGet()
                            try { Log.w(TAG, "Worker shield caught ${t.javaClass.simpleName}: ${t.message}") } catch (_: Throwable) {}
                        } finally {
                            try { if (!sock.isClosed) sock.close() } catch (_: Throwable) {}
                        }
                    }
                }
            } catch (t: Throwable) {
                try { Log.w(TAG, "Accept loop exited: ${t.javaClass.simpleName}: ${t.message}") } catch (_: Throwable) {}
            } finally {
                running.set(false)
                try { serverSocket?.close() } catch (_: Throwable) {}
                serverSocket = null
            }
        }
    }

    fun stop() {
        running.set(false)
        try { serverSocket?.close() } catch (_: Throwable) {}
        serverSocket = null
    }

    /** Unified RPC entrypoint used by GatewayWsClient (remote WSS) & LocalHttpServer (ADB). */
    fun dispatchRpc(req: JSONObject): JSONObject {
        return try {
            val cmd = req.optString("cmd", "").lowercase()
            val params = req.optJSONObject("params") ?: req
            val (_, json) = when (cmd) {
                "ping", "status" -> buildPing()
                "apps" -> 200 to listApps(params.optString("filter", ""))
                "snapshot" -> handleSnapshot(params)
                "screenshot" -> handleScreenshot()
                "act" -> handleAct(params)
                "batch" -> handleBatch(params)
                "volume" -> VolumeController.handleVolume(context, params)
                "ota_update" -> OtaUpdater.startUpdate(context, wsClient, params)
                "deep_link", "open_preset" -> handleDeepLink(params)
                "stop" -> handleStop()
                else -> 400 to JSONObject().put("ok", false).put("error", "Unknown RPC cmd '$cmd'")
            }
            json
        } catch (t: Throwable) {
            handlerErrors.incrementAndGet()
            JSONObject()
                .put("ok", false)
                .put("error_code", "ERR_INTERNAL")
                .put("error", "${t.javaClass.simpleName}: ${t.message ?: ""}")
        }
    }

    private fun handleClient(sock: Socket) {
        serveClientSocket(
            sock = sock,
            onDroppedPipe = { droppedPipes.incrementAndGet() },
            onHandlerError = { t ->
                handlerErrors.incrementAndGet()
                try { Log.w(TAG, "HTTP handler error: ${t.javaClass.simpleName}: ${t.message}") } catch (_: Throwable) {}
            }
        ) { method, path, bodyStr ->
            val (status, json) = routeHttp(method, path, bodyStr)
            status to json.toString()
        }
    }

    private fun routeHttp(method: String, path: String, bodyStr: String): Pair<Int, JSONObject> {
        if (method == "GET" && (path == "/ping" || path == "/health")) return buildPing()
        if (method == "POST" && path == "/stop") return handleStop()
        if (method == "GET" && path == "/apps") return 200 to listApps("")

        if (method == "POST" && path == "/config") {
            val req = try { JSONObject(bodyStr.ifBlank { "{}" }) } catch (_: Exception) {
                return 400 to JSONObject().put("ok", false).put("error", "Invalid JSON")
            }
            val url = req.optString("gateway_url", "").trim()
            val token = req.optString("device_token", "").trim()
            if (url.isEmpty() || token.isEmpty()) {
                return 400 to JSONObject().put("ok", false).put("error", "gateway_url and device_token required")
            }
            wsClient.configureAndStart(url, token)
            return 200 to JSONObject()
                .put("ok", true)
                .put("gateway_url", url)
                .put("ws_connecting", true)
        }

        if (method == "GET" && path == "/snapshot") return handleSnapshot(JSONObject())
        if (method == "GET" && path == "/screenshot") return handleScreenshot()

        if (method == "POST" && path == "/deep_link") {
            val req = try { JSONObject(bodyStr.ifBlank { "{}" }) } catch (_: Exception) {
                return 400 to JSONObject().put("ok", false).put("error", "Invalid JSON")
            }
            return handleDeepLink(req)
        }

        if (method == "POST" && path == "/act") {
            val req = try { JSONObject(bodyStr.ifBlank { "{}" }) } catch (_: Exception) {
                return 400 to JSONObject().put("ok", false).put("error", "Invalid JSON")
            }
            return handleAct(req)
        }

        if (method == "POST" && path == "/batch") {
            val req = try { JSONObject(bodyStr.ifBlank { "{}" }) } catch (_: Exception) {
                return 400 to JSONObject().put("ok", false).put("error", "Invalid JSON")
            }
            return handleBatch(req)
        }

        if ((method == "GET" || method == "POST") && path == "/volume") {
            val req = try { JSONObject(bodyStr.ifBlank { "{}" }) } catch (_: Exception) {
                return 400 to JSONObject().put("ok", false).put("error", "Invalid JSON")
            }
            return VolumeController.handleVolume(context, req)
        }

        if (method == "POST" && path == "/ota_update") {
            val req = try { JSONObject(bodyStr.ifBlank { "{}" }) } catch (_: Exception) {
                return 400 to JSONObject().put("ok", false).put("error", "Invalid JSON")
            }
            return OtaUpdater.startUpdate(context, wsClient, req)
        }

        return 404 to JSONObject().put("ok", false).put("error", "Unknown endpoint $method $path")
    }

    private fun buildPing(): Pair<Int, JSONObject> {
        val svc = StationAccessibilityService.instance.get()
        val mem = Debug.MemoryInfo()
        Debug.getMemoryInfo(mem)
        val pkgInfo = try {
            context.packageManager.getPackageInfo(context.packageName, 0)
        } catch (_: Exception) { null }
        val verName = pkgInfo?.versionName ?: "0.3.1-ota"
        val verCode = pkgInfo?.longVersionCode ?: 4L
        val installerPkg = OtaUpdater.installerPackageName(context)
        return 200 to JSONObject().apply {
            put("ok", true)
            put("version", verName)
            put("version_code", verCode)
            put("installer_package", installerPkg)
            put("ota_ready", OtaUpdater.canRequestInstalls(context))
            put("ota_unattended_eligible", installerPkg == context.packageName && OtaUpdater.canRequestInstalls(context))
            put("ota_last", OtaUpdater.lastStatusJson(context))
            put("device_id", "SM-G781B-RFCR708JM5A")
            put("a11y_connected", svc != null)
            put("ws_connected", wsClient.isConnected())
            put("ws_reconnects", wsClient.totalReconnects())
            put("gateway_url", wsClient.gatewayUrl)
            if (wsClient.lastError.isNotEmpty()) put("ws_last_error", wsClient.lastError)
            put("foreground_pkg", svc?.lastForegroundPackage ?: "")
            put("device_locked", svc?.isDeviceLocked() ?: false)
            put("screen_interactive", svc?.isScreenInteractive() ?: false)
            put("pss_kb", mem.totalPss)
            put("pss_mb", Math.round((mem.totalPss / 1024.0) * 10.0) / 10.0)
            put("uptime_ms", System.currentTimeMillis() - startedAtMs)
            put("http_listening", isListening())
            put("http_dropped_pipes", droppedPipes.get())
            put("http_handler_errors", handlerErrors.get())
        }
    }

    private fun handleStop(): Pair<Int, JSONObject> {
        val svc = StationAccessibilityService.instance.get()
        val gen = svc?.abortAll() ?: 0L
        return 200 to JSONObject().put("ok", true).put("aborted", true).put("kill_generation", gen)
    }

    private fun handleSnapshot(req: JSONObject): Pair<Int, JSONObject> {
        val svc = StationAccessibilityService.instance.get()
            ?: return 503 to JSONObject().put("ok", false).put("error_code", "ERR_A11Y_DISCONNECTED").put("error", "StationAccessibilityService is not enabled/bound.")
        val force = req.optBoolean("force", false)
        val compact = req.optBoolean("compact", true)
        val snap = svc.captureSnapshot(forceRefresh = force, compact = compact)
        val json = snap.toJson().apply {
            put("stuck_count", svc.stuckCount())
            put("stuck", svc.stuckCount() >= 2)
        }
        return (if (snap.ok) 200 else 422) to json
    }

    private fun handleDeepLink(req: JSONObject): Pair<Int, JSONObject> {
        val svc = StationAccessibilityService.instance.get()
        val beforeSeq = svc?.currentUiSeq() ?: 0L
        val preset = req.optString("preset", "")
        val allowed = parseAllowedPackages(req)
        val (status, res) = if (preset.isNotEmpty()) {
            DeepLinkRouter.openPreset(context, preset, req, allowed)
        } else {
            DeepLinkRouter.openAppOrDeepLink(context, req.optString("package", ""), req.optString("url", ""), allowed)
        }
        if (res.optBoolean("ok", false) && svc != null) {
            svc.invalidateSnapshot()
            val skipUiWait = res.optBoolean("skip_ui_wait", false)
            if (!skipUiWait && req.optBoolean("include_snapshot", true)) {
                val pkg = res.optString("package", "")
                val (mw, sw) = StationAccessibilityService.settleProfileFor("open_preset", pkg)
                svc.attachSettledSnapshot(res, beforeSeq, maxWaitMs = mw, settleMs = sw, expectPackage = pkg)
            }
        }
        return status to res
    }

    private fun handleBatch(req: JSONObject): Pair<Int, JSONObject> {
        val svc = StationAccessibilityService.instance.get()
            ?: return 503 to JSONObject().put("ok", false).put("error_code", "ERR_A11Y_DISCONNECTED").put("error", "StationAccessibilityService is not enabled/bound.")
        val steps = req.optJSONArray("steps")
            ?: return 400 to JSONObject().put("ok", false).put("error", "Missing 'steps' array")
        val allowed = parseAllowedPackages(req)
        val interactiveBio = req.optBoolean("interactive_biometric", true)
        val includeSnap = req.optBoolean("include_snapshot", true)
        val res = svc.performBatch(steps, allowed, interactiveBio, includeSnap)
        return (if (res.optBoolean("ok", false)) 200 else 422) to res
    }

    private fun handleScreenshot(): Pair<Int, JSONObject> {
        val svc = StationAccessibilityService.instance.get()
            ?: return 503 to JSONObject().put("ok", false).put("error_code", "ERR_A11Y_DISCONNECTED").put("error", "StationAccessibilityService is not enabled/bound.")
        val res = svc.captureScreenshotBase64()
        return (if (res.optBoolean("ok")) 200 else 429) to res
    }

    private fun handleAct(req: JSONObject): Pair<Int, JSONObject> {
        val svc = StationAccessibilityService.instance.get()
            ?: return 503 to JSONObject().put("ok", false).put("error_code", "ERR_A11Y_DISCONNECTED").put("error", "StationAccessibilityService is not enabled/bound.")
        val action = req.optString("action", "")
        val allowed = parseAllowedPackages(req)
        val includeSnap = req.optBoolean("include_snapshot", true)
        if (action.equals("scroll_until", true)) {
            val res = svc.runScrollUntil(
                text = req.optString("text", req.optString("value", "")),
                direction = req.optString("direction", "down"),
                maxScrolls = req.optInt("max_scrolls", 5),
                taskAllowedPackages = allowed
            )
            if (includeSnap && res.optBoolean("ok", false)) {
                svc.attachSettledSnapshot(res, svc.currentUiSeq(), maxWaitMs = 120L, settleMs = 40L)
            }
            return (if (res.optBoolean("ok", false)) 200 else 422) to res
        }
        if (action.equals("fill_form", true)) {
            val fields = req.optJSONArray("fields") ?: org.json.JSONArray()
            val res = svc.runFillForm(
                fields = fields,
                submitTarget = req.optString("submit_target", "").takeIf { it.isNotEmpty() },
                taskAllowedPackages = allowed,
                interactiveBiometric = req.optBoolean("interactive_biometric", true)
            )
            if (includeSnap && res.optBoolean("ok", false)) {
                svc.attachSettledSnapshot(res, svc.currentUiSeq(), maxWaitMs = 350L, settleMs = 85L)
            }
            return (if (res.optBoolean("ok", false)) 200 else 422) to res
        }
        if (action.equals("open_app", true)) {
            val beforeSeq = svc.currentUiSeq()
            val (code, res) = DeepLinkRouter.openAppOrDeepLink(
                context = context,
                pkg = req.optString("package", ""),
                deepLink = req.optString("url", ""),
                taskAllowedPackages = allowed
            )
            if (res.optBoolean("ok", false)) {
                svc.invalidateSnapshot()
                if (includeSnap) {
                    val pkg = res.optString("package", "")
                    val (mw, sw) = StationAccessibilityService.settleProfileFor("open_app", pkg)
                    svc.attachSettledSnapshot(res, beforeSeq, maxWaitMs = mw, settleMs = sw, expectPackage = pkg)
                }
            }
            return code to res
        }
        val target = req.optString("target", "").takeIf { it.isNotEmpty() }
        val value = req.optString("value", "").takeIf { it.isNotEmpty() }
        val interactiveBio = req.optBoolean("interactive_biometric", true)
        val submit = req.optBoolean("submit", false)
        val res = svc.performAction(action, target, value, allowed, interactiveBio, submit, includeSnap)
        val status = when {
            res.optBoolean("ok") -> 200
            res.optString("verdict") in setOf("REQUIRE_BIOMETRIC", "DENY", "USER_DENIED_BIOMETRIC") -> 403
            else -> 422
        }
        return status to res
    }

    private fun parseAllowedPackages(req: JSONObject): Set<String> {
        val arr = req.optJSONArray("task_allowed_packages") ?: return emptySet()
        val out = mutableSetOf<String>()
        for (i in 0 until arr.length()) {
            val s = arr.optString(i, "").trim()
            if (s.isNotEmpty()) out.add(s)
        }
        return out
    }

    private fun listApps(filter: String): JSONObject {
        val pm = context.packageManager
        val active = JSONArray()
        val archived = JSONArray()
        val q = filter.trim().lowercase()
        val pkgs = pm.getInstalledApplications(PackageManager.GET_META_DATA)
        for (ai in pkgs) {
            if (pm.getLaunchIntentForPackage(ai.packageName) == null) continue
            val label = pm.getApplicationLabel(ai)?.toString() ?: ""
            if (q.isNotEmpty() && !ai.packageName.lowercase().contains(q) && !label.lowercase().contains(q)) continue
            val size = File(ai.sourceDir).length()
            val hasSplits = !ai.splitSourceDirs.isNullOrEmpty()
            val obj = JSONObject()
                .put("package", ai.packageName)
                .put("label", label)
                .put("denylisted", SafetyPolicy.isDenylistedPackage(ai.packageName))
                .put("base_bytes", size)
            if (size < 1_000_000L && !hasSplits) archived.put(obj) else active.put(obj)
        }
        return JSONObject()
            .put("ok", true)
            .put("active_count", active.length())
            .put("archived_stub_count", archived.length())
            .put("active", active)
            .put("archived_stubs", archived)
    }

    private fun writeJson(out: OutputStream, status: Int, body: String) {
        writeJsonSafe(out, status, body)
    }
}
