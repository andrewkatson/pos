package com.example.positiveonlysocial.ui.main

import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.AddBox
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.navigation.NavController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.auth.AuthenticationManager
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import androidx.compose.ui.tooling.preview.Preview
import com.example.positiveonlysocial.ui.preview.PreviewHelpers
import com.example.positiveonlysocial.ui.navigation.ProfileTabNavigator
import com.example.positiveonlysocial.ui.navigation.Screen
import com.example.positiveonlysocial.ui.theme.PositiveOnlySocialTheme

@Composable
fun MainScreen(
    rootNavController: NavController, // For navigating out of the main flow (e.g. logout)
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol,
    authManager: AuthenticationManager,
    // True while a declined privacy policy is logging the user out. Its flags
    // clear before the session does, and the tutorial mustn't slip in between.
    isLeaving: Boolean = false
) {
    val bottomNavController = rememberNavController()

    // Tapping your own username anywhere in the app selects the Profile tab
    // rather than pushing a second copy of your profile onto the root stack
    // (issue #347). The request is parked in ProfileTabNavigator because the
    // requesting screen may not even be composed alongside the bottom bar.
    val openOwnProfileRequested by ProfileTabNavigator.openOwnProfileRequested.collectAsState()
    LaunchedEffect(openOwnProfileRequested) {
        if (openOwnProfileRequested) {
            ProfileTabNavigator.clearRequest()
            bottomNavController.navigate(Screen.Home.route) { launchSingleTop = true }
        }
    }

    // The optional opening tutorial (issue #589): offered to a brand-new member
    // here, and started again from Settings. Null while it isn't showing.
    val context = LocalContext.current
    val tutorialStore = remember(context) { TutorialStore(context) }
    var tutorialPosition by rememberSaveable { mutableStateOf<Int?>(null) }
    val userId = authManager.session.collectAsState().value?.userId
    LaunchedEffect(userId) {
        if (tutorialPosition == null && tutorialStore.isPending(userId)) tutorialPosition = TUTORIAL_OFFER
    }

    fun showTab(route: String) {
        bottomNavController.navigate(route) {
            // Keep the tour's tabs off the back stack: back leaves for Profile.
            // Profile itself is rebuilt, so it shows the member's own profile
            // rather than a search they had left open there.
            popUpTo(Screen.Home.route) { inclusive = route == Screen.Home.route }
            launchSingleTop = true
        }
    }

    fun moveTutorial(step: Int) {
        tutorialStore.clearPending(userId)
        tutorialPosition = step
        showTab(TUTORIAL_STEPS[step].route)
    }

    fun closeTutorial() {
        tutorialStore.clearPending(userId)
        tutorialPosition = null
    }

    // Waits for the privacy-policy check (issue #620) to settle, so the two
    // dialogs never stack.
    val needsPrivacyPolicy by authManager.needsPrivacyPolicyAcceptance.collectAsState()
    val isCheckingPrivacyPolicy by authManager.isCheckingPrivacyPolicyAcceptance.collectAsState()

    PositiveOnlySocialTheme {
        tutorialPosition?.takeIf { !needsPrivacyPolicy && !isCheckingPrivacyPolicy && !isLeaving }?.let { position ->
            Tutorial(
                position = position,
                onMove = ::moveTutorial,
                onSkip = ::closeTutorial,
                onFinish = {
                    // Back to where the app opens. Skipping instead leaves the
                    // user on whichever tab they had reached.
                    closeTutorial()
                    showTab(Screen.Home.route)
                }
            )
        }

        Scaffold(
            bottomBar = {
                NavigationBar {
                    val currentRoute = bottomNavController.currentBackStackEntryAsState().value?.destination?.route
                    
                    // The first destination is the signed-in user's own profile,
                    // so it's always one tap away (issue #347).
                    NavigationBarItem(
                        icon = { Icon(Icons.Default.Person, contentDescription = "Profile") },
                        label = { Text("Profile") },
                        selected = currentRoute == Screen.Home.route,
                        onClick = { bottomNavController.navigate(Screen.Home.route) }
                    )
                    NavigationBarItem(
                        icon = { Icon(Icons.Default.List, contentDescription = "Feed") },
                        label = { Text("Feed") },
                        selected = currentRoute == Screen.Feed.route,
                        onClick = { bottomNavController.navigate(Screen.Feed.route) }
                    )
                    NavigationBarItem(
                        icon = { Icon(Icons.Default.AddBox, contentDescription = "Post") },
                        label = { Text("Post") },
                        selected = currentRoute == Screen.NewPost.route,
                        onClick = { bottomNavController.navigate(Screen.NewPost.route) }
                    )
                    NavigationBarItem(
                        icon = { Icon(Icons.Default.Settings, contentDescription = "Settings") },
                        label = { Text("Settings") },
                        selected = currentRoute == Screen.Settings.route,
                        onClick = { bottomNavController.navigate(Screen.Settings.route) }
                    )
                }
            }
        ) { innerPadding ->
            NavHost(
                navController = bottomNavController,
                startDestination = Screen.Home.route,
                modifier = Modifier.padding(innerPadding)
            ) {
                composable(Screen.Home.route) {
                    HomeScreen(rootNavController, api, keychainHelper)
                }
                composable(Screen.Feed.route) {
                    FeedScreen(rootNavController, api, keychainHelper)
                }
                composable(Screen.NewPost.route) {
                    NewPostScreen(bottomNavController, api, keychainHelper)
                }
                composable(Screen.Settings.route) {
                    SettingsScreen(
                        rootNavController, api, keychainHelper, authManager,
                        onStartTutorial = { moveTutorial(0) }
                    )
                }
            }
        }
    }
}

// Helper to observe current back stack entry
@Composable
fun androidx.navigation.NavController.currentBackStackEntryAsState(): State<androidx.navigation.NavBackStackEntry?> {
    val currentNavBackStackEntry = remember { mutableStateOf(currentBackStackEntry) }
    DisposableEffect(this) {
        val listener = androidx.navigation.NavController.OnDestinationChangedListener { controller, _, _ ->
            currentNavBackStackEntry.value = controller.currentBackStackEntry
        }
        addOnDestinationChangedListener(listener)
        onDispose {
            removeOnDestinationChangedListener(listener)
        }
    }
    return currentNavBackStackEntry
}

@Preview(showBackground = true)
@Composable
fun MainScreenPreview() {
    MainScreen(
        rootNavController = rememberNavController(),
        api = PreviewHelpers.mockApi,
        keychainHelper = PreviewHelpers.mockKeychainHelper,
        authManager = PreviewHelpers.mockAuthManager
    )
}
