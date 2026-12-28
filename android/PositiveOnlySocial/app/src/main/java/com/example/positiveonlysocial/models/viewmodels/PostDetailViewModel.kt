package com.example.positiveonlysocial.models.viewmodels

import android.util.Log
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.example.positiveonlysocial.api.ApiErrors
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.*
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.data.uploader.ImageUploader
import com.example.positiveonlysocial.data.uploader.JpegMetadata
import com.example.positiveonlysocial.util.AudienceSaves
import com.example.positiveonlysocial.util.PostEvents
import com.example.positiveonlysocial.util.withSavedAudience
import com.example.positiveonlysocial.util.parseBackendDate
import com.example.positiveonlysocial.util.savedEditIsNewer
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import retrofit2.Response
import java.util.Date

private const val TAG = "PostDetailViewModel"

/** Comments per thread-comments page, matching the backend's COMMENT_BATCH_SIZE.
 * A page shorter than this is the thread's last. */
const val COMMENT_BATCH_SIZE = 30

/** How often, and how many times, an open post asks whether a replacement photo
 * has been checked (issue #651). Opening the post again shows the outcome too. */
const val PHOTO_CHECK_INTERVAL_MS = 5_000L
const val MAX_PHOTO_CHECKS = 24

class PostDetailViewModel(
    private val postIdentifier: String,
    private val api: PositiveOnlySocialAPI,
    private val keychainHelper: KeychainHelperProtocol,
    private val account: String = "userSessionToken",
    private val imageUploader: ImageUploader = ImageUploader()
) : ViewModel() {

    // Published State
    private val _postDetail = MutableStateFlow<Post?>(null)
    val postDetail: StateFlow<Post?> = _postDetail.asStateFlow()

    // We need a View Model for CommentThread to hold the list of comments
    // Since we don't have a dedicated DTO for the full thread with comments in one go,
    // we'll use the new View Data models we added to Models.kt
    // Actually, we added CommentThreadViewData to Models.kt, so we can use that directly.
    
    private val _commentThreads = MutableStateFlow<List<CommentThreadViewData>>(emptyList())
    val commentThreads: StateFlow<List<CommentThreadViewData>> = _commentThreads.asStateFlow()

    private val _isLoading = MutableStateFlow(true)
    val isLoading: StateFlow<Boolean> = _isLoading.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    private val _alertMessage = MutableStateFlow<String?>(null)
    val alertMessage: StateFlow<String?> = _alertMessage.asStateFlow()

    // State for presentation
    private val _showReportSheetForPost = MutableStateFlow(false)
    val showReportSheetForPost: StateFlow<Boolean> = _showReportSheetForPost.asStateFlow()

    private val _commentToReport = MutableStateFlow<CommentViewData?>(null)
    val commentToReport: StateFlow<CommentViewData?> = _commentToReport.asStateFlow()

    // Drives the long-press action menu for the post. The menu offers either
    // "Report" (others' posts) or "Delete" (the user's own post) — never both,
    // so you can't report your own content.
    private val _showActionSheetForPost = MutableStateFlow(false)
    val showActionSheetForPost: StateFlow<Boolean> = _showActionSheetForPost.asStateFlow()

    // The comment whose long-press action menu is showing, if any.
    private val _commentForAction = MutableStateFlow<CommentViewData?>(null)
    val commentForAction: StateFlow<CommentViewData?> = _commentForAction.asStateFlow()

    // Drives the retract-report confirmation for the post / a comment. The
    // dialog shows the user's original report reason pre-populated (issue #176).
    private val _showRetractDialogForPost = MutableStateFlow(false)
    val showRetractDialogForPost: StateFlow<Boolean> = _showRetractDialogForPost.asStateFlow()

    // Drives the "Delete Post?" confirmation: deleting a post can't be undone,
    // so the menu asks first instead of deleting on the tap.
    private val _showDeleteDialogForPost = MutableStateFlow(false)
    val showDeleteDialogForPost: StateFlow<Boolean> = _showDeleteDialogForPost.asStateFlow()

    private val _commentToRetract = MutableStateFlow<CommentViewData?>(null)
    val commentToRetract: StateFlow<CommentViewData?> = _commentToRetract.asStateFlow()

    // Drives the "Delete Comment?" confirmation. Deleting can't be undone, and on
    // your own post it may be someone else's comment (issue #603), so the menu
    // asks first instead of deleting on the tap.
    private val _commentToDelete = MutableStateFlow<CommentViewData?>(null)
    val commentToDelete: StateFlow<CommentViewData?> = _commentToDelete.asStateFlow()

    // Set once the post has been deleted so the screen can pop back — the post
    // no longer exists to display.
    private val _postWasDeleted = MutableStateFlow(false)
    val postWasDeleted: StateFlow<Boolean> = _postWasDeleted.asStateFlow()

    // Ids of comments the user has reported this session, so the reported flag
    // stays shown after a successful report (the backend doesn't echo it back).
    private val _reportedCommentIds = MutableStateFlow<Set<String>>(emptySet())
    val reportedCommentIds: StateFlow<Set<String>> = _reportedCommentIds.asStateFlow()

    private val _newCommentText = MutableStateFlow("")
    val newCommentText: StateFlow<String> = _newCommentText.asStateFlow()

    private val _threadToReplyTo = MutableStateFlow<CommentThreadViewData?>(null)
    val threadToReplyTo: StateFlow<CommentThreadViewData?> = _threadToReplyTo.asStateFlow()

    // Drives the "Add a comment" composer dialog for a brand new comment on the
    // post. Both this and the reply flow go through the same dialog so the
    // character counter is always shown and comments aren't typed inline
    // (issues #266, #289, #290).
    private val _showAddCommentDialog = MutableStateFlow(false)
    val showAddCommentDialog: StateFlow<Boolean> = _showAddCommentDialog.asStateFlow()

    // Drive the same composer dialog, prefilled, for editing the caption or one
    // of the user's own comments (issue #462).
    private val _showEditCaptionDialog = MutableStateFlow(false)
    val showEditCaptionDialog: StateFlow<Boolean> = _showEditCaptionDialog.asStateFlow()

    private val _commentToEdit = MutableStateFlow<CommentViewData?>(null)
    val commentToEdit: StateFlow<CommentViewData?> = _commentToEdit.asStateFlow()

    // Ids of comments whose thread below them is collapsed. Tapping a comment's
    // username/time header toggles its presence here (issue #243).
    private val _collapsedCommentIds = MutableStateFlow<Set<String>>(emptySet())
    val collapsedCommentIds: StateFlow<Set<String>> = _collapsedCommentIds.asStateFlow()

    // The signed-in user's username, loaded alongside the post. The backend
    // rejects liking your own post/comment, so the UI hides the like control
    // (and the like actions are guarded) for content this user authored.
    private val _currentUsername = MutableStateFlow<String?>(null)
    val currentUsername: StateFlow<String?> = _currentUsername.asStateFlow()

    // The active comment-list filter — the followed-feed toggle applied to
    // comments (issue #445). null means no filter (all visible comments).
    private val _selectedCategory = MutableStateFlow<FollowCategory?>(null)
    val selectedCategory: StateFlow<FollowCategory?> = _selectedCategory.asStateFlow()

    private val service = "positive-only-social.Positive-Only-Social"

    // Drive the dialog for changing who can see the user's own post or one of
    // their own comments (issue #650).
    private val _showChangeAudienceDialog = MutableStateFlow(false)
    val showChangeAudienceDialog: StateFlow<Boolean> = _showChangeAudienceDialog.asStateFlow()

    private val _commentToChangeAudience = MutableStateFlow<CommentViewData?>(null)
    val commentToChangeAudience: StateFlow<CommentViewData?> = _commentToChangeAudience.asStateFlow()

    // Drive the dialog for swapping the post's photo for the original (issue
    // #651). It stays open until the photo has been accepted for checking, so a
    // refused one can be swapped for another.
    private val _showReplacePhotoDialog = MutableStateFlow(false)
    val showReplacePhotoDialog: StateFlow<Boolean> = _showReplacePhotoDialog.asStateFlow()

    private val _uncompressedQuota = MutableStateFlow<UncompressedQuota?>(null)
    val uncompressedQuota: StateFlow<UncompressedQuota?> = _uncompressedQuota.asStateFlow()

    private val _isReplacingPhoto = MutableStateFlow(false)
    val isReplacingPhoto: StateFlow<Boolean> = _isReplacingPhoto.asStateFlow()

    private val _replacePhotoError = MutableStateFlow<String?>(null)
    val replacePhotoError: StateFlow<String?> = _replacePhotoError.asStateFlow()

    private var photoCheck: Job? = null

    // Counts the changes to the post's photo or its replacement seen here, so a
    // load sent before the latest one keeps what it brought.
    private var photoVersion = 0

    // Edits saved on this screen (issue #462). A load whose request went out
    // before a save can land after it with the old text, so every load
    // re-applies these over anything older (see savedEditIsNewer).
    private var savedCaptionEdit: EditPostResponse? = null
    private val savedCommentEdits = mutableMapOf<String, EditCommentResponse>()

    private fun applySavedEdit(post: Post): Post {
        val saved = savedCaptionEdit ?: return post
        if (!savedEditIsNewer(saved.editedTime, post.editedTime)) return post
        return post.copy(caption = saved.caption, tags = saved.tags, editedTime = saved.editedTime)
    }

    private fun applySavedEdit(comment: CommentViewData): CommentViewData {
        val saved = savedCommentEdits[comment.id] ?: return comment
        if (!savedEditIsNewer(saved.editedTime, comment.editedTime)) return comment
        return comment.copy(
            body = saved.body,
            formatting = saved.bodyFormatting,
            isEdited = true,
            editedTime = saved.editedTime
        )
    }

    init {
        // Audiences saved here or on another screen (issue #650), even one that
        // has closed since: a save outlives the screen that sent it.
        viewModelScope.launch {
            PostEvents.audienceChanges.collect { (identifier, audience) -> showAudience(identifier, audience) }
        }
        loadAllData()
    }

    private fun showAudience(identifier: String, audience: String) {
        if (identifier == postIdentifier) {
            _postDetail.value = _postDetail.value?.copy(audience = audience)
            return
        }
        _commentThreads.value = _commentThreads.value.map { thread ->
            if (thread.comments.none { it.id == identifier }) thread
            else thread.copy(comments = thread.comments.map {
                if (it.id == identifier) it.copy(audience = audience) else it
            })
        }
    }

    /** Switch the comment filter and reload. A no-op when unchanged so tapping
     * the active chip doesn't refetch, mirroring the following feed. */
    fun selectCategory(category: FollowCategory?) {
        if (category == _selectedCategory.value) return
        _selectedCategory.value = category
        loadAllData()
    }

    fun updateNewCommentText(text: String) {
        _newCommentText.value = text
    }

    fun setThreadToReplyTo(thread: CommentThreadViewData?) {
        _threadToReplyTo.value = thread
    }

    fun setShowEditCaptionDialog(show: Boolean) {
        _showEditCaptionDialog.value = show
    }

    fun setShowChangeAudienceDialog(show: Boolean) {
        _showChangeAudienceDialog.value = show
    }

    fun setCommentToChangeAudience(comment: CommentViewData?) {
        _commentToChangeAudience.value = comment
    }

    fun setCommentToEdit(comment: CommentViewData?) {
        _commentToEdit.value = comment
    }

    /** Edit is offered on the user's own post once it's live — a pending,
     * rejected or hidden post isn't theirs to rewrite (issue #462). */
    fun canEditPost(): Boolean = isOwnPost() && _postDetail.value?.hidden != true

    /** Edit is offered on the user's own comments while the post accepts
     * comments: turning commenting off (issue #492) freezes existing ones too. */
    fun canEditComment(comment: CommentViewData): Boolean =
        isOwnComment(comment) && _postDetail.value?.commentsDisabled != true

    /** Delete is offered on the user's own comments and — so they can moderate
     * their own comment section (issue #603) — on anyone's comment on their post. */
    fun canDeleteComment(comment: CommentViewData): Boolean =
        isOwnComment(comment) || isOwnPost()

    fun setShowAddCommentDialog(show: Boolean) {
        _showAddCommentDialog.value = show
    }

    /** Toggles whether the thread below the given comment is collapsed. */
    fun toggleCommentCollapsed(commentId: String) {
        val current = _collapsedCommentIds.value
        _collapsedCommentIds.value =
            if (current.contains(commentId)) current - commentId else current + commentId
    }

    fun setShowReportSheetForPost(show: Boolean) {
        _showReportSheetForPost.value = show
    }

    fun setCommentToReport(comment: CommentViewData?) {
        _commentToReport.value = comment
    }

    fun setShowActionSheetForPost(show: Boolean) {
        _showActionSheetForPost.value = show
    }

    fun setCommentForAction(comment: CommentViewData?) {
        _commentForAction.value = comment
    }

    fun setShowDeleteDialogForPost(show: Boolean) {
        _showDeleteDialogForPost.value = show
    }

    fun setShowRetractDialogForPost(show: Boolean) {
        _showRetractDialogForPost.value = show
    }

    fun setCommentToDelete(comment: CommentViewData?) {
        _commentToDelete.value = comment
    }

    fun setCommentToRetract(comment: CommentViewData?) {
        _commentToRetract.value = comment
    }

    fun dismissAlert() {
        _alertMessage.value = null
    }

    /** Whether the loaded post was authored by the signed-in user. */
    fun isOwnPost(): Boolean {
        val username = _currentUsername.value ?: return false
        return _postDetail.value?.authorUsername == username
    }

    /** Whether the given comment was authored by the signed-in user. */
    fun isOwnComment(comment: CommentViewData): Boolean {
        return comment.authorUsername == _currentUsername.value
    }

    fun loadAllData() {
        _isLoading.value = true

        viewModelScope.launch {
            try {
                loadAllDataInternal()
            } finally {
                _isLoading.value = false
            }
        }
    }

    /**
     * Pull-to-refresh: reloads the post details and comments from the backend.
     * Uses a separate [isRefreshing] flag so the pull-to-refresh indicator is
     * shown instead of the initial full-screen loading spinner.
     */
    fun refresh() {
        // Don't start a refresh while another load is already in flight (the
        // initial loadAllData() from init or an action-triggered reload). Two
        // concurrent loadAllDataInternal() calls both write _postDetail and
        // _commentThreads, so an older response could otherwise overwrite the
        // fresher refreshed data.
        if (_isRefreshing.value || _isLoading.value) return
        _isRefreshing.value = true

        viewModelScope.launch {
            try {
                loadAllDataInternal()
            } finally {
                _isRefreshing.value = false
            }
        }
    }

    private suspend fun loadAllDataInternal() {
        val audienceMark = AudienceSaves.mark()
        val photoMark = photoVersion
        try {
            // These authenticated GETs need the session token so the backend can
            // report whether the current user has liked the post / each comment.
            val userSession = keychainHelper.load(UserSession::class.java, service, account)
            if (userSession == null) {
                Log.e(TAG, "No active session found — cannot load post details")
                _alertMessage.value = "Not logged in."
                return
            }
            val token = userSession.sessionToken
            _currentUsername.value = userSession.username

            // 1. Fetch the main post details
            val postResponse = api.getPostDetails(token, postIdentifier)
            if (postResponse.isSuccessful) {
                val shown = _postDetail.value
                val loaded = postResponse.body()?.let { applySavedEdit(it).withSavedAudience(audienceMark) }
                if (shown != null && photoVersion != photoMark) {
                    _postDetail.value = loaded?.withPhotoOf(shown)
                } else {
                    _postDetail.value = loaded
                    watchPhotoReplacement()
                    announceUncompressedPhoto()
                }
            } else {
                throw Exception("Failed to load post details")
            }

            // 2. Fetch the list of comment thread IDs for this post. The optional
            // category applies the followed-feed toggle to comments (issue #445);
            // null returns all visible threads.
            val category = _selectedCategory.value?.value
            val threadListResponse = api.getCommentsForPost(token, postIdentifier, 0, category)
            val threadDtos = threadListResponse.body() ?: emptyList()
            val threadIdentifiers = threadDtos.map { it.threadIdentifier }

            // When each comment was read: an audience save may finish between requests.
            val commentMarks = mutableMapOf<String, Long>()

            // 3. Fetch all comments for *each* thread in parallel
            val loadedThreads = coroutineScope {
                threadIdentifiers.map { threadId ->
                    async {
                        // Keep fetching while a page is full, so the whole
                        // thread is loaded and a comment at a page boundary
                        // still knows it has replies (issue #537).
                        val comments = mutableListOf<CommentDto>()
                        val seenIds = mutableSetOf<String>()
                        var commentBatch = 0
                        while (true) {
                            // A failed page (e.g. rate limited, or a dropped
                            // connection) keeps the pages already loaded;
                            // pull-to-refresh retries the rest. A failure on the
                            // first page still fails the load as before.
                            val pageMark = AudienceSaves.mark()
                            val response = try {
                                api.getCommentsForThread(token, threadId, commentBatch, category)
                            } catch (e: CancellationException) {
                                throw e
                            } catch (e: Exception) {
                                if (commentBatch == 0) throw e
                                Log.w(TAG, "Comment page $commentBatch of thread $threadId failed", e)
                                break
                            }
                            if (!response.isSuccessful) {
                                Log.w(TAG, "Comment page $commentBatch of thread $threadId failed: ${response.code()}")
                                break
                            }
                            val page = response.body() ?: emptyList()
                            // The thread is paged by a live ranking, so a comment can
                            // shift onto the next page between requests; keep the
                            // first copy. The full-page check uses the raw page.
                            page.filterTo(comments) { seenIds.add(it.commentIdentifier) }
                            page.forEach { commentMarks.getOrPut(it.commentIdentifier) { pageMark } }
                            if (page.size < COMMENT_BATCH_SIZE) break
                            commentBatch++
                        }
                        // Sort comments by date (oldest first)
                        val sortedComments = comments.sortedBy { it.creationTime }

                        // Convert to CommentViewData
                        val commentViewDataList = sortedComments.map { c ->
                            CommentViewData(
                                id = c.commentIdentifier,
                                threadId = threadId,
                                authorUsername = c.authorUsername,
                                body = c.body,
                                formatting = c.bodyFormatting,
                                likeCount = c.likeCount,
                                isLiked = c.isLiked,
                                isReported = c.isReported,
                                reportReason = c.reportReason,
                                createdDate = parseBackendDate(c.creationTime) ?: Date(),
                                authorProfileImageUrl = c.authorProfileImageUrl,
                                authorProfileImageOriginalUrl = c.authorProfileImageOriginalUrl,
                                audience = c.audience,
                                authorProfileImageBlurHash = c.authorProfileImageBlurHash,
                                isEdited = c.editedTime != null,
                                editedTime = c.editedTime,
                                authorMood = c.authorMood ?: ""
                            )
                        }

                        CommentThreadViewData(threadId, commentViewDataList)
                    }
                }.awaitAll()
            }

            // Filter out empty threads if needed, or keep them
            val nonEmptyThreads = loadedThreads.filter { it.comments.isNotEmpty() }

            // Order threads oldest-to-newest by their first comment's date, so the
            // post's comments always read top-to-bottom in chronological order
            // (issue #293). Comments within each thread are already sorted oldest
            // first above.
            // Saved edits are laid over the fetched comments only now, at the
            // moment of publishing: a thread that finished early was buffered
            // while the others loaded, and an edit saved meanwhile (issue #462)
            // must not be undone by that buffered copy.
            _commentThreads.value = nonEmptyThreads
                .map { thread ->
                    // Saved audiences (issue #650) go on last for the same reason.
                    thread.copy(comments = thread.comments.map {
                        applySavedEdit(it).copy(audience = AudienceSaves.current(it.id, it.audience, commentMarks[it.id] ?: audienceMark))
                    })
                }
                .sortedBy { it.comments.firstOrNull()?.createdDate }

        } catch (e: Exception) {
            Log.e(TAG, "Error loading post details", e)
            _alertMessage.value = ApiErrors.messageFor(e, fallback = "Failed to load the post. Please try again.")
        }
    }

    fun likePost() {
        // The backend rejects liking your own post; ignore the request.
        if (isOwnPost()) return
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.likePost(userSession.sessionToken, postIdentifier)
                if (response.isSuccessful) {
                    // Reload data to get fresh counts
                    loadAllData()
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to like the post. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to like post", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    fun unlikePost() {
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.unlikePost(userSession.sessionToken, postIdentifier)
                if (response.isSuccessful) {
                    loadAllData()
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to unlike the post. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to unlike post", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    fun reportPost(reason: String) {
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.reportPost(userSession.sessionToken, postIdentifier, ReportRequest(reason))
                if (response.isSuccessful) {
                    _alertMessage.value = "Post reported successfully."
                    // Reload so the server-backed isReported/reportReason state
                    // (used by the action menu and retract dialog) refreshes.
                    loadAllData()
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to report the post. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to report post", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /**
     * Retracts the user's own report against the post (issue #176), then reloads
     * so the isReported/reportReason state refreshes.
     */
    fun retractReportPost() {
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.retractReportPost(userSession.sessionToken, postIdentifier)
                if (response.isSuccessful) {
                    _alertMessage.value = "Report retracted."
                    loadAllData()
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to retract the report. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to retract post report", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /**
     * Deletes the user's own post, then signals the screen to pop back since the
     * post no longer exists. Only reachable from the action menu on an own post.
     */
    fun deletePost() {
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.deletePost(userSession.sessionToken, postIdentifier)
                if (response.isSuccessful) {
                    _postWasDeleted.value = true
                    // Tell the Home grid to drop this post so its now-deleted image
                    // doesn't linger as an empty black tile (issue #256).
                    PostEvents.postDeleted(postIdentifier)
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to delete the post. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to delete post", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /**
     * Turns off commenting on the post (issue #492), optimistically hiding the
     * composer/reply controls and reverting on failure. Only reachable from
     * the action menu on an own post.
     */
    fun lockComments() {
        val previous = _postDetail.value ?: return
        _postDetail.value = previous.copy(commentsDisabled = true)
        // On failure, revert only the flag: a caption or comment edit saved
        // meanwhile (issue #462) must survive the rollback.
        val revert = { _postDetail.value = _postDetail.value?.copy(commentsDisabled = false) }
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    revert()
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.lockComments(userSession.sessionToken, postIdentifier)
                if (response.isSuccessful) {
                    PostEvents.commentsDisabledChanged(postIdentifier, true)
                } else {
                    revert()
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to turn off commenting. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to lock comments", e)
                revert()
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /**
     * Re-allows commenting on a post previously locked with [lockComments]
     * (issue #492).
     */
    fun unlockComments() {
        val previous = _postDetail.value ?: return
        _postDetail.value = previous.copy(commentsDisabled = false)
        val revert = { _postDetail.value = _postDetail.value?.copy(commentsDisabled = true) }
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    revert()
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.unlockComments(userSession.sessionToken, postIdentifier)
                if (response.isSuccessful) {
                    PostEvents.commentsDisabledChanged(postIdentifier, false)
                } else {
                    revert()
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to turn on commenting. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to unlock comments", e)
                revert()
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /**
     * Deletes one of the user's own comments, or any comment on their own post
     * (issue #603), then reloads so it disappears from the thread. Only
     * reachable from the action menu where [canDeleteComment] allows it.
     */
    fun deleteComment(comment: CommentViewData, threadId: String) {
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.deleteComment(userSession.sessionToken, postIdentifier, threadId, comment.id)
                if (response.isSuccessful) {
                    loadAllData()
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to delete the comment. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to delete comment", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    fun likeComment(comment: CommentViewData, threadId: String) {
        // The backend rejects liking your own comment; ignore the request.
        if (isOwnComment(comment)) return
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.likeComment(userSession.sessionToken, postIdentifier, threadId, comment.id)
                if (response.isSuccessful) {
                    loadAllData()
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to like the comment. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to like comment", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    fun unlikeComment(comment: CommentViewData, threadId: String) {
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.unlikeComment(userSession.sessionToken, postIdentifier, threadId, comment.id)
                if (response.isSuccessful) {
                    loadAllData()
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to unlike the comment. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to unlike comment", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    fun reportComment(comment: CommentViewData, threadId: String, reason: String) {
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.reportComment(userSession.sessionToken, postIdentifier, threadId, comment.id, ReportRequest(reason))
                if (response.isSuccessful) {
                    _reportedCommentIds.value = _reportedCommentIds.value + comment.id
                    _alertMessage.value = "Comment reported successfully."
                    // Reload so the server-backed isReported/reportReason state
                    // (used by the action menu and retract dialog) refreshes.
                    loadAllData()
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to report the comment. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to report comment", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /**
     * Retracts the user's own report against a comment (issue #176), then
     * reloads so the isReported/reportReason state refreshes.
     */
    fun retractReportComment(comment: CommentViewData, threadId: String) {
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.retractReportComment(userSession.sessionToken, postIdentifier, threadId, comment.id)
                if (response.isSuccessful) {
                    _reportedCommentIds.value = _reportedCommentIds.value - comment.id
                    _alertMessage.value = "Report retracted."
                    loadAllData()
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to retract the report. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to retract comment report", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    fun commentOnPost(
        commentText: String,
        formatting: List<CommentFormatSpan>? = null,
        audience: PostAudience = PostAudience.PUBLIC
    ) {
        if (commentText.isEmpty()) return

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }

                val response = api.commentOnPost(
                    userSession.sessionToken,
                    postIdentifier,
                    CommentRequest(commentText, formatting, audience.value)
                )
                
                if (response.isSuccessful) {
                    _newCommentText.value = ""
                    loadAllData() // Reload to get the new thread
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to post comment. Please try again.")
                }
            } catch (e: Exception) {
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Failed to post comment. Please try again.")
            }
        }
    }

    fun replyToCommentThread(
        thread: CommentThreadViewData,
        commentText: String,
        formatting: List<CommentFormatSpan>? = null,
        audience: PostAudience = PostAudience.PUBLIC
    ) {
        if (commentText.isEmpty()) return

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot perform action")
                    _alertMessage.value = "Not logged in."
                    return@launch
                }

                val response = api.replyToThread(
                    userSession.sessionToken,
                    postIdentifier,
                    thread.id,
                    CommentRequest(commentText, formatting, audience.value)
                )
                
                if (response.isSuccessful) {
                    loadAllData() // Reload to get the new comment
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to post reply. Please try again.")
                }
            } catch (e: Exception) {
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Failed to post reply. Please try again.")
            }
        }
    }

    /**
     * Saves an edited caption (issue #462). The backend judges the new caption
     * before it replaces anything and keeps the original on a rejection, so the
     * post on screen only changes once the save succeeds.
     */
    fun editCaption(caption: String) {
        val current = _postDetail.value ?: return
        if (caption.isEmpty() || caption == current.caption) return
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.editPost(userSession.sessionToken, postIdentifier, EditPostRequest(caption))
                val saved = response.body()
                if (response.isSuccessful && saved != null) {
                    // A slow response can arrive after a refresh already showed
                    // a later edit (made on another device, or a newer save from
                    // here): then it is stale and changes nothing — not the
                    // screen, the saved-edit cache, or the lists.
                    if (savedEditIsNewer(savedCaptionEdit?.editedTime, saved.editedTime) ||
                        savedEditIsNewer(_postDetail.value?.editedTime, saved.editedTime)
                    ) return@launch
                    savedCaptionEdit = saved
                    _postDetail.value = _postDetail.value?.copy(
                        caption = saved.caption,
                        tags = saved.tags,
                        editedTime = saved.editedTime
                    )
                    // Lists already showing this post pick up the new caption.
                    PostEvents.captionEdited(postIdentifier, saved.caption, saved.tags.orEmpty(), saved.editedTime)
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to edit the caption. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to edit caption", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /** Saves an edit to one of the user's own comments, with the same
     * change-only-on-success behaviour as [editCaption]. */
    fun editComment(comment: CommentViewData, commentText: String, formatting: List<CommentFormatSpan>?) {
        if (commentText.isEmpty()) return
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.editComment(
                    userSession.sessionToken,
                    postIdentifier,
                    comment.threadId,
                    comment.id,
                    EditCommentRequest(commentText, formatting)
                )
                val saved = response.body()
                if (response.isSuccessful && saved != null) {
                    // As for captions — compared against the comment as it is
                    // shown now, not as it was when the edit began.
                    val shown = _commentThreads.value.flatMap { it.comments }.firstOrNull { it.id == comment.id }
                    if (savedEditIsNewer(savedCommentEdits[comment.id]?.editedTime, saved.editedTime) ||
                        savedEditIsNewer(shown?.editedTime, saved.editedTime)
                    ) return@launch
                    savedCommentEdits[comment.id] = saved
                    _commentThreads.value = _commentThreads.value.map { thread ->
                        if (thread.id != comment.threadId) thread
                        else thread.copy(comments = thread.comments.map {
                            if (it.id != comment.id) it
                            else it.copy(
                                body = saved.body,
                                formatting = saved.bodyFormatting,
                                isEdited = saved.editedTime != null,
                                editedTime = saved.editedTime
                            )
                        })
                    }
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to edit the comment. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to edit comment", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /** Offered on the user's own live post whose photo is still compressed, one
     * attempt at a time (issue #651). */
    fun canReplacePhoto(): Boolean {
        val post = _postDetail.value ?: return false
        return isOwnPost() && post.imageUrl != null && post.isUncompressed != true &&
            post.hidden != true && post.imageReplacement?.isPending != true
    }

    fun openReplacePhotoDialog() {
        _replacePhotoError.value = null
        _uncompressedQuota.value = null
        _showReplacePhotoDialog.value = true
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                _uncompressedQuota.value = userSession?.let { api.getUncompressedQuota(it.sessionToken).body() }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.e(TAG, "Failed to load the uncompressed photo allowance", e)
            }
            if (_uncompressedQuota.value == null) {
                _replacePhotoError.value = "Could not load your uncompressed photo allowance. Please try again later."
            }
        }
    }

    fun closeReplacePhotoDialog() {
        if (!_isReplacingPhoto.value) _showReplacePhotoDialog.value = false
    }

    /**
     * Uploads the original and asks for the swap (issue #651). The post keeps
     * its photo until the backend has checked this one. [readPhoto] returns the
     * picked file's bytes.
     */
    fun replacePhoto(readPhoto: suspend () -> ByteArray?) {
        val maxBytes = _uncompressedQuota.value?.maxBytes ?: return
        if (_isReplacingPhoto.value) return
        _isReplacingPhoto.value = true
        _replacePhotoError.value = null
        viewModelScope.launch {
            try {
                _replacePhotoError.value = sendOriginal(readPhoto, maxBytes)
                if (_replacePhotoError.value == null) _showReplacePhotoDialog.value = false
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.e(TAG, "Failed to replace the photo", e)
                _replacePhotoError.value = ApiErrors.messageFor(e, fallback = "We couldn't upload your photo. Please try again.")
            } finally {
                _isReplacingPhoto.value = false
            }
        }
    }

    /** Returns what went wrong, or null. */
    private suspend fun sendOriginal(readPhoto: suspend () -> ByteArray?, maxBytes: Long): String? {
        val token = keychainHelper.load(UserSession::class.java, service, account)?.sessionToken
            ?: return "Not logged in."
        // Checked before asking for an upload URL, so a photo that is too large
        // never uses one up.
        val original = try {
            readPhoto()?.let { imageUploader.originalJpeg(it, maxBytes) }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "Could not prepare the original photo", e)
            null
        } ?: return "That photo could not be opened."
        if (original.size > maxBytes) {
            return "This photo is larger than ${maxBytes / (1024 * 1024)} MB, the limit for uncompressed photos."
        }
        val sha256 = withContext(Dispatchers.Default) { JpegMetadata.sha256(original) }

        val uploadResponse = api.createUploadUrl(token)
        val upload = uploadResponse.body()
            ?: return ApiErrors.messageFor(uploadResponse, fallback = "We couldn't upload your photo. Please try again.")
        imageUploader.uploadOriginal(original, upload.uploadUrl)
        val response = api.replacePostImage(token, postIdentifier, ReplacePostImageRequest(upload.imageUrl, sha256))
        val result = response.body()
            ?: return ApiErrors.messageFor(response, fallback = "Failed to replace the photo. Please try again.")
        photoVersion++
        _postDetail.value = _postDetail.value?.copy(imageReplacement = result.imageReplacement)
        if (result.imageReplacement != null) {
            watchPhotoReplacement()
        } else if (!showCheckedPhoto()) {
            refresh()
        }
        return null
    }

    /** Shows the outcome of the latest replacement. False if it is still being
     * checked, or can't be fetched. Not a [refresh], which is skipped while the
     * page is loading. */
    private suspend fun showCheckedPhoto(): Boolean {
        val latest = try {
            keychainHelper.load(UserSession::class.java, service, account)
                ?.let { api.getPostDetails(it.sessionToken, postIdentifier).body() }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "Could not check on the replacement photo", e)
            null
        }
        if (latest == null || latest.imageReplacement?.isPending == true) return false
        photoVersion++
        _postDetail.value = _postDetail.value?.withPhotoOf(latest)
        announceUncompressedPhoto()
        return true
    }

    /** Lets lists loaded before a swap show the new photo. Also after a load, as
     * the check may have finished while this screen was closed. */
    private fun announceUncompressedPhoto() {
        _postDetail.value?.takeIf { isOwnPost() && it.isUncompressed == true }?.let(PostEvents::photoUncompressed)
    }

    /** While a replacement is being checked, asks now and then whether it is
     * done, for two minutes at most. Outlives this screen: the author may be
     * back in a list, which has to show the new photo too, before that. */
    private fun watchPhotoReplacement() {
        photoCheck?.cancel()
        if (_postDetail.value?.imageReplacement?.isPending != true) return
        photoCheck = CoroutineScope(Dispatchers.Main.immediate).launch {
            repeat(MAX_PHOTO_CHECKS) {
                delay(PHOTO_CHECK_INTERVAL_MS)
                if (showCheckedPhoto()) return@launch
            }
        }
    }

    /**
     * Changes who can see the user's own post (issue #650). The badge changes
     * only once the save succeeds: showing a narrower audience than the post
     * really has would be the wrong way to be wrong.
     */
    fun setPostAudience(audience: PostAudience) = saveAudience(
        identifier = postIdentifier,
        request = { token -> api.setPostAudience(token, postIdentifier, SetAudienceRequest(audience.value)) }
    )

    /** The comment counterpart of [setPostAudience]. */
    fun setCommentAudience(comment: CommentViewData, audience: PostAudience) = saveAudience(
        identifier = comment.id,
        request = { token ->
            api.setCommentAudience(token, postIdentifier, comment.threadId, comment.id, SetAudienceRequest(audience.value))
        }
    )

    private fun saveAudience(
        identifier: String,
        request: suspend (String) -> Response<SetAudienceResponse>
    ) {
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    _alertMessage.value = "Not logged in."
                    return@launch
                }
                AudienceSaves.inOrder(identifier) {
                    // Signing in again must not carry out a choice still waiting.
                    if (keychainHelper.load(UserSession::class.java, service, account)?.sessionToken != userSession.sessionToken) {
                        _alertMessage.value = "This change wasn't sent because your session ended."
                        return@inOrder
                    }
                    val response = request(userSession.sessionToken)
                    val saved = response.body()
                    if (response.isSuccessful && saved != null) {
                        PostEvents.audienceChanged(identifier, saved.audience)
                    } else {
                        _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to change the audience. Please try again.")
                    }
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to change audience", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }
}
