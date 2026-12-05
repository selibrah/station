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
        private const val SCREENSHOT_COOLDOWN_MS = 1150L
        private const val MAX_SHOT_WIDTH = 540
    }

    @Volatile
    var lastForegroundPackage: String = ""
        private set

    @Volatile
    private var lastSnapshot: SnapshotResult? = null

    @Volatile
    private var lastScreenHash: String = ""

    private val sameHashCount = AtomicInteger(0)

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
        val pkg = event?.packageName?.toString() ?: return
        if (pkg.isNotEmpty() && !SafetyPolicy.isIgnoredOverlay(pkg)) {
            lastForegroundPackage = pkg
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

    fun captureSnapshot(): SnapshotResult {
        val start = System.nanoTime()
        if (isDeviceLocked()) {
            return SnapshotResult(ok = false, error = "ERR_DEVICE_LOCKED: Unlock device before observing screen.")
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
            if (snap.packageName.isNotEmpty()) lastForegroundPackage = snap.packageName
        }
        return snap
    }

    fun stuckCount(): Int = sameHashCount.get()

    fun performAction(
        action: String,
        target: String?,
        value: String?,
        taskAllowedPackages: Set<String> = emptySet(),
        interactiveBiometric: Boolean = true
    ): JSONObject {
        val genAtStart = killGeneration.get()
        val start = System.nanoTime()
        val act = action.trim().lowercase()

        if (isDeviceLocked()) {
            return errJson("ERR_DEVICE_LOCKED", "Device is locked.", start)
        }

        when (act) {
            "back" -> {
                val ok = performGlobalAction(GLOBAL_ACTION_BACK)
                return okJson(act, ok, null, start)
            }
            "home" -> {
                val ok = performGlobalAction(GLOBAL_ACTION_HOME)
                return okJson(act, ok, null, start)
            }
            "recents" -> {
                val ok = performGlobalAction(GLOBAL_ACTION_RECENTS)
                return okJson(act, ok, null, start)
            }
        }

        val snap = lastSnapshot ?: captureSnapshot()
        if (!snap.ok) {
            return errJson("ERR_NO_SNAPSHOT", snap.error ?: "Snapshot unavailable", start)
        }

        if (act == "scroll") {
            val dir = (value ?: "down").lowercase()
            val (w, h) = screenDimensions()
            val x = w / 2f
            val (y1, y2) = if (dir == "up") Pair(h * 0.30f, h * 0.78f) else Pair(h * 0.78f, h * 0.28f)
            val ok = dispatchSwipe(x, y1, x, y2, 320L, genAtStart)
            return okJson("scroll:$dir", ok, null, start)
        }

        val normRef = target?.trim()?.removePrefix("@")?.lowercase()
        val el = snap.elements.find { it.ref == normRef }
            ?: return errJson("ERR_REF_NOT_FOUND", "Ref '$target' not found in last snapshot (${snap.elements.size} refs). Run /snapshot first.", start)

        val decision = SafetyPolicy.evaluateAction(
            activePackage = snap.packageName,
            targetPackage = null,
            action = act,
            targetLabel = el.label,
            targetResourceId = el.resourceId,
            screenIsCheckout = snap.isCheckoutScreen,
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
                appPkg = snap.packageName,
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
                okJson("tap", ok, JSONObject().apply {
                    put("ref", el.ref)
                    put("label", el.label)
                    put("method", method)
                    put("x", el.centerX())
                    put("y", el.centerY())
                }, start)
            }
            "type", "fill" -> {
                val text = value ?: ""
                val node = findNodeByBounds(rootInActiveWindow, el.bounds)
                var method = "ACTION_SET_TEXT"
                var ok = false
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
                } else {
                    dispatchTap(el.centerX().toFloat(), el.centerY().toFloat(), genAtStart)
                    method = "TAP_ONLY_NO_NODE"
                }
                okJson("type", ok, JSONObject().apply {
                    put("ref", el.ref)
                    put("chars", text.length)
                    put("method", method)
                }, start)
            }
            else -> errJson("ERR_UNKNOWN_ACTION", "Unsupported action '$action'", start)
        }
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
                            scaled.compress(Bitmap.CompressFormat.JPEG, 65, baos)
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
            .addStroke(GestureDescription.StrokeDescription(path, 0L, 45L))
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
