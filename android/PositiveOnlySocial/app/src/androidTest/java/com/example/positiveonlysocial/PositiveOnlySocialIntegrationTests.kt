package com.example.positiveonlysocial

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.espresso.Espresso
import com.example.positiveonlysocial.di.DependencyProvider
import com.example.positiveonlysocial.fcm.PushNavigator
import com.example.positiveonlysocial.ui.main.TUTORIAL_STEPS
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.util.UUID
import org.junit.Assert.assertTrue
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull

@RunWith(AndroidJUnit4::class)
class PositiveOnlySocialIntegrationTests {

    @get:Rule
    val composeTestRule = createAndroidComposeRule<MainActivity>()

    // "Remember Me" logins now persist tokens to the keychain, and these tests
    // share one process, so a prior test's session could auto-log-in on the next
    // test's launch and skip the Welcome screen. Clear it so every test starts
    // from a clean, signed-out state.
    @Before
    fun clearPersistedAuth() {
        val keychain = DependencyProvider.keychainHelper
        keychain.delete("positive-only-social.Positive-Only-Social", "userRememberMeTokens")
        keychain.delete("positive-only-social.Positive-Only-Social", "userSessionToken")
        // The AuthenticationManager singleton also outlives each test's
        // Activity. Left signed in, the fresh launch would treat this as
        // reopening the app and put the privacy-policy prompt over Welcome
        // (issue #620); logging it out clears that too.
        kotlinx.coroutines.runBlocking { DependencyProvider.authManager.logout() }
        composeTestRule.waitForIdle()
    }

    private val testUsername = "test_user_${UUID.randomUUID().toString().take(5)}"
    private val otherTestUsername = "other_user_${UUID.randomUUID().toString().take(5)}"
    private val newTestUsername = "new_user_${UUID.randomUUID().toString().take(5)}"
    private val strongPassword = "StrongPassword123-"
    private val newStrongPassword = "NewStrongPassword456-"

    // MARK: Helpers

    private fun dismissKeyboardIfPresent() {
        Espresso.closeSoftKeyboard()
    }

    private fun assertOnWelcomeView() {
        composeTestRule.onNodeWithText("Register").assertExists()
        composeTestRule.onNodeWithText("Login").assertExists()
    }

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
        // Bottom navigation items. The first destination is the signed-in user's
        // own profile now, so it is labelled "Profile" (issue #347).
        composeTestRule.onNodeWithText("Profile").assertExists()
        composeTestRule.onNodeWithText("Feed").assertExists()
        composeTestRule.onNodeWithText("Post")
            .assertExists() // "New Post" might be just "Post" or icon
        composeTestRule.onNodeWithText("Settings").assertExists()
    }

    private fun assertOnSettingsView() {
        composeTestRule.onNodeWithText("Logout").assertExists()
        composeTestRule.onNodeWithText("Delete Account").assertExists()
    }

    private fun assertOnProfileView() {
        composeTestRule.waitUntil(timeoutMillis = 10000) {
            composeTestRule
                .onAllNodesWithTag("tag_Posts")
                .fetchSemanticsNodes().isNotEmpty()
        }

        composeTestRule
            .onNodeWithTag("tag_Followers", true).assertIsDisplayed()
        composeTestRule
            .onNodeWithTag("tag_Following", true).assertIsDisplayed()
        composeTestRule
            .onNodeWithTag("tag_Posts", true).assertIsDisplayed()
    }

    private fun assertOnNewPostView() {
        // The composer opens on the Text tab (issue #520), so the photo picker
        // isn't on screen yet; the post-type tabs are the reliable marker.
        composeTestRule.onNodeWithText("Text").assertExists()
        composeTestRule.onNodeWithText("Image").assertExists()
        composeTestRule.onNodeWithText("Caption").assertExists()
        composeTestRule.onNodeWithText("Share Post").assertExists()
    }

    private fun assertOnFeedView() {
        composeTestRule.onNodeWithText("For You").assertExists()
        composeTestRule.onNodeWithText("Keep Up With").assertExists()
    }

    private fun assertOnPostDetailView() {
        composeTestRule.onNodeWithText("Add a comment...").assertExists()
    }

    private fun scrollToComment(body: String) {
        // Threads are loaded asynchronously and LazyColumn does not compose
        // off-screen rows. Scroll the list to the matching row before finding it.
        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            runCatching {
                composeTestRule.onNodeWithTag("postDetailList")
                    .performScrollToNode(hasText(body))
                true
            }.getOrDefault(false)
        }
        composeTestRule.onNodeWithText(body).assertExists()
    }

    private fun assertOnCheckEmailView() {
        composeTestRule.onNodeWithText("Check Your Email").assertExists()
        composeTestRule.onNodeWithText("Resend Verification Email").assertExists()
        composeTestRule.onNodeWithText("Go to Login").assertExists()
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

        // Privacy Policy Dialog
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
        assertOnCheckEmailView()
        composeTestRule.onNodeWithText("Go to Login").performClick()
        assertOnLoginView()

        composeTestRule.onNodeWithText("Username or Email").performTextInput(username)
        composeTestRule.onNodeWithText("Password").performTextInput(password)
        composeTestRule.onNodeWithText("Login").performClick()

        acceptPrivacyPolicyUpdate()
        declineTutorial()
        assertOnHomeView()
    }

    private fun loginUser(username: String, password: String, rememberMe: Boolean, registerToo: Boolean = false) {
        if (registerToo) {
            registerUser(username, password)
            logoutUserFromHome()
        }

        composeTestRule.onNodeWithText("Login").performClick()
        assertOnLoginView()

        composeTestRule.onNodeWithText("Username or Email").performTextInput(username)
        composeTestRule.onNodeWithText("Password").performTextInput(password)

        if (rememberMe) {
            composeTestRule.onNodeWithText("Remember Me").performClick() // Toggle switch
        }

        composeTestRule.onNodeWithText("Login").performClick()
        // Registering through the UI already signed in and accepted once.
        if (registerToo) assertPrivacyPolicyNotAskedAgain() else acceptPrivacyPolicyUpdate()
        assertOnHomeView()
    }

    private fun logoutUserFromHome() {
        composeTestRule.onNodeWithText("Settings").performClick()
        assertOnSettingsView()
        
        // The Settings list scrolls, so bring Logout into view before tapping.
        composeTestRule.onNodeWithText("Logout").performScrollTo().performClick()
        composeTestRule.onNodeWithText("Confirm").performClick() // Assuming confirm dialog
        
        assertOnLoginView()
    }

    private fun registerUserViaApi(username: String, password: String) = kotlinx.coroutines.runBlocking {
        val request = com.example.positiveonlysocial.data.model.RegisterRequest(
            username = username,
            email = "$username@test.com",
            password = password,
            rememberMe = "false",
            ip = "127.0.0.1",
            dateOfBirth = "1970-01-01"
        )
        com.example.positiveonlysocial.di.DependencyProvider.api.register(request)
    }


    private fun loginUserViaApi(username: String, password: String): String =
        kotlinx.coroutines.runBlocking {
            val request = com.example.positiveonlysocial.data.model.LoginRequest(
                usernameOrEmail = username,
                password = password,
                rememberMe = "false",
                ip = "127.0.0.1"
            )
            val response =
                com.example.positiveonlysocial.di.DependencyProvider.api.loginUser(request)
            response.body()?.sessionToken ?: throw IllegalStateException("Failed to login via API")
        }

    private fun makePostViaApi(
        username: String,
        password: String,
        caption: String,
        // Null creates a text-only post (#307).
        imageUrl: String? = "https://example.com/image.jpg"
    ) =
        kotlinx.coroutines.runBlocking {
            val token = loginUserViaApi(username, password)
            val request = com.example.positiveonlysocial.data.model.CreatePostRequest(
                imageUrl = imageUrl,
                caption = caption
            )
            com.example.positiveonlysocial.di.DependencyProvider.api.makePost(token, request)
        }

    private fun makeCommentViaApi(username: String, password: String, postId: String, body: String) =
        kotlinx.coroutines.runBlocking {
            val token = loginUserViaApi(username, password)
            val request = com.example.positiveonlysocial.data.model.CommentRequest(body)
            com.example.positiveonlysocial.di.DependencyProvider.api.commentOnPost(token, postId, request)
        }

    // MARK: Tests

    /** Declining the offer isn't final: the tour can be taken from Settings (#589). */
    @Test
    fun testTutorialFromSettingsWalksEveryTab() {
        registerUser(testUsername, strongPassword)
        composeTestRule.onNodeWithText("Settings").performClick()
        composeTestRule.onNodeWithText("Take the Tour").performScrollTo().performClick()

        TUTORIAL_STEPS.forEachIndexed { index, step ->
            composeTestRule.onNodeWithText(step.title, substring = true).assertExists()
            composeTestRule.onNodeWithText(if (index == TUTORIAL_STEPS.lastIndex) "Done" else "Next").performClick()
        }

        composeTestRule.onNodeWithText("Done").assertDoesNotExist()
        // It finishes back on the Profile tab.
        composeTestRule.onNodeWithText("Followers").assertExists()
    }

    @Test
    fun testDeleteAccount() {
        // Register and Login
        loginUser(testUsername, strongPassword, rememberMe = true, registerToo = true)

        // Navigate to Settings
        composeTestRule.onNodeWithText("Settings").performClick()

        // Click Delete Account (scroll it into view — the Settings list scrolls)
        composeTestRule.onNodeWithText("Delete Account").performScrollTo().performClick()

        // Confirm Delete
        composeTestRule.onNodeWithText("Delete").performClick()

        // Should be on Login/Welcome
        assertOnLoginView()

        // Try to login again
        composeTestRule.onNodeWithText("Username or Email").performTextInput(testUsername)
        composeTestRule.onNodeWithText("Password").performTextInput(strongPassword)
        composeTestRule.onNodeWithText("Login").performClick()

        // Should fail
        composeTestRule.onNodeWithText("Login Failed").assertExists()
        composeTestRule.onNodeWithText("OK").performClick()
    }

    @Test
    fun testDecliningPrivacyPolicyUpdateLogsOut() {
        registerUserViaApi(testUsername, strongPassword)

        // Sign in by hand: loginUser accepts the dialog.
        composeTestRule.onNodeWithText("Login").performClick()
        assertOnLoginView()
        composeTestRule.onNodeWithText("Username or Email").performTextInput(testUsername)
        composeTestRule.onNodeWithText("Password").performTextInput(strongPassword)
        composeTestRule.onNodeWithText("Login").performClick()

        // The re-accept dialog (issue #620) comes up over Home; Log Out declines it.
        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            composeTestRule.onAllNodesWithText("Terms and Privacy Policy Updated").fetchSemanticsNodes().isNotEmpty()
        }
        // Opening a text and closing it unread leads back to it, still locked (#632).
        composeTestRule.onNodeWithTag("ReadTermsButton").performScrollTo().performClick()
        composeTestRule.onNodeWithText("Ok").performClick()
        composeTestRule.onNodeWithTag("AgreePoliciesButton").assertIsNotEnabled()

        composeTestRule.onNodeWithText("Log Out").performClick()

        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            composeTestRule.onAllNodesWithText("Username or Email").fetchSemanticsNodes().isNotEmpty()
        }
        assertOnLoginView()
        composeTestRule.onNodeWithText("Terms and Privacy Policy Updated").assertDoesNotExist()
    }

    @Test
    fun testSharedLinkWaitsForPrivacyPolicyAcceptance() {
        registerUserViaApi(testUsername, strongPassword)
        registerUserViaApi(otherTestUsername, strongPassword)

        composeTestRule.onNodeWithText("Login").performClick()
        assertOnLoginView()
        composeTestRule.onNodeWithText("Username or Email").performTextInput(testUsername)
        composeTestRule.onNodeWithText("Password").performTextInput(strongPassword)
        composeTestRule.onNodeWithText("Login").performClick()
        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            composeTestRule.onAllNodesWithText("Terms and Privacy Policy Updated").fetchSemanticsNodes().isNotEmpty()
        }

        // A shared profile link arrives while the re-accept prompt is open
        // (issue #620). Opening it would push a screen outside the prompt, so
        // it has to wait.
        try {
            PushNavigator.openProfile(otherTestUsername)
            composeTestRule.waitForIdle()
            composeTestRule.onNodeWithText("Terms and Privacy Policy Updated").assertExists()
            // Still held, not consumed. (The Home tab is the user's own profile,
            // which has no Follow button; the other user's profile would.)
            assertEquals(otherTestUsername, PushNavigator.pendingProfileUsername.value)
            composeTestRule.onAllNodes(hasText("Follow") and hasClickAction()).assertCountEquals(0)

            // Accepting replays it.
            composeTestRule.readBothPolicies()
            composeTestRule.onNodeWithText("Accept").performClick()
            composeTestRule.waitUntil(timeoutMillis = 10_000) {
                composeTestRule.onAllNodes(hasText("Follow") and hasClickAction())
                    .fetchSemanticsNodes().isNotEmpty()
            }
            assertNull(PushNavigator.pendingProfileUsername.value)
            composeTestRule.onNodeWithText("Terms and Privacy Policy Updated").assertDoesNotExist()
        } finally {
            // PushNavigator is process-wide: a request left behind by a failure
            // here would open in whichever test signs in next.
            PushNavigator.clearProfileRequest()
        }
    }

    @Test
    fun testResetPassword() {
        // Register
        registerUser(testUsername, strongPassword)
        logoutUserFromHome()

        // Go to Login -> Forgot Password
        composeTestRule.onNodeWithText("Login").performClick()
        composeTestRule.onNodeWithText("Forgot Password?").performClick()

        // Request Reset
        composeTestRule.onNodeWithText("Find Your Account").assertExists()
        composeTestRule.onNodeWithText("Username or Email").performTextInput(testUsername)
        composeTestRule.onNodeWithText("Request Reset").performClick()

        // Verify Reset — stub issues "stub_verification_token_<username>"
        composeTestRule.onNodeWithText("Verify Your Identity").assertExists()
        composeTestRule.onNodeWithText("Verification Token")
            .performTextInput("stub_verification_token_$testUsername")
        composeTestRule.onNodeWithText("Verify").performClick()

        // Reset Password
        composeTestRule.onNodeWithTag("ResetPasswordHeader").assertExists()
        composeTestRule.onNodeWithText("Username").performTextInput(testUsername)
        composeTestRule.onNodeWithText("Email").performTextInput("$testUsername@test.com")
        composeTestRule.onNodeWithText("New Password").performTextInput(newStrongPassword)
        composeTestRule.onNodeWithText("Confirm Password").performTextInput(newStrongPassword)
        composeTestRule.onNodeWithTag("ResetPasswordButton").performClick()

        // After reset the user is sent to Login (no session was created).
        assertOnLoginView()

        // Verify the new password works.
        composeTestRule.onNodeWithText("Username or Email").performTextInput(testUsername)
        composeTestRule.onNodeWithText("Password").performTextInput(newStrongPassword)
        composeTestRule.onNodeWithText("Login").performClick()
        // Accepted at the sign-in after registering, which the backend recorded.
        assertPrivacyPolicyNotAskedAgain()
        assertOnHomeView()
    }

    @Test
    fun testFollowAndUnfollowFromSearch() {
        // Setup: Create other user via API
        registerUserViaApi(otherTestUsername, strongPassword)

        // Login as main user
        loginUser(testUsername, strongPassword, rememberMe = false, registerToo = true)

        // Search a substring of the username, so clicking the full name verifies
        // substring search works. The substring keeps the account's unique
        // suffix rather than being the bare "other_user" prefix: every test that
        // registers an other_user_<uuid> account leaves it in the shared stub,
        // and searchUsers caps results at 10 in insertion order, so a prefix
        // match would grow ambiguous — and eventually miss — as tests are added.
        composeTestRule
            .onNodeWithText("Search for Users")
            .performTextInput(otherTestUsername.dropLast(1))

        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onNodeWithTag(otherTestUsername, useUnmergedTree = true).isDisplayed()
        }

        composeTestRule
            .onNodeWithTag(
                otherTestUsername, useUnmergedTree = true
            )
            .performClick()

        // Should be on Profile View
        assertOnProfileView()

        // Verify Followers count is 0
        composeTestRule
            .onNodeWithTag("tag_Followers", true)
            .assert(hasAnyDescendant(hasText("0")))

        // Follow (disambiguate the clickable button from the "Following" stat label)
        composeTestRule.onNode(hasText("Follow") and hasClickAction()).performClick()
        composeTestRule.onNode(hasText("Following") and hasClickAction()).assertExists()

        // Verify Followers count is 1
        composeTestRule
            .onNodeWithTag("tag_Followers")
            .assert(hasAnyDescendant(hasText("1")))


        // Unfollow (target the button, not the "Following" stat label)
        composeTestRule.onNode(hasText("Following") and hasClickAction()).performClick()
        composeTestRule.onNode(hasText("Follow") and hasClickAction()).assertExists()
    }

    @Test
    fun testViewAllSearchResultsLoadsMoreAndOpensProfile() {
        // 25 matching users span three batches of ten: the inline list shows
        // batch 0, "View all results" opens with batches 0-1, and Load more
        // pages in batch 2. A per-test prefix keeps other tests' accounts out.
        val prefix = "page_${UUID.randomUUID().toString().take(5)}_"
        val usernames = List(25) { index -> prefix + index.toString().padStart(2, '0') }
        usernames.forEach { registerUserViaApi(it, strongPassword) }

        loginUser(testUsername, strongPassword, rememberMe = false, registerToo = true)

        composeTestRule.onNodeWithText("Search for Users").performTextInput(prefix)
        dismissKeyboardIfPresent()

        // The button appears once the batch-1 check finds more users.
        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            runCatching {
                composeTestRule.onNodeWithTag("SearchResults")
                    .performScrollToNode(hasText("View all results"))
                true
            }.getOrDefault(false)
        }
        composeTestRule.onNodeWithText("View all results").performClick()

        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            composeTestRule.onAllNodesWithTag("AllSearchResults")
                .fetchSemanticsNodes().isNotEmpty()
        }
        // The dialog opens with the two prefetched batches only.
        composeTestRule.onNodeWithTag("AllSearchResults")
            .performScrollToNode(hasText(usernames[19]))
        val batchTwoAlreadyListed = runCatching {
            composeTestRule.onNodeWithTag("AllSearchResults")
                .performScrollToNode(hasText(usernames[20]))
        }.isSuccess
        assertTrue("Batch 2 must wait for Load more", !batchTwoAlreadyListed)

        composeTestRule.onNodeWithTag("AllSearchResults")
            .performScrollToNode(hasText("Load more"))
        composeTestRule.onNodeWithText("Load more").performClick()

        // Select a user from the page Load more added.
        val addedUser = usernames.last()
        composeTestRule.waitUntil(timeoutMillis = 10_000) {
            runCatching {
                composeTestRule.onNodeWithTag("AllSearchResults")
                    .performScrollToNode(hasText(addedUser))
                true
            }.getOrDefault(false)
        }
        // Batch 2 is short, so pagination is over.
        composeTestRule.onAllNodesWithText("Load more").assertCountEquals(0)

        composeTestRule.onNodeWithText(addedUser).performClick()

        assertOnProfileView()
        // The profile's top bar is titled with the selected username.
        composeTestRule.onAllNodesWithText(addedUser).onFirst().assertExists()
    }
    @Test
    fun testLikeAndUnlikePost() {
        // Setup
        registerUserViaApi(testUsername, strongPassword)
        val postResponse = makePostViaApi(testUsername, strongPassword, "Some Post Caption")
        val postId = postResponse.body()?.postIdentifier ?: throw IllegalStateException("Failed to create post")
        
        // Login as other user
        loginUser(otherTestUsername, strongPassword, rememberMe = false, registerToo = true)
        
        // Go to Feed
        composeTestRule.onNodeWithText("Feed").performClick()
        assertOnFeedView()
        
        // Find post and click to go to detail
        composeTestRule.onAllNodesWithContentDescription("Post Image").onFirst().performClick()
        
        assertOnPostDetailView()

        // --- New method: tap the heart icon ---
        composeTestRule.onNodeWithContentDescription("Like post").performClick()
        composeTestRule.onNodeWithText("1 likes").assertExists()

        composeTestRule.onNodeWithContentDescription("Unlike post").performClick()
        composeTestRule.onNodeWithText("0 likes").assertExists()

        // --- Old method: double-tap the post image ---
        composeTestRule.onNodeWithContentDescription("Post Image").performTouchInput { doubleClick() }
        composeTestRule.onNodeWithText("1 likes").assertExists()

        composeTestRule.onNodeWithContentDescription("Post Image").performTouchInput { doubleClick() }
        composeTestRule.onNodeWithText("0 likes").assertExists()
    }

    @Test
    fun testOpenPostDetailFromHomeGrid() {
        // Setup: a user with one post.
        registerUserViaApi(testUsername, strongPassword)
        makePostViaApi(testUsername, strongPassword, "Home Grid Post")

        // Login as that user; the Home grid loads their posts.
        loginUser(testUsername, strongPassword, rememberMe = false)
        assertOnHomeView()

        // Tap the first post in the Home grid -> post detail.
        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onAllNodesWithContentDescription("Post Image").fetchSemanticsNodes().isNotEmpty()
        }
        composeTestRule.onAllNodesWithContentDescription("Post Image").onFirst().performClick()

        assertOnPostDetailView()
    }

    @Test
    fun testTextOnlyPostShowsCaptionTileInHomeGrid() {
        // A text-only post (#307) renders its caption as the grid tile instead
        // of an image, and still opens the detail view.
        registerUserViaApi(testUsername, strongPassword)
        makePostViaApi(testUsername, strongPassword, "Text Only Post", imageUrl = null)

        loginUser(testUsername, strongPassword, rememberMe = false)
        assertOnHomeView()

        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onAllNodesWithText("Text Only Post").fetchSemanticsNodes().isNotEmpty()
        }
        composeTestRule.onAllNodesWithText("Text Only Post").onFirst().performClick()

        assertOnPostDetailView()
    }

    @Test
    fun testOpenPostDetailFromProfileGrid() {
        // Setup: an author with one post.
        registerUserViaApi(testUsername, strongPassword)
        makePostViaApi(testUsername, strongPassword, "Profile Grid Post")

        // Login as a different user and open the author's profile.
        loginUser(otherTestUsername, strongPassword, rememberMe = false, registerToo = true)

        composeTestRule.onNodeWithText("Search for Users").performTextInput(testUsername)
        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onNodeWithTag(testUsername, useUnmergedTree = true).isDisplayed()
        }
        composeTestRule.onNodeWithTag(testUsername, useUnmergedTree = true).performClick()
        assertOnProfileView()

        // Tap the first post in the Profile grid -> post detail.
        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onAllNodesWithContentDescription("Post Image").fetchSemanticsNodes().isNotEmpty()
        }
        composeTestRule.onAllNodesWithContentDescription("Post Image").onFirst().performClick()

        assertOnPostDetailView()
    }

    @Test
    fun testOpenPostDetailFromFollowingFeed() {
        // Setup: an author with one post.
        registerUserViaApi(testUsername, strongPassword)
        makePostViaApi(testUsername, strongPassword, "Following Feed Post")

        // Login as a different user and follow the author.
        loginUser(otherTestUsername, strongPassword, rememberMe = false, registerToo = true)

        composeTestRule.onNodeWithText("Search for Users").performTextInput(testUsername)
        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onNodeWithTag(testUsername, useUnmergedTree = true).isDisplayed()
        }
        composeTestRule.onNodeWithTag(testUsername, useUnmergedTree = true).performClick()
        assertOnProfileView()

        composeTestRule.onNode(hasText("Follow") and hasClickAction()).performClick()
        composeTestRule.onNode(hasText("Following") and hasClickAction()).assertExists()

        // Back to Home, then open the Keep Up With feed.
        Espresso.pressBack()
        composeTestRule.onNodeWithText("Feed").performClick()
        assertOnFeedView()
        composeTestRule.onNodeWithText("Keep Up With").performClick()

        // Tap the first post in the Keep Up With feed -> post detail.
        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onAllNodesWithContentDescription("Post Image").fetchSemanticsNodes().isNotEmpty()
        }
        composeTestRule.onAllNodesWithContentDescription("Post Image").onFirst().performClick()

        assertOnPostDetailView()
    }

    @Test
    fun testLikeAndUnlikeCommentOnPostAndThread() {
        // Setup
        registerUserViaApi(testUsername, strongPassword)
        registerUserViaApi(newTestUsername, strongPassword)
        val postResponse = makePostViaApi(testUsername, strongPassword, "Some Post Caption")
        val postId = postResponse.body()?.postIdentifier ?: throw IllegalStateException("Failed to create post")
        
        loginUser(otherTestUsername, strongPassword, rememberMe = false, registerToo = true)
        
        // Go to Feed -> Post Detail
        composeTestRule.onNodeWithText("Feed").performClick()
        composeTestRule.onAllNodesWithContentDescription("Post Image").onFirst().performClick()
        
        // Make comment via the composer dialog
        composeTestRule.onNodeWithText("Add a comment...").performClick()
        composeTestRule.onNodeWithText("Write a comment...").performTextInput("Comment On a Post")
        // Target the dialog's clickable Post button: the post-detail top bar
        // title is also "Post", so text alone matches two nodes.
        composeTestRule.onNode(hasText("Post") and hasClickAction()).performClick()

        // Verify comment appears
        scrollToComment("Comment On a Post")

        dismissKeyboardIfPresent()

        // Reply to thread via the same composer dialog. Scroll the Reply button
        // into view first so its tap isn't injected off-screen.
        composeTestRule.onNodeWithText("Reply").performScrollTo().performClick()
        composeTestRule.onNodeWithText("Write a comment...").performTextInput("Comment On a Thread")
        composeTestRule.onNode(hasText("Post") and hasClickAction()).performClick()

        // Now we logout
        Espresso.pressBack()
        Espresso.pressBack()
        logoutUserFromHome()

        loginUser(newTestUsername, strongPassword, false)

        // Go to Feed -> Post Detail
        composeTestRule.onNodeWithText("Feed").performClick()
        composeTestRule.onAllNodesWithContentDescription("Post Image").onFirst().performClick()
        
        // Verify both comments are visible before starting
        scrollToComment("Comment On a Post")
        scrollToComment("Comment On a Thread")

        // ======= Root comment =======

        // New method: tap the heart icon on the root comment. Scroll it into view
        // first so taps aren't injected at off-screen coordinates — with the body
        // on its own line, comments are taller and can sit below the fold on a
        // fresh navigation.
        scrollToComment("Comment On a Post")
        composeTestRule.onAllNodesWithContentDescription("Like comment").onFirst().performClick()
        composeTestRule.onNodeWithText("1 likes").assertExists()

        // Tap "Unlike comment" — root comment is now the only liked one
        composeTestRule.onAllNodesWithContentDescription("Unlike comment").onFirst().performClick()
        composeTestRule.onAllNodesWithText("0 likes").assertCountEquals(3)

        // Old method: double-tap the root comment row
        scrollToComment("Comment On a Post")
        composeTestRule.onNodeWithText("Comment On a Post").performTouchInput { doubleClick() }
        composeTestRule.onNodeWithText("1 likes").assertExists()

        scrollToComment("Comment On a Post")
        composeTestRule.onNodeWithText("Comment On a Post").performTouchInput { doubleClick() }
        composeTestRule.onAllNodesWithText("0 likes").assertCountEquals(3)

        // ======= Thread reply =======

        // New method: tap the heart icon on the reply (last "Like comment" node).
        // Scroll the reply into view first, for the same off-screen reason.
        scrollToComment("Comment On a Thread")
        composeTestRule.onAllNodesWithContentDescription("Like comment").onLast().performClick()
        composeTestRule.onAllNodesWithText("1 likes").onLast().assertExists()

        // Tap "Unlike comment" — reply is now the only liked one
        composeTestRule.onAllNodesWithContentDescription("Unlike comment").onFirst().performClick()
        composeTestRule.onAllNodesWithText("0 likes").assertCountEquals(3)

        // Old method: double-tap the reply row
        scrollToComment("Comment On a Thread")
        composeTestRule.onNodeWithText("Comment On a Thread").performTouchInput { doubleClick() }
        composeTestRule.onAllNodesWithText("1 likes").onLast().assertExists()

        scrollToComment("Comment On a Thread")
        composeTestRule.onNodeWithText("Comment On a Thread").performTouchInput { doubleClick() }
        composeTestRule.onAllNodesWithText("0 likes").assertCountEquals(3)
    }

    @Test
    fun testReportPost() {
        // Setup
        registerUserViaApi(testUsername, strongPassword)
        val postResponse = makePostViaApi(testUsername, strongPassword, "Some Post Caption")
        val postId = postResponse.body()?.postIdentifier ?: throw IllegalStateException("Failed to create post")
        
        loginUser(otherTestUsername, strongPassword, rememberMe = false, registerToo = true)
        
        composeTestRule.onNodeWithText("Feed").performClick()
        composeTestRule.onAllNodesWithContentDescription("Post Image").onFirst().performClick()
        
        // Long press opens the action menu; this is another user's post, so it
        // offers Report (not Delete).
        composeTestRule.onNodeWithContentDescription("Post Image").performTouchInput { longClick() }
        composeTestRule.onNodeWithText("Report Post").performClick()

        // Report Dialog
        composeTestRule.onNodeWithText("Reason for reporting...").performTextInput("Report post")
        composeTestRule.onNodeWithText("Submit").performClick()

        // Verify reported icon
        composeTestRule.onNodeWithContentDescription("Reported").assertExists()
    }

    @Test
    fun testReportComment() {
        // Setup: testUser owns both the post and the comment, so otherTestUser
        // (the viewer) can report the comment — you can't report your own.
        registerUserViaApi(testUsername, strongPassword)
        val postResponse = makePostViaApi(testUsername, strongPassword, "Some Post Caption")
        val postId = postResponse.body()?.postIdentifier ?: throw IllegalStateException("Failed to create post")
        makeCommentViaApi(testUsername, strongPassword, postId, "Comment to Report")

        loginUser(otherTestUsername, strongPassword, rememberMe = false, registerToo = true)

        composeTestRule.onNodeWithText("Feed").performClick()
        composeTestRule.onAllNodesWithContentDescription("Post Image").onFirst().performClick()

        // Long press the other user's comment; the menu offers Report. Scroll it
        // into view first so the long-press doesn't inject at off-screen
        // coordinates when the comment sits below the fold (taller comment rows).
        scrollToComment("Comment to Report")
        composeTestRule.onNodeWithText("Comment to Report").performTouchInput { longClick() }
        composeTestRule.onNodeWithText("Report Comment").performClick()

        // Report Dialog
        composeTestRule.onNodeWithText("Reason for reporting...").performTextInput("Report comment")
        composeTestRule.onNodeWithText("Submit").performClick()

        // Verify reported icon
        composeTestRule.onNodeWithContentDescription("Reported").assertExists()
    }

    @Test
    fun testDeleteOwnPost() {
        // The viewer owns the post, so long-press offers Delete (not Report).
        registerUserViaApi(testUsername, strongPassword)
        makePostViaApi(testUsername, strongPassword, "Post to Delete")

        loginUser(testUsername, strongPassword, rememberMe = false)

        composeTestRule.onNodeWithText("Feed").performClick()
        composeTestRule.onAllNodesWithContentDescription("Post Image").onFirst().performClick()

        composeTestRule.onNodeWithContentDescription("Post Image").performTouchInput { longClick() }

        // It's the user's own post: Delete is offered, Report is not.
        composeTestRule.onNodeWithText("Report Post").assertDoesNotExist()
        composeTestRule.onNodeWithText("Delete Post").performClick()

        // Delete asks for confirmation first, since it can't be undone.
        composeTestRule.onNodeWithText("Delete Post?").assertIsDisplayed()
        composeTestRule.onNodeWithTag("ConfirmDeletePostButton").performClick()

        // Deleting pops the Post Detail screen back to the feed.
        composeTestRule.waitUntil(timeoutMillis = 5_000) {
            composeTestRule.onAllNodesWithText("Add a comment...").fetchSemanticsNodes().isEmpty()
        }
        assertOnFeedView()
    }

    @Test
    fun testDeleteOwnComment() {
        // The viewer owns the comment, so long-press offers Delete (not Report).
        registerUserViaApi(testUsername, strongPassword)
        val postResponse = makePostViaApi(testUsername, strongPassword, "Some Post Caption")
        val postId = postResponse.body()?.postIdentifier ?: throw IllegalStateException("Failed to create post")
        makeCommentViaApi(testUsername, strongPassword, postId, "Comment to Delete")

        loginUser(testUsername, strongPassword, rememberMe = false)

        composeTestRule.onNodeWithText("Feed").performClick()
        composeTestRule.onAllNodesWithContentDescription("Post Image").onFirst().performClick()

        // Wait for the comment and scroll its lazy-list row into view before
        // injecting the long press.
        scrollToComment("Comment to Delete")
        composeTestRule.onNodeWithText("Comment to Delete").performTouchInput { longClick() }

        // It's the user's own comment: Delete is offered, Report is not.
        composeTestRule.onNodeWithText("Report Comment").assertDoesNotExist()
        composeTestRule.onNodeWithText("Delete Comment").performClick()

        // Delete asks for confirmation first, since it can't be undone.
        composeTestRule.onNodeWithText("Delete Comment?").assertIsDisplayed()
        composeTestRule.onNodeWithTag("ConfirmDeleteCommentButton").performClick()

        // The comment is removed from the thread.
        composeTestRule.waitUntil(timeoutMillis = 5_000) {
            composeTestRule.onAllNodesWithText("Comment to Delete").fetchSemanticsNodes().isEmpty()
        }
        composeTestRule.onNodeWithText("Comment to Delete").assertDoesNotExist()
    }
    @Test
    fun testProfileTabShowsOwnProfile() {
        // The first bottom-nav destination is the signed-in user's own profile
        // (issue #347): the same stats the pushed profile screen shows, but with
        // no back arrow and no Follow/Block, and the search bar still on top.
        registerUserViaApi(testUsername, strongPassword)
        makePostViaApi(testUsername, strongPassword, "Own Profile Post")

        loginUser(testUsername, strongPassword, rememberMe = false)
        assertOnHomeView()

        assertOnProfileView()
        composeTestRule.onNodeWithText("Search for Users").assertExists()
        composeTestRule.onNodeWithContentDescription("Back").assertDoesNotExist()
        composeTestRule.onNode(hasText("Follow") and hasClickAction()).assertDoesNotExist()
        composeTestRule.onNode(hasText("Block") and hasClickAction()).assertDoesNotExist()
    }

    @Test
    fun testTappingOwnUsernameInFeedOpensProfileTab() {
        // Tapping your own name selects the Profile tab instead of pushing a
        // second, back-arrowed copy of your profile (issue #347).
        registerUserViaApi(testUsername, strongPassword)
        makePostViaApi(testUsername, strongPassword, "My Own Feed Post")

        loginUser(testUsername, strongPassword, rememberMe = false)

        composeTestRule.onNodeWithText("Feed").performClick()
        assertOnFeedView()

        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onAllNodesWithText(testUsername).fetchSemanticsNodes().isNotEmpty()
        }
        composeTestRule.onAllNodesWithText(testUsername).onFirst().performClick()

        assertOnProfileView()
        composeTestRule.onNodeWithContentDescription("Back").assertDoesNotExist()
        composeTestRule.onNodeWithText("Search for Users").assertExists()
    }

    @Test
    fun testLikeAndUnlikePostFromFeed() {
        // Liking straight from the feed, without opening the post (issue #267).
        registerUserViaApi(testUsername, strongPassword)
        makePostViaApi(testUsername, strongPassword, "Feed Like Post")

        loginUser(otherTestUsername, strongPassword, rememberMe = false, registerToo = true)

        composeTestRule.onNodeWithText("Feed").performClick()
        assertOnFeedView()

        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onAllNodesWithContentDescription("Like post by $testUsername")
                .fetchSemanticsNodes().isNotEmpty()
        }
        composeTestRule.onAllNodesWithContentDescription("Like post by $testUsername")
            .onFirst().performClick()

        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onAllNodesWithContentDescription("Unlike post by $testUsername")
                .fetchSemanticsNodes().isNotEmpty()
        }

        composeTestRule.onAllNodesWithContentDescription("Unlike post by $testUsername")
            .onFirst().performClick()

        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onAllNodesWithContentDescription("Like post by $testUsername")
                .fetchSemanticsNodes().isNotEmpty()
        }
    }

    @Test
    fun testReportPostFromFeed() {
        // Reporting straight from the feed's overflow menu (issue #267).
        registerUserViaApi(testUsername, strongPassword)
        makePostViaApi(testUsername, strongPassword, "Feed Report Post")

        loginUser(otherTestUsername, strongPassword, rememberMe = false, registerToo = true)

        composeTestRule.onNodeWithText("Feed").performClick()
        assertOnFeedView()

        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onAllNodesWithContentDescription("Options for post by $testUsername")
                .fetchSemanticsNodes().isNotEmpty()
        }
        composeTestRule.onAllNodesWithContentDescription("Options for post by $testUsername")
            .onFirst().performClick()

        // Someone else's post, so the menu offers Report (not Delete).
        composeTestRule.onNodeWithText("Delete Post").assertDoesNotExist()
        composeTestRule.onNodeWithText("Report Post").performClick()

        composeTestRule.onNodeWithText("Reason for reporting...").performTextInput("Reported from the feed")
        composeTestRule.onNodeWithText("Submit").performClick()

        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule
                .onAllNodesWithContentDescription("You reported the post by $testUsername")
                .fetchSemanticsNodes().isNotEmpty()
        }

        // And the menu now offers to take the report back.
        composeTestRule.onAllNodesWithContentDescription("Options for post by $testUsername")
            .onFirst().performClick()
        composeTestRule.onNodeWithText("Retract Report").assertExists()
    }

    @Test
    fun testDeleteOwnPostFromFeed() {
        // Your own post offers Delete (never Report), and deleting drops it from
        // the feed in place rather than reloading it (issue #267).
        registerUserViaApi(testUsername, strongPassword)
        makePostViaApi(testUsername, strongPassword, "Feed Delete Post")

        loginUser(testUsername, strongPassword, rememberMe = false)

        composeTestRule.onNodeWithText("Feed").performClick()
        assertOnFeedView()

        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onAllNodesWithContentDescription("Options for post by $testUsername")
                .fetchSemanticsNodes().isNotEmpty()
        }
        // No like control on your own post — the backend rejects it.
        composeTestRule.onAllNodesWithContentDescription("Like post by $testUsername")
            .assertCountEquals(0)
        // With no heart beside it, the count says what it counts (issue #476).
        composeTestRule.onAllNodesWithText("0 likes").onFirst().assertExists()

        composeTestRule.onAllNodesWithContentDescription("Options for post by $testUsername")
            .onFirst().performClick()

        composeTestRule.onNodeWithText("Report Post").assertDoesNotExist()
        composeTestRule.onNodeWithText("Delete Post").performClick()

        // Delete asks for confirmation first, since it can't be undone.
        composeTestRule.onNodeWithText("Delete Post?").assertIsDisplayed()
        composeTestRule.onNodeWithTag("ConfirmDeletePostButton").performClick()

        composeTestRule.waitUntil(timeoutMillis = 5_000) {
            composeTestRule.onAllNodesWithContentDescription("Options for post by $testUsername")
                .fetchSemanticsNodes().isEmpty()
        }
        assertOnFeedView()
    }

    @Test
    fun testVerifyIdentity() {
        // Register and Login
        loginUser(testUsername, strongPassword, rememberMe = true, registerToo = true)

        // Navigate to Settings
        composeTestRule.onNodeWithText("Settings").performClick()

        // Click Verify Identity
        composeTestRule.onNodeWithText("Verify Identity").performClick()

        // Assert Dialog appears
        composeTestRule.onNodeWithTag("verifyIdentityDialog").assertExists()

        // Enter Date
        composeTestRule.onNodeWithText("YYYY-MM-DD").performTextInput("1970-01-01")

        composeTestRule.onNodeWithText("Verify").performClick()

        // Verify Success
        // Wait for success message/alert
        composeTestRule.waitUntil(timeoutMillis = 5000) {
             composeTestRule.onAllNodesWithText("Identity verified successfully!").fetchSemanticsNodes().isNotEmpty()
        }

        // Wait until dialog disappears
        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onNodeWithTag("verifyIdentityDialog").isNotDisplayed()
        }

        // Verify "Verify Identity" button is GONE
        composeTestRule.onNodeWithTag("verifyIdentityDialog").assertDoesNotExist()
    }

    @Test
    fun testBlockAndUnblockUser() {
        // Setup: Create other user via API
        registerUserViaApi(otherTestUsername, strongPassword)
        
        // Login as main user
        loginUser(testUsername, strongPassword, rememberMe = false, registerToo = true)

        // Search by the full username, not the "other_user" prefix. Every test
        // that registers an other_user_<uuid> account leaves it in the shared
        // stub, so by the time this test runs the prefix matches many accounts —
        // and searchUsers caps results at 10 in insertion order, which can push
        // this test's (newest) account off the end of the list or below the
        // fold, so it never becomes displayed. Substring search has its own
        // coverage in testFollowAndUnfollowFromSearch.
        composeTestRule.onNodeWithText("Search for Users").performTextInput(otherTestUsername)

        composeTestRule.waitUntil(timeoutMillis = 5000) {
            composeTestRule.onNodeWithTag(otherTestUsername, useUnmergedTree = true).isDisplayed()
        }

        composeTestRule
            .onNodeWithTag(otherTestUsername, useUnmergedTree = true)
            .performClick()

        assertOnProfileView()
        
        // Initially "Block" button should be visible
        composeTestRule.onNodeWithText("Block").assertExists()
        
        // Click Block
        composeTestRule.onNodeWithText("Block").performClick()
        
        // Verify changes to "Unblock"
        composeTestRule.onNodeWithText("Unblock").assertExists()
        
        // Click Unblock
        composeTestRule.onNodeWithText("Unblock").performClick()
        
        // Verify changes back to "Block"
        composeTestRule.onNodeWithText("Block").assertExists()
    }
}
