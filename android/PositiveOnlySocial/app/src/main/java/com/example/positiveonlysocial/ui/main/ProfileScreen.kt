package com.example.positiveonlysocial.ui.main

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.MoreHoriz
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.FollowCategory
import com.example.positiveonlysocial.data.constants.Constants
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.ui.components.ConfettiOverlay
import com.example.positiveonlysocial.ui.components.FEED_END_BANNER_KEY
import com.example.positiveonlysocial.ui.components.FeedEndBanner
import com.example.positiveonlysocial.ui.components.FeedEndMessage
import com.example.positiveonlysocial.ui.components.rememberEndOfListCelebration
import com.example.positiveonlysocial.ui.components.CharacterCounter
import com.example.positiveonlysocial.ui.components.isWithinLength
import com.example.positiveonlysocial.models.viewmodels.FollowListMode
import com.example.positiveonlysocial.models.viewmodels.ProfileViewModel
import com.example.positiveonlysocial.models.viewmodels.ProfileViewModelFactory
import com.example.positiveonlysocial.ui.navigation.Screen
import com.example.positiveonlysocial.ui.theme.PositiveOnlySocialTheme
import com.example.positiveonlysocial.util.ShareLinks
import androidx.compose.ui.tooling.preview.Preview
import androidx.navigation.compose.rememberNavController
import com.example.positiveonlysocial.ui.preview.PreviewHelpers
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ProfileScreen(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol,
    username: String
) {
    PositiveOnlySocialTheme {
        // Top bar carries the username as the title (like iOS's navigationTitle)
        // and a back button, since this screen is always pushed onto the root
        // nav stack with no other way back (issue #260). The app bar lives here
        // rather than in ProfileBody because the bottom-nav Profile tab renders
        // the same body with no back arrow (issue #347).
        Scaffold(
            topBar = {
                TopAppBar(
                    title = { Text(username) },
                    navigationIcon = {
                        IconButton(onClick = { navController.popBackStack() }) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                        }
                    }
                )
            }
        ) { padding ->
            ProfileBody(
                navController = navController,
                api = api,
                keychainHelper = keychainHelper,
                username = username,
                modifier = Modifier.padding(padding)
            )
        }
    }
}

/**
 * A user's profile: the Posts / Followers / Following stats, the Follow and Block
 * actions (hidden on your own profile), and their post grid with in-place like /
 * report / retract-report / delete controls (issue #267).
 *
 * Shared by the root-stack [ProfileScreen] — anyone's profile, pushed with a back
 * arrow — and by the bottom-nav Profile tab, which shows the signed-in user's own
 * profile and must not show a back arrow (issue #347). The app bar is therefore
 * the caller's responsibility, not part of this body.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ProfileBody(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol,
    username: String,
    modifier: Modifier = Modifier
) {
    val viewModel: ProfileViewModel = viewModel(
        factory = ProfileViewModelFactory(api, keychainHelper)
    )

    val userPosts by viewModel.userPosts.collectAsState()
    val profileDetails by viewModel.profileDetails.collectAsState()
    val isFollowing by viewModel.isFollowing.collectAsState()
    val isLoading by viewModel.isLoading.collectAsState()
    val isRefreshing by viewModel.isRefreshing.collectAsState()
    val isOwnProfile by viewModel.isOwnProfile.collectAsState()
    // The "you finished!" banner and confetti at the end of the grid (issue #528).
    val reachedEnd by viewModel.reachedEnd.collectAsState()
    val gridState = rememberLazyGridState()
    val celebration = rememberEndOfListCelebration(reachedEnd, gridState)
    // A private account the viewer doesn't follow (issue #96): no stats, and a
    // "this account is private" note in place of the grid.
    val isLocked = ProfileViewModel.isLocked(profileDetails, isOwnProfile, isFollowing)
    // Counts also stay hidden while an unfollow or block waits for the server
    // to say whether the viewer can still see them.
    val awaitingRevalidation by viewModel.awaitingRevalidation.collectAsState()
    val hideStats = isLocked || awaitingRevalidation
    val followRequestPending = profileDetails?.followRequestPending == true
    val isPhotoBusy by viewModel.isPhotoBusy.collectAsState()
    val photoErrorMessage by viewModel.photoErrorMessage.collectAsState()
    val reviewNotice by viewModel.reviewNotice.collectAsState()
    val isBioBusy by viewModel.isBioBusy.collectAsState()
    val bioErrorMessage by viewModel.bioErrorMessage.collectAsState()

    // Whether the owner's bio editor dialog is open (issue #380).
    var showBioEditor by rememberSaveable { mutableStateOf(false) }

    // Mood (issue #628): its editor dialog and in-flight / error state.
    val isMoodBusy by viewModel.isMoodBusy.collectAsState()
    val moodErrorMessage by viewModel.moodErrorMessage.collectAsState()
    var showMoodEditor by rememberSaveable { mutableStateOf(false) }

    // Which of the two the owner asked to delete, while its confirmation is
    // open (issue #673).
    var deleteTarget by rememberSaveable { mutableStateOf<ProfileTextField?>(null) }

    // Whether the profile's options menu (Share Profile, issue #510) is open.
    var showProfileMenu by remember { mutableStateOf(false) }

    // Reporting this account (issue #602), from the options menu.
    val isAccountReported by viewModel.isAccountReported.collectAsState()
    val accountReportReason by viewModel.accountReportReason.collectAsState()
    val reportErrorMessage by viewModel.reportErrorMessage.collectAsState()
    val isAccountReportBusy by viewModel.isAccountReportBusy.collectAsState()
    var showReportAccountDialog by remember { mutableStateOf(false) }
    var showRetractAccountReportDialog by remember { mutableStateOf(false) }

    if (showReportAccountDialog) {
        ReportDialog(
            onDismiss = { showReportAccountDialog = false },
            onSubmit = { reason -> viewModel.reportAccount(username, reason) }
        )
    }
    if (showRetractAccountReportDialog) {
        RetractReportDialog(
            reason = accountReportReason ?: "",
            onDismiss = { showRetractAccountReportDialog = false },
            onRetract = { viewModel.retractAccountReport(username) }
        )
    }
    reportErrorMessage?.let { message ->
        AlertDialog(
            onDismissRequest = { viewModel.clearReportError() },
            title = { Text("Report") },
            text = { Text(message) },
            confirmButton = {
                TextButton(onClick = { viewModel.clearReportError() }) { Text("OK") }
            },
            modifier = Modifier.testTag("reportAccountError")
        )
    }

    val postActions = viewModel.postActions
    val currentUsername by postActions.currentUsername.collectAsState()
    // Which post's action menu is open, collected once here rather than in every
    // grid tile's PostActionMenu.
    val postForAction by postActions.postForAction.collectAsState()

    // Own profile-photo controls (issue #7). Picking a photo reuses the same
    // system picker as NewPostScreen; the bytes are read here (it needs a
    // Context) and handed to the view model, which uploads them via the presigned
    // post-image pipeline and calls setProfilePhoto.
    val context = LocalContext.current
    val photoScope = rememberCoroutineScope()
    val photoPickerLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.PickVisualMedia(),
        onResult = { uri ->
            if (uri != null) {
                photoScope.launch {
                    val bytes = try {
                        withContext(Dispatchers.IO) {
                            context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                        }
                    } catch (e: Exception) {
                        android.util.Log.e("ProfileScreen", "Failed to read picked profile photo $uri", e)
                        null
                    }
                    if (bytes != null) {
                        viewModel.setProfilePhoto(username, bytes)
                    } else {
                        // A null stream / SecurityException (e.g. a lapsed picker
                        // grant) must not look like the button silently did nothing.
                        viewModel.onProfilePhotoReadFailed()
                    }
                }
            }
        }
    )

    // Surfaces the outcome when one of your posts' async review (#282) resolves
    // to a rejection while this grid is visible. Only your own posts carry a
    // status, so this never fires on someone else's profile.
    reviewNotice?.let { notice ->
        AlertDialog(
            onDismissRequest = { viewModel.dismissReviewNotice() },
            title = { Text("Post Review") },
            text = { Text(notice) },
            confirmButton = {
                TextButton(
                    onClick = { viewModel.dismissReviewNotice() },
                    modifier = Modifier.testTag("OkButtonReviewNotice")
                ) { Text("OK") }
            }
        )
    }

    // The owner's bio editor (issue #380). A plain multi-line field with the
    // shared character counter, gated by the same length cap the backend
    // enforces. Saving is synchronous: a non-positive bio is rejected inline
    // (bioErrorMessage) and the dialog stays open so the user can revise; a
    // blank value clears the bio.
    if (showBioEditor) {
        var bioDraft by rememberSaveable(showBioEditor) {
            mutableStateOf(profileDetails?.bio ?: "")
        }
        AlertDialog(
            onDismissRequest = {
                if (!isBioBusy) {
                    showBioEditor = false
                    viewModel.clearBioError()
                }
            },
            title = { Text("Your Bio") },
            text = {
                Column {
                    OutlinedTextField(
                        value = bioDraft,
                        onValueChange = { bioDraft = it },
                        placeholder = { Text("Tell people a little about yourself") },
                        enabled = !isBioBusy,
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(min = 100.dp)
                            .testTag("BioTextField")
                    )
                    CharacterCounter(text = bioDraft, max = Constants.MAX_BIO_LENGTH)
                    bioErrorMessage?.let { error ->
                        Text(
                            text = error,
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.testTag("BioError")
                        )
                    }
                }
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        viewModel.updateBio(bioDraft) { showBioEditor = false }
                    },
                    enabled = !isBioBusy && isWithinLength(bioDraft, Constants.MAX_BIO_LENGTH),
                    modifier = Modifier.testTag("SaveBioButton")
                ) { Text("Save") }
            },
            dismissButton = {
                TextButton(
                    onClick = {
                        showBioEditor = false
                        viewModel.clearBioError()
                    },
                    enabled = !isBioBusy
                ) { Text("Cancel") }
            }
        )
    }

    // The owner's mood editor (issue #628).
    if (showMoodEditor) {
        MoodEditorDialog(
            currentMood = profileDetails?.mood ?: "",
            isBusy = isMoodBusy,
            errorMessage = moodErrorMessage,
            onSave = { mood -> viewModel.updateMood(mood) { showMoodEditor = false } },
            onDismiss = {
                showMoodEditor = false
                viewModel.clearMoodError()
            }
        )
    }

    // Deleting is a save of a blank value. The dialog stays open until it
    // succeeds, so a failure shows in place.
    when (deleteTarget) {
        ProfileTextField.BIO -> DeleteProfileTextDialog(
            name = "Bio",
            isBusy = isBioBusy,
            errorMessage = bioErrorMessage,
            onDelete = { viewModel.updateBio("") { deleteTarget = null } },
            onDismiss = {
                deleteTarget = null
                viewModel.clearBioError()
            }
        )
        ProfileTextField.MOOD -> DeleteProfileTextDialog(
            name = "Mood",
            isBusy = isMoodBusy,
            errorMessage = moodErrorMessage,
            onDelete = { viewModel.updateMood("") { deleteTarget = null } },
            onDismiss = {
                deleteTarget = null
                viewModel.clearMoodError()
            }
        )
        null -> Unit
    }

    LaunchedEffect(username) {
        // Only the Profile tab's name ever changes under a live model: it follows
        // the signed-in account's renames (issue #594). Unless the model already
        // moved onto the new name (a confirmed rename), what it holds may be the
        // old name's new owner's, so load afresh.
        if (viewModel.hasLoadedOtherThan(username)) {
            viewModel.retarget(username)
            return@LaunchedEffect
        }
        if (userPosts.isEmpty()) {
            viewModel.fetchUserPosts(username)
        }
        if (profileDetails == null) {
            viewModel.fetchProfile(username)
        }
    }

    // A Box so the end-of-grid confetti (issue #528) falls across the whole
    // profile, header included, not just the grid.
    Box(modifier = modifier.fillMaxSize()) {
        Column(modifier = Modifier.fillMaxSize()) {
            // Header
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(16.dp),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                // The profile's options menu (issue #510), at the top-right of the
                // header where the post rows keep theirs. It lives in the body rather
                // than the app bar so both containers — the pushed ProfileScreen and
                // the bottom-nav Profile tab, which has no app bar — get it from one
                // implementation. Share is offered on every profile, your own and
                // everyone else's, since the link needs no session to open.
                Box(modifier = Modifier.fillMaxWidth()) {
                    // The inner Box is what the dropdown anchors to, so the menu opens
                    // next to the button the user tapped (issue #477).
                    Box(modifier = Modifier.align(Alignment.TopEnd)) {
                        IconButton(
                            onClick = { showProfileMenu = true },
                            modifier = Modifier.testTag("profileOptionsButton")
                        ) {
                            Icon(Icons.Default.MoreHoriz, contentDescription = "Profile options")
                        }
                        DropdownMenu(
                            expanded = showProfileMenu,
                            onDismissRequest = { showProfileMenu = false }
                        ) {
                            DropdownMenuItem(
                                text = { Text("Share Profile") },
                                onClick = {
                                    showProfileMenu = false
                                    ShareLinks.shareText(context, ShareLinks.profileUrl(username))
                                },
                                modifier = Modifier.testTag("shareProfileMenuItem")
                            )
                            // Add / edit / delete your own bio and mood (issue
                            // #673), once the profile says which are set.
                            if (isOwnProfile && profileDetails != null) {
                                val hasBio = !profileDetails?.bio.isNullOrEmpty()
                                val hasMood = !profileDetails?.mood.isNullOrEmpty()
                                DropdownMenuItem(
                                    text = { Text(if (hasBio) "Edit Bio" else "Add Bio") },
                                    onClick = {
                                        showProfileMenu = false
                                        viewModel.clearBioError()
                                        showBioEditor = true
                                    },
                                    modifier = Modifier.testTag("editBioMenuItem")
                                )
                                if (hasBio) {
                                    DropdownMenuItem(
                                        text = { Text("Delete Bio", color = MaterialTheme.colorScheme.error) },
                                        onClick = {
                                            showProfileMenu = false
                                            viewModel.clearBioError()
                                            deleteTarget = ProfileTextField.BIO
                                        },
                                        modifier = Modifier.testTag("deleteBioMenuItem")
                                    )
                                }
                                DropdownMenuItem(
                                    text = { Text(if (hasMood) "Edit Mood" else "Add Mood") },
                                    onClick = {
                                        showProfileMenu = false
                                        viewModel.clearMoodError()
                                        showMoodEditor = true
                                    },
                                    modifier = Modifier.testTag("editMoodMenuItem")
                                )
                                if (hasMood) {
                                    DropdownMenuItem(
                                        text = { Text("Delete Mood", color = MaterialTheme.colorScheme.error) },
                                        onClick = {
                                            showProfileMenu = false
                                            viewModel.clearMoodError()
                                            deleteTarget = ProfileTextField.MOOD
                                        },
                                        modifier = Modifier.testTag("deleteMoodMenuItem")
                                    )
                                }
                            }
                            // Report / Retract Report for anyone's account but
                            // your own (issue #602).
                            if (!isOwnProfile) {
                                if (isAccountReported) {
                                    DropdownMenuItem(
                                        text = { Text("Retract Report") },
                                        onClick = {
                                            showProfileMenu = false
                                            showRetractAccountReportDialog = true
                                        },
                                        // Disabled while a report or retraction
                                        // is still in flight, so they never overlap.
                                        enabled = !isAccountReportBusy,
                                        modifier = Modifier.testTag("retractReportAccountMenuItem")
                                    )
                                } else {
                                    DropdownMenuItem(
                                        text = { Text("Report Account", color = MaterialTheme.colorScheme.error) },
                                        onClick = {
                                            showProfileMenu = false
                                            showReportAccountDialog = true
                                        },
                                        enabled = !isAccountReportBusy,
                                        modifier = Modifier.testTag("reportAccountMenuItem")
                                    )
                                }
                            }
                        }
                    }
                }

                // Large header avatar (issue #7). The owner previews their own
                // not-yet-approved upload immediately; everyone else (and the owner
                // once approved) sees the live photo.
                val pendingAvatar = if (isOwnProfile) profileDetails?.pendingProfileImageUrl else null
                ProfileAvatar(
                    imageUrl = pendingAvatar ?: profileDetails?.profileImageUrl,
                    // Fall back to the previously approved photo, not the pending URL,
                    // so a failed pending preview still shows the live avatar (which
                    // stays visible while a new upload is under review) instead of the
                    // placeholder.
                    originalImageUrl = profileDetails?.profileImageOriginalUrl,
                    // Decorative: the username is shown right here in the header, so a
                    // contentDescription would make TalkBack announce it twice (the
                    // website uses alt="" and iOS accessibilityHidden for the same).
                    contentDescription = null,
                    size = 96.dp,
                    // The hash describes the *approved* photo, so it is withheld
                    // while the owner previews a pending upload: blurring in the old
                    // picture behind the new one would just read as a glitch.
                    blurHash = if (pendingAvatar != null) null else profileDetails?.profileImageBlurHash
                )

                // A lock under the avatar marks a private account (issue #96).
                if (profileDetails?.isPrivate == true) {
                    Spacer(modifier = Modifier.height(4.dp))
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier.testTag("PrivateAccountBadge")
                    ) {
                        Icon(
                            Icons.Filled.Lock,
                            contentDescription = null,
                            modifier = Modifier.size(14.dp),
                            tint = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Spacer(modifier = Modifier.width(4.dp))
                        Text(
                            "Private account",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }

                // The mood (issue #628), shown to everyone under the avatar — the
                // username itself is the top-bar title.
                val mood = profileDetails?.mood ?: ""
                if (mood.isNotEmpty()) {
                    Spacer(modifier = Modifier.height(6.dp))
                    Surface(
                        shape = RoundedCornerShape(50),
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        modifier = Modifier.testTag("ProfileMood")
                    ) {
                        Text(
                            text = mood,
                            style = MaterialTheme.typography.bodyMedium,
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp)
                        )
                    }
                }

                // The owner's incoming follow requests (issue #96), offered while the
                // account is private or anyone is still waiting.
                val followRequestCount = profileDetails?.followRequestCount ?: 0
                if (isOwnProfile && (profileDetails?.isPrivate == true || followRequestCount > 0)) {
                    TextButton(
                        onClick = { navController.navigate(Screen.FollowRequests.route) },
                        modifier = Modifier.testTag("FollowRequestsLink")
                    ) {
                        Text(if (followRequestCount > 0) "Follow Requests ($followRequestCount)" else "Follow Requests")
                    }
                }

                // Own-profile photo controls: add/change and remove, plus the
                // pending/rejected review status.
                if (isOwnProfile) {
                    Spacer(modifier = Modifier.height(12.dp))
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        OutlinedButton(
                            onClick = {
                                photoPickerLauncher.launch(
                                    PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)
                                )
                            },
                            enabled = !isPhotoBusy,
                            modifier = Modifier.testTag("setProfilePhotoButton")
                        ) {
                            // A pending first upload (no live photo yet) still counts
                            // as "has a photo" so the label matches the Remove button.
                            val hasPhoto = profileDetails?.profileImageUrl != null ||
                                profileDetails?.pendingProfileImageUrl != null
                            Text(if (hasPhoto) "Change photo" else "Add photo")
                        }
                        if (profileDetails?.profileImageUrl != null || profileDetails?.pendingProfileImageUrl != null) {
                            OutlinedButton(
                                onClick = { viewModel.removeProfilePhoto(username) },
                                enabled = !isPhotoBusy,
                                modifier = Modifier.testTag("removeProfilePhotoButton")
                            ) {
                                Text("Remove")
                            }
                        }
                    }
                    if (isPhotoBusy) {
                        Spacer(modifier = Modifier.height(8.dp))
                        CircularProgressIndicator(modifier = Modifier.size(24.dp))
                    } else if (photoErrorMessage != null) {
                        Spacer(modifier = Modifier.height(8.dp))
                        Text(
                            text = photoErrorMessage!!,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error,
                            modifier = Modifier.testTag("ProfilePhotoError")
                        )
                    } else {
                        val statusText = when (profileDetails?.profileImageStatus) {
                            "pending" -> "Your new photo is being reviewed."
                            "rejected" -> "Your last photo wasn't approved — try another."
                            else -> null
                        }
                        statusText?.let {
                            Spacer(modifier = Modifier.height(8.dp))
                            Text(
                                text = it,
                                style = MaterialTheme.typography.bodySmall,
                                color = Color.Gray
                            )
                        }
                    }
                }

                Spacer(modifier = Modifier.height(16.dp))

                // The backend zeroes a locked profile's counts (issue #96), so hide
                // the row rather than show zeros.
                if (!hideStats) Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceEvenly
                ) {
                    // The backend's authoritative post_count, not the loaded-grid
                    // size: the grid is paginated, so its size is only the posts
                    // fetched so far — a new post pushes the oldest off the first
                    // page and the size never moves (issue #437). Falls back to the
                    // grid size only until profile details load.
                    StatItem(
                        count = profileDetails?.postCount ?: userPosts.size,
                        label = "Posts",
                        modifier = Modifier.testTag("tag_Posts")
                    )
                    // Only your own follow lists are viewable, so the counts tap
                    // through on your own profile and are plain stats on anyone
                    // else's (issue #8).
                    StatItem(
                        count = profileDetails?.followerCount ?: 0, label = "Followers",
                        modifier = Modifier
                            .testTag("tag_Followers")
                            .then(
                                if (isOwnProfile) Modifier.clickable {
                                    navController.navigate(Screen.FollowList.createRoute(FollowListMode.FOLLOWERS.route))
                                } else Modifier
                            ),
                    )
                    StatItem(
                        count = profileDetails?.followingCount ?: 0, label = "Following",
                        modifier = Modifier
                            .testTag("tag_Following")
                            .then(
                                if (isOwnProfile) Modifier.clickable {
                                    navController.navigate(Screen.FollowList.createRoute(FollowListMode.FOLLOWING.route))
                                } else Modifier
                            ),
                    )
                }

                // The user's join number (issue #198), shown on every profile —
                // your own and everyone else's.
                profileDetails?.membershipNumber?.let { number ->
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(
                        text = "🎉 Member #$number",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.testTag("MembershipNumber")
                    )
                }

                // The user's bio (issue #380), shown to everyone when set. The owner
                // changes it from the options menu above.
                val bio = profileDetails?.bio ?: ""
                if (bio.isNotEmpty()) {
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(
                        text = bio,
                        style = MaterialTheme.typography.bodyMedium,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.testTag("ProfileBio")
                    )
                } else if (isOwnProfile) {
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(
                        text = "You haven't added a bio yet.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }

                Spacer(modifier = Modifier.height(16.dp))

                if (!isOwnProfile) {
                    val isFollowBusy by viewModel.isFollowBusy.collectAsState()
                    Button(
                        onClick = { viewModel.toggleFollow(username) },
                        // Disabled while a follow / cancel call is in flight (issue #96).
                        enabled = !isFollowBusy,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (isFollowing || followRequestPending) MaterialTheme.colorScheme.secondary
                                else MaterialTheme.colorScheme.primary
                        ),
                        modifier = Modifier
                            .fillMaxWidth()
                            .testTag("FollowButton")
                    ) {
                        // "Requested" while a follow request to a private account is
                        // pending (issue #96); tapping it cancels the request.
                        Text(
                            when {
                                isFollowing -> "Following"
                                followRequestPending -> "Requested"
                                else -> "Follow"
                            }
                        )
                    }

                    // Relationship category, shown once you follow (issue #392).
                    if (isFollowing) {
                        val followCategory by viewModel.followCategory.collectAsState()
                        var categoryMenuExpanded by remember { mutableStateOf(false) }
                        Spacer(modifier = Modifier.height(8.dp))
                        Box(modifier = Modifier.fillMaxWidth()) {
                            OutlinedButton(
                                onClick = { categoryMenuExpanded = true },
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .testTag("RelationshipCategoryPicker")
                            ) {
                                Text("Relationship: ${followCategory.displayName}")
                            }
                            DropdownMenu(
                                expanded = categoryMenuExpanded,
                                onDismissRequest = { categoryMenuExpanded = false }
                            ) {
                                FollowCategory.entries.forEach { category ->
                                    DropdownMenuItem(
                                        text = { Text(category.displayName) },
                                        onClick = {
                                            viewModel.changeCategory(username, category)
                                            categoryMenuExpanded = false
                                        }
                                    )
                                }
                            }
                        }
                    }

                    Spacer(modifier = Modifier.height(8.dp))

                    val isBlocked by viewModel.isBlocked.collectAsState()

                    Button(
                        onClick = { viewModel.toggleBlock(username) },
                        modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (isBlocked) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.surfaceVariant,
                            contentColor = if (isBlocked) MaterialTheme.colorScheme.onError else MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    ) {
                        Text(if (isBlocked) "Unblock" else "Block")
                    }
                }
            }

            Divider()

            if (isLoading && userPosts.isEmpty()) {
                Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator()
                }
            } else {
                // Pull-to-refresh reloads the newest posts/details from the backend.
                // It wraps both the empty state and the grid so the user can always
                // pull to retry — even when the profile currently has no posts.
                PullToRefreshBox(
                    isRefreshing = isRefreshing,
                    onRefresh = { viewModel.refreshProfile(username) },
                    modifier = Modifier.fillMaxSize()
                ) {
                    if (isLocked) {
                        // A private account the viewer doesn't follow (issue #96).
                        // Scrollable so pull-to-refresh still works.
                        Column(
                            modifier = Modifier
                                .fillMaxSize()
                                .verticalScroll(rememberScrollState())
                                .padding(horizontal = 16.dp)
                                .testTag("PrivateAccountNotice"),
                            horizontalAlignment = Alignment.CenterHorizontally
                        ) {
                            Spacer(modifier = Modifier.height(48.dp))
                            Icon(Icons.Filled.Lock, contentDescription = null)
                            Spacer(modifier = Modifier.height(8.dp))
                            Text("This account is private", fontWeight = FontWeight.Bold)
                            Spacer(modifier = Modifier.height(4.dp))
                            Text(
                                if (followRequestPending) "Once $username approves your request, you'll see their posts."
                                else "Follow $username to see their posts.",
                                textAlign = TextAlign.Center,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    } else if (userPosts.isEmpty()) {
                        // Scrollable so the pull-to-refresh gesture works with no posts.
                        Column(
                            modifier = Modifier
                                .fillMaxSize()
                                .verticalScroll(rememberScrollState()),
                            horizontalAlignment = Alignment.CenterHorizontally
                        ) {
                            Spacer(modifier = Modifier.height(48.dp))
                            Text(
                                if (isOwnProfile) "You haven't posted anything yet."
                                else "$username hasn't posted anything yet."
                            )
                        }
                    } else {
                        // The grid backing shows through the 1dp gaps and contentPadding,
                        // and behind any empty slots in a partial last row. Use the theme
                        // background — the Scaffold's default container color — so those
                        // empties truly match the screen behind the grid in both light and
                        // dark mode instead of painting black boxes next to posts (#415).
                        LazyVerticalGrid(
                            columns = GridCells.Fixed(3),
                            state = gridState,
                            modifier = Modifier
                                .fillMaxSize()
                                .background(MaterialTheme.colorScheme.background),
                            contentPadding = PaddingValues(1.dp),
                            horizontalArrangement = Arrangement.spacedBy(1.dp),
                            verticalArrangement = Arrangement.spacedBy(1.dp)
                        ) {
                            items(userPosts) { post ->
                                // The action bar sits below the tile rather than over
                                // it, so it can't swallow the tap that opens the post.
                                Column(modifier = Modifier.background(MaterialTheme.colorScheme.surface)) {
                                    Box {
                                        PostImageWithFallback(
                                            post = post,
                                            modifier = Modifier
                                                .fillMaxWidth()
                                                .aspectRatio(1f)
                                                .clickable {
                                                    navController.navigate(Screen.PostDetail.createRoute(post.postIdentifier))
                                                }
                                        )
                                        // Author-only classification state (#282): "In
                                        // review" while the async classifier runs, or
                                        // the appeal hint on a rejection. Only your own
                                        // posts ever carry a status, so this is simply
                                        // absent on someone else's profile.
                                        statusBadgeLabel(post.status)?.let { badge ->
                                            Text(
                                                text = badge,
                                                color = Color.White,
                                                style = MaterialTheme.typography.labelSmall,
                                                textAlign = TextAlign.Center,
                                                modifier = Modifier
                                                    .align(Alignment.BottomCenter)
                                                    .fillMaxWidth()
                                                    .background(Color.Black.copy(alpha = 0.72f))
                                                    .padding(vertical = 2.dp)
                                                    .testTag("PostStatusBadge")
                                            )
                                        }
                                    }
                                    PostActionBar(
                                        post = post,
                                        isOwnPost = currentUsername != null && postActions.isOwnPost(post),
                                        onToggleLike = { postActions.toggleLike(post) },
                                        onOpenMenu = { postActions.setPostForAction(post) },
                                        compact = true,
                                        onOpenLikes = { postActions.setPostForLikes(post) },
                                        menu = {
                                            PostActionMenu(
                                                postActions,
                                                post,
                                                expanded = postForAction?.postIdentifier ==
                                                    post.postIdentifier,
                                                isOwn = currentUsername != null && postActions.isOwnPost(post)
                                            )
                                        }
                                    )
                                }

                                if (post == userPosts.lastOrNull()) {
                                    LaunchedEffect(Unit) {
                                        viewModel.fetchUserPosts(username)
                                    }
                                }
                            }

                            if (reachedEnd) {
                                item(key = FEED_END_BANNER_KEY, span = { GridItemSpan(maxLineSpan) }) {
                                    FeedEndBanner(
                                        if (isOwnProfile) FeedEndMessage.OWN_PROFILE
                                        else FeedEndMessage.profile(username),
                                        modifier = Modifier.padding(horizontal = 16.dp)
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }

        ConfettiOverlay(celebration)
    }

    // One set of confirmations for the whole grid.
    PostActionDialogs(postActions, navController)
}

@Composable
fun StatItem(count: Int, label: String, modifier: Modifier) {
    Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = modifier) {
        Text(text = count.toString(), fontWeight = FontWeight.Bold)
        Text(text = label, style = MaterialTheme.typography.bodySmall)
    }
}

@Preview(showBackground = true)
@Composable
fun ProfileScreenPreview() {
    ProfileScreen(
        navController = rememberNavController(),
        api = PreviewHelpers.mockApi,
        keychainHelper = PreviewHelpers.mockKeychainHelper,
        username = "mockuser"
    )
}

/** Overlay label for the author's own pending/rejected grid tiles (#282). */
private fun statusBadgeLabel(status: String?): String? = when (status) {
    "pending" -> "In review"
    "rejected" -> "Hidden — you can appeal"
    else -> null
}

/** The owner's own text fields that the options menu can delete (issue #673). */
private enum class ProfileTextField { BIO, MOOD }

/** Confirms deleting the owner's bio or mood (issue #673); a failure shows inline. */
@Composable
private fun DeleteProfileTextDialog(
    name: String,
    isBusy: Boolean,
    errorMessage: String?,
    onDelete: () -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = { if (!isBusy) onDismiss() },
        title = { Text("Delete $name?") },
        text = {
            Column {
                Text("Your ${name.lowercase()} will be removed from your profile.")
                errorMessage?.let { error ->
                    Text(
                        text = error,
                        color = MaterialTheme.colorScheme.error,
                        style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.testTag("Delete${name}Error")
                    )
                }
            }
        },
        confirmButton = {
            TextButton(
                onClick = onDelete,
                enabled = !isBusy,
                modifier = Modifier.testTag("ConfirmDelete${name}Button")
            ) { Text("Delete", color = MaterialTheme.colorScheme.error) }
        },
        dismissButton = {
            TextButton(onClick = onDismiss, enabled = !isBusy) { Text("Cancel") }
        }
    )
}

/**
 * The owner's mood editor (issue #628): pick a preset chip or write your own.
 * Picking a preset fills the text field, so it can be tweaked before saving.
 * Free text is held to the backend's length cap and moderated server-side like
 * a bio, so a rejection shows inline and the dialog stays open.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun MoodEditorDialog(
    currentMood: String,
    isBusy: Boolean,
    errorMessage: String?,
    onSave: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    var draft by rememberSaveable { mutableStateOf(currentMood) }
    val trimmed = draft.trim()
    AlertDialog(
        onDismissRequest = { if (!isBusy) onDismiss() },
        title = { Text("Your Mood") },
        text = {
            Column(modifier = Modifier.verticalScroll(rememberScrollState())) {
                Text("Pick a mood", style = MaterialTheme.typography.labelLarge)
                Spacer(modifier = Modifier.height(4.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Constants.MOOD_PRESETS.forEach { preset ->
                        FilterChip(
                            selected = trimmed == preset,
                            onClick = { draft = preset },
                            label = { Text(preset) },
                            enabled = !isBusy,
                            modifier = Modifier.testTag("MoodPreset_$preset")
                        )
                    }
                }
                Spacer(modifier = Modifier.height(8.dp))
                OutlinedTextField(
                    value = draft,
                    onValueChange = { draft = it },
                    label = { Text("Or write your own") },
                    singleLine = true,
                    enabled = !isBusy,
                    modifier = Modifier
                        .fillMaxWidth()
                        .testTag("MoodTextField")
                )
                CharacterCounter(text = trimmed, max = Constants.MAX_MOOD_LENGTH)
                errorMessage?.let { error ->
                    Text(
                        text = error,
                        color = MaterialTheme.colorScheme.error,
                        style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.testTag("MoodError")
                    )
                }
                if (currentMood.isNotEmpty()) {
                    TextButton(
                        onClick = { onSave("") },
                        enabled = !isBusy,
                        modifier = Modifier.testTag("ClearMoodButton")
                    ) { Text("Clear mood") }
                }
            }
        },
        confirmButton = {
            TextButton(
                onClick = { onSave(draft) },
                enabled = !isBusy && isWithinLength(trimmed, Constants.MAX_MOOD_LENGTH),
                modifier = Modifier.testTag("SaveMoodButton")
            ) { Text("Save") }
        },
        dismissButton = {
            TextButton(onClick = onDismiss, enabled = !isBusy) { Text("Cancel") }
        }
    )
}
