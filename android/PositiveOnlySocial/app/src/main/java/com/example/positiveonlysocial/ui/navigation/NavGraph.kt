package com.example.positiveonlysocial.ui.navigation

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.auth.AuthenticationManager
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.fcm.PushNavigator
import com.example.positiveonlysocial.fcm.PushRegistrar
import com.example.positiveonlysocial.data.constants.Constants
import com.example.positiveonlysocial.ui.components.PolicyAgreementDialog
import android.util.Log
import kotlinx.coroutines.launch
import com.example.positiveonlysocial.models.viewmodels.FollowListMode
import com.example.positiveonlysocial.ui.auth.*
import com.example.positiveonlysocial.ui.main.*

private const val TAG = "NavGraph"

/**
 * Routes reached while signing in or out. The privacy-policy prompt and queued
 * links/notifications wait until the user has left them (issue #620).
 */
private val SIGNED_OUT_ROUTES = setOf(
    Screen.Welcome.route,
    Screen.Login.route,
    Screen.Register.route,
    Screen.CheckEmail.route,
    Screen.RequestReset.route,
    Screen.VerifyReset.route,
    Screen.ResetPassword.route,
)

@Composable
fun NavGraph(
    navController: NavHostController = rememberNavController(),
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol,
    authManager: AuthenticationManager
) {
    // Holds the reset token in memory between VerifyReset and ResetPassword screens.
    // Not passed via the nav route to avoid logging/persisting a bearer credential.
    var pendingResetToken by remember { mutableStateOf("") }

    // When the backend revokes the session (e.g. the account was banned),
    // send the user back to the welcome screen from wherever they are.
    val forcedLogout by authManager.forcedLogout.collectAsState()
    LaunchedEffect(forcedLogout) {
        // Someone already on a signed-out screen stays there: they may be signing
        // in, e.g. right after logging out of a session that had ended (#699).
        if (forcedLogout && authManager.consumeForcedLogout() &&
            navController.currentDestination?.route !in SIGNED_OUT_ROUTES
        ) {
            navController.navigate(Screen.Welcome.route) {
                // Welcome is the start destination, so popping to it
                // inclusively clears every authenticated screen.
                popUpTo(Screen.Welcome.route) { inclusive = true }
                launchSingleTop = true
            }
        }
    }

    // Something asked us to open a post: a tapped "post rejected" notification
    // (issues #342/#343), or a shared https://smiling.social/post/<id> App Link
    // parsed in MainActivity (issue #382). Only route into the authenticated
    // PostDetail once logged in: a stale request while logged out is left
    // pending (not cleared) and consumed after login — keying the effect on
    // isLoggedIn re-runs it when auth flips — instead of pushing an
    // authenticated screen from the Welcome flow.
    //
    // This is also why PostDetail carries no navDeepLink: NavHost would resolve
    // the incoming VIEW intent itself and build a back stack straight to an
    // authenticated screen, with no session behind it.
    //
    // Requests also wait while the privacy-policy re-accept prompt is open, or
    // while the backend is still being asked whether it needs to be (issue
    // #620): opening a root destination would leave the signed-in app usable
    // without an answer. Keying on the flags replays them once it's settled.
    val pendingPostId by PushNavigator.pendingPostId.collectAsState()
    val pushIsLoggedIn by authManager.isLoggedIn.collectAsState()
    val needsPrivacyPolicyAcceptance by authManager.needsPrivacyPolicyAcceptance.collectAsState()
    val isCheckingPrivacyPolicyAcceptance by authManager.isCheckingPrivacyPolicyAcceptance.collectAsState()
    val sessionToken = authManager.session.collectAsState().value?.sessionToken
    // Only once the user is actually inside the signed-in app. On a relaunch in
    // a surviving process the manager can already read "logged in" while
    // Welcome is still restoring the session; navigating away from Welcome then
    // would cancel that restore.
    val currentRoute = navController.currentBackStackEntryAsState().value?.destination?.route
    val inSignedInArea = currentRoute != null && currentRoute !in SIGNED_OUT_ROUTES
    val canOpenSignedInRequests = pushIsLoggedIn && !needsPrivacyPolicyAcceptance &&
        !isCheckingPrivacyPolicyAcceptance && inSignedInArea

    // Ask the backend whether this member already accepted the current privacy
    // policy (issue #620) — once inside the signed-in app, like the dialog, so
    // it asks with the session Welcome's restore settled on. A new session
    // token restarts it.
    LaunchedEffect(pushIsLoggedIn && inSignedInArea, isCheckingPrivacyPolicyAcceptance, sessionToken) {
        if (pushIsLoggedIn && inSignedInArea && isCheckingPrivacyPolicyAcceptance) {
            authManager.checkPrivacyPolicyAcceptance(api)
        }
    }
    LaunchedEffect(pendingPostId, canOpenSignedInRequests) {
        val postId = pendingPostId ?: return@LaunchedEffect
        if (!canOpenSignedInRequests) return@LaunchedEffect
        PushNavigator.clearRequest()
        navController.navigate(Screen.PostDetail.createRoute(postId)) {
            launchSingleTop = true
        }
    }

    // A shared https://smiling.social/profile/<username> App Link (issue #510),
    // parsed in MainActivity, held the same way until a session exists. It
    // pushes the ordinary Profile screen — the same one a search result opens —
    // so your own username lands on your own profile with Follow / Block hidden.
    // A follow notification (issue #604) arrives the same way. Every request
    // gets a fresh Profile entry, never launchSingleTop: that would reuse the
    // Profile entry on top and its ViewModel, and ProfileBody fetches only when
    // nothing is loaded yet, so a different username would show above the
    // previous person's bio, counts and posts. When that very profile is
    // already on top it is replaced rather than stacked, so an accepted follow
    // request swaps the old "private" view for the posts it unlocked without
    // leaving a duplicate behind it.
    val pendingProfileUsername by PushNavigator.pendingProfileUsername.collectAsState()
    LaunchedEffect(pendingProfileUsername, canOpenSignedInRequests) {
        val username = pendingProfileUsername ?: return@LaunchedEffect
        if (!canOpenSignedInRequests) return@LaunchedEffect
        PushNavigator.clearProfileRequest()
        val top = navController.currentBackStackEntry
        val sameProfileOnTop = top != null && top.destination.route == Screen.Profile.route &&
            top.arguments?.getString("username") == username
        navController.navigate(Screen.Profile.createRoute(username)) {
            if (sameProfileOnTop) {
                popUpTo(top!!.destination.id) { inclusive = true }
            }
        }
    }

    // A tapped follow-request notification (issue #604) opens the signed-in
    // user's incoming requests — the screen the profile's "Follow requests"
    // link opens — once a session exists, like the requests above. If that
    // screen is already open it is replaced rather than reused (popUpTo
    // inclusive, not launchSingleTop): a fresh back-stack entry gets a fresh
    // ViewModel that loads the list again, so the requester the notification
    // announced is actually on it.
    val pendingFollowRequests by PushNavigator.pendingFollowRequests.collectAsState()
    LaunchedEffect(pendingFollowRequests, canOpenSignedInRequests) {
        if (!pendingFollowRequests || !canOpenSignedInRequests) return@LaunchedEffect
        PushNavigator.clearFollowRequestsRequest()
        navController.navigate(Screen.FollowRequests.route) {
            popUpTo(Screen.FollowRequests.route) { inclusive = true }
        }
    }

    // Re-accept the terms and privacy policy on opening the app (#620). Shown here,
    // above every destination, rather than inside MainScreen, so no screen on
    // the root stack (a pushed post or profile) can sit outside it.
    //
    // Declining clears the local session first, then leaves for the login
    // screen; telling the backend is best-effort and comes last. The dialog
    // stays up, its buttons disabled, until that navigation has happened, so
    // the signed-in app is never usable in between. This scope belongs to the
    // root composable, so leaving Home doesn't cancel the backend call.
    val scope = rememberCoroutineScope()
    var isDecliningPrivacyPolicy by remember { mutableStateOf(false) }
    // Shown only inside the signed-in app, like the requests above: never over
    // Welcome or the other sign-in screens, which a still-"logged in" manager
    // can briefly sit behind on a relaunch.
    if ((pushIsLoggedIn && needsPrivacyPolicyAcceptance && inSignedInArea) || isDecliningPrivacyPolicy) {
        PolicyAgreementDialog(
            title = Constants.POLICIES_UPDATED_TITLE,
            message = Constants.POLICIES_UPDATED_INTRO,
            agreeLabel = "Accept",
            declineLabel = "Log Out",
            canDismiss = false,
            enabled = !isDecliningPrivacyPolicy,
            onAgree = {
                // Let them in at once, then record it on the backend so they
                // aren't asked again (best-effort, like logout).
                val acceptingToken = authManager.session.value?.sessionToken
                authManager.acceptPrivacyPolicy()
                if (acceptingToken != null) {
                    scope.launch { authManager.recordPrivacyPolicyAcceptance(api, acceptingToken) }
                }
            },
            onDecline = {
                isDecliningPrivacyPolicy = true
                val sessionToken = authManager.session.value?.sessionToken
                scope.launch {
                    try {
                        authManager.logout()
                        navController.navigate(Screen.Login.route) {
                            // Clear the whole back stack: Home and anything
                            // pushed above it.
                            popUpTo(navController.graph.id) { inclusive = true }
                        }
                    } finally {
                        isDecliningPrivacyPolicy = false
                    }
                    if (sessionToken != null) {
                        try {
                            val response = api.logout(sessionToken)
                            if (!response.isSuccessful) {
                                Log.w(TAG, "Backend logout failed: ${response.message()}")
                            }
                        } catch (e: Exception) {
                            Log.w(TAG, "Backend logout failed", e)
                        }
                    }
                }
            }
        )
    }

    NavHost(
        navController = navController,
        startDestination = Screen.Welcome.route
    ) {
        // Auth Flow
        composable(Screen.Welcome.route) {
            WelcomeScreen(navController, api, keychainHelper, authManager)
        }
        composable(Screen.Login.route) {
            LoginScreen(navController, api, keychainHelper, authManager)
        }
        composable(Screen.Register.route) {
            RegisterScreen(navController, api)
        }
        composable(
            route = Screen.CheckEmail.route,
            arguments = listOf(
                navArgument("email") { type = NavType.StringType },
                navArgument("membershipNumber") {
                    type = NavType.StringType
                    nullable = true
                    defaultValue = null
                }
            )
        ) { backStackEntry ->
            // The route arg is Uri-encoded by Screen.CheckEmail.createRoute and
            // decoded by the navigation library when it parses the route, so
            // this is already the plain address.
            val email = backStackEntry.arguments?.getString("email") ?: ""
            // Present only right after registration (issue #198); used to greet
            // the new member.
            val membershipNumber = backStackEntry.arguments?.getString("membershipNumber")?.toIntOrNull()
            CheckEmailScreen(navController, api, email, membershipNumber)
        }
        composable(Screen.RequestReset.route) {
            RequestResetScreen(navController, api, keychainHelper)
        }
        composable(
            route = Screen.VerifyReset.route,
            arguments = listOf(navArgument("usernameOrEmail") { type = NavType.StringType })
        ) { backStackEntry ->
            val usernameOrEmail = backStackEntry.arguments?.getString("usernameOrEmail") ?: ""
            VerifyResetScreen(navController, api, keychainHelper, usernameOrEmail,
                onVerified = { token -> pendingResetToken = token })
        }
        composable(
            route = Screen.ResetPassword.route,
            arguments = listOf(navArgument("usernameOrEmail") { type = NavType.StringType })
        ) { backStackEntry ->
            val usernameOrEmail = backStackEntry.arguments?.getString("usernameOrEmail") ?: ""
            // Check at composition time (not in a coroutine) so the branch is decided
            // synchronously — no race between the LaunchedEffect clock and the state write
            // from onVerified().  Process death / direct deep-link: token is "" → schedule
            // the redirect and render nothing.  Normal flow: token is set → render screen.
            if (pendingResetToken.isEmpty()) {
                LaunchedEffect(Unit) {
                    navController.navigate(Screen.Login.route) {
                        popUpTo(Screen.RequestReset.route) { inclusive = true }
                    }
                }
            } else {
                ResetPasswordScreen(navController, api, keychainHelper, usernameOrEmail, pendingResetToken)
            }
        }

        // Main App Flow
        composable(Screen.Home.route) {
            // Reaching Home means the user is signed in, so this reliably covers
            // the just-logged-in case for push registration (issues #342/#343).
            LaunchedEffect(Unit) { PushRegistrar.registerCurrentToken() }
            MainScreen(
                navController, api, keychainHelper, authManager,
                isLeaving = isDecliningPrivacyPolicy
            )
        }
        
        // These are reachable from MainScreen or other screens, but MainScreen handles its own bottom nav.
        // However, Profile and PostDetail are usually pushed onto the root stack (covering bottom nav).
        // So we define them here.
        
        composable(
            route = Screen.Profile.route,
            arguments = listOf(navArgument("username") { type = NavType.StringType })
        ) { backStackEntry ->
            val username = backStackEntry.arguments?.getString("username") ?: ""
            ProfileScreen(navController, api, keychainHelper, username)
        }
        
        composable(
            route = Screen.PostDetail.route,
            arguments = listOf(navArgument("postId") { type = NavType.StringType })
        ) { backStackEntry ->
            val postId = backStackEntry.arguments?.getString("postId") ?: ""
            PostDetailScreen(navController, api, keychainHelper, postId)
        }

        composable(
            route = Screen.TagFeed.route,
            arguments = listOf(navArgument("tag") { type = NavType.StringType })
        ) { backStackEntry ->
            // Uri-encoded by Screen.TagFeed.createRoute and decoded by the
            // navigation library, so this is already the plain tag (issue #379).
            val tag = backStackEntry.arguments?.getString("tag") ?: ""
            TagFeedScreen(navController, api, keychainHelper, tag)
        }

        composable(Screen.Appeals.route) {
            AppealsScreen(navController, api, keychainHelper)
        }

        composable(Screen.BlockedUsers.route) {
            BlockedUsersScreen(navController, api, keychainHelper)
        }

        // Where the account is signed in (issue #699).
        composable(Screen.SignedInDevices.route) {
            SignedInDevicesScreen(navController, api, keychainHelper)
        }

        // The push notification toggles (issue #593).
        composable(Screen.Passkeys.route) {
            PasskeysScreen(navController, api, keychainHelper)
        }
        composable(Screen.NotificationSettings.route) {
            NotificationSettingsScreen(navController, api, keychainHelper)
        }

        // Incoming follow requests for a private account (issue #96).
        composable(Screen.FollowRequests.route) {
            FollowRequestsScreen(navController, api, keychainHelper)
        }

        // Your own followers / following — only your own, since the endpoints
        // take no username (issue #8). The mode arg picks which list.
        composable(
            route = Screen.FollowList.route,
            arguments = listOf(navArgument("mode") { type = NavType.StringType })
        ) { backStackEntry ->
            val mode = FollowListMode.fromRoute(backStackEntry.arguments?.getString("mode"))
            FollowListScreen(navController, api, keychainHelper, mode)
        }
    }
}
