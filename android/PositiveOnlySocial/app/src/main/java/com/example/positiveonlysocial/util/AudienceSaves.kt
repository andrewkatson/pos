package com.example.positiveonlysocial.util

import com.example.positiveonlysocial.data.model.Post
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/**
 * Orders audience saves (issue #650) against the reads that race them. The
 * server puts no timestamp on an audience, so a stale read can't be told from
 * its content; what counts is whether it was sent before the save finished.
 * Each save takes the next number, and each read notes the latest one.
 */
object AudienceSaves {
    private data class Saved(val audience: String, val sequence: Long)

    private var sequence = 0L
    // Keyed by post or comment identifier; both are server-generated and unique.
    private val saved = mutableMapOf<String, Saved>()
    private val locks = mutableMapOf<String, Mutex>()

    /**
     * Runs [save], the whole of an audience save, once any earlier one for the
     * same post or comment has finished, from whichever screen it came.
     * Overlapping saves could reach the server in one order and answer in
     * another, leaving a badge that shows a narrower audience than the item
     * really has. Leaving the screen doesn't cancel a save, waiting or sent.
     */
    suspend fun inOrder(identifier: String, save: suspend () -> Unit) {
        val lock = synchronized(this) { locks.getOrPut(identifier) { Mutex() } }
        withContext(NonCancellable) { lock.withLock { save() } }
    }

    /** Take this just before sending a read. */
    @Synchronized
    fun mark(): Long = sequence

    /** Call when a save succeeds, before showing it. */
    @Synchronized
    fun record(identifier: String, audience: String) {
        sequence += 1
        saved[identifier] = Saved(audience, sequence)
    }

    /**
     * The audience to show for something read at [mark]: the saved one if that
     * read was sent before the save finished, otherwise the read, which may
     * carry a later change made elsewhere.
     */
    @Synchronized
    fun current(identifier: String, fetched: String?, mark: Long): String? =
        saved[identifier]?.takeIf { it.sequence > mark }?.audience ?: fetched
}

/** These posts, read at [mark], with any later audience save applied. */
fun List<Post>.withSavedAudiences(mark: Long): List<Post> = map { it.withSavedAudience(mark) }

/** The single-post counterpart of [withSavedAudiences]. */
fun Post.withSavedAudience(mark: Long): Post =
    copy(audience = AudienceSaves.current(postIdentifier, audience, mark))
