package com.example.positiveonlysocial.ui.main

import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyItemScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.FollowCategory
import com.example.positiveonlysocial.data.model.TopBoard
import com.example.positiveonlysocial.data.model.TopPostPeriod
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.models.viewmodels.FeedViewModel
import com.example.positiveonlysocial.models.viewmodels.FeedViewModelFactory
import com.example.positiveonlysocial.models.viewmodels.FollowingFeedViewModel
import com.example.positiveonlysocial.models.viewmodels.FollowingFeedViewModelFactory
import com.example.positiveonlysocial.models.viewmodels.PostListActions
import com.example.positiveonlysocial.models.viewmodels.TopPostsViewModel
import com.example.positiveonlysocial.models.viewmodels.TopPostsViewModelFactory
import com.example.positiveonlysocial.models.viewmodels.TopProfilesViewModel
import com.example.positiveonlysocial.models.viewmodels.TopProfilesViewModelFactory
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.tooling.preview.Preview
import androidx.navigation.compose.rememberNavController
import com.example.positiveonlysocial.ui.preview.PreviewHelpers
import com.example.positiveonlysocial.ui.components.AuthorMoodPill
import com.example.positiveonlysocial.ui.components.ConfettiOverlay
import com.example.positiveonlysocial.ui.components.FEED_END_BANNER_KEY
import com.example.positiveonlysocial.ui.components.FeedEndBanner
import com.example.positiveonlysocial.ui.components.FeedEndMessage
import com.example.positiveonlysocial.ui.components.rememberEndOfListCelebration
import com.example.positiveonlysocial.ui.navigation.Screen
import com.example.positiveonlysocial.ui.navigation.openProfileFor
import com.example.positiveonlysocial.ui.theme.PositiveOnlySocialTheme
import com.example.positiveonlysocial.util.RelativeTime
import com.example.positiveonlysocial.util.parseBackendDate

@Composable
fun FeedScreen(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol
) {
    PositiveOnlySocialTheme {
        var selectedTab by remember { mutableIntStateOf(0) }
        // Which board the Top tab shows (issue #588). Held here so it survives
        // switching to another feed tab and back.
        var topBoard by rememberSaveable { mutableStateOf(TopBoard.POSTS) }
        // Not "Following": that is one of the groups inside this feed (issue #652).
        val tabs = listOf("For You", "Keep Up With", "Top")

        Column(modifier = Modifier.fillMaxSize()) {
            TabRow(selectedTabIndex = selectedTab) {
                tabs.forEachIndexed { index, title ->
                    Tab(
                        selected = selectedTab == index,
                        onClick = { selectedTab = index },
                        text = { Text(title) }
                    )
                }
            }

            when (selectedTab) {
                0 -> ForYouFeed(navController, api, keychainHelper)
                1 -> FollowingFeed(navController, api, keychainHelper)
                2 -> TopFeed(navController, api, keychainHelper, topBoard) { topBoard = it }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ForYouFeed(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol
) {
    val viewModel: FeedViewModel = viewModel(
        factory = FeedViewModelFactory(api, keychainHelper)
    )
    val posts by viewModel.feedPosts.collectAsState()
    val isLoadingNextPage by viewModel.isLoadingNextPage.collectAsState()
    val isRefreshing by viewModel.isRefreshing.collectAsState()
    val loadError by viewModel.loadError.collectAsState()
    // The "you finished!" banner and confetti at the end (issue #528).
    val reachedEnd by viewModel.reachedEnd.collectAsState()
    val listState = rememberLazyListState()
    val celebration = rememberEndOfListCelebration(reachedEnd, listState)

    val postActions = viewModel.postActions
    val currentUsername by postActions.currentUsername.collectAsState()
    // Which post's action menu is open, collected once here rather than in every
    // row's PostActionMenu.
    val postForAction by postActions.postForAction.collectAsState()

    LaunchedEffect(Unit) {
        if (posts.isEmpty()) {
            viewModel.fetchFeed()
        }
    }

    PullToRefreshBox(
        isRefreshing = isRefreshing,
        onRefresh = { viewModel.refreshFeed() },
        modifier = Modifier.fillMaxSize()
    ) {
        LazyColumn(
            state = listState,
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(24.dp)
        ) {
            items(posts) { post ->
                PostItem(
                    post = post,
                    navController = navController,
                    actions = postActions,
                    currentUsername = currentUsername,
                    openMenuPostId = postForAction?.postIdentifier
                )

                if (post == posts.lastOrNull()) {
                    LaunchedEffect(Unit) {
                        viewModel.fetchFeed()
                    }
                }
            }

            if (isLoadingNextPage) {
                item {
                    Box(modifier = Modifier.fillMaxWidth(), contentAlignment = androidx.compose.ui.Alignment.Center) {
                        CircularProgressIndicator()
                    }
                }
            }

            if (posts.isEmpty() && !isLoadingNextPage && !isRefreshing) {
                item { FeedPlaceholder(loadError) }
            }

            if (reachedEnd && posts.isNotEmpty()) {
                item(key = FEED_END_BANNER_KEY) { FeedEndBanner(FeedEndMessage.FOR_YOU) }
            }
        }

        ConfettiOverlay(celebration)

        // One set of confirmations for every post in the feed.
        PostActionDialogs(postActions, navController)
    }
}

/**
 * What an empty feed says for itself (issue #503). Before this, a feed that
 * failed to load — no readable session, an unreachable backend — was
 * indistinguishable from one that had simply scrolled to its end: both were a
 * blank screen under the tab bar. Rendered as a lazy item so the pull-to-refresh
 * gesture still works with nothing in the list.
 */
@Composable
private fun LazyItemScope.FeedPlaceholder(loadError: String?) {
    Box(
        modifier = Modifier.fillParentMaxSize(),
        contentAlignment = androidx.compose.ui.Alignment.Center
    ) {
        Text(
            text = loadError ?: "No posts yet. Pull down to refresh.",
            textAlign = TextAlign.Center,
            // Themed rather than a fixed gray: this screen follows the system
            // light/dark setting, and a hardcoded gray reads as washed out
            // against a light surface.
            color = if (loadError != null) {
                MaterialTheme.colorScheme.error
            } else {
                MaterialTheme.colorScheme.onSurfaceVariant
            },
            modifier = Modifier
                .padding(24.dp)
                .testTag("FeedPlaceholder")
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FollowingFeed(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol
) {
    val viewModel: FollowingFeedViewModel = viewModel(
        factory = FollowingFeedViewModelFactory(api, keychainHelper)
    )
    val posts by viewModel.followingPosts.collectAsState()
    val isLoadingNextPage by viewModel.isLoadingNextPage.collectAsState()
    val isRefreshing by viewModel.isRefreshing.collectAsState()
    val loadError by viewModel.loadError.collectAsState()
    // The "you finished!" banner and confetti at the end (issue #528).
    val reachedEnd by viewModel.reachedEnd.collectAsState()
    val listState = rememberLazyListState()
    val celebration = rememberEndOfListCelebration(reachedEnd, listState)
    val selectedCategory by viewModel.selectedCategory.collectAsState()

    val postActions = viewModel.postActions
    val currentUsername by postActions.currentUsername.collectAsState()
    // Which post's action menu is open, collected once here rather than in every
    // row's PostActionMenu.
    val postForAction by postActions.postForAction.collectAsState()

    LaunchedEffect(Unit) {
        if (posts.isEmpty()) {
            viewModel.fetchFollowingFeed()
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        // Group filter (issue #392): narrow the following feed to a relationship
        // category, or show everyone.
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = 12.dp, vertical = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            FilterChip(
                selected = selectedCategory == null,
                onClick = { viewModel.selectCategory(null) },
                label = { Text("Everyone") }
            )
            FollowCategory.entries.forEach { category ->
                FilterChip(
                    selected = selectedCategory == category,
                    onClick = { viewModel.selectCategory(category) },
                    label = { Text(category.displayName) }
                )
            }
        }

        PullToRefreshBox(
            isRefreshing = isRefreshing,
            onRefresh = { viewModel.refreshFollowingFeed() },
            modifier = Modifier.fillMaxSize()
        ) {
        LazyColumn(
            state = listState,
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(24.dp)
        ) {
            items(posts) { post ->
                PostItem(
                    post = post,
                    navController = navController,
                    actions = postActions,
                    currentUsername = currentUsername,
                    openMenuPostId = postForAction?.postIdentifier
                )

                if (post == posts.lastOrNull()) {
                    LaunchedEffect(Unit) {
                        viewModel.fetchFollowingFeed()
                    }
                }
            }

            if (isLoadingNextPage) {
                item {
                    Box(modifier = Modifier.fillMaxWidth(), contentAlignment = androidx.compose.ui.Alignment.Center) {
                        CircularProgressIndicator()
                    }
                }
            }

            if (posts.isEmpty() && !isLoadingNextPage && !isRefreshing) {
                item { FeedPlaceholder(loadError) }
            }

            if (reachedEnd && posts.isNotEmpty()) {
                item(key = FEED_END_BANNER_KEY) { FeedEndBanner(FeedEndMessage.FOLLOWING) }
            }
        }

        ConfettiOverlay(celebration)

        // One set of confirmations for every post in the feed.
        PostActionDialogs(postActions, navController)
        }
    }
}

/**
 * The "Top" feed: a Posts board of the most-liked public posts across the app
 * over a chosen period (issue #558), and a Profiles board of the accounts with
 * the most followers (issue #588), each numbered by rank.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TopFeed(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol,
    board: TopBoard = TopBoard.POSTS,
    onBoardChange: (TopBoard) -> Unit = {}
) {
    Column(modifier = Modifier.fillMaxSize()) {
        SingleChoiceSegmentedButtonRow(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp)
                .padding(top = 8.dp)
                .testTag("TopBoardPicker")
        ) {
            TopBoard.entries.forEachIndexed { index, option ->
                SegmentedButton(
                    selected = board == option,
                    onClick = { onBoardChange(option) },
                    shape = SegmentedButtonDefaults.itemShape(index = index, count = TopBoard.entries.size),
                    modifier = Modifier.testTag("TopBoard_${option.name}"),
                    label = { Text(option.displayName) }
                )
            }
        }

        when (board) {
            TopBoard.POSTS -> TopPostsBoard(navController, api, keychainHelper)
            TopBoard.PROFILES -> {
                TopBoardNote(
                    "Public accounts only",
                    Modifier.padding(top = 8.dp).testTag("TopProfilesNote")
                )
                TopProfilesBoard(navController, api, keychainHelper)
            }
        }
    }
}

/** The line above a Top board's list saying what it ranks (issue #696). */
@Composable
private fun TopBoardNote(text: String, modifier: Modifier = Modifier) {
    Text(
        text = text,
        style = MaterialTheme.typography.bodySmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        textAlign = TextAlign.Center,
        modifier = modifier
            .fillMaxWidth()
            .padding(start = 16.dp, end = 16.dp, bottom = 8.dp)
    )
}

/** The Posts board of the Top feed (issue #558). */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TopPostsBoard(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol
) {
    val viewModel: TopPostsViewModel = viewModel(
        factory = TopPostsViewModelFactory(api, keychainHelper)
    )
    val posts by viewModel.topPosts.collectAsState()
    val isLoadingNextPage by viewModel.isLoadingNextPage.collectAsState()
    val isRefreshing by viewModel.isRefreshing.collectAsState()
    val loadError by viewModel.loadError.collectAsState()
    // The "you finished!" banner and confetti at the end (issue #528).
    val reachedEnd by viewModel.reachedEnd.collectAsState()
    val listState = rememberLazyListState()
    val celebration = rememberEndOfListCelebration(reachedEnd, listState)
    val selectedPeriod by viewModel.selectedPeriod.collectAsState()

    val postActions = viewModel.postActions
    val currentUsername by postActions.currentUsername.collectAsState()
    val postForAction by postActions.postForAction.collectAsState()

    LaunchedEffect(Unit) {
        if (posts.isEmpty()) {
            viewModel.fetchTopPosts()
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        // Time period for the scoreboard.
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = 12.dp, vertical = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            TopPostPeriod.entries.forEach { period ->
                FilterChip(
                    selected = selectedPeriod == period,
                    onClick = { viewModel.selectPeriod(period) },
                    label = { Text(period.displayName) },
                    modifier = Modifier.testTag("TopPeriod_${period.value}")
                )
            }
        }

        // Why a post seen in the other feeds can be missing here (issue #696).
        TopBoardNote("Public posts from public accounts", Modifier.testTag("TopPostsNote"))

        PullToRefreshBox(
            isRefreshing = isRefreshing,
            onRefresh = { viewModel.refreshTopPosts() },
            modifier = Modifier.fillMaxSize()
        ) {
            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(16.dp),
                verticalArrangement = Arrangement.spacedBy(24.dp)
            ) {
                itemsIndexed(posts) { index, post ->
                    PostItem(
                        post = post,
                        navController = navController,
                        actions = postActions,
                        currentUsername = currentUsername,
                        openMenuPostId = postForAction?.postIdentifier,
                        rank = index + 1
                    )

                    if (post == posts.lastOrNull()) {
                        // Keyed to the row and the list size rather than Unit,
                        // so a reused last row still asks for the next page once
                        // the list it ends has changed.
                        LaunchedEffect(post.postIdentifier, posts.size) {
                            viewModel.fetchTopPosts()
                        }
                    }
                }

                if (isLoadingNextPage) {
                    item {
                        Box(modifier = Modifier.fillMaxWidth(), contentAlignment = androidx.compose.ui.Alignment.Center) {
                            CircularProgressIndicator()
                        }
                    }
                }

                if (posts.isEmpty() && !isLoadingNextPage && !isRefreshing) {
                    item { FeedPlaceholder(loadError) }
                }

                if (reachedEnd && posts.isNotEmpty()) {
                    item(key = FEED_END_BANNER_KEY) {
                        FeedEndBanner(FeedEndMessage.top(selectedPeriod))
                    }
                }
            }

            ConfettiOverlay(celebration)

            PostActionDialogs(postActions, navController)
        }
    }
}

/**
 * The Profiles board of the Top feed (issue #588): public accounts ranked by
 * followers, all-time, each row opening that profile.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TopProfilesBoard(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol
) {
    val viewModel: TopProfilesViewModel = viewModel(
        factory = TopProfilesViewModelFactory(api, keychainHelper)
    )
    // The Posts board's view model already reads the signed-in username; reuse
    // it so tapping your own row opens the Profile tab like a post's author line.
    val postsViewModel: TopPostsViewModel = viewModel(
        factory = TopPostsViewModelFactory(api, keychainHelper)
    )
    val currentUsername by postsViewModel.postActions.currentUsername.collectAsState()
    val profiles by viewModel.topProfiles.collectAsState()
    val isLoadingNextPage by viewModel.isLoadingNextPage.collectAsState()
    val isRefreshing by viewModel.isRefreshing.collectAsState()
    val loadError by viewModel.loadError.collectAsState()
    val reachedEnd by viewModel.reachedEnd.collectAsState()
    val refreshRevision by viewModel.refreshRevision.collectAsState()
    val listState = rememberLazyListState()
    val celebration = rememberEndOfListCelebration(reachedEnd, listState)

    LaunchedEffect(Unit) {
        if (profiles.isEmpty()) {
            viewModel.fetchTopProfiles()
        }
    }

    PullToRefreshBox(
        isRefreshing = isRefreshing,
        onRefresh = { viewModel.refreshTopProfiles() },
        modifier = Modifier.fillMaxSize()
    ) {
        LazyColumn(
            state = listState,
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(vertical = 8.dp)
        ) {
            itemsIndexed(profiles, key = { _, profile -> profile.username }) { index, profile ->
                TopProfileRow(
                    profile = profile,
                    rank = index + 1,
                    onClick = { navController.openProfileFor(profile.username, currentUsername) }
                )
                HorizontalDivider()

                if (profile == profiles.lastOrNull()) {
                    // Also keyed to refreshes: one that returns the identical
                    // page leaves the row and size unchanged, and the effect
                    // must still restart to ask for the next page.
                    LaunchedEffect(profile.username, profiles.size, refreshRevision) {
                        viewModel.fetchTopProfiles()
                    }
                }
            }

            if (isLoadingNextPage) {
                item {
                    Box(modifier = Modifier.fillMaxWidth().padding(16.dp), contentAlignment = androidx.compose.ui.Alignment.Center) {
                        CircularProgressIndicator()
                    }
                }
            }

            if (profiles.isEmpty() && !isLoadingNextPage && !isRefreshing) {
                item {
                    Box(
                        modifier = Modifier.fillParentMaxSize(),
                        contentAlignment = androidx.compose.ui.Alignment.Center
                    ) {
                        Text(
                            text = loadError ?: "No profiles here yet. Pull down to refresh.",
                            textAlign = TextAlign.Center,
                            color = if (loadError != null) {
                                MaterialTheme.colorScheme.error
                            } else {
                                MaterialTheme.colorScheme.onSurfaceVariant
                            },
                            modifier = Modifier
                                .padding(24.dp)
                                .testTag("TopProfilesPlaceholder")
                        )
                    }
                }
            }

            if (reachedEnd && profiles.isNotEmpty()) {
                item(key = FEED_END_BANNER_KEY) {
                    FeedEndBanner(FeedEndMessage.TOP_PROFILES)
                }
            }
        }

        ConfettiOverlay(celebration)
    }
}

/** One ranked account on the Top profiles board (issue #588). */
@Composable
fun TopProfileRow(
    profile: com.example.positiveonlysocial.data.model.TopProfile,
    rank: Int,
    onClick: () -> Unit
) {
    Row(
        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 12.dp)
            .testTag("TopProfileRow_${profile.username}")
    ) {
        Text(
            text = "#$rank",
            fontWeight = FontWeight.Bold,
            color = MaterialTheme.colorScheme.primary,
            modifier = Modifier
                .widthIn(min = 36.dp)
                .testTag("TopProfileRank")
        )
        ProfileAvatar(
            imageUrl = profile.authorProfileImageUrl,
            originalImageUrl = profile.authorProfileImageOriginalUrl,
            // Decorative — the username is rendered right next to it.
            contentDescription = null,
            size = 32.dp,
            blurHash = profile.authorProfileImageBlurHash
        )
        // Name + badge take the row's slack and the name ellipsizes, so a long
        // username can't squeeze the follower total out of the row.
        Row(
            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
            modifier = Modifier.weight(1f)
        ) {
            Text(
                text = profile.username,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false)
            )
            if (profile.identityIsVerified == true) {
                Icon(
                    Icons.Filled.CheckCircle,
                    contentDescription = "Verified",
                    tint = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(16.dp)
                )
            }
        }
        Text(
            text = profile.followerCountLabel,
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
}

@Composable
fun PostItem(
    post: com.example.positiveonlysocial.data.model.Post,
    navController: NavController,
    actions: PostListActions,
    currentUsername: String?,
    /** The post whose action menu is open, if any — see [PostActionMenu]. */
    openMenuPostId: String? = null,
    /** Scoreboard position on the Top feed (issue #558); null elsewhere. */
    rank: Int? = null
) {
    Column(
        modifier = Modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        // Author avatar + name, both opening the author's profile.
        Row(
            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            modifier = Modifier.clickable {
                // Your own name goes to the Profile tab, not a pushed copy of it.
                navController.openProfileFor(post.authorUsername, currentUsername)
            }
        ) {
            rank?.let {
                Text(
                    text = "#$it",
                    fontWeight = FontWeight.Bold,
                    color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.testTag("TopPostRank")
                )
            }
            ProfileAvatar(
                imageUrl = post.authorProfileImageUrl,
                originalImageUrl = post.authorProfileImageOriginalUrl,
                // Decorative — the author username is rendered right next to it.
                contentDescription = null,
                size = 32.dp,
                blurHash = post.authorProfileImageBlurHash
            )
            Text(
                text = post.authorUsername,
                fontWeight = FontWeight.Bold
            )
            AuthorMoodPill(mood = post.authorMood)
        }

        // Square, cropped to fill so images keep a standard size, with rounded
        // corners and a thin border — matching the web and iOS feeds (#414).
        // Clip before the border so the image and the outline share the shape.
        PostImageWithFallback(
            post = post,
            modifier = Modifier
                .fillMaxWidth()
                .aspectRatio(1f)
                .clip(RoundedCornerShape(12.dp))
                .border(1.dp, Color.Black, RoundedCornerShape(12.dp))
                .clickable {
                    navController.navigate(Screen.PostDetail.createRoute(post.postIdentifier))
                }
        )

        // The caption under the photo (issue #378). Text-only posts (#307)
        // already render their caption as the tile above, so it isn't repeated
        // for them. The author's chosen caption font (issue #318) applies here
        // too, so the feed matches the detail view (issue #450).
        if (post.imageUrl != null) {
            Text(
                text = post.caption,
                fontFamily = TextFormatting.fontFamily(post.captionFont),
                modifier = Modifier.testTag("PostCaption")
            )
        }

        // Like / comment count / report / retract / delete without leaving the
        // feed (issues #267, #249). A sibling of the image, so it can't swallow
        // the tap that opens the post.
        PostActionBar(
            post = post,
            // Former names count too (issue #594); reading currentUsername keeps this recomposing.
            isOwnPost = currentUsername != null && actions.isOwnPost(post),
            onToggleLike = { actions.toggleLike(post) },
            onOpenMenu = { actions.setPostForAction(post) },
            onOpenComments = {
                navController.navigate(Screen.PostDetail.createRoute(post.postIdentifier))
            },
            onOpenLikes = { actions.setPostForLikes(post) },
            menu = {
                PostActionMenu(
                    actions,
                    post,
                    expanded = openMenuPostId == post.postIdentifier,
                    isOwn = currentUsername != null && actions.isOwnPost(post)
                )
            }
        )

        // How long ago the post was made, at the same coarse granularity as the
        // post detail screen and comment times (issues #249, #174). Older backend
        // responses omit creation_time, in which case no label is shown at all.
        post.creationTime?.let { parseBackendDate(it) }?.let { created ->
            Text(
                text = RelativeTime.format(created),
                fontSize = 12.sp,
                color = Color.Gray
            )
        }
    }
}

@Preview(showBackground = true)
@Composable
fun FeedScreenPreview() {
    FeedScreen(
        navController = rememberNavController(),
        api = PreviewHelpers.mockApi,
        keychainHelper = PreviewHelpers.mockKeychainHelper
    )
}
