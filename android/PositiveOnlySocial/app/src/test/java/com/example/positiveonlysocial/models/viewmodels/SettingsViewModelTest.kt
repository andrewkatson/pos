package com.example.positiveonlysocial.models.viewmodels

import com.example.positiveonlysocial.MainDispatcherRule
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.auth.AuthenticationManager
import com.example.positiveonlysocial.data.model.GenericResponse
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.mockito.kotlin.any
import org.mockito.kotlin.doSuspendableAnswer
import org.mockito.kotlin.mock
import org.mockito.kotlin.stub
import org.mockito.kotlin.times
import org.mockito.kotlin.verify
import org.mockito.kotlin.whenever
import com.example.positiveonlysocial.data.model.IdentityVerificationRequest
import com.example.positiveonlysocial.data.model.ConfirmTotpRequest
import com.example.positiveonlysocial.data.model.ConfirmTotpResponse
import com.example.positiveonlysocial.data.model.DisableTotpRequest
import com.example.positiveonlysocial.data.model.DisableTotpResponse
import com.example.positiveonlysocial.data.model.TotpSetupResponse
import com.example.positiveonlysocial.data.model.ChangePasswordRequest
import com.example.positiveonlysocial.data.model.ChangeUsernameResponse
import com.example.positiveonlysocial.data.model.CurrentUserResponse
import org.mockito.kotlin.eq
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import retrofit2.Response

@OptIn(ExperimentalCoroutinesApi::class)
class SettingsViewModelTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    private lateinit var viewModel: SettingsViewModel
    private lateinit var api: PositiveOnlySocialAPI
    private lateinit var authManager: AuthenticationManager
    private lateinit var keychainHelper: KeychainHelperProtocol

    private val mockUserSession = UserSession("token123", "testuser", "1", false, null, null)

    @Before
    fun setup() {
        api = mock()
        authManager = mock()
        keychainHelper = mock()
        
        whenever(keychainHelper.load(any<Class<UserSession>>(), any(), any())).thenReturn(mockUserSession)
        
        viewModel = SettingsViewModel(api, authManager, keychainHelper)
    }

    @Test
    fun `logout success calls api and authManager`() = runTest {
        whenever(api.logout("token123")).thenReturn(Response.success(GenericResponse("Success", "None")))

        viewModel.logout()

        verify(api).logout("token123")
        verify(authManager).logout("token123")
        assertNull(viewModel.errorMessage.value)
    }

    @Test
    fun `logout failure sets errorMessage but still logs out locally`() = runTest {
        whenever(api.logout("token123")).thenThrow(RuntimeException("Network error"))

        viewModel.logout()

        verify(authManager).logout("token123")
        assertEquals("Logout failed. Please try again.", viewModel.errorMessage.value)
    }

    @Test
    fun `a slow logout or deletion leaves a newer sign-in alone (issue 699)`() = runTest {
        val newSession = mockUserSession.copy(sessionToken = "new-token")
        for (start in listOf(SettingsViewModel::logout, SettingsViewModel::deleteAccount)) {
            val manager = AuthenticationManager(keychainHelper)
            manager.login(mockUserSession)
            val respond = CompletableDeferred<Unit>()
            val answer = Response.success(GenericResponse("Success", "None"))
            api.stub {
                onBlocking { logout("token123") } doSuspendableAnswer { respond.await(); answer }
                onBlocking { deleteUser("token123") } doSuspendableAnswer { respond.await(); answer }
            }

            start(SettingsViewModel(api, manager, keychainHelper))
            // Another device ends the session, and the user signs in again.
            manager.onSessionEnded("token123")
            manager.login(newSession)
            respond.complete(Unit)
            advanceUntilIdle()

            assertEquals(newSession, manager.session.value)
            assertTrue(manager.isLoggedIn.value)
        }
    }

    @Test
    fun `a slow rename or verification does not bring an ended session back (issue 699)`() = runTest {
        val newSession = mockUserSession.copy(sessionToken = "new-token")
        val updates = listOf<SettingsViewModel.() -> Unit>({ changeUsername("renamed_user") }, { verifyIdentity("1990-01-01") })
        for (update in updates) for (signedInAgain in listOf(false, true)) {
            val keychain: KeychainHelperProtocol = mock()
            whenever(keychain.load(any<Class<UserSession>>(), any(), any())).thenReturn(mockUserSession)
            val manager = AuthenticationManager(keychain)
            manager.login(mockUserSession)
            val respond = CompletableDeferred<Unit>()
            api.stub {
                onBlocking { changeUsername(any(), any()) } doSuspendableAnswer {
                    respond.await(); Response.success(ChangeUsernameResponse("renamed_user", null))
                }
                onBlocking { verifyIdentity(any(), any()) } doSuspendableAnswer {
                    respond.await(); Response.success(GenericResponse("Success", "None"))
                }
            }
            val settings = SettingsViewModel(api, manager, keychain)

            settings.update()
            manager.onSessionEnded("token123")
            if (signedInAgain) manager.login(newSession)
            respond.complete(Unit)
            advanceUntilIdle()

            assertEquals(if (signedInAgain) newSession else null, manager.session.value)
            // Only the sign-ins were stored.
            verify(keychain, times(if (signedInAgain) 2 else 1)).save(any<UserSession>(), any(), any())
            assertEquals(!signedInAgain, manager.forcedLogout.value)
        }
    }

    @Test
    fun `deleteAccount success calls api and logs out`() = runTest {
        whenever(api.deleteUser("token123")).thenReturn(Response.success(GenericResponse("Success", "None")))

        viewModel.deleteAccount()

        verify(api).deleteUser("token123")
        verify(authManager).logout("token123")
    }

    @Test
    fun `deleteAccount failure sets errorMessage`() = runTest {
        whenever(api.deleteUser("token123")).thenReturn(Response.error(400, "{\"error\":\"Account deletion failed\"}".toResponseBody()))

        viewModel.deleteAccount()

        verify(api).deleteUser("token123")
        verify(authManager, org.mockito.kotlin.never()).logout(any())
        assertEquals("Account deletion failed", viewModel.errorMessage.value)
    }
    @Test
    fun `verifyIdentity success calls api and updates state`() = runTest {
        whenever(api.verifyIdentity(
            "token123",
            IdentityVerificationRequest("1990-01-01")
        )).thenReturn(Response.success(GenericResponse("Success", "None")))
        whenever(authManager.updateSession(any())).thenReturn(true)

        viewModel.verifyIdentity("1990-01-01")

        verify(api).verifyIdentity("token123", IdentityVerificationRequest("1990-01-01"))
        verify(authManager).updateSession(mockUserSession.copy(isIdentityVerified = true))
        assertEquals("Identity verified successfully!", viewModel.verificationMessage.value)
    }

    // --- Two-Factor Authentication Tests (issue #348) ---

    @Test
    fun `startTotpSetup populates secret and uri`() = runTest {
        whenever(api.setupTotp("token123")).thenReturn(
            Response.success(TotpSetupResponse("SECRETBASE32", "otpauth://totp/x?secret=SECRETBASE32"))
        )

        viewModel.startTotpSetup()

        verify(api).setupTotp("token123")
        val setup = viewModel.totpSetup.value
        assertNotNull(setup)
        assertEquals("SECRETBASE32", setup?.totpSecret)
        assertEquals("otpauth://totp/x?secret=SECRETBASE32", setup?.otpauthUri)
        assertEquals(false, viewModel.showingErrorAlert.value)
    }

    @Test
    fun `confirmTotp success exposes recovery codes`() = runTest {
        val codes = (0 until 10).map { "code$it" }
        whenever(api.confirmTotp("token123", ConfirmTotpRequest("pw12345", "123456"))).thenReturn(
            Response.success(ConfirmTotpResponse(totpEnabled = true, recoveryCodes = codes))
        )

        viewModel.confirmTotp("pw12345", "123456")

        verify(api).confirmTotp("token123", ConfirmTotpRequest("pw12345", "123456"))
        assertEquals(10, viewModel.recoveryCodes.value?.size)
        // The in-flight flag is cleared once the request settles, so the UI can
        // block a duplicate submission while it runs and re-enable Verify after.
        assertEquals(false, viewModel.isConfirmingTotp.value)
    }

    @Test
    fun `confirmTotp ignores a duplicate submission while one is in flight`() = runTest {
        // Disabling the Verify button only takes effect on the next Compose
        // recomposition, so a fast double-tap can reach the view model twice.
        // Park the first call inside its API request so it is genuinely in
        // flight, then confirm the second is dropped rather than racing it.
        val gate = CompletableDeferred<Unit>()
        api.stub {
            onBlocking { confirmTotp(any(), any()) } doSuspendableAnswer {
                gate.await()
                Response.success(ConfirmTotpResponse(totpEnabled = true, recoveryCodes = listOf("a")))
            }
        }

        viewModel.confirmTotp("pw12345", "123456") // suspends at the gate, in flight
        viewModel.confirmTotp("pw12345", "123456") // must be ignored by the guard

        gate.complete(Unit)
        advanceUntilIdle()

        verify(api, times(1)).confirmTotp(any(), any())
        assertEquals(1, viewModel.recoveryCodes.value?.size)
    }

    @Test
    fun `confirmTotp failure clears the in-flight confirm flag`() = runTest {
        whenever(api.confirmTotp(any(), any())).thenReturn(
            Response.error(400, "{\"error\":\"Invalid password\"}".toResponseBody())
        )

        viewModel.confirmTotp("wrongpw", "123456")

        // A failed confirm must not leave Verify stuck disabled on retry.
        assertEquals(false, viewModel.isConfirmingTotp.value)
    }

    @Test
    fun `confirmTotp failure surfaces error and no codes`() = runTest {
        whenever(api.confirmTotp("token123", ConfirmTotpRequest("pw12345", "000000"))).thenReturn(
            Response.error(400, "{\"error\":\"Invalid two-factor code\"}".toResponseBody())
        )

        viewModel.confirmTotp("pw12345", "000000")

        assertNull(viewModel.recoveryCodes.value)
        assertTrue(viewModel.showingErrorAlert.value)
    }

    @Test
    fun `clearError dismisses the error alert - both message and flag`() = runTest {
        // Drive an error into the state via a failing 2FA confirm.
        whenever(api.confirmTotp(eq("token123"), any())).thenReturn(
            Response.error(500, "".toResponseBody())
        )
        viewModel.confirmTotp("pw12345", "000000")
        assertTrue(viewModel.showingErrorAlert.value)

        viewModel.clearError()

        assertNull(viewModel.errorMessage.value)
        // The alert flag must reset too, or the dialog can't be dismissed.
        assertEquals(false, viewModel.showingErrorAlert.value)
    }

    @Test
    fun `finishTotpEnrollment clears state and sets status message`() = runTest {
        whenever(api.setupTotp("token123")).thenReturn(
            Response.success(TotpSetupResponse("SECRET", "otpauth://totp/x"))
        )
        whenever(api.confirmTotp("token123", ConfirmTotpRequest("pw12345", "123456"))).thenReturn(
            Response.success(ConfirmTotpResponse(totpEnabled = true, recoveryCodes = listOf("a", "b")))
        )
        // Enroll fully so recovery codes exist — finishTotpEnrollment only
        // reports success when confirm actually produced them.
        viewModel.startTotpSetup()
        viewModel.confirmTotp("pw12345", "123456")

        viewModel.finishTotpEnrollment()

        assertNull(viewModel.totpSetup.value)
        assertNull(viewModel.recoveryCodes.value)
        assertEquals("Two-factor authentication is now enabled.", viewModel.twoFactorStatusMessage.value)
    }

    @Test
    fun `finishTotpEnrollment without recovery codes does not claim enabled`() = runTest {
        // Called with no confirmed enrollment (recoveryCodes still null): must
        // not fake a success state.
        viewModel.finishTotpEnrollment()

        assertNull(viewModel.twoFactorStatusMessage.value)
    }

    @Test
    fun `disableTotp with authenticator code sends totp_code and reports status`() = runTest {
        whenever(api.disableTotp("token123", DisableTotpRequest(password = "pw", totpCode = "123456", recoveryCode = null)))
            .thenReturn(Response.success(DisableTotpResponse(totpEnabled = false)))

        viewModel.disableTotp(password = "pw", code = "123456", isRecoveryCode = false)

        verify(api).disableTotp("token123", DisableTotpRequest(password = "pw", totpCode = "123456", recoveryCode = null))
        assertEquals("Two-factor authentication has been disabled.", viewModel.twoFactorStatusMessage.value)
    }

    @Test
    fun `disableTotp with recovery code lowercases it and sends recovery_code`() = runTest {
        whenever(api.disableTotp("token123", DisableTotpRequest(password = "pw", totpCode = null, recoveryCode = "abcdef0123")))
            .thenReturn(Response.success(DisableTotpResponse(totpEnabled = false)))

        viewModel.disableTotp(password = "pw", code = "ABCDEF0123", isRecoveryCode = true)

        verify(api).disableTotp("token123", DisableTotpRequest(password = "pw", totpCode = null, recoveryCode = "abcdef0123"))
    }

    @Test
    fun `disableTotp failure surfaces error`() = runTest {
        whenever(api.disableTotp(org.mockito.kotlin.eq("token123"), any())).thenReturn(
            Response.error(400, "{\"error\":\"Invalid password\"}".toResponseBody())
        )

        viewModel.disableTotp(password = "wrong", code = "123456", isRecoveryCode = false)

        assertTrue(viewModel.showingErrorAlert.value)
    }

    // --- Contact info + change password Tests (issue #197/#194) ---

    @Test
    fun `loadCurrentUser populates username and email`() = runTest {
        whenever(api.getCurrentUser("token123")).thenReturn(
            Response.success(CurrentUserResponse(username = "testuser", email = "testuser@example.com"))
        )

        viewModel.loadCurrentUser()

        verify(api).getCurrentUser("token123")
        assertEquals("testuser", viewModel.currentUser.value?.username)
        assertEquals("testuser@example.com", viewModel.currentUser.value?.email)
    }

    @Test
    fun `loadCurrentUser failure is non-fatal and raises no error alert`() = runTest {
        whenever(api.getCurrentUser("token123")).thenThrow(RuntimeException("Network error"))

        viewModel.loadCurrentUser()

        assertNull(viewModel.currentUser.value)
        assertEquals(false, viewModel.showingErrorAlert.value)
    }

    @Test
    fun `changePassword success sets confirmation message and clears in-flight flag`() = runTest {
        whenever(api.changePassword("token123", ChangePasswordRequest("Oldpass1", "Newpass1"))).thenReturn(
            Response.success(GenericResponse("Password changed successfully", null))
        )

        viewModel.changePassword("Oldpass1", "Newpass1")

        verify(api).changePassword("token123", ChangePasswordRequest("Oldpass1", "Newpass1"))
        assertEquals("Your password has been changed.", viewModel.passwordChangeMessage.value)
        assertEquals(false, viewModel.isChangingPassword.value)
        assertEquals(false, viewModel.showingErrorAlert.value)
    }

    @Test
    fun `changePassword failure surfaces backend error and no confirmation`() = runTest {
        whenever(api.changePassword(eq("token123"), any())).thenReturn(
            Response.error(400, "{\"error\":\"Invalid password\"}".toResponseBody())
        )

        viewModel.changePassword("wrongpass", "Newpass1")

        // ApiErrors.messageFor sanitizes the backend's "Invalid password" into
        // the friendlier "Password is incorrect" (see ApiErrors.sanitizeErrorMessage).
        assertEquals("Password is incorrect", viewModel.errorMessage.value)
        assertTrue(viewModel.showingErrorAlert.value)
        assertNull(viewModel.passwordChangeMessage.value)
        // A failed change must not leave the button stuck disabled on retry.
        assertEquals(false, viewModel.isChangingPassword.value)
    }

    @Test
    fun `changePassword ignores a duplicate submission while one is in flight`() = runTest {
        // Disabling the button only takes effect on the next recomposition, so a
        // fast double-tap can reach the view model twice. Park the first call
        // inside its request, then confirm the second is dropped.
        val gate = CompletableDeferred<Unit>()
        api.stub {
            onBlocking { changePassword(any(), any()) } doSuspendableAnswer {
                gate.await()
                Response.success(GenericResponse("Password changed successfully", null))
            }
        }

        viewModel.changePassword("Oldpass1", "Newpass1") // suspends at the gate, in flight
        viewModel.changePassword("Oldpass1", "Newpass1") // must be ignored by the guard

        gate.complete(Unit)
        advanceUntilIdle()

        verify(api, times(1)).changePassword(any(), any())
    }
}
