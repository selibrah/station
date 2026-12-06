package dev.phonestation.v2

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.app.KeyguardManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.util.Base64
import android.util.DisplayMetrics
import android.view.Display
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference

class StationAccessibilityService : AccessibilityService() {

    companion object {
        val instance = AtomicReference<StationAccessibilityService?>(null)
        private val lastScreenshotMs = AtomicLong(0L)
        private val killGeneration = AtomicLong(0L)
        private const val SCREENSHOT_COOLDOWN_MS = 900L
        private const val MAX_SHOT_WIDTH = 480

        /** Pure element resolver supporting @eN, text:<query>, and id:<resId> (prefers innermost clickable). */
        fun matchElement(elements: List<CapturedElement>, rawTarget: String?): CapturedElement? {
            val t = rawTarget?.trim() ?: return null
            if (t.isEmpty()) return null
            if (t.startsWith("text:", ignoreCase = true)) {
                val q = t.substring(5).trim()
                if (q.isEmpty()) return null
                val exact = elements.filter { it.label.equals(q, ignoreCase = true) }
                val pool = if (exact.isNotEmpty()) exact else elements.filter { it.label.contains(q, ignoreCase = true) }
                if (pool.isEmpty()) return null
                return pool.lastOrNull { it.clickable || it.editable } ?: pool.last()
            }
            if (t.startsWith("id:", ignoreCase = true)) {
                val q = t.substring(3).trim()
                if (q.isEmpty()) return null
                val exact = elements.filter { it.resourceId.equals(q, ignoreCase = true) }
                val pool = if (exact.isNotEmpty()) exact else elements.filter { it.resourceId.contains(q, ignoreCase = true) }
                if (pool.isEmpty()) return null
                return pool.lastOrNull { it.clickable || it.editable } ?: pool.last()
            }
            val normRef = t.removePrefix("@").lowercase()
            return elements.find { it.ref == normRef }
        }
    }

    @Volatile
    var lastForegroundPackage: String = ""
        private set

    @Volatile
    private var lastSnapshot: SnapshotResult? = null

    @Volatile
    private var lastSnapshotSeq: Long = -1L

    @Volatile
    private var lastSnapshotTimeMs: Long = 0L

    @Volatile
    private var lastScreenHash: String = ""

    private val sameHashCount = AtomicInteger(0)
    private val uiChangeSeq = AtomicLong(0L)
    private val uiEventLock = Object()

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance.set(this)
        // Mutual watchdog: ensure StationForegroundService & WSS tunnel are alive whenever A11y binds
        try {
            applicationContext.startForegroundService(
                android.content.Intent(applicationContext, StationForegroundService::class.java)
            )
        } catch (_: Exception) {}
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (event == null) return
        val pkg = event.packageName?.toString() ?: ""
        if (pkg.isNotEmpty() && !SafetyPolicy.isIgnoredOverlay(pkg)) {
            lastForegroundPackage = pkg
        }
        val type = event.eventType
        if (type == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED ||
            type == AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED ||
            type == AccessibilityEvent.TYPE_VIEW_SCROLLED ||
            type == AccessibilityEvent.TYPE_VIEW_FOCUSED
        ) {
            uiChangeSeq.incrementAndGet()
            synchronized(uiEventLock) {
                uiEventLock.notifyAll()
            }
        }
    }

    override fun onInterrupt() {
        abortAll()
    }

    override fun onDestroy() {
        instance.compareAndSet(this, null)
        super.onDestroy()
    }

    fun abortAll(): Long {
        return killGeneration.incrementAndGet()
    }

    fun isDeviceLocked(): Boolean {
        val km = getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
        return km?.isDeviceLocked == true
    }

    fun isScreenInteractive(): Boolean {
        val pm = getSystemService(Context.POWER_SERVICE) as? PowerManager
        return pm?.isInteractive == true
    }

    private fun screenDimensions(): Pair<Int, Int> {
        val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val b = wm.currentWindowMetrics.bounds
            Pair(b.width(), b.height())
        } else {
            @Suppress("DEPRECATION")
            val dm = DisplayMetrics()
            @Suppress("DEPRECATION")
            wm.defaultDisplay.getRealMetrics(dm)
            Pair(dm.widthPixels, dm.heightPixels)
        }
    }

    fun currentUiSeq(): Long = uiChangeSeq.get()

    /** Event-driven UI settle wait: wakes as soon as UI finishes updating instead of blind sleeps. */
    fun waitForUiSettle(beforeSeq: Long, maxWaitMs: Long = 450L, settleMs: Long = 100L) {
        val deadline = System.currentTimeMillis() + maxWaitMs
        // Phase 1: wait for first UI event after beforeSeq (up to maxWaitMs)
        synchronized(uiEventLock) {
            while (uiChangeSeq.get() == beforeSeq) {
                val rem = deadline - System.currentTimeMillis()
                if (rem <= 0) return
                try { uiEventLock.wait(rem.coerceAtMost(120L)) } catch (_: InterruptedException) { return }
            }
        }
        // Phase 2: wait until no new UI events arrive for settleMs (capped by deadline)
        while (true) {
            val seen = uiChangeSeq.get()
            val rem = deadline - System.currentTimeMillis()
            if (rem <= 0) return
            val waitSlice = settleMs.coerceAtMost(rem)
            synchronized(uiEventLock) {
                try { uiEventLock.wait(waitSlice) } catch (_: InterruptedException) { return }
            }
            if (uiChangeSeq.get() == seen) return
        }
    }

    fun captureSnapshot(forceRefresh: Boolean = false): SnapshotResult {
        val start = System.nanoTime()
        if (isDeviceLocked()) {
            return SnapshotResult(ok = false, error = "ERR_DEVICE_LOCKED: Unlock device before observing screen.")
        }
        val seqNow = uiChangeSeq.get()
        val nowMs = System.currentTimeMillis()
        val cached = lastSnapshot
        if (!forceRefresh && cached != null && cached.ok && seqNow == lastSnapshotSeq && (nowMs - lastSnapshotTimeMs) < 1500L) {
            return cached.copy(latencyMs = (System.nanoTime() - start) / 1_000_000.0)
        }

        val (w, h) = screenDimensions()
        val snap = TreeCompressor.compress(
            windows = windows ?: emptyList(),
            activeRoot = rootInActiveWindow,
            screenWidth = w,
            screenHeight = h,
            startNanos = start
        )
        if (snap.ok) {
            if (snap.screenHash == lastScreenHash && lastScreenHash.isNotEmpty()) {
                sameHashCount.incrementAndGet()
            } else {
                lastScreenHash = snap.screenHash
                sameHashCount.set(0)
            }
            lastSnapshot = snap
            lastSnapshotSeq = uiChangeSeq.get()
            lastSnapshotTimeMs = System.currentTimeMillis()
            if (snap.packageName.isNotEmpty()) lastForegroundPackage = snap.packageName
        }
        return snap
    }

    fun attachSettledSnapshot(resp: JSONObject, beforeSeq: Long, maxWaitMs: Long = 450L, settleMs: Long = 100L) {
        if (!resp.optBoolean("ok", false)) return
        waitForUiSettle(beforeSeq, maxWaitMs, settleMs)
        val snap = captureSnapshot(forceRefresh = true)
        if (snap.ok) {
            resp.put("snapshot_text", snap.snapshotText)
            resp.put("screen_hash", snap.screenHash)
            resp.put("is_checkout_screen", snap.isCheckoutScreen)
            resp.put("package", snap.packageName)
            resp.put("snapshot_latency_ms", Math.round(snap.latencyMs * 100.0) / 100.0)
            resp.put("stuck", sameHashCount.get() >= 2)
        }
    }

    fun stuckCount(): Int = sameHashCount.get()

    fun performAction(
        action: String,
        target: String?,
        value: String?,
        taskAllowedPackages: Set<String> = emptySet(),
        interactiveBiometric: Boolean = true,
        submit: Boolean = false,
        includeSnapshot: Boolean = false
    ): JSONObject {
        val genAtStart = killGeneration.get()
        val start = System.nanoTime()
        val beforeSeq = uiChangeSeq.get()
        val act = action.trim().lowercase()

        if (isDeviceLocked()) {
            return errJson("ERR_DEVICE_LOCKED", "Device is locked.", start)
        }

        fun finalize(res: JSONObject): JSONObject {
            if (includeSnapshot && res.optBoolean("ok", false)) {
                attachSettledSnapshot(res, beforeSeq, maxWaitMs = 420L, settleMs = 100L)
            }
            return res
        }

        when (act) {
            "back" -> {
                val ok = performGlobalAction(GLOBAL_ACTION_BACK)
                return finalize(okJson(act, ok, null, start))
            }
            "home" -> {
                val ok = performGlobalAction(GLOBAL_ACTION_HOME)
                return finalize(okJson(act, ok, null, start))
            }
            "recents" -> {
                val ok = performGlobalAction(GLOBAL_ACTION_RECENTS)
                return finalize(okJson(act, ok, null, start))
            }
        }

        val snap = lastSnapshot ?: captureSnapshot()
        if (!snap.ok) {
            return errJson("ERR_NO_SNAPSHOT", snap.error ?: "Snapshot unavailable", start)
        }

        if (act == "scroll") {
            val dir = (value ?: "down").lowercase()
            val (w, h) = screenDimensions()
            val ok = when (dir) {
                "up" -> dispatchSwipe(w / 2f, h * 0.30f, w / 2f, h * 0.78f, 180L, genAtStart)
                "left" -> dispatchSwipe(w * 0.82f, h / 2f, w * 0.18f, h / 2f, 180L, genAtStart)
                "right" -> dispatchSwipe(w * 0.18f, h / 2f, w * 0.82f, h / 2f, 180L, genAtStart)
                else -> dispatchSwipe(w / 2f, h * 0.78f, w / 2f, h * 0.28f, 180L, genAtStart)
            }
            return finalize(okJson("scroll:$dir", ok, null, start))
        }

        // Fast-path: type directly into currently focused EditText without needing a snapshot ref
        if ((act == "type" || act == "fill") && (target.isNullOrBlank() || target.equals("@focused", ignoreCase = true))) {
            val focusedNode = rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            if (focusedNode != null) {
                val decision = SafetyPolicy.evaluateAction(
                    activePackage = snap.packageName,
                    targetPackage = null,
                    action = act,
                    targetLabel = focusedNode.hintText?.toString() ?: "",
                    targetResourceId = focusedNode.viewIdResourceName?.substringAfterLast('/') ?: "",
                    screenIsCheckout = snap.isCheckoutScreen,
                    taskAllowedPackages = taskAllowedPackages
                )
                if (decision.verdict != PolicyVerdict.ALLOW) {
                    return errJson(decision.code, decision.reason, start)
                }
                val text = value ?: ""
                val args = Bundle().apply {
                    putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
                }
                var ok = focusedNode.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
                var method = "FOCUSED_SET_TEXT"
                if (!ok) {
                    method = "FOCUSED_CLIPBOARD_PASTE"
                    val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                    cm?.setPrimaryClip(ClipData.newPlainText("station", text))
                    ok = focusedNode.performAction(AccessibilityNodeInfo.ACTION_PASTE)
                }
                var submitted = false
                if (ok && submit && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    submitted = focusedNode.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)
                }
                return finalize(okJson("type", ok, JSONObject().apply {
                    put("ref", "@focused")
                    put("chars", text.length)
                    put("method", method)
                    if (submit) put("submitted", submitted)
                }, start))
            }
        }

        var activeSnap = snap
        var el = matchElement(activeSnap.elements, target)
        if (el == null && target != null && (target.startsWith("text:", true) || target.startsWith("id:", true))) {
            activeSnap = captureSnapshot(forceRefresh = true)
            if (activeSnap.ok) el = matchElement(activeSnap.elements, target)
        }
        if (el == null) {
            return errJson("ERR_REF_NOT_FOUND", "Target '$target' not found in snapshot (${activeSnap.elements.size} refs).", start)
        }

        val decision = SafetyPolicy.evaluateAction(
            activePackage = activeSnap.packageName,
            targetPackage = null,
            action = act,
            targetLabel = el.label,
            targetResourceId = el.resourceId,
            screenIsCheckout = activeSnap.isCheckoutScreen,
            taskAllowedPackages = taskAllowedPackages
        )

        if (decision.verdict == PolicyVerdict.DENY) {
            return JSONObject().apply {
                put("ok", false)
                put("verdict", decision.verdict.name)
                put("error_code", decision.code)
                put("error", decision.reason)
                put("target_ref", el.ref)
                put("target_label", el.label)
                put("latency_ms", elapsedMs(start))
            }
        }

        if (decision.verdict == PolicyVerdict.REQUIRE_BIOMETRIC) {
            if (!interactiveBiometric) {
                return JSONObject().apply {
                    put("ok", false)
                    put("verdict", decision.verdict.name)
                    put("error_code", decision.code)
                    put("error", decision.reason)
                    put("target_ref", el.ref)
                    put("target_label", el.label)
                    put("latency_ms", elapsedMs(start))
                }
            }
            val approved = BiometricGateActivity.requestApproval(
                context = applicationContext,
                appPkg = activeSnap.packageName,
                targetLabel = el.label.ifEmpty { "(unlabeled checkout button)" },
                reason = decision.reason
            )
            if (!approved) {
                return JSONObject().apply {
                    put("ok", false)
                    put("verdict", "USER_DENIED_BIOMETRIC")
                    put("error_code", "ERR_BIOMETRIC_DENIED")
                    put("error", "User declined or timed out biometric confirmation for '${el.label}'.")
                    put("target_ref", el.ref)
                    put("latency_ms", elapsedMs(start))
                }
            }
        }

        if (killGeneration.get() != genAtStart) {
            return errJson("ERR_ABORTED", "Kill switch triggered before dispatch.", start)
        }

        return when (act) {
            "tap", "click" -> {
                val node = findNodeByBounds(rootInActiveWindow, el.bounds)
                val viaA11y = node?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true
                val ok = if (viaA11y) true else dispatchTap(el.centerX().toFloat(), el.centerY().toFloat(), genAtStart)
                val method = if (viaA11y) "ACTION_CLICK" else "dispatchGesture"
                finalize(okJson("tap", ok, JSONObject().apply {
                    put("ref", el.ref)
                    put("label", el.label)
                    put("method", method)
                    put("x", el.centerX())
                    put("y", el.centerY())
                }, start))
            }
            "type", "fill" -> {
                val text = value ?: ""
                val node = findNodeByBounds(rootInActiveWindow, el.bounds)
                var method = "ACTION_SET_TEXT"
                var ok = false
                var submitted = false
                if (node != null) {
                    node.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
                    node.performAction(AccessibilityNodeInfo.ACTION_CLICK)
                    val args = Bundle().apply {
                        putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
                    }
                    ok = node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
                    if (!ok) {
                        method = "CLIPBOARD_PASTE"
                        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                        cm?.setPrimaryClip(ClipData.newPlainText("station", text))
                        ok = node.performAction(AccessibilityNodeInfo.ACTION_PASTE)
                    }
                    if (ok && submit && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                        submitted = node.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)
                    }
                } else {
                    dispatchTap(el.centerX().toFloat(), el.centerY().toFloat(), genAtStart)
                    method = "TAP_ONLY_NO_NODE"
                }
                finalize(okJson("type", ok, JSONObject().apply {
                    put("ref", el.ref)
                    put("chars", text.length)
                    put("method", method)
                    if (submit) put("submitted", submitted)
                }, start))
            }
            else -> errJson("ERR_UNKNOWN_ACTION", "Unsupported action '$action'", start)
        }
    }

    /** Event-driven wait until a text, id, or package appears on screen. */
    fun waitForCondition(
        text: String?,
        id: String?,
        pkg: String?,
        timeoutMs: Long,
        genAtStart: Long
    ): JSONObject {
        val start = System.nanoTime()
        val deadline = System.currentTimeMillis() + timeoutMs.coerceIn(200L, 6000L)
        while (true) {
            if (killGeneration.get() != genAtStart) return errJson("ERR_ABORTED", "Kill switch triggered.", start)
            val seqBefore = uiChangeSeq.get()
            val snap = captureSnapshot(forceRefresh = true)
            if (snap.ok) {
                val pkgOk = pkg.isNullOrBlank() || snap.packageName.equals(pkg, ignoreCase = true)
                val textOk = text.isNullOrBlank() ||
                    snap.elements.any { it.label.contains(text, ignoreCase = true) } ||
                    snap.snapshotText.contains(text, ignoreCase = true)
                val idOk = id.isNullOrBlank() || snap.elements.any { it.resourceId.contains(id, ignoreCase = true) }
                if (pkgOk && textOk && idOk) {
                    return okJson("wait_for", true, JSONObject().apply {
                        if (!text.isNullOrBlank()) put("text", text)
                        if (!id.isNullOrBlank()) put("id", id)
                        if (!pkg.isNullOrBlank()) put("package", snap.packageName)
                    }, start)
                }
            }
            val rem = deadline - System.currentTimeMillis()
            if (rem <= 0) {
                return errJson("ERR_WAIT_TIMEOUT", "Timed out waiting for text='$text' id='$id' pkg='$pkg'", start)
            }
            synchronized(uiEventLock) {
                if (uiChangeSeq.get() == seqBefore) {
                    try { uiEventLock.wait(rem.coerceAtMost(200L)) } catch (_: InterruptedException) {}
                }
            }
        }
    }

    /** Atomic multi-step turbo executor: collapses 3-6 LLM turns into 1 RPC on-device. */
    fun performBatch(
        steps: org.json.JSONArray,
        taskAllowedPackages: Set<String> = emptySet(),
        interactiveBiometric: Boolean = true,
        includeSnapshot: Boolean = true
    ): JSONObject {
        val genAtStart = killGeneration.get()
        val batchStart = System.nanoTime()
        val count = steps.length().coerceAtMost(12)
        val results = org.json.JSONArray()
        var completed = 0
        var lastSeqBefore = uiChangeSeq.get()
        var batchOk = true
        var failErr = ""

        for (i in 0 until count) {
            if (killGeneration.get() != genAtStart) {
                batchOk = false
                failErr = "ERR_ABORTED: Kill switch triggered at step $i"
                break
            }
            val st = steps.optJSONObject(i) ?: continue
            val act = st.optString("action", "").trim().lowercase()
            lastSeqBefore = uiChangeSeq.get()

            val stepRes: JSONObject = when (act) {
                "open_preset", "deep_link" -> {
                    val preset = st.optString("preset", "")
                    val (_, j) = DeepLinkRouter.openPreset(applicationContext, preset, st, taskAllowedPackages)
                    if (j.optBoolean("ok", false)) waitForUiSettle(lastSeqBefore, maxWaitMs = 900L, settleMs = 120L)
                    j
                }
                "open_app" -> {
                    val (_, j) = DeepLinkRouter.openAppOrDeepLink(
                        applicationContext,
                        st.optString("package", ""),
                        st.optString("url", ""),
                        taskAllowedPackages
                    )
                    if (j.optBoolean("ok", false)) waitForUiSettle(lastSeqBefore, maxWaitMs = 900L, settleMs = 120L)
                    j
                }
                "volume" -> {
                    val (_, j) = VolumeController.handleVolume(applicationContext, st)
                    j
                }
                "wait_for" -> {
                    waitForCondition(
                        text = st.optString("text", "").takeIf { it.isNotEmpty() },
                        id = st.optString("id", "").takeIf { it.isNotEmpty() },
                        pkg = st.optString("package", "").takeIf { it.isNotEmpty() },
                        timeoutMs = st.optLong("timeout_ms", 2500L),
                        genAtStart = genAtStart
                    )
                }
                "sleep" -> {
                    val ms = st.optLong("ms", 300L).coerceIn(50L, 2000L)
                    try { Thread.sleep(ms) } catch (_: InterruptedException) {}
                    JSONObject().put("ok", true).put("action", "sleep").put("ms", ms)
                }
                else -> {
                    val target = st.optString("target", "").takeIf { it.isNotEmpty() }
                    val value = st.optString("value", "").takeIf { it.isNotEmpty() }
                    val submit = st.optBoolean("submit", false)
                    var res = performAction(act, target, value, taskAllowedPackages, interactiveBiometric, submit, includeSnapshot = false)
                    // Brief auto-retry if a prior step just navigated and text:/id: selector is still animating in
                    if (!res.optBoolean("ok", false) && res.optString("error_code") == "ERR_REF_NOT_FOUND" && i > 0) {
                        waitForUiSettle(lastSeqBefore, maxWaitMs = 700L, settleMs = 100L)
                        captureSnapshot(forceRefresh = true)
                        res = performAction(act, target, value, taskAllowedPackages, interactiveBiometric, submit, includeSnapshot = false)
                    }
                    if (res.optBoolean("ok", false) && i < count - 1) {
                        waitForUiSettle(lastSeqBefore, maxWaitMs = 450L, settleMs = 90L)
                    }
                    res
                }
            }

            results.put(stepRes)
            if (stepRes.optBoolean("ok", false)) {
                completed++
            } else {
                batchOk = false
                failErr = stepRes.optString("error", stepRes.optString("error_code", "Step $i failed"))
                break
            }
        }

        val out = JSONObject().apply {
            put("ok", batchOk)
            put("action", "batch")
            put("completed_steps", completed)
            put("total_steps", count)
            if (!batchOk) put("error", failErr)
            put("steps", results)
            put("total_latency_ms", elapsedMs(batchStart))
        }
        if (includeSnapshot) {
            attachSettledSnapshot(out, lastSeqBefore, maxWaitMs = 450L, settleMs = 100L)
        }
        return out
    }

    /** Downscaled 540px-wide JPEG capture to keep PSS RAM <= 40 MB under One UI 5.1. */
    fun captureScreenshotBase64(): JSONObject {
        val start = System.nanoTime()
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            return errJson("ERR_API_LEVEL", "takeScreenshot requires Android 11+ (API 30).", start)
        }
        if (isDeviceLocked()) {
            return errJson("ERR_DEVICE_LOCKED", "Device is locked.", start)
        }
        if (SafetyPolicy.isDenylistedPackage(lastForegroundPackage)) {
            return errJson("ERR_DENYLISTED_PACKAGE", "Refused screenshot of '$lastForegroundPackage'.", start)
        }

        val now = System.currentTimeMillis()
        val prev = lastScreenshotMs.get()
        val wait = SCREENSHOT_COOLDOWN_MS - (now - prev)
        if (wait > 0) {
            return errJson("ERR_SCREENSHOT_THROTTLED", "Android 13 screenshot throttle active; retry in ${wait}ms.", start)
        }
        lastScreenshotMs.set(now)

        val latch = CountDownLatch(1)
        var resultJson: JSONObject? = null

        takeScreenshot(
            Display.DEFAULT_DISPLAY,
            mainExecutor,
            object : TakeScreenshotCallback {
                override fun onSuccess(screenshot: ScreenshotResult) {
                    var hwBmp: Bitmap? = null
                    var swBmp: Bitmap? = null
                    var scaled: Bitmap? = null
                    try {
                        hwBmp = Bitmap.wrapHardwareBuffer(screenshot.hardwareBuffer, screenshot.colorSpace)
                        swBmp = hwBmp?.copy(Bitmap.Config.ARGB_8888, false)
                        screenshot.hardwareBuffer.close()
                        hwBmp?.recycle()
                        hwBmp = null

                        if (swBmp != null) {
                            val targetW = swBmp.width.coerceAtMost(MAX_SHOT_WIDTH)
                            val targetH = ((swBmp.height.toDouble() / swBmp.width) * targetW).toInt().coerceAtLeast(1)
                            scaled = Bitmap.createScaledBitmap(swBmp, targetW, targetH, true)
                            swBmp.recycle()
                            swBmp = null

                            val baos = ByteArrayOutputStream()
                            scaled.compress(Bitmap.CompressFormat.JPEG, 55, baos)
                            val b64 = Base64.encodeToString(baos.toByteArray(), Base64.NO_WRAP)
                            resultJson = JSONObject().apply {
                                put("ok", true)
                                put("width", targetW)
                                put("height", targetH)
                                put("bytes", baos.size())
                                put("mime", "image/jpeg")
                                put("latency_ms", elapsedMs(start))
                                put("base64", b64)
                            }
                        } else {
                            resultJson = errJson("ERR_BITMAP", "Failed to copy hardware screenshot buffer.", start)
                        }
                    } catch (e: Exception) {
                        resultJson = errJson("ERR_SCREENSHOT_EX", e.message ?: "exception", start)
                    } finally {
                        scaled?.recycle()
                        swBmp?.recycle()
                        hwBmp?.recycle()
                        latch.countDown()
                    }
                }

                override fun onFailure(errorCode: Int) {
                    resultJson = errJson("ERR_TAKE_SCREENSHOT_$errorCode", "Android takeScreenshot failed with code $errorCode (FLAG_SECURE or interval throttle).", start)
                    latch.countDown()
                }
            }
        )

        latch.await(4, TimeUnit.SECONDS)
        return resultJson ?: errJson("ERR_TIMEOUT", "Screenshot callback timed out.", start)
    }

    private fun findNodeByBounds(root: AccessibilityNodeInfo?, targetBounds: Rect): AccessibilityNodeInfo? {
        if (root == null) return null
        val r = Rect()
        root.getBoundsInScreen(r)
        if (r == targetBounds && (root.isClickable || root.isEditable)) return root
        for (i in 0 until root.childCount) {
            val ch = root.getChild(i) ?: continue
            val hit = findNodeByBounds(ch, targetBounds)
            if (hit != null) return hit
        }
        return null
    }

    private fun dispatchTap(x: Float, y: Float, genAtStart: Long): Boolean {
        if (killGeneration.get() != genAtStart) return false
        val path = Path().apply { moveTo(x, y) }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0L, 25L))
            .build()
        val latch = CountDownLatch(1)
        var ok = false
        dispatchGesture(gesture, object : GestureResultCallback() {
            override fun onCompleted(gestureDescription: GestureDescription?) { ok = true; latch.countDown() }
            override fun onCancelled(gestureDescription: GestureDescription?) { ok = false; latch.countDown() }
        }, null)
        latch.await(1500, TimeUnit.MILLISECONDS)
        return ok
    }

    private fun dispatchSwipe(x1: Float, y1: Float, x2: Float, y2: Float, durationMs: Long, genAtStart: Long): Boolean {
        if (killGeneration.get() != genAtStart) return false
        val path = Path().apply { moveTo(x1, y1); lineTo(x2, y2) }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0L, durationMs))
            .build()
        val latch = CountDownLatch(1)
        var ok = false
        dispatchGesture(gesture, object : GestureResultCallback() {
            override fun onCompleted(gestureDescription: GestureDescription?) { ok = true; latch.countDown() }
            override fun onCancelled(gestureDescription: GestureDescription?) { ok = false; latch.countDown() }
        }, null)
        latch.await(2000, TimeUnit.MILLISECONDS)
        return ok
    }

    private fun elapsedMs(startNanos: Long): Double =
        Math.round(((System.nanoTime() - startNanos) / 1_000_000.0) * 100.0) / 100.0

    private fun okJson(action: String, ok: Boolean, data: JSONObject?, start: Long): JSONObject =
        JSONObject().apply {
            put("ok", ok)
            put("action", action)
            if (data != null) put("data", data)
            put("latency_ms", elapsedMs(start))
        }

    private fun errJson(code: String, msg: String, start: Long): JSONObject =
        JSONObject().apply {
            put("ok", false)
            put("error_code", code)
            put("error", msg)
            put("latency_ms", elapsedMs(start))
        }
}
