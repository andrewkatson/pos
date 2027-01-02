package com.example.positiveonlysocial.models.viewmodels

import android.content.Context
import com.example.positiveonlysocial.MainDispatcherRule
import com.example.positiveonlysocial.api.ApiErrors
import com.example.positiveonlysocial.api.StatefulStubbedAPI
import com.example.positiveonlysocial.data.auth.GoogleSignInFailure
import com.example.positiveonlysocial.data.auth.PasskeyFailure
import com.example.positiveonlysocial.data.auth.StubbedGoogleSignIn
import com.example.positiveonlysocial.data.auth.StubbedPasskeyProvider
import com.example.positiveonlysocial.data.model.AuthResponse
import com.example.positiveonlysocial.data.model.ChangePasswordRequest
import com.example.positiveonlysocial.data.model.ConfirmTotpRequest
import com.example.positiveonlysocial.data.model.FinishAddingPasskeyRequest
import com.example.positiveonlysocial.data.model.GoogleLoginRequest
import com.example.positiveonlysocial.data.model.Passkey
import com.example.positiveonlysocial.data.model.PasskeyLoginRequest
import com.example.positiveonlysocial.data.model.PasswordResetSubmitRequest
import com.example.positiveonlysocial.data.model.RegisterRequest
import com.example.positiveonlysocial.data.model.ResetRequest
import com.example.positiveonlysocial.data.model.StartAddingPasskeyRequest
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.model.VerificationRequest
import com.example.positiveonlysocial.ui.main.passkeyDetails
import com.example.positiveonlysocial.ui.preview.MockKeychainHelper
import com.google.gson.JsonObject
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.mockito.kotlin.mock
import retrofit2.Response

/** Passkeys (issue #694): the Settings screen's logic, run against the stubbed API. */
class PasskeysViewModelTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    private val api = StatefulStubbedAPI()
    private val keychain = MockKeychainHelper()
    private val device = StubbedPasskeyProvider()
    private val context = mock<Context>()
    private var now = 0L
    private var sheetsShown = 0
    private var nextFailure: PasskeyFailure? = null

    private fun saveSession(token: String?, username: String?) = keychain.save(
        UserSession(token!!, username!!, "1", false, null, null),
        "positive-only-social.Positive-Only-Social", "userSessionToken"
    )

    private suspend fun signUp(): String {
        val body = api.register(
            RegisterRequest(
                username = USERNAME, email = EMAIL, password = PASSWORD,
                rememberMe = "false", ip = "127.0.0.1", dateOfBirth = "1970-01-01"
            )
        ).body()!!
        saveSession(body.sessionToken, body.username)
        return body.sessionToken!!
    }

    private fun loadedViewModel() = PasskeysViewModel(api, keychain, now = { now }).also {
        it.load()
        it.startAdding()
    }

    private fun PasskeysViewModel.add(
        name: String = "",
        password: String? = PASSWORD,
        google: (suspend (String) -> String)? = null,
        code: String = "",
        isRecoveryCode: Boolean = false,
    ) = add(name, password, google, code, isRecoveryCode) { options ->
        sheetsShown++
        nextFailure?.let { nextFailure = null; throw it }
        device.create(context, options)
    }

    /** A passkey the password has approved, ready to be added. */
    private suspend fun newCredential(token: String): JsonObject =
        device.create(context, api.startAddingPasskey(token, StartAddingPasskeyRequest(PASSWORD)).body()!!.publicKey)

    private suspend fun resetPassword() {
        api.requestReset(ResetRequest(USERNAME))
        val reset = api.verifyReset(VerificationRequest(USERNAME, "stub_verification_token_$USERNAME")).body()!!
        assertTrue(api.resetPassword(PasswordResetSubmitRequest(USERNAME, EMAIL, "Another1-", reset.resetToken!!)).isSuccessful)
    }

    private suspend fun signIn(rememberMe: Boolean = false): Response<AuthResponse> {
        val credential = device.signIn(context, api.getPasskeyLoginOptions().body()!!.publicKey)
        return api.loginWithPasskey(PasskeyLoginRequest(credential, rememberMe.toString()))
    }

    @Test
    fun `signing in is a device of its own, which can be signed out`() = runTest {
        val token = signUp()
        loadedViewModel().add()
        val login = signIn(rememberMe = true).body()!!
        assertEquals(2, api.getSignedInDevices(token).body()!!.devices.size)

        assertTrue(api.signOutOtherDevices(token).isSuccessful)

        assertEquals(401, api.getSignedInDevices(login.sessionToken!!).code())
    }

    @Test
    fun `an added passkey signs in until it is removed`() = runTest {
        signUp()
        val viewModel = loadedViewModel()
        assertTrue(viewModel.list.value!!.hasPassword)

        viewModel.add(name = " My phone ")
        assertEquals(listOf("My phone"), viewModel.list.value!!.passkeys.map { it.name })
        assertTrue(viewModel.statusMessage.value!!.contains("My phone"))
        assertFalse(viewModel.isAdding.value)

        val session = signIn(rememberMe = true).body()!!
        assertEquals(USERNAME, session.username)
        assertNotNull(session.loginCookieToken)
        saveSession(session.sessionToken, session.username)
        viewModel.load()
        assertNotNull(viewModel.list.value!!.passkeys.single().lastUsedTime)

        viewModel.remove(viewModel.list.value!!.passkeys.single())
        assertTrue(viewModel.list.value!!.passkeys.isEmpty())
        assertEquals(400, signIn().code())
    }

    @Test
    fun `a failed load is over and can be tried again`() = runTest {
        // Nobody is signed in yet.
        val viewModel = PasskeysViewModel(api, keychain)
        viewModel.load()
        assertTrue(viewModel.loadFailed.value)
        assertNotNull(viewModel.errorMessage.value)
        assertNull(viewModel.list.value)

        signUp()
        viewModel.load()
        assertFalse(viewModel.loadFailed.value)
        assertNotNull(viewModel.list.value)
    }

    @Test
    fun `a wrong password is explained and never reaches the device`() = runTest {
        signUp()
        val viewModel = loadedViewModel()
        viewModel.add(password = "nope")
        assertEquals(ApiErrors.codeMessages[ApiErrors.REAUTHENTICATION_REQUIRED], viewModel.addErrorMessage.value)
        assertEquals(0, sheetsShown)
        assertTrue(viewModel.isAdding.value)
        assertFalse(viewModel.isBusy.value)
    }

    @Test
    fun `closing the sheet keeps the go-ahead`() = runTest {
        val token = signUp()
        api.setupTotp(token)
        val recoveryCode = api.confirmTotp(token, ConfirmTotpRequest(PASSWORD, "123456")).body()!!.recoveryCodes.first()
        val viewModel = loadedViewModel()
        assertTrue(viewModel.list.value!!.totpEnabled)

        nextFailure = PasskeyFailure.Cancelled
        viewModel.add(code = recoveryCode.uppercase(), isRecoveryCode = true)
        assertEquals(PasskeyFailure.Cancelled.message, viewModel.addErrorMessage.value)
        assertNotNull(viewModel.approval.value)

        // The recovery code is spent by now, so this only works on the go-ahead.
        viewModel.add(password = null)
        assertEquals(listOf("Passkey"), viewModel.list.value!!.passkeys.map { it.name })
        assertNull(viewModel.approval.value)
    }

    @Test
    fun `an old go-ahead is dropped`() = runTest {
        signUp()
        val viewModel = loadedViewModel()
        nextFailure = PasskeyFailure.Cancelled
        viewModel.add()
        now += PasskeysViewModel.APPROVAL_LIFETIME_MS
        viewModel.add()
        assertNull(viewModel.approval.value)
        assertTrue(viewModel.addErrorMessage.value!!.contains("confirm it's you"))
        assertEquals(1, sheetsShown)
    }

    @Test
    fun `two-factor needs a working code`() = runTest {
        val token = signUp()
        api.setupTotp(token)
        api.confirmTotp(token, ConfirmTotpRequest(PASSWORD, "123456"))
        val viewModel = loadedViewModel()
        viewModel.add(code = "000000")
        assertEquals(ApiErrors.codeMessages[ApiErrors.INVALID_TWO_FACTOR_CODE], viewModel.addErrorMessage.value)
        viewModel.add(code = "123456")
        assertEquals(1, viewModel.list.value!!.passkeys.size)
    }

    @Test
    fun `a Google-only account confirms with Google`() = runTest {
        val google = StubbedGoogleSignIn()
        val body = api.loginWithGoogle(
            GoogleLoginRequest(google.signIn(context), "false", "127.0.0.1", acceptedPolicies = true)
        ).body()!!
        saveSession(body.sessionToken, body.username)
        val viewModel = loadedViewModel()
        assertFalse(viewModel.list.value!!.hasPassword)

        viewModel.add(password = null, google = { throw GoogleSignInFailure.Cancelled })
        assertNull(viewModel.addErrorMessage.value)
        assertTrue(viewModel.isAdding.value)

        viewModel.add(password = null, google = { nonce -> google.signIn(context, nonce) })
        assertEquals(1, viewModel.list.value!!.passkeys.size)
    }

    @Test
    fun `an earlier Google token does not confirm anything`() = runTest {
        val google = StubbedGoogleSignIn()
        val signInToken = google.signIn(context)
        val token = api.loginWithGoogle(
            GoogleLoginRequest(signInToken, "false", "127.0.0.1", acceptedPolicies = true)
        ).body()!!.sessionToken!!
        assertEquals(400, api.startAddingPasskey(token, StartAddingPasskeyRequest(idToken = signInToken)).code())

        val fresh = google.signIn(context, api.getPasskeyGoogleNonce(token).body()!!.nonce)
        assertTrue(api.startAddingPasskey(token, StartAddingPasskeyRequest(idToken = fresh)).isSuccessful)
        assertEquals(400, api.startAddingPasskey(token, StartAddingPasskeyRequest(idToken = fresh)).code())
    }

    @Test
    fun `turning on two-factor cancels a passkey being added`() = runTest {
        val token = signUp()
        val pending = newCredential(token)
        api.setupTotp(token)
        assertTrue(api.confirmTotp(token, ConfirmTotpRequest(PASSWORD, "123456")).isSuccessful)
        assertEquals(400, api.finishAddingPasskey(token, FinishAddingPasskeyRequest(pending, "")).code())
    }

    @Test
    fun `resetting the password removes passkeys`() = runTest {
        signUp()
        loadedViewModel().add()
        resetPassword()
        assertEquals(400, signIn().code())
    }

    @Test
    fun `resetting the password cancels a passkey being added`() = runTest {
        val token = signUp()
        val pending = newCredential(token)
        resetPassword()
        assertEquals(400, api.finishAddingPasskey(token, FinishAddingPasskeyRequest(pending, "")).code())
    }

    @Test
    fun `changing the password cancels a passkey being added but keeps finished ones`() = runTest {
        val token = signUp()
        loadedViewModel().add()
        val pending = newCredential(token)
        assertTrue(api.changePassword(token, ChangePasswordRequest(PASSWORD, "Another1-")).isSuccessful)
        assertEquals(400, api.finishAddingPasskey(token, FinishAddingPasskeyRequest(pending, "")).code())
        assertEquals(1, api.getPasskeys(token).body()!!.passkeys.size)
    }

    @Test
    fun `the same passkey cannot be added twice`() = runTest {
        val token = signUp()
        val first = newCredential(token)
        assertTrue(api.finishAddingPasskey(token, FinishAddingPasskeyRequest(first, "First")).isSuccessful)
        val again = newCredential(token).apply { add("id", first["id"]) }
        assertEquals(400, api.finishAddingPasskey(token, FinishAddingPasskeyRequest(again, "Again")).code())
        assertEquals(listOf("First"), api.getPasskeys(token).body()!!.passkeys.map { it.name })
    }

    @Test
    fun `a used answer cannot be replayed`() = runTest {
        signUp()
        loadedViewModel().add()
        val credential: JsonObject = device.signIn(context, api.getPasskeyLoginOptions().body()!!.publicKey)
        assertTrue(api.loginWithPasskey(PasskeyLoginRequest(credential, "false")).isSuccessful)
        assertEquals(400, api.loginWithPasskey(PasskeyLoginRequest(credential, "false")).code())
    }

    @Test
    fun `code formats`() {
        assertTrue(PasskeysViewModel.isCodeValid(" 123456 ", isRecoveryCode = false))
        assertFalse(PasskeysViewModel.isCodeValid("12345", isRecoveryCode = false))
        assertTrue(PasskeysViewModel.isCodeValid("ABCdef0123", isRecoveryCode = true))
        assertFalse(PasskeysViewModel.isCodeValid("xyzdef0123", isRecoveryCode = true))
    }

    @Test
    fun `details leave out a time that can't be read`() {
        val backendTime = "2027-01-02T12:00:00.123456+00:00"
        assertFalse(passkeyDetails(Passkey("1", "a", backendTime)).contains("Last used"))
        assertTrue(passkeyDetails(Passkey("1", "a", backendTime, backendTime)).contains(" · Last used "))
        assertEquals("", passkeyDetails(Passkey("1", "a", "soon")))
    }

    private companion object {
        const val USERNAME = "passkeyuser"
        const val EMAIL = "passkeyuser@example.com"
        const val PASSWORD = "Password1-"
    }
}
