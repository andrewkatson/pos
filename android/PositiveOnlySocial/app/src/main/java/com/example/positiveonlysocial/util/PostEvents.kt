package com.example.positiveonlysocial.util

import com.example.positiveonlysocial.data.model.Post
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow

/**
 * A tiny app-wide event bus for post lifecycle changes that need to cross screen
 * (and ViewModel) boundaries — the Android analogue of the iOS `.postDeleted`
 * NotificationCenter notification.
 *
 * The feeds and the profile grids live in different nav back-stack entries than
 * the post detail screen, so a delete performed on one of them can't otherwise
 * reach the others' cached lists. Without this, the deleted post's now-missing
 * image lingers as an empty black tile until the user logs out. See issue #256.
 *
 * Every list picks these up through
 * [com.example.positiveonlysocial.models.viewmodels.PostListActions], which also
 * publishes here when a post is deleted from a list (issue #267).
 */
object PostEvents {
    // extraBufferCapacity lets tryEmit succeed without a collector suspending the
    // emitter; deletes are rare so a small buffer is plenty. DROP_OLDEST keeps
    // tryEmit non-suspending and never failing even if the buffer fills while the
    // collector is briefly busy, so a delete event is never silently dropped.
    private val _deletedPostIds = MutableSharedFlow<String>(
        extraBufferCapacity = 16,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val deletedPostIds: SharedFlow<String> = _deletedPostIds.asSharedFlow()

    /** Announce that the post with [postIdentifier] was deleted. */
    fun postDeleted(postIdentifier: String) {
        _deletedPostIds.tryEmit(postIdentifier)
    }

    // Commenting turned off/on (issue #492): the detail screen's toggle has to
    // reach the list rows too, or their menu keeps offering the stale action.
    private val _commentsDisabledChanges = MutableSharedFlow<Pair<String, Boolean>>(
        extraBufferCapacity = 16,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val commentsDisabledChanges: SharedFlow<Pair<String, Boolean>> = _commentsDisabledChanges.asSharedFlow()

    /** Announce that commenting on [postIdentifier] was turned off or on. */
    fun commentsDisabledChanged(postIdentifier: String, commentsDisabled: Boolean) {
        _commentsDisabledChanges.tryEmit(postIdentifier to commentsDisabled)
    }

    // Who can see a post or comment (issue #650), as its identifier and the raw
    // backend audience value: a change made anywhere has to reach every badge.
    private val _audienceChanges = MutableSharedFlow<Pair<String, String>>(
        extraBufferCapacity = 16,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val audienceChanges: SharedFlow<Pair<String, String>> = _audienceChanges.asSharedFlow()

    /** Record and announce that the post or comment [identifier] is now shared with [audience]. */
    fun audienceChanged(identifier: String, audience: String) {
        // Recorded first, so a load still in flight can't undo it.
        AudienceSaves.record(identifier, audience)
        _audienceChanges.tryEmit(identifier to audience)
    }

    // One of the user's posts shown with an uncompressed photo (issue #651): a
    // list loaded before the photo was swapped has to show it too.
    private val _uncompressedPhotos = MutableSharedFlow<Post>(
        extraBufferCapacity = 16,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val uncompressedPhotos: SharedFlow<Post> = _uncompressedPhotos.asSharedFlow()

    /** Announce that [post] has the author's original as its photo. */
    fun photoUncompressed(post: Post) {
        _uncompressedPhotos.tryEmit(post)
    }

    // A caption edit (issue #462), saved from the detail screen or a list row,
    // has to reach every list already showing that post.
    private val _captionEdits = MutableSharedFlow<CaptionEdit>(
        extraBufferCapacity = 16,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val captionEdits: SharedFlow<CaptionEdit> = _captionEdits.asSharedFlow()

    /** Announce that [postIdentifier]'s caption was edited to [caption]. */
    fun captionEdited(postIdentifier: String, caption: String, tags: List<String>, editedTime: String?) {
        _captionEdits.tryEmit(CaptionEdit(postIdentifier, caption, tags, editedTime))
    }
}

/** A saved caption edit: the caption, its re-parsed hashtags, and the edit
 * time the server stamped on it — what lets a list tell a refreshed row that
 * is older than the edit from one that is newer. */
data class CaptionEdit(
    val postIdentifier: String,
    val caption: String,
    val tags: List<String>,
    val editedTime: String?
)
