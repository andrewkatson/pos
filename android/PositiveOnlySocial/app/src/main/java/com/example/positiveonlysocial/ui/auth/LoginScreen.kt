package com.example.positiveonlysocial.ui.auth

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.tooling.preview.Preview
import androidx.navigation.NavController
import androidx.navigation.compose.rememberNavController
import com.example.positiveonlysocial.di.DependencyProvider
import com.example.positiveonlysocial.ui.preview.PreviewHelpers
import com.example.positiveonlysocial.api.ApiErrors
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.auth.AuthenticationManager
import com.example.positiveonlysocial.data.auth.GoogleSignInFailure
import com.example.positiveonlysocial.data.auth.GoogleSignInProvider
import com.example.positiveonlysocial.data.auth.GoogleSignInProviding
import com.example.positiveonlysocial.data.auth.PasskeyFailure
import com.example.positiveonlysocial.data.auth.PasskeyProvider
import com.example.positiveonlysocial.data.auth.PasskeyProviding
import com.example.positiveonlysocial.data.auth.SessionPersistenceException
import com.example.positiveonlysocial.data.constants.Constants
import com.example.positiveonlysocial.data.model.GoogleLoginRequest
import com.example.positiveonlysocial.data.model.LoginRequest
import com.example.positiveonlysocial.data.model.LoginTwoFactorRequest
import com.example.positiveonlysocial.data.model.PasskeyLoginRequest
import com.example.positiveonlysocial.data.model.RememberMeTokens
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.ui.components.PolicyAgreementDialog
import com.example.positiveonlysocial.ui.dismissKeyboardOnTap
import com.example.positiveonlysocial.ui.main.TutorialStore
import com.example.positiveonlysocial.ui.navigation.Screen
import com.example.positiveonlysocial.ui.theme.PositiveOnlySocialTheme
import kotlinx.coroutines.launch

@Composable
fun LoginScreen(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol,
    authManager: AuthenticationManager,
    // Google sign-in (issue #10). Injected so previews and instrumentation
    // runs never try to drive a real Credential Manager account picker.
    googleSignIn: GoogleSignInProviding = remember { GoogleSignInProvider() },
    // Passkeys (issue #694), injected for the same reason.
    passkeys: PasskeyProviding = remember { PasskeyProvider() },
) {
    PositiveOnlySocialTheme {
        var usernameOrEmail by remember { mutableStateOf("") }
        var password by remember { mutableStateOf("") }
        var rememberMe by remember { mutableStateOf(false) }
        var isLoading by remember { mutableStateOf(false) }
        var errorMessage by remember { mutableStateOf<String?>(null) }
        var showingErrorAlert by remember { mutableStateOf(false) }

        // Two-factor step (issue #348). Set when login answered with a
        // challenge instead of a session; the login form is replaced by the
        // code-entry step until the challenge is exchanged (or the user goes
        // back).
        var twoFactorChallengeToken by remember { mutableStateOf<String?>(null) }
        var twoFactorCode by remember { mutableStateOf("") }
        var useRecoveryCode by remember { mutableStateOf(false) }

        // A Google ID token for which no account exists yet. The backend won't
        // create one until the user agrees to the privacy policy and terms, so
        // the token waits here while the consent dialog is up, then is retried
        // with consent. Google's ID tokens stay valid for an hour.
        var pendingGoogleIdToken by remember { mutableStateOf<String?>(null) }

        val scope = rememberCoroutineScope()
        val focusManager = LocalFocusManager.current
        // Credential Manager needs an Activity context to show the account picker.
        val context = LocalContext.current

        // Keychain identifiers, matching WelcomeScreen's auto-login reader and
        // AuthenticationManager's session store.
        val keychainService = "positive-only-social.Positive-Only-Social"
        val rememberMeAccount = "userRememberMeTokens"

        // Authenticator codes are 6 digits; recovery codes are 10 hex
        // characters (backend/user_system/constants.py Patterns).
        val trimmedCode = twoFactorCode.trim()
        val isTwoFactorCodeValid = if (useRecoveryCode) {
            trimmedCode.length == 10 && trimmedCode.lowercase().all { it in "0123456789abcdef" }
        } else {
            trimmedCode.length == 6 && trimmedCode.all { it.isDigit() }
        }

        /**
         * Shared tail of both login steps: persist the session and enter the app.
         * [acceptedPolicies] is true when this sign-in follows the Google consent
         * dialog, where the user has just agreed to the privacy policy.
         */
        suspend fun completeLogin(
            sessionToken: String?,
            username: String?,
            userId: String?,
            seriesIdentifier: String?,
            loginCookieToken: String?,
            acceptedPolicies: Boolean = false,
            createdAccount: Boolean = false
        ) {
            if (sessionToken == null || userId == null) {
                errorMessage = "Login failed: the server response was missing a session token or user ID."
                showingErrorAlert = true
                return
            }
            val session = UserSession(
                sessionToken = sessionToken,
                username = username ?: usernameOrEmail,
                userId = userId,
                isIdentityVerified = false
            )
            // A session that can't be written to secure storage is useless: every
            // screen loads it back from the keychain, so entering the app anyway
            // meant a signed-in shell where everything rendered blank (issue
            // #503). Stay on the login screen and say so instead.
            try {
                authManager.login(session)
            } catch (e: SessionPersistenceException) {
                errorMessage = e.message ?: Constants.SESSION_STORAGE_FAILED_MESSAGE
                showingErrorAlert = true
                return
            }
            // A sign-in asks the re-accept question afresh (#620); someone who
            // answered it in the Google consent dialog a moment ago isn't asked
            // twice.
            if (acceptedPolicies) authManager.acceptPrivacyPolicy()
            // A first Google sign-in creates the account, so it is a registration
            // too: offer the opening tutorial (issue #589).
            if (createdAccount) TutorialStore(context).markPending(userId)

            // Persist (or clear) the remember-me tokens so WelcomeScreen can
            // silently re-authenticate on the next launch. Mirrors iOS
            // LoginView. Best-effort: a storage failure must not block this
            // session's login.
            try {
                if (rememberMe && seriesIdentifier != null && loginCookieToken != null) {
                    keychainHelper.save(
                        RememberMeTokens(seriesIdentifier, loginCookieToken),
                        keychainService,
                        rememberMeAccount
                    )
                } else {
                    keychainHelper.delete(keychainService, rememberMeAccount)
                }
            } catch (e: Exception) {
                android.util.Log.w(
                    "LoginScreen",
                    "Failed to persist/clear remember-me tokens; continuing without auto-login.",
                    e,
                )
            }

            navController.navigate(Screen.Home.route) {
                popUpTo(Screen.Login.route) { inclusive = true }
            }
        }

        /**
         * Trades a Google ID token for a session (issue #10). The first attempt
         * never claims consent: an existing member needs none, and if the token
         * belongs to nobody yet the backend refuses with
         * `policy_acceptance_required` — the cue to show the privacy policy and
         * terms and ask before an account is created. Network failures are left
         * to the caller.
         */
        suspend fun exchangeGoogleToken(idToken: String, acceptedPolicies: Boolean) {
            val response = api.loginWithGoogle(
                GoogleLoginRequest(
                    idToken = idToken,
                    rememberMe = rememberMe.toString(),
                    ip = "127.0.0.1",
                    acceptedPolicies = if (acceptedPolicies) true else null,
                    policyVersion = if (acceptedPolicies) Constants.POLICY_VERSION else null,
                    deviceId = DependencyProvider.installId(),
                )
            )
            if (response.isSuccessful) {
                val body = response.body()
                val challenge = body?.challengeToken
                if (body?.twoFactorRequired == true && !challenge.isNullOrBlank()) {
                    // Holding the Google account is a first factor, not a
                    // bypass of the second.
                    twoFactorChallengeToken = challenge
                    twoFactorCode = ""
                    useRecoveryCode = false
                } else {
                    completeLogin(
                        sessionToken = body?.sessionToken,
                        username = body?.username,
                        userId = body?.userId,
                        seriesIdentifier = body?.seriesIdentifier,
                        loginCookieToken = body?.loginCookieToken,
                        acceptedPolicies = acceptedPolicies,
                        createdAccount = body?.createdAccount == true
                    )
                }
                return
            }
            val code = ApiErrors.messageFor(response, fallback = Constants.GOOGLE_SIGN_IN_FAILED_MESSAGE)
            when (val refusal = googleSignInRefusal(code)) {
                // Not a failure: this sign-in would create an account. Ask first.
                GoogleSignInRefusal.NeedsConsent -> pendingGoogleIdToken = idToken
                is GoogleSignInRefusal.Show -> {
                    errorMessage = refusal.message
                    showingErrorAlert = true
                }
            }
        }

        /** Signs in with a passkey (issue #694). Network failures are left to the caller. */
        suspend fun signInWithPasskey() {
            val fallback = "Passkey sign-in failed. Please try again."
            val options = api.getPasskeyLoginOptions()
            val publicKey = options.body()?.publicKey
            if (!options.isSuccessful || publicKey == null) {
                errorMessage = ApiErrors.messageFor(options, fallback)
                showingErrorAlert = true
                return
            }
            val credential = passkeys.signIn(context, publicKey)
            val response = api.loginWithPasskey(
                PasskeyLoginRequest(credential, rememberMe.toString(), deviceId = DependencyProvider.installId())
            )
            val body = response.body()
            if (response.isSuccessful) {
                completeLogin(
                    sessionToken = body?.sessionToken,
                    username = body?.username,
                    userId = body?.userId,
                    seriesIdentifier = body?.seriesIdentifier,
                    loginCookieToken = body?.loginCookieToken
                )
                return
            }
            errorMessage = when (val message = ApiErrors.messageFor(response, fallback)) {
                Constants.ACCOUNT_BANNED -> Constants.ACCOUNT_SUSPENDED_MESSAGE
                Constants.EMAIL_NOT_VERIFIED -> Constants.EMAIL_NOT_VERIFIED_MESSAGE
                else -> message
            }
            showingErrorAlert = true
        }

        // Reading the texts opens on top of this dialog, so the held token
        // survives it.
        pendingGoogleIdToken?.let { heldToken ->
            PolicyAgreementDialog(
                title = Constants.GOOGLE_SIGN_UP_CONSENT_TITLE,
                message = Constants.GOOGLE_SIGN_UP_CONSENT_INTRO,
                agreeLabel = "Agree and create account",
                declineLabel = "Cancel",
                // Dismissing is a decline, and declining discards the token.
                onDecline = { pendingGoogleIdToken = null },
                onAgree = {
                    pendingGoogleIdToken = null
                    scope.launch {
                        isLoading = true
                        try {
                            exchangeGoogleToken(heldToken, acceptedPolicies = true)
                        } catch (e: Exception) {
                            errorMessage = "Google sign-in failed. Please check your network connection."
                            showingErrorAlert = true
                        } finally {
                            isLoading = false
                        }
                    }
                }
            )
        }

        if (showingErrorAlert) {
            AlertDialog(
                onDismissRequest = { showingErrorAlert = false },
                title = { Text("Login Failed") },
                text = { Text(errorMessage ?: "An unknown error occurred.") },
                confirmButton = {
                    Button(onClick = { showingErrorAlert = false }) {
                        Text("OK")
                    }
                }
            )
        }

        Column(
            modifier = Modifier
                .fillMaxSize()
                .dismissKeyboardOnTap()
                // So every way to sign in stays reachable on a small phone.
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(20.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Icon(
                imageVector = Icons.Default.Lock,
                contentDescription = "Logo",
                modifier = Modifier.size(80.dp),
                tint = Color.Blue
            )

            if (twoFactorChallengeToken != null) {
                // MARK: - Two-factor code entry step
                Text(
                    if (useRecoveryCode) "Enter one of your recovery codes. Each code works only once."
                    else "Enter the 6-digit code from your authenticator app."
                )

                TextField(
                    value = twoFactorCode,
                    onValueChange = { twoFactorCode = it },
                    label = { Text(if (useRecoveryCode) "Recovery Code" else "Authenticator Code") },
                    modifier = Modifier
                        .fillMaxWidth()
                        .testTag("TwoFactorCodeField"),
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(
                        keyboardType = if (useRecoveryCode) KeyboardType.Ascii else KeyboardType.NumberPassword,
                        imeAction = ImeAction.Done
                    ),
                    keyboardActions = KeyboardActions(onDone = { focusManager.clearFocus() })
                )

                if (isLoading) {
                    CircularProgressIndicator()
                } else {
                    Button(
                        onClick = {
                            // Snapshot the token before suspending: it can be
                            // cleared (Back to login, or an expired-challenge
                            // reset) while this request is in flight, and !!
                            // inside the coroutine would then crash.
                            val challengeToken = twoFactorChallengeToken ?: return@Button
                            scope.launch {
                                isLoading = true
                                try {
                                    val code = twoFactorCode.trim()
                                    val response = api.loginUser2FA(
                                        LoginTwoFactorRequest(
                                            challengeToken = challengeToken,
                                            totpCode = if (useRecoveryCode) null else code,
                                            // Recovery codes are sent lowercased to
                                            // match the backend pattern.
                                            recoveryCode = if (useRecoveryCode) code.lowercase() else null,
                                            deviceId = DependencyProvider.installId()
                                        )
                                    )
                                    if (response.isSuccessful) {
                                        val body = response.body()
                                        completeLogin(
                                            sessionToken = body?.sessionToken,
                                            username = body?.username,
                                            userId = body?.userId,
                                            seriesIdentifier = body?.seriesIdentifier,
                                            loginCookieToken = body?.loginCookieToken
                                        )
                                    } else {
                                        val errorMsg = ApiErrors.messageFor(response, fallback = "Verification failed. Please try again.")
                                        if (errorMsg == Constants.INVALID_TWO_FACTOR_CHALLENGE) {
                                            // The challenge timed out (or was
                                            // invalidated): start over from the
                                            // default authenticator-code entry.
                                            twoFactorChallengeToken = null
                                            twoFactorCode = ""
                                            useRecoveryCode = false
                                            errorMessage = "Your login expired. Please sign in again."
                                        } else {
                                            errorMessage = errorMsg
                                        }
                                        showingErrorAlert = true
                                    }
                                } catch (e: Exception) {
                                    errorMessage = "Verification failed. Please check your network connection."
                                    showingErrorAlert = true
                                } finally {
                                    isLoading = false
                                }
                            }
                        },
                        modifier = Modifier
                            .fillMaxWidth()
                            .testTag("VerifyTwoFactorButton"),
                        enabled = isTwoFactorCodeValid
                    ) {
                        Text("Verify", fontWeight = FontWeight.Bold)
                    }
                }

                // Both are disabled mid-request so the code kind can't change
                // under an in-flight verification, and so a completing request
                // can't log the user in after they've navigated back.
                TextButton(
                    onClick = {
                        useRecoveryCode = !useRecoveryCode
                        twoFactorCode = ""
                    },
                    enabled = !isLoading
                ) {
                    Text(if (useRecoveryCode) "Use an authenticator code instead" else "Use a recovery code instead")
                }

                TextButton(
                    onClick = {
                        twoFactorChallengeToken = null
                        twoFactorCode = ""
                        useRecoveryCode = false
                    },
                    enabled = !isLoading
                ) {
                    Text("Back to login")
                }
            } else {
                TextField(
                    value = usernameOrEmail,
                    onValueChange = { usernameOrEmail = it },
                    label = { Text("Username or Email") },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email, imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { focusManager.clearFocus() })
                )

                TextField(
                    value = password,
                    onValueChange = { password = it },
                    label = { Text("Password") },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { focusManager.clearFocus() })
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text("Remember Me")
                    Spacer(modifier = Modifier.weight(1f))
                    Switch(
                        checked = rememberMe,
                        onCheckedChange = { rememberMe = it },
                        // Tag the actual toggle so tests flip it directly. Clicking the
                        // "Remember Me" label does nothing — it's a sibling, not the switch.
                        modifier = Modifier.testTag("RememberMeToggle")
                    )
                }

                if (isLoading) {
                    CircularProgressIndicator()
                } else {
                    Button(
                        onClick = {
                            scope.launch {
                                isLoading = true
                                try {
                                    val loginRequest = LoginRequest(
                                        usernameOrEmail = usernameOrEmail,
                                        password = password,
                                        rememberMe = rememberMe.toString(),
                                        ip = "127.0.0.1",
                                        deviceId = DependencyProvider.installId()
                                    )

                                    val response = api.loginUser(
                                        request = loginRequest
                                    )

                                    if (response.isSuccessful) {
                                        val body = response.body()
                                        val challengeToken = body?.challengeToken
                                        if (body?.twoFactorRequired == true && !challengeToken.isNullOrBlank()) {
                                            // Password accepted, but the account
                                            // needs its second factor. Start in
                                            // the default authenticator-code mode.
                                            twoFactorChallengeToken = challengeToken
                                            twoFactorCode = ""
                                            useRecoveryCode = false
                                        } else if (body?.twoFactorRequired == true) {
                                            // 2FA was demanded but no usable
                                            // challenge came back. Say so plainly
                                            // instead of falling through to the
                                            // session path, which would report a
                                            // misleading "missing session token".
                                            errorMessage =
                                                "Two-factor authentication is required, but the server did not return a challenge. Please try again."
                                            showingErrorAlert = true
                                        } else {
                                            completeLogin(
                                                sessionToken = body?.sessionToken,
                                                username = body?.username,
                                                userId = body?.userId,
                                                seriesIdentifier = body?.seriesIdentifier,
                                                loginCookieToken = body?.loginCookieToken
                                            )
                                        }
                                    } else {
                                        val errorMsg = ApiErrors.messageFor(response, fallback = "Login failed. Please check your credentials.")
                                        errorMessage = when (errorMsg) {
                                            Constants.ACCOUNT_BANNED -> Constants.ACCOUNT_SUSPENDED_MESSAGE
                                            Constants.EMAIL_NOT_VERIFIED -> Constants.EMAIL_NOT_VERIFIED_MESSAGE
                                            else -> errorMsg
                                        }
                                        showingErrorAlert = true
                                    }
                                } catch (e: Exception) {
                                    errorMessage = "Login failed. Please check your network connection."
                                    showingErrorAlert = true
                                } finally {
                                    isLoading = false
                                }
                            }
                        },
                        modifier = Modifier.fillMaxWidth(),
                        enabled = usernameOrEmail.isNotEmpty() && password.isNotEmpty()
                    ) {
                        Text("Login", fontWeight = FontWeight.Bold)
                    }
                }

                TextButton(
                    onClick = { navController.navigate(Screen.RequestReset.route) },
                    modifier = Modifier.align(Alignment.End)
                ) {
                    Text("Forgot Password?")
                }

                if (passkeys.isSupported || googleSignIn.isConfigured) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        HorizontalDivider(modifier = Modifier.weight(1f))
                        Text(
                            "or",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(horizontal = 8.dp)
                        )
                        HorizontalDivider(modifier = Modifier.weight(1f))
                    }
                }

                // Hidden where Android has no passkeys.
                if (passkeys.isSupported) {
                    OutlinedButton(
                        onClick = {
                            scope.launch {
                                isLoading = true
                                try {
                                    signInWithPasskey()
                                } catch (e: PasskeyFailure.Cancelled) {
                                    // Closing the sheet is a choice, not a failure.
                                } catch (e: PasskeyFailure) {
                                    errorMessage = e.message
                                    showingErrorAlert = true
                                } catch (e: Exception) {
                                    errorMessage = ApiErrors.messageFor(e, "Passkey sign-in failed. Please try again.")
                                    showingErrorAlert = true
                                } finally {
                                    isLoading = false
                                }
                            }
                        },
                        modifier = Modifier
                            .fillMaxWidth()
                            .testTag("PasskeySignInButton"),
                        enabled = !isLoading
                    ) {
                        Text("Sign in with a passkey", fontWeight = FontWeight.Bold)
                    }
                }

                // Hidden outright when this build has no web OAuth client ID,
                // rather than shown as a button that could only ever fail.
                if (googleSignIn.isConfigured) {
                    Button(
                        onClick = {
                            scope.launch {
                                isLoading = true
                                try {
                                    val idToken = googleSignIn.signIn(context)
                                    exchangeGoogleToken(idToken, acceptedPolicies = false)
                                } catch (e: GoogleSignInFailure.Cancelled) {
                                    // Dismissing the account picker is a choice,
                                    // not a failure to report.
                                } catch (e: GoogleSignInFailure) {
                                    errorMessage = e.message
                                    showingErrorAlert = true
                                } catch (e: Exception) {
                                    errorMessage = "Google sign-in failed. Please check your network connection."
                                    showingErrorAlert = true
                                } finally {
                                    isLoading = false
                                }
                            }
                        },
                        modifier = Modifier
                            .fillMaxWidth()
                            .testTag("GoogleSignInButton"),
                        enabled = !isLoading
                    ) {
                        Text("Sign in with Google", fontWeight = FontWeight.Bold)
                    }
                }
            }

        }
    }
}

/** What the login screen does with an error code from login/google/. */
internal sealed interface GoogleSignInRefusal {
    /** The sign-in would create an account: show the policies and ask. */
    data object NeedsConsent : GoogleSignInRefusal

    /** A real refusal, with the copy to show for it. */
    data class Show(val message: String) : GoogleSignInRefusal
}

/**
 * The backend answers with stable codes rather than prose (see constants.py),
 * so the copy lives here. An unmapped message is a transport failure that
 * already reads well on its own.
 */
internal fun googleSignInRefusal(code: String): GoogleSignInRefusal = when (code) {
    Constants.POLICY_ACCEPTANCE_REQUIRED -> GoogleSignInRefusal.NeedsConsent
    Constants.ACCOUNT_BANNED -> GoogleSignInRefusal.Show(Constants.ACCOUNT_SUSPENDED_MESSAGE)
    Constants.EMAIL_NOT_VERIFIED -> GoogleSignInRefusal.Show(Constants.EMAIL_NOT_VERIFIED_MESSAGE)
    Constants.GOOGLE_SIGN_IN_UNAVAILABLE -> GoogleSignInRefusal.Show(Constants.GOOGLE_SIGN_IN_UNAVAILABLE_MESSAGE)
    Constants.GOOGLE_EMAIL_UNVERIFIED -> GoogleSignInRefusal.Show(Constants.GOOGLE_EMAIL_UNVERIFIED_MESSAGE)
    Constants.GOOGLE_EMAIL_AMBIGUOUS -> GoogleSignInRefusal.Show(Constants.GOOGLE_EMAIL_AMBIGUOUS_MESSAGE)
    Constants.INVALID_GOOGLE_TOKEN -> GoogleSignInRefusal.Show(Constants.GOOGLE_SIGN_IN_FAILED_MESSAGE)
    else -> GoogleSignInRefusal.Show(code)
}

@Preview(showBackground = true)
@Composable
fun LoginScreenPreview() {
    LoginScreen(
        navController = rememberNavController(),
        api = PreviewHelpers.mockApi,
        keychainHelper = PreviewHelpers.mockKeychainHelper,
        authManager = PreviewHelpers.mockAuthManager
    )
}
