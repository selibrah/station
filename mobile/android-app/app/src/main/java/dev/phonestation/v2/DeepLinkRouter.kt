package dev.phonestation.v2

import android.content.Context
import android.content.Intent
import android.net.Uri
import org.json.JSONObject
import java.io.File
import java.net.URLEncoder

/**
 * Intent / Deep-Link First Router: jumps straight into target workflows (0 UI traversal taps)
 * while enforcing the Day-1 Denylist and archived-stub (<1 MB) APK check.
 */
object DeepLinkRouter {

    fun openAppOrDeepLink(
        context: Context,
        pkg: String,
        deepLink: String,
        taskAllowedPackages: Set<String> = emptySet()
    ): Pair<Int, JSONObject> {
        val cleanPkg = pkg.trim()
        val cleanUrl = deepLink.trim()

        val decision = SafetyPolicy.evaluateAction(
            activePackage = null,
            targetPackage = cleanPkg.ifEmpty { null },
            action = "open_app",
            targetLabel = cleanUrl.ifEmpty { cleanPkg },
            targetResourceId = "",
            screenIsCheckout = false,
            taskAllowedPackages = taskAllowedPackages
        )
        if (decision.verdict != PolicyVerdict.ALLOW) {
            return 403 to JSONObject()
                .put("ok", false)
                .put("verdict", decision.verdict.name)
                .put("error_code", decision.code)
                .put("error", decision.reason)
        }

        if (cleanPkg.isNotEmpty()) {
            val pm = context.packageManager
            val appInfo = try {
                pm.getApplicationInfo(cleanPkg, 0)
            } catch (_: Exception) {
                return 404 to JSONObject()
                    .put("ok", false)
                    .put("error_code", "ERR_APP_NOT_INSTALLED")
                    .put("error", "Package '$cleanPkg' is not installed on this device.")
            }
            val baseSize = File(appInfo.sourceDir).length()
            val hasSplits = !appInfo.splitSourceDirs.isNullOrEmpty()
            if (baseSize < 1_000_000L && !hasSplits) {
                return 409 to JSONObject()
                    .put("ok", false)
                    .put("error_code", "ERR_APP_ARCHIVED")
                    .put("error", "Package '$cleanPkg' is a Google Play auto-archived stub (${baseSize}B). Restore it first or use Chrome.")
            }
        }

        val intent = if (cleanUrl.isNotEmpty()) {
            Intent(Intent.ACTION_VIEW, Uri.parse(cleanUrl)).apply {
                if (cleanPkg.isNotEmpty()) setPackage(cleanPkg)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        } else {
            context.packageManager.getLaunchIntentForPackage(cleanPkg)?.apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        } ?: return 404 to JSONObject()
            .put("ok", false)
            .put("error_code", "ERR_NO_INTENT")
            .put("error", "No launchable intent found for package='$cleanPkg' url='$cleanUrl'.")

        return try {
            context.startActivity(intent)
            200 to JSONObject()
                .put("ok", true)
                .put("action", "open_app")
                .put("package", cleanPkg)
                .put("url", cleanUrl)
        } catch (e: Exception) {
            422 to JSONObject()
                .put("ok", false)
                .put("error_code", "ERR_START_ACTIVITY")
                .put("error", e.message ?: "startActivity failed")
        }
    }

    /** High-level deterministic deep-link presets verified on SM-G781B. */
    fun openPreset(
        context: Context,
        preset: String,
        params: JSONObject,
        taskAllowedPackages: Set<String> = emptySet()
    ): Pair<Int, JSONObject> {
        val enc = { s: String -> URLEncoder.encode(s, "UTF-8") }
        return when (preset.lowercase()) {
            "flights", "google_flights" -> {
                val origin = params.optString("origin", "Casablanca").trim()
                val dest = params.optString("destination", "Paris").trim()
                val date = params.optString("date", "").trim()
                val q = buildString {
                    append("Flights from $origin to $dest")
                    if (date.isNotEmpty()) append(" on $date")
                }
                openAppOrDeepLink(
                    context,
                    "com.android.chrome",
                    "https://www.google.com/travel/flights?q=${enc(q)}",
                    taskAllowedPackages
                )
            }
            "ryanair" -> {
                openAppOrDeepLink(context, "com.ryanair.cheapflights", "", taskAllowedPackages)
            }
            "glovo" -> {
                openAppOrDeepLink(context, "com.glovo", "glovoapp://open", taskAllowedPackages)
            }
            "maps" -> {
                val q = params.optString("query", "").trim()
                openAppOrDeepLink(context, "", "geo:0,0?q=${enc(q)}", taskAllowedPackages)
            }
            "youtube", "youtube_search" -> {
                val q = params.optString("query", "").trim()
                val rawUrl = params.optString("url", "").trim()
                val targetUrl = when {
                    rawUrl.isNotEmpty() -> rawUrl
                    q.isNotEmpty() -> "https://www.youtube.com/results?search_query=${enc(q)}"
                    else -> ""
                }
                openAppOrDeepLink(context, "com.google.android.youtube", targetUrl, taskAllowedPackages)
            }
            "whatsapp" -> {
                val phone = params.optString("phone", "").filter { it.isDigit() }
                val text = params.optString("text", "").trim()
                val url = when {
                    phone.isNotEmpty() && text.isNotEmpty() -> "https://wa.me/$phone?text=${enc(text)}"
                    phone.isNotEmpty() -> "https://wa.me/$phone"
                    else -> ""
                }
                openAppOrDeepLink(context, "com.whatsapp", url, taskAllowedPackages)
            }
            "oncf" -> {
                openAppOrDeepLink(context, "com.android.chrome", "https://www.oncf-voyages.ma/", taskAllowedPackages)
            }
            "spotify", "spotify_search" -> {
                val q = params.optString("query", "").trim()
                val url = if (q.isNotEmpty()) "spotify:search:${enc(q)}" else ""
                openAppOrDeepLink(context, "com.spotify.music", url, taskAllowedPackages)
            }
            "url", "web", "chrome" -> {
                val url = params.optString("url", "").trim()
                if (!url.startsWith("http://") && !url.startsWith("https://")) {
                    return 400 to JSONObject().put("ok", false).put("error", "Preset 'url' requires http(s):// URL")
                }
                openAppOrDeepLink(context, "com.android.chrome", url, taskAllowedPackages)
            }
            else -> 400 to JSONObject()
                .put("ok", false)
                .put("error", "Unknown preset '$preset'. Supported: youtube_search, youtube, whatsapp, oncf, spotify_search, flights, ryanair, glovo, maps, url.")
        }
    }
}
