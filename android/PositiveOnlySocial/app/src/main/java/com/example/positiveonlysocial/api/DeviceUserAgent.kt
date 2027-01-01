package com.example.positiveonlysocial.api

import android.os.Build
import com.example.positiveonlysocial.BuildConfig

/**
 * The User-Agent sent with every API request, e.g.
 * "Vibes-Android/1.01.07 (Android 14; Pixel 7)".
 *
 * The backend names the device in new-login emails from it, and uses it to tell
 * one phone from another (backend/user_system/device_identity.py, which matches
 * on the "Vibes-Android/" prefix). OkHttp's default, "okhttp/<version>", says
 * neither.
 */
object DeviceUserAgent {

    val value: String by lazy {
        build(BuildConfig.VERSION_NAME, Build.VERSION.RELEASE, Build.MODEL)
    }

    internal fun build(appVersion: String, osVersion: String?, model: String?): String =
        "Vibes-Android/$appVersion (Android ${clean(osVersion)}; ${clean(model)})"

    /**
     * Manufacturers choose these strings. OkHttp throws on a header value that
     * isn't printable ASCII, and the punctuation would break up the comment.
     */
    private fun clean(value: String?): String =
        value.orEmpty()
            .map { if (it in ' '..'~' && it !in "();/") it else ' ' }
            .joinToString("")
            .trim()
            .replace(Regex(" +"), " ")
            .ifEmpty { "unknown" }
}
