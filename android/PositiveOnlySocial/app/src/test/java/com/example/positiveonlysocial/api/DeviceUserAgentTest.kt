package com.example.positiveonlysocial.api

import okhttp3.Request
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceUserAgentTest {

    @Test
    fun `names the app, Android version and model`() {
        assertEquals(
            "Vibes-Android/1.01.07 (Android 14; Pixel 7)",
            DeviceUserAgent.build("1.01.07", "14", "Pixel 7")
        )
    }

    @Test
    fun `missing details are reported as unknown`() {
        assertEquals(
            "Vibes-Android/1.0 (Android unknown; unknown)",
            DeviceUserAgent.build("1.0", null, "")
        )
    }

    @Test
    fun `a model that is not plain ASCII still makes a valid header`() {
        val userAgent = DeviceUserAgent.build("1.0", "14", "\u5c0f\u7c73 Mi (11); Pro\n")

        assertEquals("Vibes-Android/1.0 (Android 14; Mi 11 Pro)", userAgent)
        // Throws if OkHttp would reject the value.
        Request.Builder().url("https://example.com/").header("User-Agent", userAgent)
    }

    @Test
    fun `API requests carry it in place of OkHttp's default`() {
        val original = Request.Builder().url("https://example.com/").build()

        val prepared = APIProvider.prepareRequest(original)

        assertEquals(DeviceUserAgent.value, prepared.header("User-Agent"))
        assertTrue(DeviceUserAgent.value.startsWith("Vibes-Android/"))
    }

    @Test
    fun `preparing a request adds the Bearer prefix only when it is missing`() {
        fun authorizationFor(token: String) = APIProvider.prepareRequest(
            Request.Builder().url("https://example.com/").header("Authorization", token).build()
        ).header("Authorization")

        assertEquals("Bearer abc", authorizationFor("abc"))
        assertEquals("Bearer abc", authorizationFor("Bearer abc"))
    }
}
