package dev.phonestation.v2

import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest

data class CapturedElement(
    val ref: String,
    val role: String,
    val label: String,
    val resourceId: String,
    val bounds: Rect,
    val clickable: Boolean,
    val editable: Boolean,
    val scrollable: Boolean,
    val focused: Boolean,
    val password: Boolean,
    val unlabeledClickable: Boolean
) {
    fun centerX(): Int = (bounds.left + bounds.right) / 2
    fun centerY(): Int = (bounds.top + bounds.bottom) / 2

    fun toJson(): JSONObject = JSONObject().apply {
        put("ref", ref)
        put("role", role)
        put("label", label)
        if (resourceId.isNotEmpty()) put("resource_id", resourceId)
        put("bounds", JSONArray(listOf(bounds.left, bounds.top, bounds.right, bounds.bottom)))
        put("center", JSONArray(listOf(centerX(), centerY())))
        if (clickable) put("clickable", true)
        if (editable) put("editable", true)
        if (scrollable) put("scrollable", true)
        if (focused) put("focused", true)
        if (password) put("password", true)
        if (unlabeledClickable) put("unlabeled", true)
    }
}

data class SnapshotResult(
    val ok: Boolean,
    val error: String? = null,
    val packageName: String = "",
    val latencyMs: Double = 0.0,
    val rawNodeCount: Int = 0,
    val elements: List<CapturedElement> = emptyList(),
    val unlabeledClickableCount: Int = 0,
    val clickableCount: Int = 0,
    val redactedCount: Int = 0,
    val isCheckoutScreen: Boolean = false,
    val screenHash: String = "",
    val snapshotText: String = ""
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("ok", ok)
        if (error != null) put("error", error)
        put("package", packageName)
        put("latency_ms", Math.round(latencyMs * 100.0) / 100.0)
        put("raw_node_count", rawNodeCount)
        put("ref_count", elements.size)
        put("clickable_count", clickableCount)
        put("unlabeled_clickable", unlabeledClickableCount)
        val ratio = if (clickableCount > 0) (unlabeledClickableCount * 100.0 / clickableCount) else 0.0
        put("unlabeled_clickable_pct", Math.round(ratio * 10.0) / 10.0)
        put("redacted_count", redactedCount)
        put("is_checkout_screen", isCheckoutScreen)
        put("screen_hash", screenHash)
        put("snapshot_text", snapshotText)
        val arr = JSONArray()
        for (el in elements) arr.put(el.toJson())
        put("elements", arr)
    }
}

object TreeCompressor {

    private const val DEFAULT_MAX_ELEMENTS = 85
    private const val MAX_DEPTH = 28
    private val MULTI_WS_REGEX = Regex("\\s+")

    fun compress(
        windows: List<AccessibilityWindowInfo>,
        activeRoot: AccessibilityNodeInfo?,
        screenWidth: Int,
        screenHeight: Int,
        startNanos: Long,
        maxElements: Int = DEFAULT_MAX_ELEMENTS
    ): SnapshotResult {
        val roots = mutableListOf<AccessibilityNodeInfo>()
        var primaryPkg = ""

        val activePkg = activeRoot?.packageName?.toString() ?: ""
        if (activePkg.isNotEmpty() && !SafetyPolicy.isIgnoredOverlay(activePkg)) {
            primaryPkg = activePkg
        }

        // Fast window selection: prefer activeRoot + active/focused application windows (avoids walking occluded background layers)
        if (activeRoot != null && !SafetyPolicy.isIgnoredOverlay(activePkg)) {
            roots.add(activeRoot)
        }
        for (w in windows) {
            if (w.type != AccessibilityWindowInfo.TYPE_APPLICATION &&
                w.type != AccessibilityWindowInfo.TYPE_SYSTEM
            ) continue
            if (roots.isNotEmpty() && !w.isActive && !w.isFocused) continue
            val r = w.root ?: continue
            val pkg = r.packageName?.toString() ?: ""
            if (SafetyPolicy.isIgnoredOverlay(pkg)) continue
            if (pkg == "com.android.systemui" && w.type == AccessibilityWindowInfo.TYPE_SYSTEM) continue
            if (primaryPkg.isEmpty() && pkg.isNotEmpty()) {
                primaryPkg = pkg
            }
            if (roots.none { it == r }) {
                roots.add(r)
            }
        }

        if (SafetyPolicy.isDenylistedPackage(primaryPkg)) {
            val ms = (System.nanoTime() - startNanos) / 1_000_000.0
            return SnapshotResult(
                ok = false,
                error = "ERR_DENYLISTED_PACKAGE: Refused to read screen of '$primaryPkg'",
                packageName = primaryPkg,
                latencyMs = ms
            )
        }

        if (roots.isEmpty()) {
            val ms = (System.nanoTime() - startNanos) / 1_000_000.0
            return SnapshotResult(
                ok = false,
                error = "No active window root available (screen may be transitioning or locked).",
                packageName = primaryPkg,
                latencyMs = ms
            )
        }

        val elements = mutableListOf<CapturedElement>()
        val hashLines = mutableListOf<String>()
        val textLines = mutableListOf<String>()
        var rawNodes = 0
        var clickableCount = 0
        var unlabeledClickable = 0
        var redactedTotal = 0
        val seenBoundsLabel = HashMap<String, Int>()
        val interactiveCentersLabel = HashSet<String>()

        fun clean(s: String?, max: Int = 110): String {
            if (s.isNullOrEmpty()) return ""
            val trimmed = s.trim()
            if (trimmed.isEmpty()) return ""
            var needsCollapse = false
            for (i in 0 until trimmed.length) {
                val c = trimmed[i]
                if (c == '\n' || c == '\r' || c == '\t' || (c == ' ' && i + 1 < trimmed.length && trimmed[i + 1] == ' ')) {
                    needsCollapse = true
                    break
                }
            }
            val out = if (needsCollapse) MULTI_WS_REGEX.replace(trimmed, " ") else trimmed
            return if (out.length > max) out.substring(0, max) else out
        }

        fun collectDescendantText(node: AccessibilityNodeInfo, depth: Int = 0): String {
            if (depth > 3) return ""
            val sb = StringBuilder()
            val ownTxt = node.text?.toString()
            val ownDesc = node.contentDescription?.toString()
            val chosen = ownTxt?.takeIf { it.isNotBlank() } ?: ownDesc?.takeIf { it.isNotBlank() }
            if (chosen != null) {
                val red = SafetyPolicy.redact(chosen, node.isPassword)
                redactedTotal += red.count
                sb.append(clean(red.text, 80))
            }
            val lim = node.childCount.coerceAtMost(10)
            for (i in 0 until lim) {
                val ch = node.getChild(i) ?: continue
                val sub = collectDescendantText(ch, depth + 1)
                if (sub.isNotEmpty()) {
                    if (sb.isNotEmpty()) sb.append(" · ")
                    sb.append(sub)
                }
                if (sb.length >= 100) break
            }
            return sb.toString().take(100)
        }

        fun roleOf(node: AccessibilityNodeInfo): String {
            val cls = node.className?.toString()?.substringAfterLast('.') ?: "View"
            return when {
                node.isEditable || cls.contains("EditText", true) -> "input"
                cls.contains("Button", true) -> "button"
                cls.contains("CheckBox", true) -> "checkbox"
                cls.contains("Switch", true) || cls.contains("Toggle", true) -> "switch"
                cls.contains("SeekBar", true) || cls.contains("Slider", true) || node.rangeInfo != null -> "slider"
                cls.contains("WebView", true) -> "webview"
                cls.contains("RecyclerView", true) || cls.contains("ListView", true) || cls.contains("ScrollView", true) -> "list"
                cls.contains("Image", true) -> "image"
                cls.contains("TextView", true) -> "text"
                node.isClickable -> "button"
                else -> cls.lowercase()
            }
        }

        fun walk(node: AccessibilityNodeInfo, depth: Int) {
            if (depth > MAX_DEPTH || elements.size >= maxElements) return
            rawNodes += 1
            if (!node.isVisibleToUser) return

            val pkg = node.packageName?.toString() ?: primaryPkg
            if (SafetyPolicy.isIgnoredOverlay(pkg) || SafetyPolicy.isDenylistedPackage(pkg)) return

            val rect = Rect()
            node.getBoundsInScreen(rect)
            val validBox = rect.width() >= 4 && rect.height() >= 4 &&
                rect.right > 0 && rect.bottom > 0 &&
                rect.left < screenWidth && rect.top < screenHeight

            val isClickable = node.isClickable
            val isEditable = node.isEditable || (node.className?.toString()?.contains("EditText", true) == true)
            val isScrollable = node.isScrollable
            val isPwd = node.isPassword

            val rawOwnText = node.text?.toString()
            val rawDesc = node.contentDescription?.toString()
            val rawHint = node.hintText?.toString()

            val redOwn = SafetyPolicy.redact(rawOwnText ?: rawDesc ?: rawHint, isPwd)
            redactedTotal += redOwn.count
            var label = clean(redOwn.text)

            val isSlider = (node.className?.toString()?.let { it.contains("SeekBar", true) || it.contains("Slider", true) } == true) ||
                node.rangeInfo != null
            val interactive = isClickable || isEditable || node.isCheckable || isSlider
            if (interactive && label.isEmpty()) {
                label = collectDescendantText(node)
            }
            if (isSlider) {
                val ri = node.rangeInfo
                if (ri != null) {
                    val rangeStr = "${ri.current.toInt()}/${ri.max.toInt()}"
                    label = if (label.isEmpty()) rangeStr else "$label ($rangeStr)"
                }
            }

            val include = validBox && (interactive || (label.isNotEmpty() && !node.isScrollable))
            if (include) {
                val role = roleOf(node)
                val resId = node.viewIdResourceName?.substringAfterLast('/') ?: ""
                val cx = (rect.left + rect.right) / 2
                val cy = (rect.top + rect.bottom) / 2
                val centerKey = "${cx / 8},${cy / 8}|$label"
                val dedupKey = "$role|${rect.left},${rect.top},${rect.right},${rect.bottom}|$label"

                // Skip redundant non-interactive child text already represented by its parent button at same center
                val redundantChildText = !interactive && label.isNotEmpty() && centerKey in interactiveCentersLabel

                val prevIdx = seenBoundsLabel[dedupKey]
                if (!redundantChildText && (prevIdx == null || interactive)) {
                    if (prevIdx != null && interactive) {
                        // Replace outer wrapper with deeper/innermost interactive node (fixes Ant Design/React nested buttons)
                        val old = elements[prevIdx]
                        val updated = old.copy(resourceId = resId.ifEmpty { old.resourceId }, editable = isEditable || old.editable)
                        elements[prevIdx] = updated
                    } else if (interactive || label.length >= 2) {
                        if (isClickable) {
                            clickableCount += 1
                            if (label.isEmpty()) unlabeledClickable += 1
                        }
                        if (interactive && label.isNotEmpty()) {
                            interactiveCentersLabel.add(centerKey)
                        }
                        val ref = "e${elements.size + 1}"
                        val el = CapturedElement(
                            ref = ref,
                            role = role,
                            label = label,
                            resourceId = resId,
                            bounds = rect,
                            clickable = isClickable,
                            editable = isEditable,
                            scrollable = isScrollable,
                            focused = node.isFocused,
                            password = isPwd,
                            unlabeledClickable = isClickable && label.isEmpty()
                        )
                        seenBoundsLabel[dedupKey] = elements.size
                        elements.add(el)

                        val flags = buildList {
                            if (isClickable) add("click")
                            if (isEditable) add("edit")
                            if (isScrollable) add("scroll")
                            if (node.isFocused) add("focused")
                            if (isPwd) add("pwd")
                        }.joinToString(",")
                        val idTag = if (resId.isNotEmpty()) " #$resId" else ""
                        val lblTag = if (label.isNotEmpty()) " \"$label\"" else " (unlabeled)"
                        textLines.add("[@$ref] $role$lblTag$idTag [$flags] (${el.centerX()},${el.centerY()})")
                        hashLines.add("$role|$label|$resId|${rect.left},${rect.top},${rect.right},${rect.bottom}")
                    }
                }
            }

            val childCount = node.childCount
            for (i in 0 until childCount) {
                if (elements.size >= maxElements) break
                val child = node.getChild(i) ?: continue
                walk(child, depth + 1)
            }
        }

        for (root in roots) {
            walk(root, 0)
        }

        val header = "Package: $primaryPkg | RawNodes: $rawNodes -> Refs: ${elements.size} | Clickable: $clickableCount (Unlabeled: $unlabeledClickable)"
        val fullText = header + "\n---\n" + textLines.joinToString("\n")
        val checkout = SafetyPolicy.isCheckoutScreen(fullText)
        val hash = sha256Hex("$primaryPkg\n" + hashLines.joinToString("\n")).take(16)
        val latencyMs = (System.nanoTime() - startNanos) / 1_000_000.0

        return SnapshotResult(
            ok = true,
            packageName = primaryPkg,
            latencyMs = latencyMs,
            rawNodeCount = rawNodes,
            elements = elements,
            unlabeledClickableCount = unlabeledClickable,
            clickableCount = clickableCount,
            redactedCount = redactedTotal,
            isCheckoutScreen = checkout,
            screenHash = hash,
            snapshotText = fullText
        )
    }

    private fun sha256Hex(s: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(s.toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }
}
