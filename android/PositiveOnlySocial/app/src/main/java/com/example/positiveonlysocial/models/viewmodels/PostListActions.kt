package com.example.positiveonlysocial.models.viewmodels

import android.util.Log
import com.example.positiveonlysocial.api.ApiErrors
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.EditPostRequest
import com.example.positiveonlysocial.data.model.Post
import com.example.positiveonlysocial.data.model.PostAudience
import com.example.positiveonlysocial.data.model.ReportRequest
import com.example.positiveonlysocial.data.model.SetAudienceRequest
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.model.withPhotoOf
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.util.AudienceSaves
import com.example.positiveonlysocial.util.CaptionEdit
import com.example.positiveonlysocial.util.PostEvents
import com.example.positiveonlysocial.util.SessionEvents
import com.example.positiveonlysocial.util.savedEditIsNewer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

private const val TAG = "PostListActions"

/**
 * Like / report / retract-report / delete for posts shown in a *list* — the feed,
 * the Following feed, and the profile grids — so a post can be acted on without
 * opening it first (issue #267). It offers exactly what the post detail screen
 * offers for a single post, and is shared by every list so they behave
 * identically.
 *
 * The like/report state comes from the listing endpoints themselves
 * (`post_likes` / `is_liked` / `is_reported` / `report_reason`, which they now
 * return alongside the post details endpoint). Actions update the owning list's
 * [posts] flow optimistically and revert that entry on failure, matching
 * [PostDetailViewModel]'s behaviour, so nothing has to be refetched — refetching
 * the feed would reshuffle its weighted ordering under the user.
 *
 * A ViewModel owning a list of posts creates one of these over its own backing
 * flow and exposes it to the screen; the screen renders the shared action bar and
 * the shared dialogs against it.
 */
class PostListActions(
    // Public so the shared dialogs can build the "who liked this" list
    // (issue #478) from the same API/session the actions already use, rather
    // than every list screen threading them through separately.
    val api: PositiveOnlySocialAPI,
    val keychainHelper: KeychainHelperProtocol,
    private val scope: CoroutineScope,
    private val posts: MutableStateFlow<List<Post>>,
    private val account: String = "userSessionToken"
) {

    private val service = "positive-only-social.Positive-Only-Social"

    // The signed-in user. The backend rejects liking your own post, so the like
    // control is hidden on it and the action menu offers Delete instead of Report.
    private val _currentUsername = MutableStateFlow<String?>(null)
    val currentUsername: StateFlow<String?> = _currentUsername.asStateFlow()

    // Names this account gave up while these actions were alive (issue #594),
    // each with when its hold ends (epoch ms). A renamed-away name stays reserved
    // for its former owner until then, so rows fetched before the rename — still
    // carrying it — are still the user's own; after it, someone else may hold it.
    private val formerUsernames = mutableMapOf<String, Long>()

    /** Remembers only the old name the server says is still held, and only
     * until its hold ends — never the name cached here, which after a rename
     * missed elsewhere may already belong to someone else. */
    private fun setCurrentUsername(
        username: String?,
        formerUsername: String? = null,
        formerHeldUntilMillis: Long? = null,
    ) {
        if (formerUsername != null && formerUsername != username &&
            formerHeldUntilMillis != null && formerHeldUntilMillis > System.currentTimeMillis()
        ) {
            formerUsernames[formerUsername] = formerHeldUntilMillis
        }
        if (username != null) formerUsernames.remove(username)
        _currentUsername.value = username
    }

    private val _alertMessage = MutableStateFlow<String?>(null)
    val alertMessage: StateFlow<String?> = _alertMessage.asStateFlow()

    // The post whose action menu (Delete / Retract Report / Report) is showing.
    private val _postForAction = MutableStateFlow<Post?>(null)
    val postForAction: StateFlow<Post?> = _postForAction.asStateFlow()

    // The post whose report dialog / retract-report confirmation is showing.
    private val _postToReport = MutableStateFlow<Post?>(null)
    val postToReport: StateFlow<Post?> = _postToReport.asStateFlow()

    private val _postToRetract = MutableStateFlow<Post?>(null)
    val postToRetract: StateFlow<Post?> = _postToRetract.asStateFlow()

    // The post whose "Delete Post?" confirmation is showing: deleting can't be
    // undone, so the menu asks first instead of deleting on the tap.
    private val _postToDelete = MutableStateFlow<Post?>(null)
    val postToDelete: StateFlow<Post?> = _postToDelete.asStateFlow()

    // The post whose caption the edit composer is open for (issue #462).
    private val _postToEdit = MutableStateFlow<Post?>(null)
    val postToEdit: StateFlow<Post?> = _postToEdit.asStateFlow()

    // The post the change-audience dialog is open for (issue #650).
    private val _postToChangeAudience = MutableStateFlow<Post?>(null)
    val postToChangeAudience: StateFlow<Post?> = _postToChangeAudience.asStateFlow()

    // The post whose "who liked this" dialog is showing (issue #478). Only ever
    // set for the signed-in user's own posts — the count is inert on everyone
    // else's, and the backend refuses them.
    private val _postForLikes = MutableStateFlow<Post?>(null)
    val postForLikes: StateFlow<Post?> = _postForLikes.asStateFlow()

    fun setPostForLikes(post: Post?) {
        _postForLikes.value = post
    }

    init {
        _currentUsername.value = loadSession()?.username

        // A delete performed anywhere else (the post detail screen, or another
        // list) announces itself through PostEvents; drop the post here too so
        // its now-missing image doesn't linger as an empty black tile (issue #256).
        scope.launch {
            PostEvents.deletedPostIds.collect { deletedId -> removeLocally(deletedId) }
        }
        // Ownership checks follow a rename made in Settings (issue #594).
        scope.launch {
            SessionEvents.usernameChanges.collect {
                setCurrentUsername(it.username, it.formerUsername, it.formerHeldUntilMillis)
            }
        }
        // Likewise keep the lock-comments menu action in sync with a toggle made
        // on the post detail screen (issue #492).
        scope.launch {
            PostEvents.commentsDisabledChanges.collect { (postId, disabled) ->
                applyCommentsDisabled(postId, disabled)
            }
        }
        // And the audience badge with a change made anywhere (issue #650).
        scope.launch {
            PostEvents.audienceChanges.collect { (postId, audience) ->
                updatePost(postId) { it.copy(audience = audience) }
            }
        }
        // And the photo with one swapped for the original on the post detail
        // screen (issue #651).
        scope.launch {
            PostEvents.uncompressedPhotos.collect { swapped ->
                swappedPhotos[swapped.postIdentifier] = swapped
                reconcileSwappedPhotos()
            }
        }
        // And show a caption edited anywhere — this list included — in place
        // (issue #462), without refetching and reshuffling the list.
        scope.launch {
            PostEvents.captionEdits.collect { edit ->
                // An older save's event can arrive after a newer one's; keep
                // the newest, or a later stale refresh would be "repaired"
                // with the older caption.
                val cached = captionEdits[edit.postIdentifier]
                if (cached == null || !savedEditIsNewer(cached.editedTime, edit.editedTime)) {
                    captionEdits[edit.postIdentifier] = edit
                }
                reconcileCaptionEdits()
            }
        }
        // A refresh whose request went out before an edit was saved can land
        // after it and replace the list with the old caption. Re-apply saved
        // edits to any row older than them whenever the list changes; a row at
        // least as new (a later edit made elsewhere, or a reload that already
        // carries this one) wins. Likewise for a swapped photo.
        scope.launch {
            posts.collect {
                reconcileCaptionEdits()
                reconcileSwappedPhotos()
            }
        }
    }

    // Caption edits saved this session, keyed by post id (issue #462).
    private val captionEdits = mutableMapOf<String, CaptionEdit>()

    // Posts whose photo was swapped for the original this session, by id (issue #651).
    private val swappedPhotos = mutableMapOf<String, Post>()

    /** A swap can't be undone, so a row that is still compressed was read before
     * it. Any other row keeps its own photo URLs, which may be newer. */
    private fun reconcileSwappedPhotos() {
        val current = posts.value
        val reconciled = current.map { post ->
            val swapped = swappedPhotos[post.postIdentifier]
            if (swapped != null && post.isUncompressed != true) post.withPhotoOf(swapped) else post
        }
        if (reconciled != current) posts.value = reconciled
    }

    private fun reconcileCaptionEdits() {
        val current = posts.value
        val reconciled = current.map { post ->
            val edit = captionEdits[post.postIdentifier]
            if (edit != null && editIsNewer(edit, post) &&
                (post.caption != edit.caption || post.editedTime != edit.editedTime)
            ) {
                post.copy(caption = edit.caption, tags = edit.tags, editedTime = edit.editedTime)
            } else {
                post
            }
        }
        if (reconciled != current) posts.value = reconciled
    }

    private fun editIsNewer(edit: CaptionEdit, row: Post): Boolean =
        savedEditIsNewer(edit.editedTime, row.editedTime)

    /** Edit is offered on your own post once it's live — a pending, rejected or
     * hidden one isn't yours to rewrite (issue #462). */
    fun canEdit(post: Post): Boolean = isOwnPost(post) && post.hidden != true

    /** Whether [post] was authored by the signed-in user. */
    fun isOwnPost(post: Post, nowMillis: Long = System.currentTimeMillis()): Boolean {
        val username = _currentUsername.value ?: return false
        if (post.authorUsername == username) return true
        val heldUntil = formerUsernames[post.authorUsername] ?: return false
        return heldUntil > nowMillis
    }

    fun dismissAlert() {
        _alertMessage.value = null
    }

    fun setPostForAction(post: Post?) {
        // Re-read the post from the list so the menu (and the retract dialog it
        // opens) sees the freshest report state rather than a stale snapshot.
        _postForAction.value = post?.let { currentVersionOf(it) ?: it }
    }

    fun setPostToReport(post: Post?) {
        _postToReport.value = post?.let { currentVersionOf(it) ?: it }
    }

    fun setPostToRetract(post: Post?) {
        _postToRetract.value = post?.let { currentVersionOf(it) ?: it }
    }

    fun setPostToDelete(post: Post?) {
        _postToDelete.value = post
    }

    fun setPostToEdit(post: Post?) {
        _postToEdit.value = post?.let { currentVersionOf(it) ?: it }
    }

    fun setPostToChangeAudience(post: Post?) {
        _postToChangeAudience.value = post?.let { currentVersionOf(it) ?: it }
    }

    /**
     * Changes who can see one of the user's own posts (issue #650). The badge
     * changes only once the save succeeds — showing a narrower audience than the
     * post really has would be the wrong way to be wrong — and the change is
     * announced so every list showing the post updates.
     */
    fun setAudience(post: Post, audience: PostAudience) {
        if (!isOwnPost(post)) return
        scope.launch {
            val token = sessionToken() ?: return@launch
            AudienceSaves.inOrder(post.postIdentifier) {
                // Signing in again must not carry out a choice still waiting.
                if (sessionToken() != token) {
                    _alertMessage.value = "This change wasn't sent because your session ended."
                    return@inOrder
                }
                try {
                    val response = api.setPostAudience(token, post.postIdentifier, SetAudienceRequest(audience.value))
                    val saved = response.body()
                    if (response.isSuccessful && saved != null) {
                        PostEvents.audienceChanged(post.postIdentifier, saved.audience)
                    } else {
                        _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to change the audience. Please try again.")
                    }
                } catch (e: Exception) {
                    Log.e(TAG, "Failed to change audience", e)
                    _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
                }
            }
        }
    }

    /**
     * Saves an edited caption for one of the user's own posts (issue #462). The
     * backend judges the new caption first and keeps the original on a
     * rejection, so the row only changes once the save succeeds; the saved
     * caption is then announced so every list showing the post updates.
     */
    fun editCaption(post: Post, caption: String) {
        val current = currentVersionOf(post) ?: post
        if (caption.isEmpty() || caption == current.caption) return
        scope.launch {
            val token = sessionToken() ?: return@launch
            try {
                val response = api.editPost(token, post.postIdentifier, EditPostRequest(caption))
                val saved = response.body()
                if (response.isSuccessful && saved != null) {
                    // An older save's response arriving after a newer one's is
                    // stale: don't broadcast it.
                    val cached = captionEdits[post.postIdentifier]
                    if (cached != null && savedEditIsNewer(cached.editedTime, saved.editedTime)) return@launch
                    PostEvents.captionEdited(post.postIdentifier, saved.caption, saved.tags.orEmpty(), saved.editedTime)
                } else {
                    _alertMessage.value = ApiErrors.messageFor(response, fallback = "Failed to edit the caption. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to edit caption", e)
                _alertMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /**
     * Likes or unlikes [post], depending on its current server-backed like state.
     * The count and heart update immediately and revert if the request fails.
     */
    fun toggleLike(post: Post) {
        // The backend rejects liking your own post; the control isn't rendered
        // for it, but guard anyway so a stray call can't desync the count.
        if (isOwnPost(post)) return

        val current = currentVersionOf(post) ?: return
        val wasLiked = current.isLiked
        val previousCount = current.likeCount ?: 0
        val liking = !wasLiked

        applyLike(post.postIdentifier, liking, if (liking) previousCount + 1 else maxOf(0, previousCount - 1))

        scope.launch {
            val token = sessionToken()
            if (token == null) {
                applyLike(post.postIdentifier, wasLiked, previousCount)
                return@launch
            }
            try {
                val response = if (liking) {
                    api.likePost(token, post.postIdentifier)
                } else {
                    api.unlikePost(token, post.postIdentifier)
                }
                if (!response.isSuccessful) {
                    applyLike(post.postIdentifier, wasLiked, previousCount)
                    _alertMessage.value = ApiErrors.messageFor(
                        response,
                        fallback = if (liking) "Failed to like the post. Please try again."
                        else "Failed to unlike the post. Please try again."
                    )
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to toggle like on post", e)
                applyLike(post.postIdentifier, wasLiked, previousCount)
                _alertMessage.value =
                    ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /**
     * Saves or unsaves [post], depending on its current server-backed save state.
     * The bookmark updates immediately and reverts if the request fails. Unlike
     * liking, saving your own post is allowed (issue #193/#412).
     */
    fun toggleSave(post: Post) {
        val current = currentVersionOf(post) ?: return
        val wasSaved = current.isSaved == true
        val saving = !wasSaved

        applySave(post.postIdentifier, saving)

        scope.launch {
            val token = sessionToken()
            if (token == null) {
                applySave(post.postIdentifier, wasSaved)
                return@launch
            }
            try {
                val response = if (saving) {
                    api.savePost(token, post.postIdentifier)
                } else {
                    api.unsavePost(token, post.postIdentifier)
                }
                if (!response.isSuccessful) {
                    applySave(post.postIdentifier, wasSaved)
                    _alertMessage.value = ApiErrors.messageFor(
                        response,
                        fallback = if (saving) "Failed to save the post. Please try again."
                        else "Failed to unsave the post. Please try again."
                    )
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to toggle save on post", e)
                applySave(post.postIdentifier, wasSaved)
                _alertMessage.value =
                    ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /**
     * Turns commenting on [post] off or on, depending on its current
     * server-backed state (issue #492). Owner-only — the caller only ever
     * offers this row for the signed-in user's own posts. Updates immediately
     * and reverts if the request fails, mirroring [toggleSave].
     */
    fun toggleCommentsLock(post: Post) {
        val current = currentVersionOf(post) ?: return
        val wasDisabled = current.commentsDisabled == true
        val locking = !wasDisabled

        applyCommentsDisabled(post.postIdentifier, locking)

        scope.launch {
            val token = sessionToken()
            if (token == null) {
                applyCommentsDisabled(post.postIdentifier, wasDisabled)
                return@launch
            }
            try {
                val response = if (locking) {
                    api.lockComments(token, post.postIdentifier)
                } else {
                    api.unlockComments(token, post.postIdentifier)
                }
                if (!response.isSuccessful) {
                    applyCommentsDisabled(post.postIdentifier, wasDisabled)
                    _alertMessage.value = ApiErrors.messageFor(
                        response,
                        fallback = if (locking) "Failed to turn off commenting. Please try again."
                        else "Failed to turn on commenting. Please try again."
                    )
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to toggle comments lock on post", e)
                applyCommentsDisabled(post.postIdentifier, wasDisabled)
                _alertMessage.value =
                    ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /** Files a report against [post] with [reason]. */
    fun reportPost(post: Post, reason: String) {
        val current = currentVersionOf(post) ?: return
        val wasReported = current.isReported
        val previousReason = current.reportReason

        applyReport(post.postIdentifier, isReported = true, reason = reason)

        scope.launch {
            val token = sessionToken()
            if (token == null) {
                applyReport(post.postIdentifier, wasReported, previousReason)
                return@launch
            }
            try {
                val response = api.reportPost(token, post.postIdentifier, ReportRequest(reason))
                if (!response.isSuccessful) {
                    applyReport(post.postIdentifier, wasReported, previousReason)
                    _alertMessage.value = ApiErrors.messageFor(
                        response,
                        fallback = "Failed to report the post. Please try again."
                    )
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to report post", e)
                applyReport(post.postIdentifier, wasReported, previousReason)
                _alertMessage.value =
                    ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /** Retracts the user's own report against [post] (issue #176). */
    fun retractReport(post: Post) {
        val current = currentVersionOf(post) ?: return
        val wasReported = current.isReported
        val previousReason = current.reportReason

        applyReport(post.postIdentifier, isReported = false, reason = null)

        scope.launch {
            val token = sessionToken()
            if (token == null) {
                applyReport(post.postIdentifier, wasReported, previousReason)
                return@launch
            }
            try {
                val response = api.retractReportPost(token, post.postIdentifier)
                if (!response.isSuccessful) {
                    applyReport(post.postIdentifier, wasReported, previousReason)
                    _alertMessage.value = ApiErrors.messageFor(
                        response,
                        fallback = "Failed to retract the report. Please try again."
                    )
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to retract post report", e)
                applyReport(post.postIdentifier, wasReported, previousReason)
                _alertMessage.value =
                    ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    /**
     * Deletes one of the user's own posts and drops it from the list. The list is
     * *not* reloaded: a feed reload would reshuffle the weighted ordering under
     * the user. Other screens learn about the delete through [PostEvents].
     */
    fun deletePost(post: Post) {
        scope.launch {
            val token = sessionToken() ?: return@launch
            try {
                val response = api.deletePost(token, post.postIdentifier)
                if (response.isSuccessful) {
                    removeLocally(post.postIdentifier)
                    PostEvents.postDeleted(post.postIdentifier)
                } else {
                    _alertMessage.value = ApiErrors.messageFor(
                        response,
                        fallback = "Failed to delete the post. Please try again."
                    )
                }
            } catch (e: Exception) {
                Log.e(TAG, "Failed to delete post", e)
                _alertMessage.value =
                    ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    // ------------------------------------------------------------------------
    // Internals
    // ------------------------------------------------------------------------

    private fun loadSession(): UserSession? = try {
        keychainHelper.load(UserSession::class.java, service, account)
    } catch (e: Exception) {
        Log.e(TAG, "Failed to read the stored session", e)
        null
    }

    private fun sessionToken(): String? {
        val session = loadSession()
        if (session == null) {
            Log.e(TAG, "No active session found — cannot perform action")
            _alertMessage.value = "Not logged in."
            return null
        }
        setCurrentUsername(session.username)
        return session.sessionToken
    }

    private fun currentVersionOf(post: Post): Post? =
        posts.value.firstOrNull { it.postIdentifier == post.postIdentifier }

    private fun updatePost(postIdentifier: String, transform: (Post) -> Post) {
        posts.value = posts.value.map {
            if (it.postIdentifier == postIdentifier) transform(it) else it
        }
    }

    // Only the like fields are written back, so a concurrent report can't be
    // clobbered by a like reverting (and vice versa).
    private fun applyLike(postIdentifier: String, isLiked: Boolean, likeCount: Int) {
        updatePost(postIdentifier) { it.copy(isLiked = isLiked, likeCount = likeCount) }
    }

    private fun applyReport(postIdentifier: String, isReported: Boolean, reason: String?) {
        updatePost(postIdentifier) { it.copy(isReported = isReported, reportReason = reason) }
    }

    // Only the saved flag is written back, so a concurrent like/report revert
    // can't clobber it (and vice versa).
    private fun applySave(postIdentifier: String, isSaved: Boolean) {
        updatePost(postIdentifier) { it.copy(isSaved = isSaved) }
    }

    private fun applyCommentsDisabled(postIdentifier: String, commentsDisabled: Boolean) {
        updatePost(postIdentifier) { it.copy(commentsDisabled = commentsDisabled) }
    }

    private fun removeLocally(postIdentifier: String) {
        posts.value = posts.value.filterNot { it.postIdentifier == postIdentifier }
        if (_postForAction.value?.postIdentifier == postIdentifier) _postForAction.value = null
        if (_postToReport.value?.postIdentifier == postIdentifier) _postToReport.value = null
        if (_postToRetract.value?.postIdentifier == postIdentifier) _postToRetract.value = null
        if (_postToEdit.value?.postIdentifier == postIdentifier) _postToEdit.value = null
        if (_postToDelete.value?.postIdentifier == postIdentifier) _postToDelete.value = null
        if (_postToChangeAudience.value?.postIdentifier == postIdentifier) _postToChangeAudience.value = null
    }
}
