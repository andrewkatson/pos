package com.example.positiveonlysocial.api

import com.example.positiveonlysocial.data.model.LoginRequest
import com.example.positiveonlysocial.data.model.RegisterRequest
import com.example.positiveonlysocial.data.model.TokenRefreshRequest
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The signed-in devices endpoints (issue #699) against the in-memory stub. */
class StatefulStubbedApiDevicesTest {

    private val api = StatefulStubbedAPI()

    private suspend fun login() =
        api.loginUser(LoginRequest("ada", "Password1", "true", "127.0.0.1")).body()!!

    @Test
    fun `devices can be listed and signed out`() = runTest {
        api.register(RegisterRequest("ada", "ada@test.com", "Password1", "false", "127.0.0.1", "1970-01-01"))
        val phoneLogin = login()
        val phone = phoneLogin.sessionToken!!
        val here = login()
        // A refresh stays the same device.
        val token = api.loginUserWithRememberMe(
            TokenRefreshRequest(here.sessionToken!!, here.seriesIdentifier!!, here.loginCookieToken!!, "127.0.0.1")
        ).body()!!.newSessionToken

        val devices = api.getSignedInDevices(token).body()!!.devices
        assertEquals(listOf(true, false, false), devices.map { it.isCurrent })
        assertFalse(api.signOutDevice(token, devices[0].deviceIdentifier).isSuccessful)

        assertTrue(api.signOutDevice(token, devices[1].deviceIdentifier).isSuccessful)
        assertFalse(api.getCurrentUser(phone).isSuccessful)
        assertFalse(
            api.loginUserWithRememberMe(
                TokenRefreshRequest(phone, phoneLogin.seriesIdentifier!!, phoneLogin.loginCookieToken!!, "127.0.0.1")
            ).isSuccessful
        )
        assertEquals(2, api.getSignedInDevices(token).body()!!.devices.size)

        assertTrue(api.signOutOtherDevices(token).isSuccessful)
        assertEquals(listOf(devices[0]), api.getSignedInDevices(token).body()!!.devices)
    }

    @Test
    fun `one login's remember-me cookie cannot be refreshed with another login's session`() = runTest {
        api.register(RegisterRequest("ada", "ada@test.com", "Password1", "false", "127.0.0.1", "1970-01-01"))
        val phone = login()
        val tablet = login()
        suspend fun refreshPhoneWith(sessionToken: String) = api.loginUserWithRememberMe(
            TokenRefreshRequest(sessionToken, phone.seriesIdentifier!!, phone.loginCookieToken!!, "127.0.0.1")
        )

        assertEquals(400, refreshPhoneWith(tablet.sessionToken!!).code())
        // The cookie still works with its own login's session.
        assertTrue(refreshPhoneWith(phone.sessionToken!!).isSuccessful)
    }
}
