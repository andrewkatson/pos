package com.example.positiveonlysocial

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.example.positiveonlysocial.di.DependencyProvider
import com.example.positiveonlysocial.fcm.PushNavigator
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.util.UUID

/**
 * Android counterpart to the iOS `testAutomaticLoginAfterRememberMe` UI test
 * (Positive Only SocialUITests). After logging in with "Remember Me" on, killing
 * and relaunching the app should land the user straight on Home without
 * re-entering credentials — the WelcomeScreen reads the persisted Remember Me
 * tokens and silently refreshes the session.
 *
 * Uses [createEmptyComposeRule] (instead of `createAndroidComposeRule`) so the
 * test owns the [ActivityScenario] lifecycle and can launch a genuinely fresh
 * Activity for the "relaunch". Recreating the existing Activity would restore the
 * saved Navigation back stack straight to Home and never exercise the auto-login.
 */
@RunWith(AndroidJUnit4::class)
class RememberMeLoginTest {

    @get:Rule
    val composeTestRule = createEmptyComposeRule()

    private val testUsername = "remember_user_${UUID.randomUUID().toString().take(5)}"
    private val strongPassword = "StrongPassword123-"

    // Matches the identifiers used by WelcomeScreen / AuthenticationManager.
    private val keychainService = "positive-only-social.Positive-Only-Social"
    private val rememberMeAccount = "userRememberMeTokens"
    private val sessionAccount = "userSessionToken"

    private var scenario: ActivityScenario<MainActivity>? = null

    @Before
    fun clearPersistedAuth() {
        clearKeychain()
        // The AuthenticationManager singleton outlives Activities too; start
        // each test signed out so a launch isn't treated as reopening the app
        // with a live session (issue #620).
        kotlinx.coroutines.runBlocking { DependencyProvider.authManager.logout() }
    }

    @After
    fun tearDown() {
        scenario?.close()
        // Don't leak a logged-in session into other tests running in this process.
        clearKeychain()
    }

    private fun clearKeychain() {
        val keychain = DependencyProvider.keychainHelper
        keychain.delete(keychainService, rememberMeAccount)
        keychain.delete(keychainService, sessionAccount)
    }

    @Test
    fun testAutomaticLoginAfterRememberMe() {
        // First launch: register, log out, then log back in with Remember Me on.
        scenario = ActivityScenario.launch(MainActivity::class.java)

        registerUser(testUsername, strongPassword)
        logoutUserFromHome()
        loginWithRememberMe(testUsername, strongPassword)
        assertOnHomeView()

        // Simulate killing and relaunching the app: a brand-new Activity with no
        // saved navigation state starts at the Welcome screen, whose auto-login
        // reads the persisted Remember Me tokens and signs us straight in.
        scenario?.close()
        scenario = ActivityScenario.launch(MainActivity::class.java)

        // If the tokens were not persisted at login we'd be stuck on the Welcome
        // screen, so waiting for the Home tabs proves the auto-login happened.
        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            composeTestRule.onAllNodesWithText("Settings").fetchSemanticsNodes().isNotEmpty()
        }
        // Reopening the app checks the privacy policy again (issue #620), but
        // the acceptance given after registering is on record.
        assertPrivacyPolicyNotAskedAgain()
        assertOnHomeView()
    }

    @Test
    fun testRelaunchWithLinkAsksForPrivacyPolicyFirst() {
        // Sign in with Remember Me and accept, then close the Activity. The
        // process (and the signed-in AuthenticationManager singleton) survives.
        scenario = ActivityScenario.launch(MainActivity::class.java)
        registerUser(testUsername, strongPassword)
        logoutUserFromHome()
        loginWithRememberMe(testUsername, strongPassword)
        // The policy changes before the next opening: what's on record is now
        // older than the version this build shows, so the opening asks.
        val token = DependencyProvider.authManager.session.value!!.sessionToken
        kotlinx.coroutines.runBlocking {
            DependencyProvider.api.acceptPolicies(
                token, com.example.positiveonlysocial.data.model.AcceptPoliciesRequest("2000-01-01")
            )
        }
        scenario?.close()

        // A shared profile link opens a brand-new Activity (issue #620). It
        // must wait while Welcome restores the session (opening it then would
        // cancel that restore) and while this opening's prompt is unanswered.
        PushNavigator.openProfile(testUsername)
        try {
            scenario = ActivityScenario.launch(MainActivity::class.java)
            composeTestRule.waitUntil(timeoutMillis = 10_000) {
                composeTestRule.onAllNodesWithText("Terms and Privacy Policy Updated").fetchSemanticsNodes().isNotEmpty()
            }
            assertEquals(testUsername, PushNavigator.pendingProfileUsername.value)

            composeTestRule.readBothPolicies()
            composeTestRule.onNodeWithText("Accept").performClick()
            composeTestRule.waitUntil(timeoutMillis = 10_000) {
                PushNavigator.pendingProfileUsername.value == null
            }
            // The restore finished rather than being cancelled, so the saved
            // session is still there for the screens that read it.
            assertNotNull(
                DependencyProvider.keychainHelper.load(
                    com.example.positiveonlysocial.data.model.UserSession::class.java,
                    keychainService,
                    sessionAccount
                )
            )
        } finally {
            PushNavigator.clearProfileRequest()
        }
    }

    // MARK: Helpers (mirrored from PositiveOnlySocialIntegrationTests)

    private fun assertOnRegisterView() {
        composeTestRule.onNodeWithText("Create Account").assertExists()
        composeTestRule.onNodeWithText("Username").assertExists()
        composeTestRule.onNodeWithText("Email").assertExists()
        composeTestRule.onNodeWithText("Password").assertExists()
        composeTestRule.onNodeWithText("Confirm Password").assertExists()
        composeTestRule.onNodeWithText("Register").assertExists()
    }

    private fun assertOnLoginView() {
        composeTestRule.onNodeWithText("Username or Email").assertExists()
        composeTestRule.onNodeWithText("Password").assertExists()
        composeTestRule.onNodeWithText("Login").assertExists()
        composeTestRule.onNodeWithText("Remember Me").assertExists()
        composeTestRule.onNodeWithText("Forgot Password?").assertExists()
    }

    /**
     * Accepts the privacy-policy re-accept dialog (issue #620). It comes up
     * after a sign-in or an opening of the app until the account's acceptance
     * of the current version is on record. The stub records it on Accept and
     * keeps it for the rest of the run, but its register doesn't, so this is
     * for an account's first sign-in; later ones use
     * [assertPrivacyPolicyNotAskedAgain].
     */
    private fun acceptPrivacyPolicyUpdate() {
        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            composeTestRule.onAllNodesWithText("Terms and Privacy Policy Updated").fetchSemanticsNodes().isNotEmpty()
        }
        composeTestRule.readBothPolicies()
        composeTestRule.onNodeWithText("Accept").performClick()
        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            composeTestRule.onAllNodesWithText("Terms and Privacy Policy Updated").fetchSemanticsNodes().isEmpty()
        }
    }

    /**
     * The account's acceptance is already on record, so once the backend check
     * that follows a sign-in or an opening settles, no dialog comes up (#620).
     */
    private fun assertPrivacyPolicyNotAskedAgain() {
        val auth = DependencyProvider.authManager
        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            auth.isLoggedIn.value && !auth.isCheckingPrivacyPolicyAcceptance.value
        }
        composeTestRule.waitForIdle()
        assertFalse(auth.needsPrivacyPolicyAcceptance.value)
        composeTestRule.onNodeWithText("Terms and Privacy Policy Updated").assertDoesNotExist()
    }

    private fun assertOnHomeView() {
        // The first bottom-nav destination is now the user's own profile (#347).
        composeTestRule.onNodeWithText("Profile").assertExists()
        composeTestRule.onNodeWithText("Feed").assertExists()
        composeTestRule.onNodeWithText("Post").assertExists()
        composeTestRule.onNodeWithText("Settings").assertExists()
    }

    private fun assertOnSettingsView() {
        composeTestRule.onNodeWithText("Logout").assertExists()
        composeTestRule.onNodeWithText("Delete Account").assertExists()
    }

    /** Turns down the opening tutorial a brand-new member is offered (issue #589). */
    private fun declineTutorial() {
        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            composeTestRule.onAllNodesWithText("Take a quick tour?").fetchSemanticsNodes().isNotEmpty()
        }
        composeTestRule.onNodeWithText("Not Now").performClick()
        composeTestRule.onNodeWithText("Take a quick tour?").assertDoesNotExist()
    }

    private fun registerUser(username: String, password: String) {
        composeTestRule.onNodeWithText("Register").performClick()
        assertOnRegisterView()

        composeTestRule.onNodeWithText("Username").performTextInput(username)
        composeTestRule.onNodeWithText("Email").performTextInput("$username@test.com")
        composeTestRule.onNodeWithText("Date of Birth (YYYY-MM-DD)").performTextInput("1970-01-01")
        composeTestRule.onNodeWithText("Password").performTextInput(password)
        composeTestRule.onNodeWithText("Confirm Password").performTextInput(password)

        composeTestRule.onNodeWithText("Register").performClick()

        // Terms and privacy policy dialog.
        composeTestRule.onNodeWithText("Terms and Privacy Policy").assertExists()
        composeTestRule.readBothPolicies()
        composeTestRule.onNodeWithText("Agree").performClick()

        // A brand new account is greeted with its membership number (issue
        // #198). Dismiss the welcome dialog before continuing.
        composeTestRule.onNodeWithText("Welcome! 🎉").assertExists()
        composeTestRule.onNodeWithText("OK").performClick()

        // Registration parks the user on the "check your email" screen
        // (issue #237). The stub API pre-verifies accounts, so continue to
        // Login and sign in to reach Home.
        composeTestRule.onNodeWithText("Check Your Email").assertExists()
        composeTestRule.onNodeWithText("Go to Login").performClick()
        assertOnLoginView()

        composeTestRule.onNodeWithText("Username or Email").performTextInput(username)
        composeTestRule.onNodeWithText("Password").performTextInput(password)
        composeTestRule.onNodeWithText("Login").performClick()

        acceptPrivacyPolicyUpdate()
        declineTutorial()
        assertOnHomeView()
    }

    private fun logoutUserFromHome() {
        composeTestRule.onNodeWithText("Settings").performClick()
        assertOnSettingsView()

        // The Settings list scrolls, so bring Logout into view before tapping.
        composeTestRule.onNodeWithText("Logout").performScrollTo().performClick()
        composeTestRule.onNodeWithText("Confirm").performClick()

        assertOnLoginView()
    }

    private fun loginWithRememberMe(username: String, password: String) {
        // logoutUserFromHome leaves us on the Login screen.
        assertOnLoginView()

        composeTestRule.onNodeWithText("Username or Email").performTextInput(username)
        composeTestRule.onNodeWithText("Password").performTextInput(password)
        // Flip the actual switch, not the "Remember Me" label next to it — the
        // label is a plain sibling and clicking it leaves remember-me off.
        composeTestRule.onNodeWithTag("RememberMeToggle").performClick()

        composeTestRule.onNodeWithText("Login").performClick()
        // Every caller registered (and accepted) through the UI first.
        assertPrivacyPolicyNotAskedAgain()
        assertOnHomeView()
    }
}
