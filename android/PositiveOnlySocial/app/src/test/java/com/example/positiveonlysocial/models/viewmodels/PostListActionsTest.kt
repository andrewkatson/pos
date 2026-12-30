package com.example.positiveonlysocial.models.viewmodels

import com.example.positiveonlysocial.MainDispatcherRule
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.EditPostRequest
import com.example.positiveonlysocial.data.model.EditPostResponse
import com.example.positiveonlysocial.data.model.GenericResponse
import com.example.positiveonlysocial.data.model.Post
import com.example.positiveonlysocial.data.model.PostAudience
import com.example.positiveonlysocial.data.model.SetAudienceRequest
import com.example.positiveonlysocial.data.model.SetAudienceResponse
import com.example.positiveonlysocial.data.model.ReportRequest
import com.example.positiveonlysocial.data.model.SetCommentsDisabledResponse
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.util.AudienceSaves
import com.example.positiveonlysocial.util.PostEvents
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.mockito.kotlin.any
import org.mockito.kotlin.doSuspendableAnswer
import org.mockito.kotlin.eq
import org.mockito.kotlin.mock
import org.mockito.kotlin.never
import org.mockito.kotlin.verify
import org.mockito.kotlin.whenever
import retrofit2.Response

/**
 * Covers the in-place post actions shared by every post list (issue #267). A
 * [FeedViewModel] hosts them here because it owns the list they mutate; the
 * profile grids use the very same [PostListActions] over their own list.
 */
@OptIn(ExperimentalCoroutinesApi::class)
class PostListActionsTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    private lateinit var viewModel: FeedViewModel
    private lateinit var api: PositiveOnlySocialAPI
    private lateinit var keychainHelper: KeychainHelperProtocol

    private val mockUserSession = UserSession("token123", "testuser", "1", false, null, null)

    private val otherPost = Post(
        postIdentifier = "1",
        imageUrl = "url1",
        caption = "caption1",
        authorUsername = "someone_else",
        likeCount = 3
    )

    private val ownPost = Post(
        postIdentifier = "2",
        imageUrl = "url2",
        caption = "caption2",
        authorUsername = "testuser",
        likeCount = 7
    )

    private val actions: PostListActions get() = viewModel.postActions

    private fun postWithId(id: String): Post =
        viewModel.feedPosts.value.first { it.postIdentifier == id }

    @Before
    fun setup() {
        api = mock()
        keychainHelper = mock()

        whenever(keychainHelper.load(any<Class<UserSession>>(), any(), any())).thenReturn(mockUserSession)

        viewModel = FeedViewModel(api, keychainHelper)
    }

    private suspend fun loadFeed() {
        whenever(api.getPostsInFeed("token123", 0))
            .thenReturn(Response.success(listOf(otherPost, ownPost)))
        viewModel.fetchFeed()
    }

    @Test
    fun `currentUsername comes from the stored session`() = runTest {
        assertEquals("testuser", actions.currentUsername.value)
    }

    @Test
    fun `isOwnPost distinguishes the signed-in user's posts`() = runTest {
        assertTrue(actions.isOwnPost(ownPost))
        assertFalse(actions.isOwnPost(otherPost))
    }

    @Test
    fun `toggleLike likes optimistically and calls the api`() = runTest {
        loadFeed()
        whenever(api.likePost("token123", "1"))
            .thenReturn(Response.success(GenericResponse("Liked", null)))

        actions.toggleLike(otherPost)

        assertTrue(postWithId("1").isLiked)
        assertEquals(4, postWithId("1").likeCount)
        verify(api).likePost("token123", "1")
    }

    @Test
    fun `toggleLike unlikes a post that is already liked`() = runTest {
        whenever(api.getPostsInFeed("token123", 0))
            .thenReturn(Response.success(listOf(otherPost.copy(isLiked = true))))
        viewModel.fetchFeed()
        whenever(api.unlikePost("token123", "1"))
            .thenReturn(Response.success(GenericResponse("Unliked", null)))

        actions.toggleLike(otherPost)

        assertFalse(postWithId("1").isLiked)
        assertEquals(2, postWithId("1").likeCount)
        verify(api).unlikePost("token123", "1")
    }

    @Test
    fun `toggleLike reverts the count when the request fails`() = runTest {
        loadFeed()
        whenever(api.likePost("token123", "1"))
            .thenReturn(Response.error(500, "{\"error\":\"Server error\"}".toResponseBody()))

        actions.toggleLike(otherPost)
        advanceUntilIdle()

        assertFalse(postWithId("1").isLiked)
        assertEquals(3, postWithId("1").likeCount)
        assertEquals("Server error", actions.alertMessage.value)
    }

    @Test
    fun `toggleLike is a no-op on your own post`() = runTest {
        loadFeed()

        actions.toggleLike(ownPost)
        advanceUntilIdle()

        // The backend rejects liking your own post, so no request is made and
        // the count can't drift.
        verify(api, never()).likePost(any(), eq("2"))
        assertEquals(7, postWithId("2").likeCount)
        assertFalse(postWithId("2").isLiked)
    }

    @Test
    fun `toggleSave saves optimistically and calls the api`() = runTest {
        loadFeed()
        whenever(api.savePost("token123", "1"))
            .thenReturn(Response.success(GenericResponse("Saved", null)))

        actions.toggleSave(otherPost)

        assertEquals(true, postWithId("1").isSaved)
        verify(api).savePost("token123", "1")
    }

    @Test
    fun `toggleSave unsaves a post that is already saved`() = runTest {
        whenever(api.getPostsInFeed("token123", 0))
            .thenReturn(Response.success(listOf(otherPost.copy(isSaved = true))))
        viewModel.fetchFeed()
        whenever(api.unsavePost("token123", "1"))
            .thenReturn(Response.success(GenericResponse("Unsaved", null)))

        actions.toggleSave(otherPost)

        assertEquals(false, postWithId("1").isSaved)
        verify(api).unsavePost("token123", "1")
    }

    @Test
    fun `toggleSave is allowed on your own post`() = runTest {
        loadFeed()
        whenever(api.savePost("token123", "2"))
            .thenReturn(Response.success(GenericResponse("Saved", null)))

        // Unlike liking, saving your own post is permitted (issue #193/#412).
        actions.toggleSave(ownPost)

        assertEquals(true, postWithId("2").isSaved)
        verify(api).savePost("token123", "2")
    }

    @Test
    fun `toggleSave reverts when the request fails`() = runTest {
        loadFeed()
        whenever(api.savePost("token123", "1"))
            .thenReturn(Response.error(500, "{\"error\":\"Server error\"}".toResponseBody()))

        actions.toggleSave(otherPost)
        advanceUntilIdle()

        assertEquals(false, postWithId("1").isSaved)
        assertEquals("Server error", actions.alertMessage.value)
    }

    @Test
    fun `toggleCommentsLock locks optimistically and calls the api`() = runTest {
        loadFeed()
        whenever(api.lockComments("token123", "2"))
            .thenReturn(Response.success(SetCommentsDisabledResponse(commentsDisabled = true)))

        actions.toggleCommentsLock(ownPost)

        assertEquals(true, postWithId("2").commentsDisabled)
        verify(api).lockComments("token123", "2")
    }

    @Test
    fun `toggleCommentsLock unlocks a post that is already locked`() = runTest {
        whenever(api.getPostsInFeed("token123", 0))
            .thenReturn(Response.success(listOf(otherPost, ownPost.copy(commentsDisabled = true))))
        viewModel.fetchFeed()
        whenever(api.unlockComments("token123", "2"))
            .thenReturn(Response.success(SetCommentsDisabledResponse(commentsDisabled = false)))

        actions.toggleCommentsLock(ownPost)

        assertEquals(false, postWithId("2").commentsDisabled)
        verify(api).unlockComments("token123", "2")
    }

    @Test
    fun `toggleCommentsLock reverts when the request fails`() = runTest {
        loadFeed()
        whenever(api.lockComments("token123", "2"))
            .thenReturn(Response.error(500, "{\"error\":\"Server error\"}".toResponseBody()))

        actions.toggleCommentsLock(ownPost)
        advanceUntilIdle()

        assertEquals(false, postWithId("2").commentsDisabled)
        assertEquals("Server error", actions.alertMessage.value)
    }

    @Test
    fun `reportPost marks the post reported and keeps the reason`() = runTest {
        loadFeed()
        whenever(api.reportPost(eq("token123"), eq("1"), any()))
            .thenReturn(Response.success(GenericResponse("Reported", null)))

        actions.reportPost(otherPost, "spam")

        assertTrue(postWithId("1").isReported)
        assertEquals("spam", postWithId("1").reportReason)
        verify(api).reportPost("token123", "1", ReportRequest("spam"))
    }

    @Test
    fun `reportPost reverts when the request fails`() = runTest {
        loadFeed()
        whenever(api.reportPost(eq("token123"), eq("1"), any()))
            .thenReturn(Response.error(500, "{\"error\":\"Server error\"}".toResponseBody()))

        actions.reportPost(otherPost, "spam")
        advanceUntilIdle()

        assertFalse(postWithId("1").isReported)
        assertNull(postWithId("1").reportReason)
        assertNotNull(actions.alertMessage.value)
    }

    @Test
    fun `retractReport clears the reported state and the reason`() = runTest {
        whenever(api.getPostsInFeed("token123", 0)).thenReturn(
            Response.success(listOf(otherPost.copy(isReported = true, reportReason = "spam")))
        )
        viewModel.fetchFeed()
        whenever(api.retractReportPost("token123", "1"))
            .thenReturn(Response.success(GenericResponse("Retracted", null)))

        actions.retractReport(otherPost)

        assertFalse(postWithId("1").isReported)
        assertNull(postWithId("1").reportReason)
        verify(api).retractReportPost("token123", "1")
    }

    @Test
    fun `retractReport restores the reason when the request fails`() = runTest {
        whenever(api.getPostsInFeed("token123", 0)).thenReturn(
            Response.success(listOf(otherPost.copy(isReported = true, reportReason = "spam")))
        )
        viewModel.fetchFeed()
        whenever(api.retractReportPost("token123", "1"))
            .thenReturn(Response.error(500, "{\"error\":\"Server error\"}".toResponseBody()))

        actions.retractReport(otherPost)
        advanceUntilIdle()

        assertTrue(postWithId("1").isReported)
        assertEquals("spam", postWithId("1").reportReason)
    }

    @Test
    fun `deletePost drops the post from the list without reloading the feed`() = runTest {
        loadFeed()
        whenever(api.deletePost("token123", "2"))
            .thenReturn(Response.success(GenericResponse("Deleted", null)))

        actions.deletePost(ownPost)
        advanceUntilIdle()

        assertEquals(listOf("1"), viewModel.feedPosts.value.map { it.postIdentifier })
        // Reloading would reshuffle the weighted feed ordering under the user, so
        // only the original page-0 load happened.
        verify(api).getPostsInFeed("token123", 0)
    }

    @Test
    fun `confirming a delete clears the pending confirmation`() = runTest {
        loadFeed()
        whenever(api.deletePost("token123", "2"))
            .thenReturn(Response.success(GenericResponse("Deleted", null)))

        // The menu's Delete only asks; nothing is deleted until it is confirmed.
        actions.setPostToDelete(ownPost)
        assertEquals("2", actions.postToDelete.value?.postIdentifier)
        verify(api, never()).deletePost(any(), any())

        actions.deletePost(ownPost)
        advanceUntilIdle()

        assertNull(actions.postToDelete.value)
    }

    @Test
    fun `deletePost failure leaves the post in place`() = runTest {
        loadFeed()
        whenever(api.deletePost("token123", "2"))
            .thenReturn(Response.error(500, "{\"error\":\"Server error\"}".toResponseBody()))

        actions.deletePost(ownPost)
        advanceUntilIdle()

        assertEquals(2, viewModel.feedPosts.value.size)
        assertEquals("Server error", actions.alertMessage.value)
    }

    @Test
    fun `a delete announced elsewhere removes the post from the list`() = runTest {
        loadFeed()

        // The post detail screen (a different ViewModel entirely) announces its
        // delete through PostEvents; every list drops it (issue #256).
        PostEvents.postDeleted("1")
        advanceUntilIdle()

        assertEquals(listOf("2"), viewModel.feedPosts.value.map { it.postIdentifier })
    }

    @Test
    fun `a comments lock toggled on the detail screen reaches the list`() = runTest {
        loadFeed()

        // The post detail screen announces its toggle through PostEvents so the
        // row menu doesn't keep offering the stale action (issue #492).
        PostEvents.commentsDisabledChanged("2", true)
        advanceUntilIdle()

        assertEquals(true, postWithId("2").commentsDisabled)
    }

    @Test
    fun `setAudience updates the badge only once saved (#650)`() = runTest {
        loadFeed()
        whenever(api.setPostAudience("token123", "2", SetAudienceRequest("family")))
            .thenReturn(Response.success(SetAudienceResponse("family")))
        whenever(api.setPostAudience("token123", "2", SetAudienceRequest("public")))
            .thenReturn(Response.error(400, "{\"error\":\"Nope\"}".toResponseBody()))

        actions.setAudience(ownPost, PostAudience.FAMILY)
        advanceUntilIdle()
        assertEquals("family", postWithId("2").audience)

        actions.setAudience(ownPost, PostAudience.PUBLIC)
        advanceUntilIdle()
        assertEquals("family", postWithId("2").audience)
        assertEquals("Nope", actions.alertMessage.value)
    }

    @Test
    fun `a saved audience outlasts a refresh sent before it, but not one sent after (#650)`() = runTest {
        loadFeed()
        whenever(api.setPostAudience("token123", "2", SetAudienceRequest("family")))
            .thenReturn(Response.success(SetAudienceResponse("family")))
        val respond = CompletableDeferred<Unit>()
        whenever(api.getPostsInFeed("token123", 0)).doSuspendableAnswer {
            respond.await()
            Response.success(listOf(otherPost, ownPost.copy(audience = "public")))
        }
        viewModel.refreshFeed()
        actions.setAudience(ownPost, PostAudience.FAMILY)
        assertEquals("family", postWithId("2").audience)

        respond.complete(Unit)
        advanceUntilIdle()
        assertEquals("family", postWithId("2").audience)

        // Made public again on another device; this refresh is newer than the save.
        viewModel.refreshFeed()
        advanceUntilIdle()
        assertEquals("public", postWithId("2").audience)
    }

    @Test
    fun `a second audience change waits for the first (#650)`() = runTest {
        loadFeed()
        val respond = CompletableDeferred<Unit>()
        whenever(api.setPostAudience("token123", "2", SetAudienceRequest("family"))).doSuspendableAnswer {
            respond.await()
            Response.success(SetAudienceResponse("family"))
        }
        whenever(api.setPostAudience("token123", "2", SetAudienceRequest("public")))
            .thenReturn(Response.success(SetAudienceResponse("public")))

        actions.setAudience(ownPost, PostAudience.FAMILY)
        actions.setAudience(ownPost, PostAudience.PUBLIC)
        advanceUntilIdle()
        verify(api, never()).setPostAudience("token123", "2", SetAudienceRequest("public"))

        respond.complete(Unit)
        advanceUntilIdle()
        verify(api).setPostAudience("token123", "2", SetAudienceRequest("public"))
        assertEquals("public", postWithId("2").audience)
    }

    @Test
    fun `an audience change still waiting when the session changes is never sent (#650)`() = runTest {
        loadFeed()
        val respond = CompletableDeferred<Unit>()
        whenever(api.setPostAudience(any(), any(), any())).doSuspendableAnswer {
            respond.await()
            Response.success(SetAudienceResponse(it.getArgument<SetAudienceRequest>(2).audience))
        }
        actions.setAudience(ownPost, PostAudience.FAMILY)
        actions.setAudience(ownPost, PostAudience.PUBLIC)

        AudienceSaves.dropWaiting()
        respond.complete(Unit)
        advanceUntilIdle()

        verify(api).setPostAudience("token123", "2", SetAudienceRequest("family"))
        verify(api, never()).setPostAudience(any(), any(), eq(SetAudienceRequest("public")))
        assertEquals("family", postWithId("2").audience)
    }

    @Test
    fun `an audience change is not sent if the user signs out as its token is read (#650)`() = runTest {
        loadFeed()
        whenever(keychainHelper.load(eq(UserSession::class.java), any(), any())).thenAnswer {
            AudienceSaves.dropWaiting()
            mockUserSession
        }

        actions.setAudience(ownPost, PostAudience.FAMILY)
        advanceUntilIdle()

        verify(api, never()).setPostAudience(any(), any(), any())
    }

    @Test
    fun `setAudience ignores someone else's post (#650)`() = runTest {
        loadFeed()

        actions.setAudience(otherPost, PostAudience.FAMILY)
        advanceUntilIdle()

        verify(api, never()).setPostAudience(any(), any(), any())
    }

    @Test
    fun `an audience changed on the detail screen reaches the list (#650)`() = runTest {
        loadFeed()

        PostEvents.audienceChanged("2", "friends")
        advanceUntilIdle()

        assertEquals("friends", postWithId("2").audience)
    }

    @Test
    fun `a photo swapped on the detail screen reaches the list (#651)`() = runTest {
        loadFeed()
        val swapped = ownPost.copy(imageUrl = "new", originalImageUrl = "newOriginal", isUncompressed = true, caption = "x")

        PostEvents.photoUncompressed(swapped)
        advanceUntilIdle()

        val row = postWithId("2")
        assertEquals(ownPost.copy(imageUrl = "new", originalImageUrl = "newOriginal", isUncompressed = true), row)

        // A row that already has the original keeps its own, fresher URLs.
        PostEvents.photoUncompressed(swapped.copy(imageUrl = "older"))
        advanceUntilIdle()
        assertEquals("new", postWithId("2").imageUrl)
    }

    @Test
    fun `a swapped photo outlasts a refresh sent before it, but not one sent after (#651)`() = runTest {
        loadFeed()
        val respond = CompletableDeferred<Unit>()
        var answer = ownPost
        whenever(api.getPostsInFeed("token123", 0)).doSuspendableAnswer {
            respond.await()
            Response.success(listOf(otherPost, answer))
        }
        viewModel.refreshFeed()
        val swapped = ownPost.copy(imageUrl = "new", originalImageUrl = "newOriginal", isUncompressed = true)
        PostEvents.photoUncompressed(swapped)

        respond.complete(Unit)
        advanceUntilIdle()
        assertEquals(swapped, postWithId("2"))

        answer = swapped.copy(imageUrl = "new?signature=2")
        viewModel.refreshFeed()
        advanceUntilIdle()
        assertEquals("new?signature=2", postWithId("2").imageUrl)
    }

    @Test
    fun `editCaption shows the saved caption in place without reloading (#462)`() = runTest {
        loadFeed()
        whenever(api.editPost("token123", "2", EditPostRequest("still mine")))
            .thenReturn(Response.success(EditPostResponse("still mine", "2024-01-02T00:00:00Z", listOf("tag"))))
        assertTrue(actions.canEdit(ownPost))

        actions.editCaption(ownPost, "still mine")
        advanceUntilIdle()

        assertEquals("still mine", postWithId("2").caption)
        assertEquals(listOf("tag"), postWithId("2").tags)
        verify(api).getPostsInFeed("token123", 0)
    }

    @Test
    fun `a stale refresh landing after the save keeps the saved caption (#462)`() = runTest {
        loadFeed()
        whenever(api.editPost("token123", "2", EditPostRequest("still mine")))
            .thenReturn(Response.success(EditPostResponse("still mine", "2024-01-02T00:00:00Z", emptyList())))
        actions.editCaption(ownPost, "still mine")
        advanceUntilIdle()

        // A refresh fetched before the save comes back afterwards, pre-edit.
        whenever(api.getPostsInFeed("token123", 0))
            .thenReturn(Response.success(listOf(otherPost, ownPost)))
        viewModel.refreshFeed()
        advanceUntilIdle()

        assertEquals("still mine", postWithId("2").caption)
    }

    @Test
    fun `a refreshed row edited later elsewhere replaces the saved caption (#462)`() = runTest {
        loadFeed()
        whenever(api.editPost("token123", "2", EditPostRequest("still mine")))
            .thenReturn(Response.success(EditPostResponse("still mine", "2024-01-02T00:00:00Z", emptyList())))
        actions.editCaption(ownPost, "still mine")
        advanceUntilIdle()

        whenever(api.getPostsInFeed("token123", 0)).thenReturn(Response.success(listOf(
            otherPost, ownPost.copy(caption = "edited on the web", editedTime = "2024-01-03T00:00:00Z")
        )))
        viewModel.refreshFeed()
        advanceUntilIdle()

        assertEquals("edited on the web", postWithId("2").caption)
    }

    @Test
    fun `an older caption event after a newer one does not win a later stale refresh (#462)`() = runTest {
        loadFeed()

        PostEvents.captionEdited("2", "newest", emptyList(), "2024-01-03T00:00:00Z")
        PostEvents.captionEdited("2", "older", emptyList(), "2024-01-02T00:00:00Z")
        advanceUntilIdle()
        assertEquals("newest", postWithId("2").caption)

        // A refresh fetched before both saves comes back with the pre-edit row.
        whenever(api.getPostsInFeed("token123", 0))
            .thenReturn(Response.success(listOf(otherPost, ownPost)))
        viewModel.refreshFeed()
        advanceUntilIdle()

        assertEquals("newest", postWithId("2").caption)
    }

    @Test
    fun `a rejected caption edit leaves the row alone (#462)`() = runTest {
        loadFeed()
        whenever(api.editPost(eq("token123"), eq("2"), any()))
            .thenReturn(Response.error(400, "{\"error\":\"Your edit was not saved\"}".toResponseBody()))

        actions.editCaption(ownPost, "negative")
        advanceUntilIdle()

        assertEquals("caption2", postWithId("2").caption)
        assertEquals("Your edit was not saved", actions.alertMessage.value)
    }

    @Test
    fun `edit is only offered on your own live posts (#462)`() = runTest {
        assertFalse(actions.canEdit(otherPost))
        assertFalse(actions.canEdit(ownPost.copy(hidden = true)))
        assertTrue(actions.canEdit(ownPost))
    }

    @Test
    fun `a caption edited on the detail screen reaches the list (#462)`() = runTest {
        loadFeed()

        PostEvents.captionEdited("2", "edited elsewhere", emptyList(), "2024-01-02T00:00:00Z")
        advanceUntilIdle()

        assertEquals("edited elsewhere", postWithId("2").caption)
    }

    @Test
    fun `setPostForAction picks up the freshest report state`() = runTest {
        loadFeed()
        whenever(api.reportPost(eq("token123"), eq("1"), any()))
            .thenReturn(Response.success(GenericResponse("Reported", null)))

        actions.reportPost(otherPost, "spam")
        // The caller still holds the pre-report snapshot; the menu must not.
        actions.setPostForAction(otherPost)

        assertTrue(actions.postForAction.value!!.isReported)
        assertEquals("spam", actions.postForAction.value!!.reportReason)
    }
}
