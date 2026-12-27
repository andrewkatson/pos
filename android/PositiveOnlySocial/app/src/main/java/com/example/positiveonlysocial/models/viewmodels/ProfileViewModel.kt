package com.example.positiveonlysocial.models.viewmodels

import android.util.Log
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.example.positiveonlysocial.api.ApiErrors
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.FollowCategory
import com.example.positiveonlysocial.data.model.Post
import com.example.positiveonlysocial.data.model.ProfileDetailsResponse
import com.example.positiveonlysocial.data.model.ReportRequest
import com.example.positiveonlysocial.data.model.SetBioRequest
import com.example.positiveonlysocial.data.model.SetMoodRequest
import com.example.positiveonlysocial.data.model.SetCategoryRequest
import com.example.positiveonlysocial.data.model.SetProfilePhotoRequest
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.data.uploader.ImageUploader
import com.example.positiveonlysocial.util.PostEvents
import com.example.positiveonlysocial.util.SessionEvents
import com.example.positiveonlysocial.util.UsernameChange
import com.example.positiveonlysocial.util.AudienceSaves
import com.example.positiveonlysocial.util.withSavedAudiences
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val TAG = "ProfileViewModel"

class ProfileViewModel(
    private val api: PositiveOnlySocialAPI,
    private val keychainHelper: KeychainHelperProtocol,
    private val account: String = "userSessionToken",
    // Uploads the JPEG bytes to the presigned S3 URL. Defaulted to the real
    // ImageUploader (compress + EXIF-strip + PUT), and injectable so unit tests
    // can substitute a no-op — the real one decodes a Bitmap, which needs the
    // Android framework (issue #7).
    private val uploadBytes: suspend (ByteArray, String) -> Unit = { data, url ->
        ImageUploader().upload(data, url)
    }
) : ViewModel() {

    // Published properties
    private val _profileDetails = MutableStateFlow<ProfileDetailsResponse?>(null)
    val profileDetails: StateFlow<ProfileDetailsResponse?> = _profileDetails.asStateFlow()

    private val _userPosts = MutableStateFlow<List<Post>>(emptyList())
    val userPosts: StateFlow<List<Post>> = _userPosts.asStateFlow()

    private val _isLoading = MutableStateFlow(false)
    val isLoading: StateFlow<Boolean> = _isLoading.asStateFlow()

    private val _isFollowing = MutableStateFlow(false)
    val isFollowing: StateFlow<Boolean> = _isFollowing.asStateFlow()

    // The viewer's relationship category for this profile (issue #392); only
    // meaningful while following.
    private val _followCategory = MutableStateFlow(FollowCategory.FOLLOWING)
    val followCategory: StateFlow<FollowCategory> = _followCategory.asStateFlow()

    private val _isBlocked = MutableStateFlow(false)
    val isBlocked: StateFlow<Boolean> = _isBlocked.asStateFlow()

    // The viewer's own standing report of this account (issue #602), and the
    // reason they gave, so the menu offers Retract Report and shows it.
    private val _isAccountReported = MutableStateFlow(false)
    val isAccountReported: StateFlow<Boolean> = _isAccountReported.asStateFlow()

    private val _accountReportReason = MutableStateFlow<String?>(null)
    val accountReportReason: StateFlow<String?> = _accountReportReason.asStateFlow()

    // True while a report or retraction of this account is in flight. Both
    // share it so they never overlap: a report whose response is slow could
    // otherwise land after a later retraction and set the reported state back.
    private val _isAccountReportBusy = MutableStateFlow(false)
    val isAccountReportBusy: StateFlow<Boolean> = _isAccountReportBusy.asStateFlow()

    private val _reportErrorMessage = MutableStateFlow<String?>(null)
    val reportErrorMessage: StateFlow<String?> = _reportErrorMessage.asStateFlow()

    // A follow / unfollow / cancel-request call is in flight (issue #96). The
    // Follow button is disabled meanwhile, and toggleFollow ignores taps, so a
    // quick second tap can't send "cancel" before the "follow" it would cancel
    // has reached the server.
    private val _isFollowBusy = MutableStateFlow(false)
    val isFollowBusy: StateFlow<Boolean> = _isFollowBusy.asStateFlow()

    // Set when an unfollow or block may have just revoked access to a profile
    // whose privacy the cached payload can't vouch for (issue #96): the screen
    // hides the counts until a fresh profile read clears it — indefinitely if
    // that read fails, so stale counts never stand for a now-private account.
    private val _awaitingRevalidation = MutableStateFlow(false)
    val awaitingRevalidation: StateFlow<Boolean> = _awaitingRevalidation.asStateFlow()

    private val _errorMessage = MutableStateFlow<String?>(null)
    val errorMessage: StateFlow<String?> = _errorMessage.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    private val _isOwnProfile = MutableStateFlow(false)
    val isOwnProfile: StateFlow<Boolean> = _isOwnProfile.asStateFlow()

    // True while the owner's profile-photo set/remove is in flight (issue #7), so
    // the header can disable the controls and show a spinner.
    private val _isPhotoBusy = MutableStateFlow(false)
    val isPhotoBusy: StateFlow<Boolean> = _isPhotoBusy.asStateFlow()

    // Photo-specific error (issue #7), shown next to the photo controls in the
    // header rather than via the shared errorMessage (which the profile screen
    // uses for load failures). Covers the whole flow: reading the picked bytes,
    // the presigned upload, and the set/remove calls.
    private val _photoErrorMessage = MutableStateFlow<String?>(null)
    val photoErrorMessage: StateFlow<String?> = _photoErrorMessage.asStateFlow()

    // Bio editing (issue #380). Unlike the photo, a bio is plain text moderated
    // synchronously, so a rejection comes back inline (no pending/approved state
    // to poll) — surfaced through _bioErrorMessage so the editor can show it.
    private val _isBioBusy = MutableStateFlow(false)
    val isBioBusy: StateFlow<Boolean> = _isBioBusy.asStateFlow()

    private val _bioErrorMessage = MutableStateFlow<String?>(null)
    val bioErrorMessage: StateFlow<String?> = _bioErrorMessage.asStateFlow()

    // Mood editing (issue #628): a preset, or free text moderated synchronously
    // like the bio, so a rejection comes back inline through _moodErrorMessage.
    private val _isMoodBusy = MutableStateFlow(false)
    val isMoodBusy: StateFlow<Boolean> = _isMoodBusy.asStateFlow()

    private val _moodErrorMessage = MutableStateFlow<String?>(null)
    val moodErrorMessage: StateFlow<String?> = _moodErrorMessage.asStateFlow()

    // Keeps the authoritative post_count in step when the signed-in user deletes
    // one of their posts (issue #437). The Posts stat now reads
    // profileDetails.postCount rather than the paginated grid size, so a delete
    // has to drop the count too.
    //
    // A user can only delete their *own* posts, so this only applies on their own
    // profile — a delete while viewing someone else's profile is for a post not
    // counted here. Gating on isOwnProfile (rather than on grid membership) is
    // deliberate: PostListActions.deletePost() removes the post from the shared
    // list *before* it emits PostEvents.postDeleted, so by the time this runs the
    // grid no longer holds the id; and it correctly decrements even for a post
    // deleted from a page that was never loaded into the grid.
    private val postCountDeleteWatcher = viewModelScope.launch {
        PostEvents.deletedPostIds.collect {
            if (_isOwnProfile.value) {
                _profileDetails.update { details ->
                    details?.let { it.copy(postCount = maxOf(0, it.postCount - 1)) }
                }
            }
        }
    }

    /**
     * Like / report / retract-report / delete for the posts in this profile's
     * grid, so they can be acted on without opening each one (issue #267).
     * Deleting drops the post from [userPosts]; [postCountDeleteWatcher] keeps
     * the Posts stat (backed by profileDetails.postCount, issue #437) in step.
     */
    val postActions = PostListActions(api, keychainHelper, viewModelScope, _userPosts, account)

    // Reconciling async post classification (issue #282): a short bounded poll
    // runs while any of the *viewer's own* posts is pending, then stops; the
    // ordinary mount/pull-to-refresh reload is the backstop after that. A
    // rejection surfaces once through `reviewNotice`.
    //
    // This lives here rather than in HomeViewModel because the Profile tab's
    // grid is this view model's (issue #347). Only your own posts ever carry a
    // status — everyone else's pending/hidden posts are filtered out
    // server-side — so a non-own profile simply never has anything to poll.
    private val _reviewNotice = MutableStateFlow<String?>(null)
    val reviewNotice: StateFlow<String?> = _reviewNotice.asStateFlow()

    private var statusPollJob: Job? = null
    private var statusPollAttempts = 0
    // ~30s of checks, 3s apart. Internal so tests can shorten the interval.
    var statusPollIntervalMs = 3000L
    private val statusPollMaxAttempts = 10
    /** At most this many pending posts are polled per round (see
     * startStatusPollIfNeeded for the rate-limit math). */
    private val statusPollMaxPosts = 3

    fun dismissReviewNotice() {
        _reviewNotice.value = null
    }

    private val service = "positive-only-social.Positive-Only-Social"

    // Pagination state
    private var currentPage = 0
    private val _reachedEnd = MutableStateFlow(false)
    /**
     * True once a page comes back empty: every post is loaded, so the screen
     * shows the "you finished!" banner (issue #528). Mirrors [canLoadMore]; a
     * failed load leaves it alone, since that doesn't mean the list ran out.
     */
    val reachedEnd: StateFlow<Boolean> = _reachedEnd.asStateFlow()

    private var canLoadMore = true
        set(value) {
            field = value
            _reachedEnd.value = !value
        }

    // The username this view model last loaded, so an event-driven refresh
    // (follow request decisions, issue #96) knows which profile to reload.
    private var loadedUsername: String? = null

    // The signed-in account's current name. Kept up to date with renames
    // (issue #594), so ownership never compares against a name the account
    // has since given up — whether the rename lands before, during or after a
    // load.
    private var sessionUsername: String? = null

    // Names the account gave up while this profile was alive, with when the
    // server says their hold ends (epoch ms). A response requested before a
    // rename still carries the old name; it counts as yours only while the
    // server holds that name for you, never after (someone else may take it).
    private val heldFormerUsernames = mutableMapOf<String, Long>()

    private fun isOwn(profileUsername: String): Boolean {
        if (isOwnUsername(sessionUsername.orEmpty(), profileUsername)) return true
        val heldUntil = heldFormerUsernames[profileUsername] ?: return false
        return heldUntil > System.currentTimeMillis()
    }

    /** Ownership from the current session name and, once loaded, the
     * profile's own name (a link to a former handle resolves to the account
     * under its current name). */
    private fun recomputeOwnership(requestedUsername: String?) {
        val profileUsername = _profileDetails.value?.username ?: requestedUsername ?: return
        _isOwnProfile.value = isOwn(profileUsername)
    }

    /** Whether this model holds data loaded for a name other than [username]. */
    fun hasLoadedOtherThan(username: String): Boolean {
        val loaded = loadedUsername
        return loaded != null && loaded != username
    }

    /** Drops what was loaded and loads [username] instead. Used by the Profile
     * tab when the signed-in account's name changes underneath it (issue #594)
     * and the data it has may belong to whoever holds the old name now. */
    fun retarget(username: String) {
        // A refresh queued for the old name would otherwise run when the load in
        // flight finishes and bring the old name's profile back.
        queuedRefreshUsername = null
        _profileDetails.value = null
        fetchProfile(username)
    }

    /** Follows a rename of the signed-in account (issue #594): a profile
     * already loaded as yours is renamed in place, so it stays yours. */
    private fun applyRename(change: UsernameChange) {
        val previous = sessionUsername ?: return
        sessionUsername = change.username
        val held = change.formerUsername
        val heldUntil = change.formerHeldUntilMillis
        if (held != null && heldUntil != null && held != change.username) {
            heldFormerUsernames[held] = heldUntil
        }
        heldFormerUsernames.remove(change.username)
        // Relabel only when the server confirms the name this device had is the
        // one still held for the account. After renames missed here (A -> B -> C)
        // the held name is B, and A — and a profile loaded under it — may
        // belong to someone else by now.
        val previousStillHeld = held == previous && heldUntil != null && heldUntil > System.currentTimeMillis()
        if (previousStillHeld) {
            if (loadedUsername == previous) loadedUsername = change.username
            _profileDetails.update { details ->
                if (details != null && details.username == previous) details.copy(username = change.username) else details
            }
        }
        recomputeOwnership(loadedUsername)
    }

    // Bumped by every profile load and by the fail-closed privacy update (issue
    // #96). Each load remembers the generation it started in and drops its
    // results if a newer one has begun since, so a slow, older response can't
    // land after the fail-closed private state and restore a stale public
    // profile and grid.
    private var loadGeneration = 0

    // A refresh asked for while another load was in flight; it runs as soon as
    // that load finishes. Several requests in the meantime coalesce into one,
    // which reads after all of them.
    private var queuedRefreshUsername: String? = null

    private fun runQueuedRefresh() {
        val username = queuedRefreshUsername ?: return
        queuedRefreshUsername = null
        refreshProfile(username)
    }

    init {
        // A rename synced or made while this profile is alive (issue #594).
        viewModelScope.launch {
            SessionEvents.usernameChanges.collect { applyRename(it) }
        }
        // Approving or denying follow requests changes the owner's request badge
        // and follower count; refresh their own profile when it happens.
        viewModelScope.launch {
            FollowRequestEvents.decisions.collect {
                val username = loadedUsername
                if (_isOwnProfile.value && username != null) refreshProfile(username)
            }
        }
    }

    fun fetchProfile(username: String) {
        _isLoading.value = true
        _errorMessage.value = null

        // Reset pagination state when loading a new profile
        currentPage = 0
        canLoadMore = true
        _userPosts.value = emptyList() // Clear old posts immediately
        _awaitingRevalidation.value = false
        val generation = ++loadGeneration

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot fetch profile")
                    // Fail safe: without a session we can't claim this is the
                    // user's own profile, so don't leave a stale `true` that would
                    // wrongly hide Follow/Block on someone else's profile.
                    _isOwnProfile.value = false
                    return@launch
                }

                sessionUsername = userSession.username
                _isOwnProfile.value = isOwnUsername(userSession.username, username)
                loadedUsername = username

                // Fetch Profile Details
                val reportGen = reportStateGeneration
                val moodGen = moodGeneration
                val profileResponse = api.getProfileDetails(userSession.sessionToken, username)
                if (generation != loadGeneration) return@launch
                if (profileResponse.isSuccessful) {
                    val profile = profileResponse.body()
                    _profileDetails.value = withSavedMood(profile, moodGen)
                    // Against the current session name, not the one read when
                    // this request started: a rename may have landed meanwhile.
                    recomputeOwnership(username)
                    _awaitingRevalidation.value = false
                    _isFollowing.value = profile?.isFollowing ?: false
                    _followCategory.value = FollowCategory.from(profile?.followCategory)
                    _isBlocked.value = profile?.isBlocked ?: false
                    applyReportState(profile, reportGen)
                } else {
                    _errorMessage.value = ApiErrors.messageFor(profileResponse, fallback = "Failed to load this profile. Please try again.")
                }

                // Fetch Initial User Posts (Page 0)
                val audienceMark = AudienceSaves.mark()
                val postsResponse = api.getPostsForUser(userSession.sessionToken, username, 0)
                if (generation != loadGeneration) return@launch
                if (postsResponse.isSuccessful) {
                    val newPosts = (postsResponse.body() ?: emptyList()).withSavedAudiences(audienceMark)
                    _userPosts.value = newPosts

                    if (newPosts.isEmpty()) {
                        canLoadMore = false
                    } else {
                        currentPage += 1
                    }
                } else {
                    if (_errorMessage.value == null) {
                        _errorMessage.value = ApiErrors.messageFor(postsResponse, fallback = "Failed to load posts. Please try again.")
                    }
                }

            } catch (e: Exception) {
                _errorMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
                Log.e(TAG, "Error fetching profile", e)
            } finally {
                _isLoading.value = false
                runQueuedRefresh()
            }
        }
    }

    /**
     * Pull-to-refresh: resets pagination and reloads the profile's details and
     * posts from the first page, replacing the existing list with the freshest
     * posts from the backend.
     */
    fun refreshProfile(username: String) {
        // Don't refresh while a paginated fetch is in flight; they share
        // _userPosts/currentPage/canLoadMore and would otherwise race. Queue it
        // instead of dropping it: an event-driven refresh (a follow request
        // answered while another reload is running, issue #96) must still
        // happen, or the badge and counts stay one decision behind.
        if (_isRefreshing.value || _isLoading.value) {
            queuedRefreshUsername = username
            return
        }

        _isRefreshing.value = true
        _errorMessage.value = null
        val generation = ++loadGeneration

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot refresh profile")
                    return@launch
                }
                sessionUsername = userSession.username

                val reportGen = reportStateGeneration
                val moodGen = moodGeneration

                val profileResponse = api.getProfileDetails(userSession.sessionToken, username)
                if (generation != loadGeneration) return@launch
                if (profileResponse.isSuccessful) {
                    val profile = profileResponse.body()
                    _profileDetails.value = withSavedMood(profile, moodGen)
                    // Against the current session name, not the one read when
                    // this request started: a rename may have landed meanwhile.
                    recomputeOwnership(username)
                    _awaitingRevalidation.value = false
                    _isFollowing.value = profile?.isFollowing ?: false
                    _followCategory.value = FollowCategory.from(profile?.followCategory)
                    _isBlocked.value = profile?.isBlocked ?: false
                    applyReportState(profile, reportGen)
                } else {
                    // Surface the failure instead of silently leaving follow/block
                    // state stale (mirrors fetchProfile()).
                    _errorMessage.value = ApiErrors.messageFor(profileResponse, fallback = "Failed to load this profile. Please try again.")
                }

                val audienceMark = AudienceSaves.mark()
                val postsResponse = api.getPostsForUser(userSession.sessionToken, username, 0)
                if (generation != loadGeneration) return@launch
                if (postsResponse.isSuccessful) {
                    val newPosts = (postsResponse.body() ?: emptyList()).withSavedAudiences(audienceMark)
                    _userPosts.value = newPosts
                    canLoadMore = newPosts.isNotEmpty()
                    currentPage = if (newPosts.isEmpty()) 0 else 1
                    // A fresh first page grants a fresh reconcile-poll budget (#282).
                    statusPollAttempts = 0
                    startStatusPollIfNeeded()
                } else if (_errorMessage.value == null) {
                    _errorMessage.value = ApiErrors.messageFor(postsResponse, fallback = "Failed to load posts. Please try again.")
                }
            } catch (e: Exception) {
                _errorMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
                Log.e(TAG, "Error refreshing profile", e)
            } finally {
                _isRefreshing.value = false
                runQueuedRefresh()
            }
        }
    }

    fun fetchUserPosts(username: String) {
        // Guard against multiple fetches, reaching the end, or racing a
        // pull-to-refresh (which resets the pagination cursor).
        if (_isLoading.value || _isRefreshing.value || !canLoadMore) return

        _isLoading.value = true
        val generation = loadGeneration

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot fetch posts")
                    return@launch
                }

                val audienceMark = AudienceSaves.mark()
                val response = api.getPostsForUser(userSession.sessionToken, username, currentPage)
                // Superseded (issue #96): an unfollow/block or privacy change
                // cleared the grid since this page was requested, so it must not
                // repopulate it.
                if (generation != loadGeneration) return@launch

                if (response.isSuccessful) {
                    val newPosts = (response.body() ?: emptyList()).withSavedAudiences(audienceMark)

                    if (newPosts.isEmpty()) {
                        canLoadMore = false
                    } else {
                        // Append new posts to existing list
                        _userPosts.value += newPosts
                        currentPage += 1
                    }
                    startStatusPollIfNeeded()
                } else {
                    Log.e(TAG, "Failed to fetch more posts: ${response.errorBody()?.string()}")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Error fetching more posts", e)
            } finally {
                _isLoading.value = false
                runQueuedRefresh()
            }
        }
    }

    /**
     * Starts (or continues) the short bounded status poll (#282) when any of
     * the viewer's own posts is still pending classification. No-op when
     * nothing is pending, a poll is already scheduled, or the budget is spent.
     */
    private fun startStatusPollIfNeeded() {
        // The grid is newest-first, so this polls the most recent pending
        // posts; the cap keeps the worst case (3 posts every 3s = 60
        // requests/min) inside the status endpoint's 120/m per-user rate
        // limit, and older pending posts reconcile on refresh.
        val pendingIds = _userPosts.value.filter { it.status == "pending" }
            .take(statusPollMaxPosts)
            .map { it.postIdentifier }
        if (pendingIds.isEmpty() || statusPollJob != null || statusPollAttempts >= statusPollMaxAttempts) return

        statusPollJob = viewModelScope.launch {
            delay(statusPollIntervalMs)
            // Clear before polling so the poll round itself can re-arm the
            // next round (directly or via the reload it triggers).
            statusPollJob = null
            statusPollAttempts += 1
            pollPendingStatuses(pendingIds)
        }
    }

    /**
     * One poll round (#282): check each pending post's status. When any has
     * resolved, reload the grid (approved posts lose their badge; final
     * rejections drop out) and surface a rejection notice; otherwise re-arm
     * the timer within the budget.
     */
    private suspend fun pollPendingStatuses(pendingIds: List<String>) {
        val userSession = keychainHelper.load(UserSession::class.java, service, account) ?: return

        var anyResolved = false
        for (postId in pendingIds) {
            try {
                val response = api.getPostStatus(userSession.sessionToken, postId)
                val body = response.body()
                if (response.isSuccessful && body != null && body.status != "pending") {
                    anyResolved = true
                    if (body.status == "rejected" || body.status == "rejected_final") {
                        _reviewNotice.value = body.message
                            ?: "One of your recent posts did not pass automated review."
                    }
                }
            } catch (e: Exception) {
                Log.e(TAG, "Error polling post status for $postId", e)
            }
        }

        if (anyResolved) {
            refreshProfile(userSession.username)
        } else {
            startStatusPollIfNeeded()
        }
    }

    /**
     * Sets the signed-in user's profile photo (issue #7): uploads the JPEG bytes
     * via the same presigned pipeline post images use (createUploadUrl +
     * ImageUploader), hands the canonical URL to setProfilePhoto, then reloads
     * the profile so the header reflects the new pending/approved state. The
     * caller reads the picked photo's bytes (it needs a Context); the byte-free
     * upload + set + reload live here.
     */
    fun setProfilePhoto(username: String, imageBytes: ByteArray) {
        if (_isPhotoBusy.value) return
        _isPhotoBusy.value = true
        _photoErrorMessage.value = null

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot set profile photo")
                    _photoErrorMessage.value = "Not logged in."
                    return@launch
                }
                val token = userSession.sessionToken

                val uploadUrlResponse = api.createUploadUrl(token)
                val uploadUrlBody = uploadUrlResponse.body()
                if (!uploadUrlResponse.isSuccessful || uploadUrlBody == null) {
                    _photoErrorMessage.value = "Could not update your profile photo. Please try again."
                    return@launch
                }

                uploadBytes(imageBytes, uploadUrlBody.uploadUrl)

                val setResponse = api.setProfilePhoto(token, SetProfilePhotoRequest(uploadUrlBody.imageUrl))
                if (!setResponse.isSuccessful) {
                    _photoErrorMessage.value = ApiErrors.messageFor(setResponse, fallback = "Could not update your profile photo. Please try again.")
                    return@launch
                }

                // Reload so the header shows the new photo / review state. On
                // async backends it reads back as pending; the eager path and the
                // stub have already approved it.
                reloadProfileDetails(username, token)
            } catch (e: Exception) {
                Log.e(TAG, "Error setting profile photo", e)
                _photoErrorMessage.value = ApiErrors.messageFor(e, fallback = "Could not update your profile photo. Please try again.")
            } finally {
                _isPhotoBusy.value = false
            }
        }
    }

    /**
     * Surface an error when the picked profile photo can't be read from the
     * content resolver — e.g. a lapsed picker grant throwing SecurityException,
     * or a null input stream — so the "Add/Change photo" action doesn't appear
     * to silently do nothing. Mirrors NewPostScreen's read-failure handling.
     */
    fun onProfilePhotoReadFailed() {
        _photoErrorMessage.value = "Could not read the selected image. Please try again."
    }

    /** Removes the signed-in user's profile photo (issue #7), then reloads. */
    fun removeProfilePhoto(username: String) {
        if (_isPhotoBusy.value) return
        _isPhotoBusy.value = true
        _photoErrorMessage.value = null

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot remove profile photo")
                    _photoErrorMessage.value = "Not logged in."
                    return@launch
                }
                val token = userSession.sessionToken

                val response = api.removeProfilePhoto(token)
                if (response.isSuccessful) {
                    reloadProfileDetails(username, token)
                } else {
                    _photoErrorMessage.value = ApiErrors.messageFor(response, fallback = "Could not remove your profile photo. Please try again.")
                }
            } catch (e: Exception) {
                Log.e(TAG, "Error removing profile photo", e)
                _photoErrorMessage.value = ApiErrors.messageFor(e, fallback = "Could not remove your profile photo. Please try again.")
            } finally {
                _isPhotoBusy.value = false
            }
        }
    }

    /**
     * Reloads just the profile details (not the post grid), used after a
     * photo set/remove so the header avatar and owner-only status refresh
     * without disturbing pagination.
     */
    private suspend fun reloadProfileDetails(username: String, token: String) {
        val reportGen = reportStateGeneration
        val moodGen = moodGeneration
        val profileResponse = api.getProfileDetails(token, username)
        if (profileResponse.isSuccessful) {
            val profile = profileResponse.body()
            _profileDetails.value = withSavedMood(profile, moodGen)
            _isFollowing.value = profile?.isFollowing ?: false
            _isBlocked.value = profile?.isBlocked ?: false
            applyReportState(profile, reportGen)
        } else {
            // The set/remove itself succeeded but this refresh didn't, so the
            // header would keep showing the old avatar/state. Surface it as a
            // photo error (a thrown network failure is already caught by the
            // calling set/remove) so the action doesn't look like it failed.
            _photoErrorMessage.value = ApiErrors.messageFor(
                profileResponse,
                fallback = "Your change was saved, but the profile couldn't refresh — pull to refresh."
            )
        }
    }

    /** Clears any inline bio error, e.g. when the editor is dismissed or reopened. */
    fun clearBioError() {
        _bioErrorMessage.value = null
    }

    /** Clears any inline mood error, e.g. when the editor is dismissed or reopened. */
    fun clearMoodError() {
        _moodErrorMessage.value = null
    }

    /**
     * Sets (or clears, with a blank string) the signed-in user's mood (issue
     * #628). On success the stored mood is written straight into
     * [profileDetails], the same no-reload pattern as [updateBio]. A free-form
     * mood the server rejects is surfaced through [moodErrorMessage].
     * [onSuccess] runs only on a successful save.
     */
    fun updateMood(newMood: String, onSuccess: () -> Unit = {}) {
        if (_isMoodBusy.value) return
        _isMoodBusy.value = true
        _moodErrorMessage.value = null

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot update mood")
                    _moodErrorMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.setMood(userSession.sessionToken, SetMoodRequest(newMood))
                if (response.isSuccessful) {
                    val storedMood = response.body()?.mood ?: newMood.trim()
                    // A profile load already in flight predates this mood;
                    // withSavedMood keeps it from putting the old one back.
                    moodGeneration++
                    savedMood = storedMood
                    _profileDetails.value = _profileDetails.value?.copy(mood = storedMood)
                    onSuccess()
                } else {
                    _moodErrorMessage.value = ApiErrors.messageFor(
                        response,
                        fallback = "Could not update your mood. Please try again."
                    )
                }
            } catch (e: Exception) {
                Log.e(TAG, "Error updating mood", e)
                _moodErrorMessage.value = ApiErrors.messageFor(e, fallback = "Could not update your mood. Please try again.")
            } finally {
                _isMoodBusy.value = false
            }
        }
    }

    /**
     * Sets (or clears, with a blank string) the signed-in user's bio (issue
     * #380). On success the new bio (returned by the endpoint) is written
     * straight into [profileDetails] so the header updates without a reload. A
     * non-positive bio is rejected by the server and surfaced through
     * [bioErrorMessage] without changing the stored bio. [onSuccess] runs only
     * on a successful save, so the caller can dismiss the editor.
     */
    fun updateBio(newBio: String, onSuccess: () -> Unit = {}) {
        if (_isBioBusy.value) return
        _isBioBusy.value = true
        _bioErrorMessage.value = null

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot update bio")
                    _bioErrorMessage.value = "Not logged in."
                    return@launch
                }
                val token = userSession.sessionToken

                val response = api.setBio(token, SetBioRequest(newBio))
                if (response.isSuccessful) {
                    // setBio returns the stored bio, so update it directly rather
                    // than reloading the whole profile — reloadProfileDetails
                    // reports refresh failures as a *photo* error, which would be
                    // misleading right after a successful bio save.
                    val storedBio = response.body()?.bio ?: newBio
                    _profileDetails.value = _profileDetails.value?.copy(bio = storedBio)
                    onSuccess()
                } else {
                    _bioErrorMessage.value = ApiErrors.messageFor(
                        response,
                        fallback = "Could not update your bio. Please try again."
                    )
                }
            } catch (e: Exception) {
                Log.e(TAG, "Error updating bio", e)
                _bioErrorMessage.value = ApiErrors.messageFor(e, fallback = "Could not update your bio. Please try again.")
            } finally {
                _isBioBusy.value = false
            }
        }
    }

    fun toggleFollow(username: String) {
        val currentProfile = _profileDetails.value ?: return
        if (_isFollowBusy.value) return
        _isFollowBusy.value = true
        // "Requested" → withdraw the pending request (issue #96).
        if (currentProfile.followRequestPending == true) {
            cancelFollowRequest(username, currentProfile)
            return
        }
        val isFollowing = currentProfile.isFollowing
        // Following a private account files a request instead (issue #96), so it
        // shows "Requested" rather than "Following" and leaves the counts alone.
        val expectsRequest = !isFollowing && currentProfile.isPrivate == true

        if (expectsRequest) {
            _profileDetails.value = currentProfile.copy(followRequestPending = true)
        } else {
            // Optimistic Update. Keep _isFollowing in sync with the profile so the
            // follow button and the follower count never drift apart.
            _profileDetails.value = currentProfile.copy(
                isFollowing = !isFollowing,
                // A fresh follow starts in the default "following" bucket; unfollowing
                // clears the category to null to match the API contract (#392).
                followCategory = if (isFollowing) null else FollowCategory.FOLLOWING.value,
                followerCount = if (isFollowing) currentProfile.followerCount - 1 else currentProfile.followerCount + 1
            )
            _isFollowing.value = !isFollowing
            // Reset the category state either way: it's the default for a fresh
            // follow and meaningless (null on the wire) once unfollowed.
            _followCategory.value = FollowCategory.FOLLOWING
        }

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot toggle follow")
                    // No call was made, so undo the optimistic follow/request.
                    _profileDetails.value = currentProfile
                    _isFollowing.value = isFollowing
                    _followCategory.value = FollowCategory.from(currentProfile.followCategory)
                    _errorMessage.value = "Not logged in."
                    return@launch
                }

                val response = if (isFollowing) {
                    api.unfollowUser(userSession.sessionToken, username)
                } else {
                    api.followUser(userSession.sessionToken, username)
                }

                if (!response.isSuccessful) {
                    // Revert on failure
                    _profileDetails.value = currentProfile
                    _isFollowing.value = isFollowing
                    _followCategory.value = FollowCategory.from(currentProfile.followCategory)
                    _errorMessage.value = "Failed to update follow status"
                } else if (isFollowing) {
                    // Losing the follow edge may revoke access: the account may
                    // have gone private since this profile loaded, which the cached
                    // isPrivate can't tell. Fail closed — drop the grid and hide
                    // the counts, superseding any load in flight — and reload what
                    // the viewer may still see (issue #96).
                    loadGeneration++
                    _userPosts.value = emptyList()
                    _awaitingRevalidation.value = true
                    refreshProfile(username)
                } else {
                    // The server has the final word on whether the account is
                    // private (it may have changed since the profile loaded).
                    val filedRequest = response.body()?.followRequestPending == true
                    if (filedRequest != expectsRequest) {
                        // The owner changed their privacy since this profile
                        // loaded, so the cached privacy, counts and grid are all
                        // stale. Reload them (and the follow state with them)
                        // rather than patching only the button.
                        if (filedRequest) {
                            // Supersede any load still in flight, so its older
                            // response can't undo what follows.
                            loadGeneration++
                            // The account went private. Fail closed before the
                            // best-effort reload: the cached public grid and
                            // counts must not stay on screen for someone who is
                            // now only a requester.
                            _profileDetails.value = currentProfile.copy(
                                isPrivate = true,
                                followRequestPending = true,
                                isFollowing = false,
                                followCategory = null,
                                postCount = 0,
                                followerCount = 0,
                                followingCount = 0
                            )
                            _isFollowing.value = false
                            _userPosts.value = emptyList()
                        } else {
                            // The account went public and the server just created
                            // the follow: apply that now, so a failed reload can't
                            // leave it showing Requested (whose cancel can't work).
                            loadGeneration++
                            _profileDetails.value = currentProfile.copy(
                                isPrivate = false,
                                isFollowing = true,
                                followRequestPending = false,
                                followCategory = FollowCategory.FOLLOWING.value
                            )
                            _isFollowing.value = true
                            _followCategory.value = FollowCategory.FOLLOWING
                        }
                        refreshProfile(username)
                    } else {
                        // Confirmed as expected. A profile load that started before
                        // this call may still land and undo it (flipping the button
                        // back), so supersede it and re-apply the confirmed state.
                        loadGeneration++
                        _profileDetails.value = if (filedRequest) {
                            currentProfile.copy(followRequestPending = true)
                        } else {
                            currentProfile.copy(
                                isFollowing = true,
                                followCategory = FollowCategory.FOLLOWING.value,
                                followerCount = currentProfile.followerCount + 1
                            )
                        }
                        _isFollowing.value = !filedRequest
                        // The bump also dropped any posts/details load still in
                        // flight (e.g. the first page), so start a replacement;
                        // it queues behind a running load and reconciles counts.
                        refreshProfile(username)
                    }
                }
            } catch (e: Exception) {
                // Revert on error
                _profileDetails.value = currentProfile
                _isFollowing.value = isFollowing
                _followCategory.value = FollowCategory.from(currentProfile.followCategory)
                _errorMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            } finally {
                _isFollowBusy.value = false
            }
        }
    }

    /**
     * Withdraws the viewer's pending request to follow this private account
     * (issue #96). Optimistic: flips back to "Follow" and restores "Requested"
     * if the call fails.
     */
    private fun cancelFollowRequest(username: String, currentProfile: ProfileDetailsResponse) {
        _profileDetails.value = currentProfile.copy(followRequestPending = false)
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    _profileDetails.value = currentProfile
                    _errorMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.cancelFollowRequest(userSession.sessionToken, username)
                if (!response.isSuccessful) {
                    // Most likely the owner already answered the request (or went
                    // public and approved it) while this profile was open, so the
                    // cached "Requested" state is stale. Reload the profile and
                    // grid rather than restore it — the viewer may now follow.
                    // Restore the last known state first, so a failed reload
                    // leaves "Requested" rather than a guess.
                    _profileDetails.value = currentProfile
                    refreshProfile(username)
                } else {
                    // Confirmed: supersede any older profile load so it can't put
                    // "Requested" back, and re-apply the cancelled state.
                    loadGeneration++
                    _profileDetails.value = currentProfile.copy(followRequestPending = false)
                    // Replace whatever load the bump dropped.
                    refreshProfile(username)
                }
            } catch (e: Exception) {
                // A transport error is ambiguous: the server may already have
                // cancelled before the response was lost. Restore the last known
                // state, then reconcile, as the HTTP-error branch does.
                _profileDetails.value = currentProfile
                _errorMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
                refreshProfile(username)
            } finally {
                _isFollowBusy.value = false
            }
        }
    }

    /**
     * Re-categorizes the relationship (issue #392). Optimistic: updates the
     * selection immediately and reverts if the call fails.
     */
    fun changeCategory(username: String, newCategory: FollowCategory) {
        val currentProfile = _profileDetails.value ?: return
        if (!_isFollowing.value || newCategory == _followCategory.value) return

        val previous = _followCategory.value
        _followCategory.value = newCategory
        _profileDetails.value = currentProfile.copy(followCategory = newCategory.value)

        // Only undo this request's optimistic update if a newer changeCategory
        // hasn't since moved the selection elsewhere — otherwise a slow failure
        // would clobber the user's newer choice.
        fun revertIfStillCurrent() {
            if (_followCategory.value == newCategory) {
                _followCategory.value = previous
                _profileDetails.value = currentProfile
            }
        }

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    revertIfStillCurrent()
                    _errorMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.setFollowCategory(
                    userSession.sessionToken, username, SetCategoryRequest(newCategory.value))
                if (!response.isSuccessful) {
                    revertIfStillCurrent()
                    _errorMessage.value = "Failed to update relationship"
                }
            } catch (e: Exception) {
                revertIfStillCurrent()
                _errorMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    // Bumped by every confirmed report or retraction (issue #602). Each profile
    // read captures it before its request and applies the report state only if
    // it is unchanged, so a read that was already in flight cannot land after
    // the mutation and restore the old menu action. Separate from
    // loadGeneration so the posts load alongside it is not discarded.
    private var reportStateGeneration = 0

    // Bumped by a saved mood (issue #628). A profile load remembers the
    // generation it started in; if a mood was saved since, its response
    // predates that mood, so the mood on screen is kept. Separate from
    // loadGeneration so a save doesn't also drop the post grid in flight.
    private var moodGeneration = 0

    // The mood the last save stored, kept apart from _profileDetails so it
    // survives a save that lands before the first profile load does.
    private var savedMood: String? = null

    private fun withSavedMood(profile: ProfileDetailsResponse?, generation: Int): ProfileDetailsResponse? {
        val saved = savedMood
        return if (generation == moodGeneration || profile == null || saved == null) profile
        else profile.copy(mood = saved)
    }

    private fun applyReportState(profile: ProfileDetailsResponse?, generation: Int) {
        if (generation != reportStateGeneration) return
        _isAccountReported.value = profile?.isReported ?: false
        _accountReportReason.value = profile?.reportReason
    }

    fun clearReportError() {
        _reportErrorMessage.value = null
    }

    /**
     * Report this account — its username, bio or photo (issue #602). Like a post
     * report it hides nothing by itself; it asks for a review. State only
     * changes once the backend accepts it.
     */
    fun reportAccount(username: String, reason: String) {
        val trimmed = reason.trim()
        if (trimmed.isEmpty() || _isOwnProfile.value || _isAccountReportBusy.value) return
        _isAccountReportBusy.value = true
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    _reportErrorMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.reportAccount(userSession.sessionToken, username, ReportRequest(trimmed))
                if (response.isSuccessful) {
                    reportStateGeneration++
                    _isAccountReported.value = true
                    _accountReportReason.value = trimmed
                } else {
                    _reportErrorMessage.value = ApiErrors.messageFor(response, fallback = "Could not report this account. Please try again.")
                }
            } catch (e: Exception) {
                _reportErrorMessage.value = ApiErrors.messageFor(e, fallback = "Could not report this account. Please try again.")
            } finally {
                _isAccountReportBusy.value = false
            }
        }
    }

    /** Withdraw the viewer's report of this account (issue #602). */
    fun retractAccountReport(username: String) {
        if (_isAccountReportBusy.value) return
        _isAccountReportBusy.value = true
        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    _reportErrorMessage.value = "Not logged in."
                    return@launch
                }
                val response = api.retractReportAccount(userSession.sessionToken, username)
                if (response.isSuccessful) {
                    reportStateGeneration++
                    _isAccountReported.value = false
                    _accountReportReason.value = null
                } else {
                    _reportErrorMessage.value = ApiErrors.messageFor(response, fallback = "Could not retract your report. Please try again.")
                }
            } catch (e: Exception) {
                _reportErrorMessage.value = ApiErrors.messageFor(e, fallback = "Could not retract your report. Please try again.")
            } finally {
                _isAccountReportBusy.value = false
            }
        }
    }

    fun toggleBlock(username: String) {
        val currentBlockedStatus = _isBlocked.value
        val currentProfile = _profileDetails.value

        // Optimistic Update
        _isBlocked.value = !currentBlockedStatus

        // Blocking also unfollows on the backend, so mirror that here. Only
        // decrement the follower count if we were actually following, otherwise
        // the count drifts (e.g. follow -> block -> follow would count twice).
        if (!currentBlockedStatus && currentProfile != null && currentProfile.isFollowing) {
            _profileDetails.value = currentProfile.copy(
                isFollowing = false,
                followerCount = currentProfile.followerCount - 1,
                followRequestPending = false
            )
            _isFollowing.value = false
        } else if (!currentBlockedStatus && currentProfile?.followRequestPending == true) {
            // A block also drops any pending follow request (issue #96).
            _profileDetails.value = currentProfile.copy(followRequestPending = false)
        }

        viewModelScope.launch {
            try {
                val userSession = keychainHelper.load(UserSession::class.java, service, account)
                if (userSession == null) {
                    Log.e(TAG, "No active session found — cannot toggle block")
                    _errorMessage.value = "Not logged in."
                    return@launch
                }

                val response = api.toggleBlock(userSession.sessionToken, username)

                if (!response.isSuccessful) {
                    // Revert on failure, including the optimistic unfollow side-effect.
                    _isBlocked.value = currentBlockedStatus
                    if (currentProfile != null) {
                        _profileDetails.value = currentProfile
                        _isFollowing.value = currentProfile.isFollowing
                    }
                    _errorMessage.value = "Failed to update block status"
                } else {
                    // A block removes any follow edge and hides each side's posts
                    // from the other, so the cached grid can't stand: fail closed
                    // and reload (issue #96). Unblocking reloads to bring it back.
                    if (!currentBlockedStatus) {
                        loadGeneration++
                        _userPosts.value = emptyList()
                        _awaitingRevalidation.value = true
                    }
                    refreshProfile(username)
                }
            } catch (e: Exception) {
                // Revert on error, including the optimistic unfollow side-effect.
                _isBlocked.value = currentBlockedStatus
                if (currentProfile != null) {
                    _profileDetails.value = currentProfile
                    _isFollowing.value = currentProfile.isFollowing
                }
                _errorMessage.value = ApiErrors.messageFor(e, fallback = "Something went wrong. Please try again.")
            }
        }
    }

    companion object {
        /**
         * Whether a profile is a private account the viewer can't see into
         * (issue #96): not their own, private, and not followed. The backend
         * then serves no posts and zeroed counts, so the screen hides the stats
         * and shows a "this account is private" note instead of a grid.
         */
        /** Whether [profileUsername] is the signed-in account's. A blank
         * session name never counts, so an unknown profile isn't claimed. */
        fun isOwnUsername(sessionUsername: String, profileUsername: String): Boolean =
            sessionUsername.isNotEmpty() && sessionUsername == profileUsername

        fun isLocked(profile: ProfileDetailsResponse?, isOwnProfile: Boolean, isFollowing: Boolean): Boolean =
            !isOwnProfile && profile?.isPrivate == true && !isFollowing
    }
}
