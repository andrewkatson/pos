package com.example.positiveonlysocial.ui.main

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.Flag
import androidx.compose.material.icons.filled.MoreHoriz
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.constants.Constants
import com.example.positiveonlysocial.data.model.CommentThreadViewData
import com.example.positiveonlysocial.data.model.FollowCategory
import com.example.positiveonlysocial.data.model.PostAudience
import com.example.positiveonlysocial.ui.components.AudienceBadge
import com.example.positiveonlysocial.ui.components.UncompressedBadge
import com.example.positiveonlysocial.ui.components.AuthorMoodPill
import com.example.positiveonlysocial.ui.components.CaptionTile
import com.example.positiveonlysocial.ui.components.CharacterCounter
import com.example.positiveonlysocial.ui.components.TaggedCaptionText
import com.example.positiveonlysocial.ui.components.isWithinLength
import com.example.positiveonlysocial.ui.navigation.Screen
import com.example.positiveonlysocial.data.model.CommentViewData
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.models.viewmodels.LikesTarget
import com.example.positiveonlysocial.models.viewmodels.PostDetailViewModel
import com.example.positiveonlysocial.models.viewmodels.PostDetailViewModelFactory
import com.example.positiveonlysocial.ui.navigation.openProfileFor
import com.example.positiveonlysocial.util.RelativeTime
import com.example.positiveonlysocial.util.ShareLinks
import com.example.positiveonlysocial.util.parseBackendDate
import androidx.compose.runtime.collectAsState
import androidx.compose.ui.tooling.preview.Preview
import androidx.navigation.compose.rememberNavController
import com.example.positiveonlysocial.ui.dismissKeyboardOnTap
import com.example.positiveonlysocial.ui.preview.PreviewHelpers
import com.example.positiveonlysocial.ui.theme.PositiveOnlySocialTheme

@OptIn(ExperimentalFoundationApi::class, ExperimentalMaterial3Api::class)
@Composable
fun PostDetailScreen(
    navController: NavController,
    api: PositiveOnlySocialAPI,
    keychainHelper: KeychainHelperProtocol,
    postId: String
) {
    PositiveOnlySocialTheme {
        val viewModel: PostDetailViewModel = viewModel(
            factory = PostDetailViewModelFactory(postId, api, keychainHelper)
        )

        // Used to launch the system share sheet from the action menus (issue #34).
        val context = LocalContext.current

        val postDetail by viewModel.postDetail.collectAsState()
        val commentThreads by viewModel.commentThreads.collectAsState()
        val isLoading by viewModel.isLoading.collectAsState()
        val isRefreshing by viewModel.isRefreshing.collectAsState()
        val alertMessage by viewModel.alertMessage.collectAsState()
        // The signed-in user; used to hide the like control on their own
        // post/comments since the backend rejects liking your own content.
        val currentUsername by viewModel.currentUsername.collectAsState()
        // The active comment-list filter — the followed-feed toggle applied to
        // comments (issue #445).
        val selectedCommentCategory by viewModel.selectedCategory.collectAsState()

        // Sheets
        val showReportSheetForPost by viewModel.showReportSheetForPost.collectAsState()
        val commentToReport by viewModel.commentToReport.collectAsState()
        val threadToReplyTo by viewModel.threadToReplyTo.collectAsState()

        // Which post/comment the "who liked this" dialog is open for, or null
        // when closed (issue #478). Only ever set from your own content.
        var likesTarget by remember { mutableStateOf<LikesTarget?>(null) }

        // The action menus (Report vs Delete, depending on ownership), opened by
        // a three-dots button or a long-press. Collected once here — the menus
        // themselves are anchored per row, but a collector per row would mean one
        // per visible post/comment.
        val showActionSheetForPost by viewModel.showActionSheetForPost.collectAsState()
        val commentForAction by viewModel.commentForAction.collectAsState()
        // Per-comment state the threads render from. Collected here for the same
        // reason: CommentThreadView runs once per thread, so collecting inside it
        // would mean a collector — and a recomposition of every thread on every
        // update — per thread rather than per screen.
        val reportedCommentIds by viewModel.reportedCommentIds.collectAsState()
        val collapsedCommentIds by viewModel.collapsedCommentIds.collectAsState()
        val postWasDeleted by viewModel.postWasDeleted.collectAsState()

        // The post was deleted out from under this screen; pop back to the feed.
        LaunchedEffect(postWasDeleted) {
            if (postWasDeleted) {
                navController.popBackStack()
            }
        }

        if (alertMessage != null) {
            AlertDialog(
                onDismissRequest = { viewModel.dismissAlert() },
                title = { Text("Error") },
                text = { Text(alertMessage ?: "Unknown error") },
                confirmButton = {
                    Button(onClick = { viewModel.dismissAlert() }) {
                        Text("OK")
                    }
                }
            )
        }

        // "Who liked this" for your own post or comment (issue #478).
        likesTarget?.let { target ->
            LikesDialog(
                target = target,
                navController = navController,
                api = api,
                keychainHelper = keychainHelper,
                onDismiss = { likesTarget = null }
            )
        }

        // NOTE: the post's and each comment's action menus are no longer rendered
        // here. They're [ActionMenu] dropdowns anchored next to the three-dots
        // button they belong to (issue #477), so they live beside those buttons —
        // the post header below and CommentRow. A long-press still opens them by
        // setting the same state; the menu just appears at that item's button.

        // Retract-report confirmations, pre-populated with the user's original
        // reason (issue #176).
        val showRetractDialogForPost by viewModel.showRetractDialogForPost.collectAsState()
        if (showRetractDialogForPost) {
            RetractReportDialog(
                reason = postDetail?.reportReason ?: "",
                onDismiss = { viewModel.setShowRetractDialogForPost(false) },
                onRetract = { viewModel.retractReportPost() }
            )
        }

        // Deleting can't be undone — and a comment on your own post may be
        // someone else's (issue #603) — so the menus' Delete asks first.
        val showDeleteDialogForPost by viewModel.showDeleteDialogForPost.collectAsState()
        if (showDeleteDialogForPost) {
            DeleteConfirmDialog(
                itemLabel = "Post",
                onDismiss = { viewModel.setShowDeleteDialogForPost(false) },
                onDelete = { viewModel.deletePost() }
            )
        }
        val commentToDelete by viewModel.commentToDelete.collectAsState()
        commentToDelete?.let { comment ->
            DeleteConfirmDialog(
                itemLabel = "Comment",
                onDismiss = { viewModel.setCommentToDelete(null) },
                onDelete = { viewModel.deleteComment(comment, comment.threadId) }
            )
        }

        val commentToRetract by viewModel.commentToRetract.collectAsState()
        commentToRetract?.let { comment ->
            RetractReportDialog(
                reason = comment.reportReason ?: "",
                onDismiss = { viewModel.setCommentToRetract(null) },
                onRetract = { viewModel.retractReportComment(comment, comment.threadId) }
            )
        }

        if (showReportSheetForPost) {
            ReportDialog(
                onDismiss = { viewModel.setShowReportSheetForPost(false) },
                onSubmit = { reason -> viewModel.reportPost(reason) }
            )
        }

        commentToReport?.let { comment ->
            ReportDialog(
                onDismiss = { viewModel.setCommentToReport(null) },
                onSubmit = { reason -> viewModel.reportComment(comment, comment.threadId, reason) }
            )
        }

        // "Add a comment" on the post and "Reply" on a thread share the same
        // composer dialog (title aside), so the character counter is always shown
        // and the dialog closes the moment the comment is submitted (issue #291).
        val showAddCommentDialog by viewModel.showAddCommentDialog.collectAsState()
        if (showAddCommentDialog) {
            CommentComposerDialog(
                title = "Add a comment",
                onDismiss = { viewModel.setShowAddCommentDialog(false) },
                onSubmit = { text, formatting, audience -> viewModel.commentOnPost(text, formatting, audience) }
            )
        }

        threadToReplyTo?.let { thread ->
            // The viewer's own comment is "your comment", never their username
            // (issue #682).
            val rootAuthor = thread.comments.firstOrNull()?.authorUsername
            CommentComposerDialog(
                title = if (rootAuthor != null && rootAuthor == currentUsername) "Reply to your comment"
                    else "Reply to ${rootAuthor ?: "Comment"}",
                onDismiss = { viewModel.setThreadToReplyTo(null) },
                onSubmit = { text, formatting, audience -> viewModel.replyToCommentThread(thread, text, formatting, audience) }
            )
        }

        // ...and, prefilled, for editing the caption or one of your own
        // comments (issue #462). An edit keeps the comment's audience, so the
        // picker is hidden.
        val showEditCaptionDialog by viewModel.showEditCaptionDialog.collectAsState()
        if (showEditCaptionDialog) {
            CaptionEditorDialog(
                caption = postDetail?.caption ?: "",
                onDismiss = { viewModel.setShowEditCaptionDialog(false) },
                onSave = { caption -> viewModel.editCaption(caption) }
            )
        }

        val commentToEdit by viewModel.commentToEdit.collectAsState()
        commentToEdit?.let { comment ->
            CommentComposerDialog(
                title = "Edit comment",
                onDismiss = { viewModel.setCommentToEdit(null) },
                confirmLabel = "Save",
                initialText = comment.body,
                initialFormatting = comment.formatting,
                showAudience = false,
                onSubmit = { text, formatting, _ -> viewModel.editComment(comment, text, formatting) }
            )
        }

        // The original for a compressed photo (issue #651).
        val showReplacePhotoDialog by viewModel.showReplacePhotoDialog.collectAsState()
        if (showReplacePhotoDialog) {
            ReplacePhotoDialog(viewModel)
        }

        // Who can see your own post or comment (issue #650).
        val showChangeAudienceDialog by viewModel.showChangeAudienceDialog.collectAsState()
        if (showChangeAudienceDialog) {
            ChangeAudienceDialog(
                audience = postDetail?.audience,
                onDismiss = { viewModel.setShowChangeAudienceDialog(false) },
                onSave = { audience -> viewModel.setPostAudience(audience) }
            )
        }

        val commentToChangeAudience by viewModel.commentToChangeAudience.collectAsState()
        commentToChangeAudience?.let { comment ->
            ChangeAudienceDialog(
                audience = comment.audience,
                onDismiss = { viewModel.setCommentToChangeAudience(null) },
                onSave = { audience -> viewModel.setCommentAudience(comment, audience) }
            )
        }

        // Top bar with a back button, since this screen is always pushed onto
        // the root nav stack with no other way back (issue #260). Title matches
        // iOS's PostDetailView navigationTitle.
        Scaffold(
            topBar = {
                TopAppBar(
                    title = { Text("Post") },
                    navigationIcon = {
                        IconButton(onClick = { navController.popBackStack() }) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                        }
                    }
                )
            }
        ) { scaffoldPadding ->
        PullToRefreshBox(
            isRefreshing = isRefreshing,
            onRefresh = { viewModel.refresh() },
            modifier = Modifier.fillMaxSize().padding(scaffoldPadding)
        ) {
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .dismissKeyboardOnTap()
                // Integration tests scroll this lazy list to off-screen comments.
                .testTag("postDetailList"),
            contentPadding = PaddingValues(bottom = 16.dp)
        ) {
            if (isLoading && postDetail == null) {
                item {
                    Box(modifier = Modifier.fillMaxWidth().padding(16.dp), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator()
                    }
                }
            } else if (postDetail != null) {
                val post = postDetail!!
                // The backend rejects liking your own post, so the like control
                // is hidden and double-tap-to-like is a no-op on it.
                val isOwnPost = post.authorUsername == currentUsername
                item {
                    Column(modifier = Modifier.fillMaxWidth()) {
                        val mediaModifier = Modifier
                            .fillMaxWidth()
                            .aspectRatio(1f)
                            .combinedClickable(
                                onDoubleClick = {
                                    if (isOwnPost) return@combinedClickable
                                    // Drive the action from the server-backed like state
                                    if (post.isLiked) viewModel.unlikePost() else viewModel.likePost()
                                },
                                onLongClick = {
                                    viewModel.setShowActionSheetForPost(true)
                                },
                                onClick = {}
                            )
                        if (post.imageUrl == null) {
                            // A text-only post (#307): the caption is the tile;
                            // double-tap-to-like and long-press still work on it.
                            CaptionTile(
                                caption = post.caption,
                                modifier = mediaModifier,
                                maxLines = Int.MAX_VALUE,
                                captionFont = post.captionFont,
                                backgroundColor = post.backgroundColor
                            )
                        } else {
                            // Falls back to the full-res original while the async
                            // Lambda-generated compressed copy is still missing
                            // (#252/#254), same as the grids.
                            PostImageWithFallback(
                                post = post,
                                modifier = mediaModifier,
                                contentScale = ContentScale.Crop
                            )
                        }

                        Column(modifier = Modifier.padding(16.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                if (!isOwnPost) {
                                    IconButton(onClick = {
                                        if (post.isLiked) viewModel.unlikePost() else viewModel.likePost()
                                    }) {
                                        Icon(
                                            if (post.isLiked) Icons.Default.Favorite else Icons.Default.FavoriteBorder,
                                            contentDescription = if (post.isLiked) "Unlike post" else "Like post",
                                            tint = Color.Red
                                        )
                                    }
                                }
                                // Tapping the count lists who liked it, but
                                // only on your own post — who liked someone
                                // else's is between them and their likers (#478).
                                if (isOwnPost) {
                                    Text(
                                        "${post.likeCount} likes",
                                        fontWeight = FontWeight.Bold,
                                        modifier = Modifier
                                            // The text already reads "<n> likes";
                                            // the label says what tapping it does.
                                            .clickable(onClickLabel = "See who liked this") {
                                                likesTarget = LikesTarget.Post(postId)
                                            }
                                            .testTag("postLikesCount")
                                    )
                                } else {
                                    Text("${post.likeCount} likes", fontWeight = FontWeight.Bold)
                                }
                                if (post.isUncompressed == true) {
                                    val uriHandler = androidx.compose.ui.platform.LocalUriHandler.current
                                    val original = post.originalImageUrl
                                    Spacer(modifier = Modifier.width(8.dp))
                                    UncompressedBadge(
                                        onOpen = original?.let { url ->
                                            // No app to open it with is no reason to crash.
                                            { runCatching { uriHandler.openUri(url) } }
                                        }
                                    )
                                }
                                // Who can see this post, shown to its author
                                // only (issue #518).
                                if (isOwnPost) {
                                    Spacer(modifier = Modifier.width(8.dp))
                                    AudienceBadge(audience = post.audience)
                                }
                                Spacer(modifier = Modifier.weight(1f))
                                if (post.isReported) {
                                    Icon(Icons.Default.Flag, contentDescription = "Reported", tint = Color.Red)
                                }
                                // Three-dots menu: the discoverable alternative to
                                // long-pressing the image (issue #304). The Box is
                                // what the dropdown anchors to, so the menu opens
                                // next to this button — for the long-press too,
                                // since both set the same state (issue #477).
                                Box {
                                    IconButton(onClick = { viewModel.setShowActionSheetForPost(true) }) {
                                        Icon(Icons.Default.MoreHoriz, contentDescription = "Post options")
                                    }
                                    // Delete on the user's own post, Report on
                                    // everyone else's — or Retract Report when
                                    // they already reported it (issues #304, #176).
                                    ActionMenu(
                                        expanded = showActionSheetForPost,
                                        isOwn = isOwnPost,
                                        isReported = post.isReported,
                                        itemLabel = "Post",
                                        onDismiss = { viewModel.setShowActionSheetForPost(false) },
                                        onShare = {
                                            ShareLinks.shareText(context, ShareLinks.postUrl(postId))
                                        },
                                        onReport = { viewModel.setShowReportSheetForPost(true) },
                                        onRetract = { viewModel.setShowRetractDialogForPost(true) },
                                        // Asks first: see the "Delete Post?" dialog below.
                                        onDelete = { viewModel.setShowDeleteDialogForPost(true) },
                                        commentsDisabled = post.commentsDisabled == true,
                                        onToggleCommentsLock = {
                                            if (post.commentsDisabled == true) viewModel.unlockComments()
                                            else viewModel.lockComments()
                                        },
                                        // Change who can see it (issue #650).
                                        onChangeAudience = { viewModel.setShowChangeAudienceDialog(true) },
                                        // Swap the compressed photo for the
                                        // original (issue #651).
                                        onReplacePhoto = if (viewModel.canReplacePhoto()) ({ viewModel.openReplacePhotoDialog() }) else null,
                                        // Edit the caption (issue #462), once
                                        // the post is live.
                                        editLabel = "Edit Caption",
                                        onEdit = if (viewModel.canEditPost()) ({ viewModel.setShowEditCaptionDialog(true) }) else null
                                    )
                                }
                            }
                            
                            post.imageReplacement?.let { replacement ->
                                Text(
                                    text = replacement.message,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.testTag("PhotoReplacementStatus")
                                )
                            }

                            Spacer(modifier = Modifier.height(8.dp))
                            
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                // Author avatar (issue #7) + name, both opening
                                // the author's profile, same as in the feed.
                                // Decorative and NOT clickable: the adjacent author
                                // name (below) is the tap target that opens the
                                // profile. A clickable avatar with a null
                                // contentDescription would be an unlabeled button to
                                // TalkBack.
                                ProfileAvatar(
                                    imageUrl = post.authorProfileImageUrl,
                                    originalImageUrl = post.authorProfileImageOriginalUrl,
                                    contentDescription = null,
                                    size = 28.dp,
                                    blurHash = post.authorProfileImageBlurHash
                                )
                                Spacer(modifier = Modifier.width(8.dp))
                                // Tap the author's name to open their profile,
                                // same as in the feed.
                                Text(
                                    text = post.authorUsername,
                                    fontWeight = FontWeight.Bold,
                                    style = MaterialTheme.typography.bodyMedium,
                                    modifier = Modifier.clickable {
                                        // Your own name goes back to the Profile
                                        // bottom-nav destination (issue #347).
                                        navController.openProfileFor(post.authorUsername, currentUsername)
                                    }
                                )
                                if (!post.authorMood.isNullOrEmpty()) {
                                    Spacer(modifier = Modifier.width(4.dp))
                                    AuthorMoodPill(mood = post.authorMood)
                                }
                                Spacer(modifier = Modifier.width(4.dp))
                                // #hashtags in the caption are tappable and open
                                // the tag feed (issue #379); the author's chosen
                                // caption font (issue #318) still applies.
                                TaggedCaptionText(
                                    caption = post.caption,
                                    style = MaterialTheme.typography.bodyMedium.copy(
                                        fontFamily = TextFormatting.fontFamily(post.captionFont)
                                    ),
                                    onTagClick = { tag ->
                                        navController.navigate(Screen.TagFeed.createRoute(tag))
                                    }
                                )
                            }

                            // When the post was made, at the same coarse
                            // granularity as comment times (issue #174). Older
                            // backend responses omit creation_time.
                            //
                            // "edited" whenever the caption changed after
                            // posting (issue #462), so it never passes for what
                            // people originally liked.
                            val created = post.creationTime?.let { parseBackendDate(it) }
                            val timeLabel = listOfNotNull(
                                created?.let { RelativeTime.format(it) },
                                if (post.editedTime != null) "edited" else null
                            ).joinToString(" · ")
                            if (timeLabel.isNotEmpty()) {
                                Spacer(modifier = Modifier.height(4.dp))
                                Text(
                                    text = timeLabel,
                                    fontSize = 12.sp,
                                    color = Color.Gray
                                )
                            }

                            Divider(modifier = Modifier.padding(vertical = 16.dp))

                            // Add Comment Section. Tapping this opens the shared
                            // comment composer dialog (which shows the character
                            // counter) rather than typing inline, so commenting on
                            // a post and replying to a thread work the same way
                            // (issues #266, #289, #290).
                            //
                            // Comments locked/disabled (issue #492): no compose
                            // entry point, just a plain notice.
                            if (post.commentsDisabled == true) {
                                Text(
                                    "Comments are turned off for this post.",
                                    color = Color.Gray,
                                    modifier = Modifier.fillMaxWidth()
                                )
                            } else {
                                OutlinedButton(
                                    onClick = { viewModel.setShowAddCommentDialog(true) },
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Text("Add a comment...", modifier = Modifier.weight(1f))
                                }
                            }

                            Spacer(modifier = Modifier.height(16.dp))
                            Text("Comments", fontWeight = FontWeight.Bold)

                            // Filter the comment list by relationship group — the
                            // same toggle the Following feed offers (issue #445).
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .horizontalScroll(rememberScrollState())
                                    .padding(top = 8.dp),
                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                FilterChip(
                                    selected = selectedCommentCategory == null,
                                    onClick = { viewModel.selectCategory(null) },
                                    label = { Text("Everyone") }
                                )
                                FollowCategory.entries.forEach { category ->
                                    FilterChip(
                                        selected = selectedCommentCategory == category,
                                        onClick = { viewModel.selectCategory(category) },
                                        label = { Text(category.displayName) }
                                    )
                                }
                            }
                        }
                    }
                }

                items(commentThreads) { thread ->
                    CommentThreadView(
                        thread = thread,
                        viewModel = viewModel,
                        postId = postId,
                        currentUsername = currentUsername,
                        commentsDisabled = post.commentsDisabled == true,
                        openCommentId = commentForAction?.id,
                        reportedCommentIds = reportedCommentIds,
                        collapsedCommentIds = collapsedCommentIds,
                        onAuthorClick = { username ->
                            navController.openProfileFor(username, currentUsername)
                        },
                        onOpenLikes = { comment ->
                            likesTarget = LikesTarget.Comment(postId, comment.threadId, comment.id)
                        }
                    )
                }
            } else {
                item {
                    Text("Post not found.", modifier = Modifier.padding(16.dp))
                }
            }
        }
        }
        }
    }
}

@Composable
fun CommentThreadView(
    thread: CommentThreadViewData,
    viewModel: PostDetailViewModel,
    /** Needed for the per-comment share link in each comment's action menu. */
    postId: String,
    currentUsername: String?,
    /** Whether the post's author has turned off commenting (issue #492), which
     * hides the Reply row below the root comment. */
    commentsDisabled: Boolean = false,
    /** The comment whose action menu is open, if any. This and the two sets
     * below are passed in rather than collected here: this composable runs once
     * per thread, so collecting would mean one collector per thread. */
    openCommentId: String?,
    /** Comments the user has an active report against (issue #176). */
    reportedCommentIds: Set<String>,
    /** Comments whose thread below them is collapsed (issue #243). */
    collapsedCommentIds: Set<String>,
    onAuthorClick: (String) -> Unit,
    /** Opens "who liked this comment" for one of the signed-in user's own
     * comments (issue #478). The owning screen shows the dialog. */
    onOpenLikes: (CommentViewData) -> Unit
) {
    val context = LocalContext.current

    // The action menu for one comment, anchored next to that row's ⋯ button.
    val commentMenu: @Composable (CommentViewData) -> Unit = { comment ->
        ActionMenu(
            expanded = openCommentId == comment.id,
            isOwn = comment.authorUsername == currentUsername,
            isReported = comment.isReported || reportedCommentIds.contains(comment.id),
            itemLabel = "Comment",
            onDismiss = { viewModel.setCommentForAction(null) },
            onShare = {
                ShareLinks.shareText(context, ShareLinks.commentUrl(postId, comment.id))
            },
            onReport = { viewModel.setCommentToReport(comment) },
            onRetract = { viewModel.setCommentToRetract(comment) },
            // Asks first: see the "Delete Comment?" dialog on the screen.
            onDelete = { viewModel.setCommentToDelete(comment) },
            // Your own comments, and anyone's comment on your own post (issue #603).
            canDelete = viewModel.canDeleteComment(comment),
            // Change who can see your own comment (issue #650). Unlike Edit it
            // stays available when commenting is off: the text is frozen, but
            // who sees it is still its author's choice.
            onChangeAudience = { viewModel.setCommentToChangeAudience(comment) },
            // Edit your own comment (issue #462) while the post accepts comments.
            onEdit = if (viewModel.canEditComment(comment)) ({ viewModel.setCommentToEdit(comment) }) else null
        )
    }

    // Hide every comment that sits below the first collapsed one in the thread,
    // so tapping a comment's header folds away the comments under it (issue #243).
    val collapseIndex = thread.comments.indexOfFirst { collapsedCommentIds.contains(it.id) }
    val visibleComments =
        if (collapseIndex == -1) thread.comments else thread.comments.take(collapseIndex + 1)
    // Computed over the whole thread, not just the visible part, so a collapsed
    // comment keeps its control to expand again.
    val commentIdsWithReplies = thread.commentIdsWithReplies

    Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) {
        visibleComments.firstOrNull()?.let { rootComment ->
            CommentRow(
                comment = rootComment,
                isOwn = rootComment.authorUsername == currentUsername,
                isReported = rootComment.isReported || reportedCommentIds.contains(rootComment.id),
                isCollapsed = collapsedCommentIds.contains(rootComment.id),
                hasReplies = commentIdsWithReplies.contains(rootComment.id),
                onToggleCollapse = { viewModel.toggleCommentCollapsed(rootComment.id) },
                onLike = { viewModel.likeComment(rootComment, rootComment.threadId) },
                onUnlike = { viewModel.unlikeComment(rootComment, rootComment.threadId) },
                onLongPress = { viewModel.setCommentForAction(rootComment) },
                onAuthorClick = onAuthorClick,
                onOpenLikes = { onOpenLikes(rootComment) },
                menu = { commentMenu(rootComment) }
            )

            // Reply Input for Thread. Hidden once comments are locked/disabled
            // (issue #492).
            if (!commentsDisabled) {
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(start = 16.dp, top = 8.dp)) {
                     TextButton(onClick = { viewModel.setThreadToReplyTo(thread) }) {
                         Text("Reply", fontSize = 12.sp)
                     }
                }
            }
        }

        if (visibleComments.size > 1) {
            Column(modifier = Modifier.padding(start = 32.dp)) {
                visibleComments.drop(1).forEach { reply ->
                    CommentRow(
                        comment = reply,
                        isOwn = reply.authorUsername == currentUsername,
                        isReported = reply.isReported || reportedCommentIds.contains(reply.id),
                        isCollapsed = collapsedCommentIds.contains(reply.id),
                        hasReplies = commentIdsWithReplies.contains(reply.id),
                        onToggleCollapse = { viewModel.toggleCommentCollapsed(reply.id) },
                        onLike = { viewModel.likeComment(reply, reply.threadId) },
                        onUnlike = { viewModel.unlikeComment(reply, reply.threadId) },
                        onLongPress = { viewModel.setCommentForAction(reply) },
                        onAuthorClick = onAuthorClick,
                        onOpenLikes = { onOpenLikes(reply) },
                        menu = { commentMenu(reply) }
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun CommentRow(
    comment: CommentViewData,
    isOwn: Boolean,
    isReported: Boolean,
    isCollapsed: Boolean,
    /** Whether any later comment in the thread sits below this one. Without one
     * there is nothing to fold, so the chevron is hidden and a tap does nothing
     * (issue #537). */
    hasReplies: Boolean,
    onToggleCollapse: () -> Unit,
    onLike: () -> Unit,
    onUnlike: () -> Unit,
    onLongPress: () -> Unit,
    onAuthorClick: (String) -> Unit,
    /** Opens "who liked this comment" (issue #478). Only reachable from your own
     * comment: the count is plain text on everyone else's. */
    onOpenLikes: () -> Unit,
    /** The row's [ActionMenu], anchored next to its three-dots button (#477). */
    menu: @Composable () -> Unit = {}
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp)
            .combinedClickable(
                onDoubleClick = {
                    // The backend rejects liking your own comment, so double-tap
                    // is a no-op on it.
                    if (isOwn) return@combinedClickable
                    // Drive the action from the server-backed like state
                    if (comment.isLiked) onUnlike() else onLike()
                },
                onLongClick = {
                    // Open the action menu (Report or Delete, by ownership).
                    onLongPress()
                },
                // A single tap collapses/expands the thread below this comment
                // (issue #243). Tapping the author's name still opens their
                // profile — that inner handler wins over this one. This lives on
                // the row's own combinedClickable (rather than a nested
                // clickable) so it can't swallow the long-press that opens the
                // action menu. A comment with no replies has nothing to fold,
                // so a tap on it does nothing (issue #537).
                onClick = { if (hasReplies) onToggleCollapse() }
            ),
        verticalAlignment = Alignment.Top
    ) {
        // Comment author's avatar (issue #7). Decorative and NOT clickable: the
        // adjacent author name (below) opens their profile. A clickable avatar
        // with a null contentDescription would be an unlabeled button to TalkBack.
        ProfileAvatar(
            imageUrl = comment.authorProfileImageUrl,
            originalImageUrl = comment.authorProfileImageOriginalUrl,
            contentDescription = null,
            size = 32.dp,
            blurHash = comment.authorProfileImageBlurHash
        )

        Spacer(modifier = Modifier.width(8.dp))

        Column(modifier = Modifier.weight(1f)) {
            // Username + time header. Tapping the comment (this header or the
            // body) collapses the thread below it (issue #243) via the row's
            // combinedClickable above; tapping the name itself still opens the
            // author's profile.
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth()
            ) {
                // Tap the author's name to open their profile, same as the
                // post author above. combinedClickable (not clickable) so the
                // row's double-tap (like) and long-press (report/delete)
                // gestures keep working over the username instead of being
                // consumed by this inner handler.
                Text(
                    comment.authorUsername,
                    fontWeight = FontWeight.Bold,
                    fontSize = 14.sp,
                    modifier = Modifier.combinedClickable(
                        onDoubleClick = {
                            if (isOwn) return@combinedClickable
                            if (comment.isLiked) onUnlike() else onLike()
                        },
                        onLongClick = { onLongPress() },
                        onClick = { onAuthorClick(comment.authorUsername) }
                    )
                )
                if (comment.authorMood.isNotEmpty()) {
                    Spacer(modifier = Modifier.width(6.dp))
                    AuthorMoodPill(mood = comment.authorMood)
                }
                Spacer(modifier = Modifier.width(8.dp))
                // Marks a comment changed after it was posted (issue #462).
                Text(
                    RelativeTime.format(comment.createdDate) + if (comment.isEdited) " · edited" else "",
                    fontSize = 12.sp,
                    color = Color.Gray
                )
                // Who can see this comment, on your own comments only (issue
                // #518): who a commenter chose to share with is their
                // information, so other readers see no badge.
                if (isOwn) {
                    Spacer(modifier = Modifier.width(4.dp))
                    AudienceBadge(audience = comment.audience)
                }
                Spacer(modifier = Modifier.width(4.dp))
                // Three-dots menu next to the timestamp: the discoverable
                // alternative to long-pressing the comment (issue #304). Opens
                // the same action menu (Report / Retract Report / Delete), which
                // the Box anchors right next to this button (issue #477).
                Box {
                    IconButton(
                        onClick = { onLongPress() },
                        modifier = Modifier.size(24.dp)
                    ) {
                        Icon(
                            Icons.Default.MoreHoriz,
                            contentDescription = if (isOwn) "Options for your comment"
                                else "Options for comment by ${comment.authorUsername}",
                            tint = Color.Gray,
                            modifier = Modifier.size(16.dp)
                        )
                    }
                    menu()
                }
                Spacer(modifier = Modifier.weight(1f))
                // Chevron hint for the collapse state of the thread below, shown
                // only when there is a thread below to collapse.
                if (hasReplies) {
                    Text(if (isCollapsed) "▸" else "▾", fontSize = 12.sp, color = Color.Gray)
                }
            }
            // The comment body sits below the username/time header line, with
            // any inline bold/italic/size formatting applied (issue #318).
            Text(TextFormatting.annotatedComment(comment.body, comment.formatting), fontSize = 14.sp)
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (!isOwn) {
                    IconButton(
                        onClick = { if (comment.isLiked) onUnlike() else onLike() },
                        // IconButton enforces a minimum 48dp touch target while
                        // keeping the visible icon small.
                        modifier = Modifier.size(36.dp)
                    ) {
                        Icon(
                            if (comment.isLiked) Icons.Default.Favorite else Icons.Default.FavoriteBorder,
                            contentDescription = if (comment.isLiked) "Unlike comment" else "Like comment",
                            tint = Color.Red,
                            modifier = Modifier.size(12.dp)
                        )
                    }
                    Spacer(modifier = Modifier.width(4.dp))
                }
                // Same rule as the post's count: tappable only on your own
                // comment (issue #478).
                if (isOwn) {
                    Text(
                        "${comment.likeCount} likes",
                        fontSize = 12.sp,
                        color = Color.Gray,
                        modifier = Modifier
                            .clickable(onClickLabel = "See who liked this comment") { onOpenLikes() }
                            .testTag("commentLikesCount")
                    )
                } else {
                    Text("${comment.likeCount} likes", fontSize = 12.sp, color = Color.Gray)
                }
                Spacer(modifier = Modifier.width(8.dp))
                if (isReported) {
                    Icon(Icons.Default.Flag, contentDescription = "Reported", tint = Color.Red)
                }
            }
        }
    }
}

/**
 * The mini action menu shown by the three-dots button or a long-press. Offers a
 * moderation action — Delete for the user's own content, Report for everyone
 * else's, or Retract Report when they already have an active report against it
 * (issues #304, #176) — so you can never report your own post or comment, plus a
 * Share action available for any post or comment (issue #34).
 *
 * It is a [DropdownMenu], so it opens against whatever layout node encloses it
 * rather than in the middle of the screen (issue #477): put it in a `Box` with
 * the three-dots button and it appears right next to the button that was
 * tapped. There's no Cancel row — tapping outside it or pressing back closes it,
 * the standard way to dismiss a menu.
 */
@Composable
fun ActionMenu(
    expanded: Boolean,
    isOwn: Boolean,
    isReported: Boolean,
    itemLabel: String,
    onDismiss: () -> Unit,
    onShare: () -> Unit,
    onReport: () -> Unit,
    onRetract: () -> Unit,
    onDelete: () -> Unit,
    // Save / unsave (issue #193/#412). `isSaved` only picks the Save vs Unsave
    // label. A null `onToggleSave` hides the Save row entirely — that's how items
    // that can't be saved (comments) opt out.
    isSaved: Boolean = false,
    onToggleSave: (() -> Unit)? = null,
    // Lock/unlock commenting (issue #492), post-only and owner-only. `commentsDisabled`
    // only picks the label. A null `onToggleCommentsLock` hides the row entirely —
    // how comments (which have no comment section of their own) opt out.
    commentsDisabled: Boolean = false,
    onToggleCommentsLock: (() -> Unit)? = null,
    // Edit your own caption or comment (issue #462). A null `onEdit` hides the
    // row — someone else's content, or content that can't be edited right now.
    editLabel: String = "Edit $itemLabel",
    onEdit: (() -> Unit)? = null,
    // Change who can see your own post or comment (issue #650). Owner-only: the
    // row never shows on someone else's.
    onChangeAudience: (() -> Unit)? = null,
    // Swap your own post's compressed photo for the original (issue #651). Null
    // hides the row.
    onReplacePhoto: (() -> Unit)? = null,
    // Whether Delete is offered. Your own items by default; a post's author can
    // also delete other people's comments on it (issue #603), so someone else's
    // comment there shows Report and Delete.
    canDelete: Boolean = isOwn
) {
    DropdownMenu(expanded = expanded, onDismissRequest = onDismiss) {
        // Share is offered for any post or comment, own or not (issue #34);
        // Save only when a save handler is supplied.
        DropdownMenuItem(
            text = { Text("Share $itemLabel") },
            onClick = { onShare(); onDismiss() }
        )
        if (onToggleSave != null) {
            DropdownMenuItem(
                text = { Text(if (isSaved) "Unsave $itemLabel" else "Save $itemLabel") },
                onClick = { onToggleSave(); onDismiss() }
            )
        }
        if (isOwn && onEdit != null) {
            DropdownMenuItem(
                text = { Text(editLabel) },
                onClick = { onEdit(); onDismiss() }
            )
        }
        if (isOwn && onChangeAudience != null) {
            DropdownMenuItem(
                text = { Text("Change Audience") },
                onClick = { onChangeAudience(); onDismiss() }
            )
        }
        if (isOwn && onReplacePhoto != null) {
            DropdownMenuItem(
                text = { Text("Replace With Uncompressed Photo") },
                onClick = { onReplacePhoto(); onDismiss() }
            )
        }
        if (isOwn && onToggleCommentsLock != null) {
            DropdownMenuItem(
                text = { Text(if (commentsDisabled) "Turn On Commenting" else "Turn Off Commenting") },
                onClick = { onToggleCommentsLock(); onDismiss() }
            )
        }
        if (!isOwn) {
            if (isReported) {
                DropdownMenuItem(
                    text = { Text("Retract Report") },
                    onClick = { onRetract(); onDismiss() }
                )
            } else {
                DropdownMenuItem(
                    text = { Text("Report $itemLabel") },
                    onClick = { onReport(); onDismiss() }
                )
            }
        }
        if (canDelete) {
            DropdownMenuItem(
                text = { Text("Delete $itemLabel") },
                onClick = { onDelete(); onDismiss() }
            )
        }
    }
}

/**
 * "Delete Post?" / "Delete Comment?" — the confirmation every Delete in a post or
 * comment menu goes through, since deleting can't be undone. The Delete button
 * carries the test tag `ConfirmDelete<itemLabel>Button`.
 */
@Composable
fun DeleteConfirmDialog(itemLabel: String, onDismiss: () -> Unit, onDelete: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Delete $itemLabel?") },
        text = { Text("This can’t be undone.") },
        confirmButton = {
            Button(
                onClick = { onDismiss(); onDelete() },
                modifier = Modifier.testTag("ConfirmDelete${itemLabel}Button")
            ) {
                Text("Delete")
            }
        },
        dismissButton = {
            Button(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}

/**
 * Changes who can see one of the user's own posts or comments after it was
 * shared (issue #650). Opens on the current audience; nothing changes until Save.
 *
 * @param audience the raw backend value; null (older responses) reads as public,
 * as on the badge.
 */
@Composable
fun ChangeAudienceDialog(audience: String?, onDismiss: () -> Unit, onSave: (PostAudience) -> Unit) {
    var selected by remember { mutableStateOf(PostAudience.badgeTier(audience)) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Who can see this?") },
        text = {
            Column(modifier = Modifier.selectableGroup()) {
                PostAudience.entries.forEach { option ->
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier
                            .fillMaxWidth()
                            .selectable(
                                selected = option == selected,
                                role = Role.RadioButton,
                                onClick = { selected = option }
                            )
                            .padding(vertical = 8.dp)
                            .testTag("AudienceOption_${option.value}")
                    ) {
                        // The whole row is the control, so the button itself isn't.
                        RadioButton(selected = option == selected, onClick = null)
                        Spacer(modifier = Modifier.width(12.dp))
                        Column {
                            Text(option.displayName)
                            Text(option.badgeDescription, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
        },
        confirmButton = {
            Button(
                onClick = { onDismiss(); onSave(selected) },
                modifier = Modifier.testTag("SaveAudienceButton")
            ) {
                Text("Save")
            }
        },
        dismissButton = {
            Button(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}

/**
 * Confirmation for retracting an existing report (issue #176). Shows the user's
 * original report reason pre-populated so they can see what they're retracting.
 */
@Composable
fun RetractReportDialog(
    reason: String,
    onDismiss: () -> Unit,
    onRetract: () -> Unit
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Retract Report?") },
        text = {
            Column {
                Text("You reported this with the reason below. Retracting removes your report.")
                Spacer(modifier = Modifier.height(8.dp))
                TextField(
                    value = reason,
                    onValueChange = {},
                    readOnly = true,
                    singleLine = true
                )
            }
        },
        confirmButton = {
            Button(onClick = { onRetract(); onDismiss() }) {
                Text("Retract Report")
            }
        },
        dismissButton = {
            Button(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}

@Composable
fun ReportDialog(onDismiss: () -> Unit, onSubmit: (String) -> Unit) {
    var reason by remember { mutableStateOf("") }
    val focusManager = LocalFocusManager.current
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Report") },
        text = {
            TextField(
                value = reason,
                onValueChange = { reason = it },
                placeholder = { Text("Reason for reporting...") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                keyboardActions = KeyboardActions(onDone = { focusManager.clearFocus() })
            )
        },
        confirmButton = {
            Button(onClick = { 
                if (reason.isNotEmpty()) {
                    onSubmit(reason)
                    onDismiss()
                }
            }) {
                Text("Submit")
            }
        },
        dismissButton = {
            Button(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}

/**
 * The shared composer dialog for writing a comment — used for a brand new
 * comment on the post, for replying to a thread (issues #266, #289, #290), and,
 * prefilled, for editing a comment or a caption (issue #462). It always shows
 * the character counter, and submitting dismisses the dialog (and thus the
 * keyboard) immediately while clearing the text, so tapping the confirm button
 * repeatedly can't post the same comment twice (issue #291).
 *
 * @param showFormatting the B / I / Size toolbar (issue #318); off for a
 * caption, which is styled as a whole rather than inline.
 * @param showAudience the audience picker (issue #445); off for an edit, which
 * keeps the audience the comment was shared with.
 */
@Composable
fun CommentComposerDialog(
    title: String,
    onDismiss: () -> Unit,
    confirmLabel: String = "Post",
    initialText: String = "",
    initialFormatting: List<com.example.positiveonlysocial.data.model.CommentFormatSpan>? = null,
    showFormatting: Boolean = true,
    showAudience: Boolean = true,
    maxLength: Int = Constants.MAX_COMMENT_LENGTH,
    onSubmit: (String, List<com.example.positiveonlysocial.data.model.CommentFormatSpan>?, PostAudience) -> Unit
) {
    // TextFieldValue exposes the selection, so the toolbar can style the
    // selected range (issue #318). `styles` is the per-character attribute
    // model, kept in sync with the text and compressed into spans on submit.
    // An edit starts from the existing text (caret at the end) and formatting.
    var value by remember {
        mutableStateOf(
            androidx.compose.ui.text.input.TextFieldValue(
                initialText,
                selection = androidx.compose.ui.text.TextRange(initialText.length)
            )
        )
    }
    var styles by remember { mutableStateOf(CommentFormatting.fromSpans(initialText, initialFormatting)) }
    var sizeMenuExpanded by remember { mutableStateOf(false) }
    // Who may see the comment being written (issue #445); defaults to public.
    var selectedAudience by remember { mutableStateOf(PostAudience.PUBLIC) }
    var audienceMenuExpanded by remember { mutableStateOf(false) }

    fun selectionRange(): Pair<Int, Int>? {
        val start = minOf(value.selection.start, value.selection.end)
        val end = maxOf(value.selection.start, value.selection.end)
        return if (start < end) start to end else null
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            // A comment can span multiple lines, so this stays multiline (Enter
            // inserts a newline). The dialog's confirm/Cancel buttons remain
            // reachable above the keyboard, so no Done-to-dismiss is needed.
            Column {
                TextField(
                    value = value,
                    onValueChange = { newValue ->
                        styles = CommentFormatting.reconcile(styles, value.text, newValue.text)
                        value = newValue
                    },
                    placeholder = { Text("Write a comment...") }
                )
                // The formatting toolbar sits BELOW the field so the native
                // Cut/Copy/Paste selection popup — which appears above the
                // highlighted text — no longer covers the B / I / Size controls
                // (issue #425).
                if (showFormatting) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        TextButton(onClick = {
                            selectionRange()?.let { (s, e) -> styles = CommentFormatting.toggleBold(styles, s, e) }
                        }) { Text("B", fontWeight = FontWeight.Bold) }
                        TextButton(onClick = {
                            selectionRange()?.let { (s, e) -> styles = CommentFormatting.toggleItalic(styles, s, e) }
                        }) { Text("I", fontStyle = FontStyle.Italic) }
                        Box {
                            TextButton(onClick = { sizeMenuExpanded = true }) { Text("Size") }
                            DropdownMenu(expanded = sizeMenuExpanded, onDismissRequest = { sizeMenuExpanded = false }) {
                                TextFormatting.sizeOptions.forEach { size ->
                                    DropdownMenuItem(
                                        text = { Text(size.replaceFirstChar { it.uppercase() }) },
                                        onClick = {
                                            selectionRange()?.let { (s, e) -> styles = CommentFormatting.setSize(styles, s, e, size) }
                                            sizeMenuExpanded = false
                                        }
                                    )
                                }
                            }
                        }
                    }
                    Text(
                        "Select text, then tap B, I, or Size to format it.",
                        style = MaterialTheme.typography.labelSmall
                    )
                    if (value.text.isNotBlank()) {
                        Text(TextFormatting.annotatedComment(value.text, CommentFormatting.toSpans(styles)))
                    }
                }
                CharacterCounter(text = value.text, max = maxLength)

                // Who may see this comment (issue #445), mirroring the post
                // audience picker in NewPostScreen.
                if (showAudience) {
                    Box {
                        OutlinedButton(onClick = { audienceMenuExpanded = true }) {
                            Text("Who can see this? ${selectedAudience.displayName}")
                        }
                        DropdownMenu(
                            expanded = audienceMenuExpanded,
                            onDismissRequest = { audienceMenuExpanded = false }
                        ) {
                            PostAudience.entries.forEach { audience ->
                                DropdownMenuItem(
                                    text = { Text("${audience.displayName} — ${audience.hint}") },
                                    onClick = {
                                        selectedAudience = audience
                                        audienceMenuExpanded = false
                                    }
                                )
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    if (value.text.isNotEmpty()) {
                        onSubmit(
                            value.text,
                            if (showFormatting) CommentFormatting.toSpans(styles) else null,
                            selectedAudience
                        )
                        onDismiss()
                    }
                },
                enabled = value.text.isNotEmpty() && isWithinLength(value.text, maxLength)
            ) {
                Text(confirmLabel)
            }
        },
        dismissButton = {
            Button(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}

/**
 * The comment composer set up for editing a post's caption (issue #462):
 * prefilled, held to the caption's length limit, and without the inline
 * formatting toolbar or the audience picker.
 */
@Composable
fun CaptionEditorDialog(caption: String, onDismiss: () -> Unit, onSave: (String) -> Unit) {
    CommentComposerDialog(
        title = "Edit caption",
        onDismiss = onDismiss,
        confirmLabel = "Save",
        initialText = caption,
        showFormatting = false,
        showAudience = false,
        maxLength = Constants.MAX_CAPTION_LENGTH,
        onSubmit = { text, _, _ -> onSave(text) }
    )
}

@Preview(showBackground = true)
@Composable
fun PostDetailScreenPreview() {
    PostDetailScreen(
        navController = rememberNavController(),
        api = PreviewHelpers.mockApi,
        keychainHelper = PreviewHelpers.mockKeychainHelper,
        postId = "1"
    )
}
