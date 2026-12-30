package com.example.positiveonlysocial.models.viewmodels

import com.example.positiveonlysocial.MainDispatcherRule
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.CommentDto
import com.example.positiveonlysocial.data.model.CommentFormatSpan
import com.example.positiveonlysocial.data.model.EditCommentRequest
import com.example.positiveonlysocial.data.model.EditCommentResponse
import com.example.positiveonlysocial.data.model.EditPostRequest
import com.example.positiveonlysocial.data.model.EditPostResponse
import com.example.positiveonlysocial.data.model.CommentThreadDto
import com.example.positiveonlysocial.data.model.CommentViewData
import com.example.positiveonlysocial.data.model.CommentThreadViewData
import com.example.positiveonlysocial.data.model.GenericResponse
import com.example.positiveonlysocial.data.model.CreateUploadUrlResponse
import com.example.positiveonlysocial.data.model.ImageReplacement
import com.example.positiveonlysocial.data.model.Post
import com.example.positiveonlysocial.data.model.ReplacePostImageRequest
import com.example.positiveonlysocial.data.model.ReplacePostImageResponse
import com.example.positiveonlysocial.data.model.UncompressedQuota
import com.example.positiveonlysocial.data.uploader.ImageUploader
import com.example.positiveonlysocial.data.uploader.JpegMetadata
import com.example.positiveonlysocial.data.model.PostAudience
import com.example.positiveonlysocial.data.model.SetAudienceRequest
import com.example.positiveonlysocial.data.model.SetAudienceResponse
import com.example.positiveonlysocial.data.model.SetCommentsDisabledResponse
import com.example.positiveonlysocial.data.model.UserSession
import java.util.Date
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import androidx.lifecycle.viewModelScope
import com.example.positiveonlysocial.util.AudienceSaves
import com.example.positiveonlysocial.util.PostEvents
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.cancel
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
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
import kotlinx.coroutines.test.advanceUntilIdle
import org.mockito.kotlin.eq
import org.mockito.kotlin.any
import org.mockito.kotlin.doSuspendableAnswer
import org.mockito.kotlin.mock
import org.mockito.kotlin.never
import org.mockito.kotlin.verify
import org.mockito.kotlin.whenever
import retrofit2.Response

@OptIn(ExperimentalCoroutinesApi::class)
class PostDetailViewModelTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    private lateinit var viewModel: PostDetailViewModel
    private lateinit var api: PositiveOnlySocialAPI
    private lateinit var keychainHelper: KeychainHelperProtocol

    private val mockUserSession = UserSession("token123", "testuser", "1", false, null, null)
    private val postIdentifier = "post123"

    @Before
    fun setup() {
        api = mock()
        keychainHelper = mock()
        
        whenever(keychainHelper.load(any<Class<UserSession>>(), any(), any())).thenReturn(mockUserSession)

        runBlocking {
            // Mock API calls for loadAllData which is called in init
            whenever(api.getPostDetails("token123", postIdentifier)).thenReturn(
                Response.success(
                    Post(
                        postIdentifier,
                        "url",
                        "caption",
                        "user",
                        1
                    )
                )
            )
            whenever(api.getCommentsForPost("token123", postIdentifier, 0)).thenReturn(
                Response.success(
                    emptyList()
                )
            )
        }
        viewModel = PostDetailViewModel(postIdentifier, api, keychainHelper)
    }

    @Test
    fun `loadAllData success updates postDetail`() = runTest {
        // loadAllData is called in init, so we just verify the state
        assertNotNull(viewModel.postDetail.value)
        assertEquals(postIdentifier, viewModel.postDetail.value?.postIdentifier)
        assertFalse(viewModel.isLoading.value)
    }

    @Test
    fun `likePost calls api and reloads data`() = runTest {
        whenever(api.likePost("token123", postIdentifier)).thenReturn(Response.success(
            GenericResponse("Success", "None")))
        
        viewModel.likePost()

        verify(api).likePost("token123", postIdentifier)
        // Verify loadAllData is called again (getPostDetails called twice: once in init, once after like)
        verify(api, org.mockito.kotlin.times(2)).getPostDetails("token123", postIdentifier)
    }

    @Test
    fun `likePost does nothing on the user's own post`() = runTest {
        // A post authored by the signed-in user ("testuser").
        whenever(api.getPostDetails("token123", postIdentifier)).thenReturn(
            Response.success(Post(postIdentifier, "url", "caption", "testuser", 1))
        )
        val ownViewModel = PostDetailViewModel(postIdentifier, api, keychainHelper)

        ownViewModel.likePost()

        // The like request is never sent for the user's own post.
        verify(api, never()).likePost(any(), any())
    }

    @Test
    fun `likeComment does nothing on the user's own comment`() = runTest {
        val ownComment = CommentViewData("c1", "t1", "testuser", "body", 0, false, Date())

        viewModel.likeComment(ownComment, "t1")

        verify(api, never()).likeComment(any(), any(), any(), any())
    }

    @Test
    fun `likeComment calls api on another user's comment`() = runTest {
        whenever(api.likeComment(any(), any(), any(), any())).thenReturn(
            Response.success(GenericResponse("ok", null))
        )
        val otherComment = CommentViewData("c1", "t1", "someoneelse", "body", 0, false, Date())

        viewModel.likeComment(otherComment, "t1")

        verify(api).likeComment("token123", postIdentifier, "t1", "c1")
    }

    @Test
    fun `refresh reloads post details and comments`() = runTest {
        // loadAllData already ran once in init.
        viewModel.refresh()

        // getPostDetails is called again on refresh (once in init, once here).
        verify(api, org.mockito.kotlin.times(2)).getPostDetails("token123", postIdentifier)
        assertNotNull(viewModel.postDetail.value)
        assertFalse(viewModel.isRefreshing.value)
    }

    @Test
    fun `commentOnPost success clears newCommentText and reloads`() = runTest {
        viewModel.updateNewCommentText("Nice post!")
        whenever(api.commentOnPost(any(), any(), any())).thenReturn(Response.success(mock()))

        viewModel.commentOnPost("Nice post!")

        assertEquals("", viewModel.newCommentText.value)
        verify(api, org.mockito.kotlin.times(2)).getPostDetails("token123", postIdentifier)
    }

    @Test
    fun `lockComments updates postDetail optimistically and calls the api`() = runTest {
        whenever(api.lockComments("token123", postIdentifier)).thenReturn(
            Response.success(SetCommentsDisabledResponse(commentsDisabled = true))
        )

        viewModel.lockComments()

        assertEquals(true, viewModel.postDetail.value?.commentsDisabled)
        verify(api).lockComments("token123", postIdentifier)
    }

    @Test
    fun `lockComments reverts when the request fails`() = runTest {
        whenever(api.lockComments("token123", postIdentifier)).thenReturn(
            Response.error(500, "{\"error\":\"Server error\"}".toResponseBody())
        )

        viewModel.lockComments()

        assertFalse(viewModel.postDetail.value?.commentsDisabled == true)
    }

    @Test
    fun `unlockComments updates postDetail optimistically and calls the api`() = runTest {
        whenever(api.getPostDetails("token123", postIdentifier)).thenReturn(
            Response.success(Post(postIdentifier, "url", "caption", "user", 1, commentsDisabled = true))
        )
        val lockedViewModel = PostDetailViewModel(postIdentifier, api, keychainHelper)
        whenever(api.unlockComments("token123", postIdentifier)).thenReturn(
            Response.success(SetCommentsDisabledResponse(commentsDisabled = false))
        )

        lockedViewModel.unlockComments()

        assertEquals(false, lockedViewModel.postDetail.value?.commentsDisabled)
        verify(api).unlockComments("token123", postIdentifier)
    }

    @Test
    fun `retractReportPost calls api and reloads data`() = runTest {
        whenever(api.retractReportPost("token123", postIdentifier)).thenReturn(
            Response.success(GenericResponse("Post report retracted", null))
        )

        viewModel.retractReportPost()

        verify(api).retractReportPost("token123", postIdentifier)
        // The reload refreshes the server-backed isReported/reportReason state
        // (getPostDetails: once in init, once after the retraction).
        verify(api, org.mockito.kotlin.times(2)).getPostDetails("token123", postIdentifier)
    }

    @Test
    fun `retractReportComment calls api, clears the local flag, and reloads`() = runTest {
        whenever(api.retractReportComment(any(), any(), any(), any())).thenReturn(
            Response.success(GenericResponse("Comment report retracted", null))
        )
        whenever(api.reportComment(any(), any(), any(), any(), any())).thenReturn(
            Response.success(GenericResponse("Comment reported", null))
        )
        val otherComment = CommentViewData("c1", "t1", "someoneelse", "body", 0, false, Date())

        // Report first so the local reported flag is set...
        viewModel.reportComment(otherComment, "t1", "negative")
        assertEquals(setOf("c1"), viewModel.reportedCommentIds.value)

        // ...then retracting clears it again.
        viewModel.retractReportComment(otherComment, "t1")

        verify(api).retractReportComment("token123", postIdentifier, "t1", "c1")
        assertFalse(viewModel.reportedCommentIds.value.contains("c1"))
    }

    @Test
    fun `toggleCommentCollapsed adds then removes the comment id`() = runTest {
        // Starts uncollapsed.
        assertFalse(viewModel.collapsedCommentIds.value.contains("c1"))

        // First toggle collapses the thread below this comment...
        viewModel.toggleCommentCollapsed("c1")
        assertEquals(setOf("c1"), viewModel.collapsedCommentIds.value)

        // ...and a second toggle expands it again.
        viewModel.toggleCommentCollapsed("c1")
        assertFalse(viewModel.collapsedCommentIds.value.contains("c1"))
    }

    @Test
    fun `toggleCommentCollapsed tracks each comment independently`() = runTest {
        viewModel.toggleCommentCollapsed("c1")
        viewModel.toggleCommentCollapsed("c2")
        assertEquals(setOf("c1", "c2"), viewModel.collapsedCommentIds.value)

        // Expanding one leaves the other collapsed.
        viewModel.toggleCommentCollapsed("c1")
        assertEquals(setOf("c2"), viewModel.collapsedCommentIds.value)
    }

    // --- Collapse control only with replies (issue #537) ---

    @Test
    fun `commentIdsWithReplies is empty for a single comment`() {
        val only = CommentViewData("c1", "t1", "someone", "love this", 0, false, Date())

        assertEquals(emptySet<String>(), CommentThreadViewData("t1", listOf(only)).commentIdsWithReplies)
    }

    @Test
    fun `commentIdsWithReplies excludes the last reply`() {
        val root = CommentViewData("c1", "t1", "someone", "love this", 0, false, Date())
        val reply = CommentViewData("c2", "t1", "other", "totally agree", 0, false, Date())

        // Only the root has another comment below it; the last reply has nothing to fold.
        assertEquals(setOf("c1"), CommentThreadViewData("t1", listOf(root, reply)).commentIdsWithReplies)
    }

    @Test
    fun `loadAllData loads the next comment page before deciding which comments have replies`() = runTest {
        fun commentDto(index: Int, creationTime: String) =
            CommentDto("c$index", "comment $index", "someone", creationTime, creationTime, 0)
        val firstPage = (1..COMMENT_BATCH_SIZE).map { commentDto(it, "2024-01-%02dT00:00:00Z".format(it)) }
        val nextPage = listOf(commentDto(COMMENT_BATCH_SIZE + 1, "2024-02-01T00:00:00Z"))
        whenever(api.getCommentsForPost("token123", postIdentifier, 0)).thenReturn(
            Response.success(listOf(CommentThreadDto("t1")))
        )
        whenever(api.getCommentsForThread("token123", "t1", 0, null)).thenReturn(Response.success(firstPage))
        whenever(api.getCommentsForThread("token123", "t1", 1, null)).thenReturn(Response.success(nextPage))

        val pagedViewModel = PostDetailViewModel(postIdentifier, api, keychainHelper)

        verify(api).getCommentsForThread("token123", "t1", 0, null)
        verify(api).getCommentsForThread("token123", "t1", 1, null)
        val thread = pagedViewModel.commentThreads.value.single()
        assertEquals(COMMENT_BATCH_SIZE + 1, thread.comments.size)
        assertEquals("comment ${COMMENT_BATCH_SIZE + 1}", thread.comments.last().body)
        // The last comment of the first page has a reply on the second page.
        assertEquals(COMMENT_BATCH_SIZE, thread.commentIdsWithReplies.size)
        assertTrue(thread.commentIdsWithReplies.contains("c$COMMENT_BATCH_SIZE"))
    }

    private fun stubFullFirstCommentPage(): List<CommentDto> {
        val firstPage = (1..COMMENT_BATCH_SIZE).map {
            val time = "2024-01-%02dT00:00:00Z".format(it)
            CommentDto("c$it", "comment $it", "someone", time, time, 0)
        }
        runBlocking {
            whenever(api.getCommentsForPost("token123", postIdentifier, 0)).thenReturn(
                Response.success(listOf(CommentThreadDto("t1")))
            )
            whenever(api.getCommentsForThread("token123", "t1", 0, null)).thenReturn(Response.success(firstPage))
        }
        return firstPage
    }

    @Test
    fun `loadAllData skips a comment repeated on the next page`() = runTest {
        val firstPage = stubFullFirstCommentPage()
        // The ranking shifted between requests, so the last comment of the
        // first page comes back again ahead of the new one.
        val newComment = CommentDto("c31", "comment 31", "someone", "2024-02-01T00:00:00Z", "2024-02-01T00:00:00Z", 0)
        whenever(api.getCommentsForThread("token123", "t1", 1, null)).thenReturn(
            Response.success(listOf(firstPage.last(), newComment))
        )

        val pagedViewModel = PostDetailViewModel(postIdentifier, api, keychainHelper)

        val ids = pagedViewModel.commentThreads.value.single().comments.map { it.id }
        assertEquals((1..COMMENT_BATCH_SIZE + 1).map { "c$it" }, ids)
    }

    @Test
    fun `loadAllData keeps the loaded pages when a later comment page fails`() = runTest {
        stubFullFirstCommentPage()
        whenever(api.getCommentsForThread("token123", "t1", 1, null)).thenReturn(
            Response.error(429, "rate limited".toResponseBody())
        )

        val pagedViewModel = PostDetailViewModel(postIdentifier, api, keychainHelper)

        assertEquals(COMMENT_BATCH_SIZE, pagedViewModel.commentThreads.value.single().comments.size)
        // No further page is requested after the failure.
        verify(api, never()).getCommentsForThread("token123", "t1", 2, null)
    }

    @Test
    fun `loadAllData keeps the loaded pages when a later comment page throws`() = runTest {
        stubFullFirstCommentPage()
        whenever(api.getCommentsForThread("token123", "t1", 1, null)).thenAnswer {
            throw java.io.IOException("connection reset")
        }

        val pagedViewModel = PostDetailViewModel(postIdentifier, api, keychainHelper)

        assertEquals(COMMENT_BATCH_SIZE, pagedViewModel.commentThreads.value.single().comments.size)
        assertEquals(null, pagedViewModel.alertMessage.value)
    }

    // --- Editing (issue #462) ---

    private fun ownPostViewModel(commentsDisabled: Boolean = false, hidden: Boolean? = null): PostDetailViewModel {
        runBlocking {
            whenever(api.getPostDetails("token123", postIdentifier)).thenReturn(
                Response.success(
                    Post(postIdentifier, "url", "caption", "testuser", 1, hidden = hidden, commentsDisabled = commentsDisabled)
                )
            )
            whenever(api.getCommentsForPost("token123", postIdentifier, 0)).thenReturn(
                Response.success(listOf(CommentThreadDto("t1")))
            )
            whenever(api.getCommentsForThread("token123", "t1", 0, null)).thenReturn(
                Response.success(listOf(CommentDto("c1", "my comment", "testuser", "2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z", 0)))
            )
        }
        return PostDetailViewModel(postIdentifier, api, keychainHelper)
    }

    @Test
    fun `setPostAudience and setCommentAudience update the badges, even with comments off (#650)`() = runTest {
        val own = ownPostViewModel(commentsDisabled = true)
        whenever(api.setPostAudience("token123", postIdentifier, SetAudienceRequest("family")))
            .thenReturn(Response.success(SetAudienceResponse("family")))
        whenever(api.setCommentAudience("token123", postIdentifier, "t1", "c1", SetAudienceRequest("friends")))
            .thenReturn(Response.success(SetAudienceResponse("friends")))

        own.setPostAudience(PostAudience.FAMILY)
        own.setCommentAudience(own.commentThreads.value.single().comments.single(), PostAudience.FRIENDS)

        assertEquals("family", own.postDetail.value?.audience)
        assertEquals("friends", own.commentThreads.value.single().comments.single().audience)
        assertNull(own.alertMessage.value)
    }

    @Test
    fun `saved audiences outlast a load sent before them, but not one sent after (#650)`() = runTest {
        val own = ownPostViewModel()
        val comment = own.commentThreads.value.single().comments.single()
        whenever(api.setPostAudience("token123", postIdentifier, SetAudienceRequest("family")))
            .thenReturn(Response.success(SetAudienceResponse("family")))
        whenever(api.setCommentAudience("token123", postIdentifier, "t1", "c1", SetAudienceRequest("friends")))
            .thenReturn(Response.success(SetAudienceResponse("friends")))
        val respond = kotlinx.coroutines.CompletableDeferred<Unit>()
        whenever(api.getPostDetails("token123", postIdentifier)).doSuspendableAnswer {
            respond.await()
            Response.success(Post(postIdentifier, "url", "caption", "testuser", 1, audience = "public"))
        }

        val respondComments = kotlinx.coroutines.CompletableDeferred<Unit>()
        whenever(api.getCommentsForThread("token123", "t1", 0, null)).doSuspendableAnswer {
            respondComments.await()
            Response.success(listOf(CommentDto("c1", "my comment", "testuser", "2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z", 0)))
        }

        // Two overlapping loads, each request sent before the save it races.
        own.loadAllData()
        own.loadAllData()
        own.setPostAudience(PostAudience.FAMILY)
        respond.complete(Unit)
        advanceUntilIdle()
        own.setCommentAudience(comment, PostAudience.FRIENDS)
        respondComments.complete(Unit)
        advanceUntilIdle()

        assertEquals("family", own.postDetail.value?.audience)
        assertEquals("friends", own.commentThreads.value.single().comments.single().audience)

        // Made public again on another device; this load is newer than the save.
        own.refresh()
        advanceUntilIdle()
        assertEquals("public", own.postDetail.value?.audience)
    }

    @Test
    fun `audience changes of one post or comment are sent one at a time (#650)`() = runTest {
        val own = ownPostViewModel()
        val comment = own.commentThreads.value.single().comments.single()
        val respond = kotlinx.coroutines.CompletableDeferred<Unit>()
        whenever(api.setPostAudience(any(), any(), any())).doSuspendableAnswer {
            respond.await()
            Response.success(SetAudienceResponse(it.getArgument<SetAudienceRequest>(2).audience))
        }
        whenever(api.setCommentAudience(any(), any(), any(), any(), any())).doSuspendableAnswer {
            respond.await()
            Response.success(SetAudienceResponse(it.getArgument<SetAudienceRequest>(4).audience))
        }

        own.setPostAudience(PostAudience.FAMILY)
        own.setPostAudience(PostAudience.PUBLIC)
        own.setCommentAudience(comment, PostAudience.FAMILY)
        own.setCommentAudience(comment, PostAudience.FRIENDS)
        advanceUntilIdle()
        verify(api, never()).setPostAudience("token123", postIdentifier, SetAudienceRequest("public"))
        verify(api, never()).setCommentAudience("token123", postIdentifier, "t1", "c1", SetAudienceRequest("friends"))

        respond.complete(Unit)
        advanceUntilIdle()
        assertEquals("public", own.postDetail.value?.audience)
        assertEquals("friends", own.commentThreads.value.single().comments.single().audience)
    }

    @Test
    fun `audiences saved after their screen closed reach the reopened one (#650)`() = runTest {
        val closed = ownPostViewModel()
        val respond = kotlinx.coroutines.CompletableDeferred<Unit>()
        whenever(api.setPostAudience(any(), any(), any())).doSuspendableAnswer {
            respond.await()
            Response.success(SetAudienceResponse("family"))
        }
        whenever(api.setCommentAudience(any(), any(), any(), any(), any())).doSuspendableAnswer {
            respond.await()
            Response.success(SetAudienceResponse(it.getArgument<SetAudienceRequest>(4).audience))
        }
        closed.setPostAudience(PostAudience.FAMILY)
        // The second one is still waiting for the first when the screen closes.
        val comment = closed.commentThreads.value.single().comments.single()
        closed.setCommentAudience(comment, PostAudience.FAMILY)
        closed.setCommentAudience(comment, PostAudience.FRIENDS)
        closed.viewModelScope.cancel()

        val reopened = ownPostViewModel()
        advanceUntilIdle()
        respond.complete(Unit)
        advanceUntilIdle()

        assertEquals("family", reopened.postDetail.value?.audience)
        assertEquals("friends", reopened.commentThreads.value.single().comments.single().audience)
    }

    @Test
    fun `a comment read after a save finished keeps its newer audience (#650)`() = runTest {
        val own = ownPostViewModel()
        val respond = kotlinx.coroutines.CompletableDeferred<Unit>()
        whenever(api.getPostDetails("token123", postIdentifier)).doSuspendableAnswer {
            respond.await()
            Response.success(Post(postIdentifier, "url", "caption", "testuser", 1))
        }
        // Made public again on another device before this load asks for it.
        whenever(api.getCommentsForThread("token123", "t1", 0, null)).thenReturn(
            Response.success(listOf(CommentDto("c1", "my comment", "testuser", "2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z", 0).copy(audience = "public")))
        )

        own.loadAllData()
        PostEvents.audienceChanged("c1", "family")
        respond.complete(Unit)
        advanceUntilIdle()

        assertEquals("public", own.commentThreads.value.single().comments.single().audience)
    }

    @Test
    fun `an audience change is not sent if the user signs out as its token is read (#650)`() = runTest {
        val own = ownPostViewModel()
        val session = keychainHelper.load(UserSession::class.java, "", "")
        whenever(keychainHelper.load(eq(UserSession::class.java), any(), any())).thenAnswer {
            AudienceSaves.dropWaiting()
            session
        }

        own.setPostAudience(PostAudience.FAMILY)
        advanceUntilIdle()

        verify(api, never()).setPostAudience(any(), any(), any())
        assertEquals("This change wasn't sent because your session ended.", own.alertMessage.value)
    }

    @Test
    fun `a failed audience change keeps the old badge and alerts (#650)`() = runTest {
        val own = ownPostViewModel()
        whenever(api.setPostAudience(any(), any(), any()))
            .thenReturn(Response.error(400, "{\"error\":\"Nope\"}".toResponseBody()))
        val before = own.postDetail.value?.audience

        own.setPostAudience(PostAudience.FAMILY)

        assertEquals(before, own.postDetail.value?.audience)
        assertEquals("Nope", own.alertMessage.value)
    }

    // --- Swapping the photo for the original (issue #651) ---

    private val original = byteArrayOf(1, 2, 3)
    private val uploader: ImageUploader = mock()
    private val checking = ImageReplacement("pending", "Being checked")

    private fun ownPhoto(
        isUncompressed: Boolean = false, replacement: ImageReplacement? = null,
        imageUrl: String? = "url", author: String = "testuser", hidden: Boolean? = null
    ) = Post(
        postIdentifier, imageUrl, "caption", author, 1,
        isUncompressed = isUncompressed, imageReplacement = replacement, hidden = hidden
    )

    private suspend fun serverHas(post: Post) =
        whenever(api.getPostDetails("token123", postIdentifier)).thenReturn(Response.success(post))

    /** The replace dialog, open on the user's own post, with a slot free. */
    private suspend fun openReplaceDialog(maxBytes: Long = 100): PostDetailViewModel {
        serverHas(ownPhoto())
        whenever(api.getUncompressedQuota("token123")).thenReturn(Response.success(UncompressedQuota(3, 25, maxBytes)))
        whenever(api.createUploadUrl("token123")).thenReturn(Response.success(CreateUploadUrlResponse("put", "new")))
        whenever(uploader.originalJpeg(any(), any())).thenReturn(original)
        val own = PostDetailViewModel(postIdentifier, api, keychainHelper, imageUploader = uploader)
        assertTrue(own.canReplacePhoto())
        own.openReplacePhotoDialog()
        assertEquals(22, own.uncompressedQuota.value?.remaining)
        return own
    }

    private fun PostDetailViewModel.awaitReplacement() {
        // Hashing runs on a real background thread.
        val deadline = System.currentTimeMillis() + 5_000
        while (isReplacingPhoto.value && System.currentTimeMillis() < deadline) {
            Thread.sleep(5)
            mainDispatcherRule.testDispatcher.scheduler.runCurrent()
        }
        assertFalse(isReplacingPhoto.value)
    }

    @Test
    fun `replacePhoto uploads the original and reloads once it has been checked (#651)`() = runTest {
        val own = openReplaceDialog()
        val request = ReplacePostImageRequest("new", JpegMetadata.sha256(original))
        whenever(api.replacePostImage("token123", postIdentifier, request))
            .thenReturn(Response.success(ReplacePostImageResponse(checking)))

        own.replacePhoto { byteArrayOf(9) }
        own.awaitReplacement()

        verify(uploader).uploadOriginal(original, "put")
        assertFalse(own.showReplacePhotoDialog.value)
        assertEquals(checking, own.postDetail.value?.imageReplacement)
        assertFalse(own.canReplacePhoto())

        serverHas(ownPhoto(replacement = checking))
        val scheduler = mainDispatcherRule.testDispatcher.scheduler
        scheduler.advanceTimeBy(PHOTO_CHECK_INTERVAL_MS + 1)
        assertEquals(checking, own.postDetail.value?.imageReplacement)
        serverHas(ownPhoto(isUncompressed = true))
        scheduler.advanceTimeBy(PHOTO_CHECK_INTERVAL_MS + 1)
        assertEquals(true, own.postDetail.value?.isUncompressed)
        assertNull(own.postDetail.value?.imageReplacement)
        assertFalse(own.canReplacePhoto())
    }

    @Test
    fun `lists hear of a swap that finishes after the page is closed (#651)`() = runTest {
        val own = openReplaceDialog()
        whenever(api.replacePostImage(any(), any(), any()))
            .thenReturn(Response.success(ReplacePostImageResponse(checking)))
        own.replacePhoto { byteArrayOf(9) }
        own.awaitReplacement()
        val announced = mutableListOf<Post>()
        val listening = launch(mainDispatcherRule.testDispatcher) { PostEvents.uncompressedPhotos.collect { announced += it } }

        own.viewModelScope.cancel()
        serverHas(ownPhoto(isUncompressed = true))
        mainDispatcherRule.testDispatcher.scheduler.advanceTimeBy(PHOTO_CHECK_INTERVAL_MS + 1)

        assertEquals(listOf(ownPhoto(isUncompressed = true)), announced)
        listening.cancel()
    }

    @Test
    fun `a load sent before the swap neither hides its progress nor undoes it (#651)`() = runTest {
        val own = openReplaceDialog()
        whenever(api.replacePostImage(any(), any(), any()))
            .thenReturn(Response.success(ReplacePostImageResponse(checking)))
        val respond = List(2) { kotlinx.coroutines.CompletableDeferred<Unit>() }
        // Stubbed once: stubbing over an answer that waits would itself wait.
        var answer: suspend () -> Post = { ownPhoto() }
        whenever(api.getPostDetails("token123", postIdentifier)).doSuspendableAnswer { Response.success(answer()) }
        val scheduler = mainDispatcherRule.testDispatcher.scheduler

        answer = { respond[0].await(); ownPhoto() }
        own.refresh()
        own.replacePhoto { byteArrayOf(9) }
        own.awaitReplacement()
        respond[0].complete(Unit)
        scheduler.runCurrent()
        assertFalse(own.isRefreshing.value)
        assertEquals(checking, own.postDetail.value?.imageReplacement)

        // The check finishes while another load is still under way.
        answer = { respond[1].await(); ownPhoto(replacement = checking) }
        own.refresh()
        answer = { ownPhoto(isUncompressed = true) }
        scheduler.advanceTimeBy(PHOTO_CHECK_INTERVAL_MS + 1)
        assertTrue(own.isRefreshing.value)
        assertEquals(true, own.postDetail.value?.isUncompressed)
        respond[1].complete(Unit)
        scheduler.runCurrent()
        assertFalse(own.isRefreshing.value)
        assertEquals(true, own.postDetail.value?.isUncompressed)
        assertNull(own.postDetail.value?.imageReplacement)
    }

    @Test
    fun `replacePhoto refuses a photo over the limit before uploading (#651)`() = runTest {
        val own = openReplaceDialog(maxBytes = 2)

        own.replacePhoto { byteArrayOf(9) }
        own.awaitReplacement()

        assertTrue(own.replacePhotoError.value!!.contains("larger than"))
        assertTrue(own.showReplacePhotoDialog.value)
        verify(api, never()).createUploadUrl(any())
    }

    @Test
    fun `replacePhoto shows why the backend refused and stays open (#651)`() = runTest {
        val own = openReplaceDialog()
        whenever(api.replacePostImage(any(), any(), any()))
            .thenReturn(Response.error(400, "{\"error\":\"All used\"}".toResponseBody()))

        own.replacePhoto { byteArrayOf(9) }
        own.awaitReplacement()
        assertEquals("All used", own.replacePhotoError.value)
        assertTrue(own.showReplacePhotoDialog.value)

        // A photo that can't be read is a different message.
        own.replacePhoto { null }
        own.awaitReplacement()
        assertEquals("That photo could not be opened.", own.replacePhotoError.value)
    }

    @Test
    fun `replacing is offered only for your own live compressed photo (#651)`() = runTest {
        suspend fun offered(post: Post): Boolean {
            serverHas(post)
            return PostDetailViewModel(postIdentifier, api, keychainHelper).canReplacePhoto()
        }
        assertTrue(offered(ownPhoto()))
        assertTrue(offered(ownPhoto(replacement = ImageReplacement("different_photo", "Another photo"))))
        assertFalse(offered(ownPhoto(replacement = checking)))
        assertFalse(offered(ownPhoto(isUncompressed = true)))
        assertFalse(offered(ownPhoto(imageUrl = null)))
        assertFalse(offered(ownPhoto(author = "someone")))
        assertFalse(offered(ownPhoto(hidden = true)))
    }

    @Test
    fun `editCaption saves the caption and marks the post edited`() = runTest {
        val own = ownPostViewModel()
        whenever(api.editPost("token123", postIdentifier, EditPostRequest("new caption"))).thenReturn(
            Response.success(EditPostResponse("new caption", "2024-01-02T00:00:00Z", emptyList()))
        )
        assertTrue(own.canEditPost())

        own.editCaption("new caption")

        assertEquals("new caption", own.postDetail.value?.caption)
        assertNotNull(own.postDetail.value?.editedTime)
    }

    @Test
    fun `a rejected caption edit keeps the original and alerts`() = runTest {
        val own = ownPostViewModel()
        whenever(api.editPost(any(), any(), any())).thenReturn(
            Response.error(400, "{\"error\":\"Your edit was not saved\"}".toResponseBody())
        )

        own.editCaption("negative")

        assertEquals("caption", own.postDetail.value?.caption)
        assertEquals(null, own.postDetail.value?.editedTime)
        assertNotNull(own.alertMessage.value)
    }

    @Test
    fun `editComment updates the comment in place and marks it edited`() = runTest {
        val own = ownPostViewModel()
        val comment = own.commentThreads.value.single().comments.single()
        val bold = listOf(CommentFormatSpan(0, 2, true, false, "normal"))
        whenever(api.editComment("token123", postIdentifier, "t1", "c1", EditCommentRequest("edited", bold))).thenReturn(
            Response.success(EditCommentResponse("edited", bold, "2024-01-02T00:00:00Z"))
        )
        assertTrue(own.canEditComment(comment))

        own.editComment(comment, "edited", bold)

        val edited = own.commentThreads.value.single().comments.single()
        assertEquals("edited", edited.body)
        assertEquals(bold, edited.formatting)
        assertTrue(edited.isEdited)
    }

    @Test
    fun `edit is not offered on someone else's post or comment`() = runTest {
        val othersComment = CommentViewData("c1", "t1", "someoneelse", "body", 0, false, Date())
        assertFalse(viewModel.canEditPost())
        assertFalse(viewModel.canEditComment(othersComment))
    }

    @Test
    fun `delete is offered on someone else's comment on your own post, but not edit (issue 603)`() = runTest {
        val own = ownPostViewModel()
        val othersComment = CommentViewData("c2", "t1", "someoneelse", "body", 0, false, Date())
        assertTrue(own.canDeleteComment(othersComment))
        assertFalse(own.canEditComment(othersComment))
    }

    @Test
    fun `delete is not offered on someone else's comment on someone else's post`() = runTest {
        val othersComment = CommentViewData("c1", "t1", "someoneelse", "body", 0, false, Date())
        assertFalse(viewModel.canDeleteComment(othersComment))
    }

    @Test
    fun `deleting someone else's comment on your own post calls the API and reloads`() = runTest {
        val own = ownPostViewModel()
        val othersComment = CommentViewData("c2", "t1", "someoneelse", "body", 0, false, Date())
        whenever(api.deleteComment("token123", postIdentifier, "t1", "c2")).thenReturn(
            Response.success(GenericResponse("Comment deleted", null))
        )

        own.deleteComment(othersComment, "t1")

        verify(api).deleteComment("token123", postIdentifier, "t1", "c2")
        assertNull(own.alertMessage.value)
    }

    @Test
    fun `edit is not offered on a hidden post or once comments are locked`() = runTest {
        assertFalse(ownPostViewModel(hidden = true).canEditPost())
        val locked = ownPostViewModel(commentsDisabled = true)
        assertFalse(locked.canEditComment(locked.commentThreads.value.single().comments.single()))
    }

    @Test
    fun `a refresh that returns the pre-edit post keeps the saved caption`() = runTest {
        val own = ownPostViewModel()
        whenever(api.editPost("token123", postIdentifier, EditPostRequest("new caption"))).thenReturn(
            Response.success(EditPostResponse("new caption", "2024-01-02T00:00:00Z", emptyList()))
        )
        own.editCaption("new caption")

        // getPostDetails still answers with the never-edited post — a response
        // to a request sent before the save.
        own.refresh()

        assertEquals("new caption", own.postDetail.value?.caption)
        assertNotNull(own.postDetail.value?.editedTime)
    }

    @Test
    fun `a refresh carrying a later edit made elsewhere replaces the saved caption`() = runTest {
        val own = ownPostViewModel()
        whenever(api.editPost("token123", postIdentifier, EditPostRequest("new caption"))).thenReturn(
            Response.success(EditPostResponse("new caption", "2024-01-02T00:00:00Z", emptyList()))
        )
        own.editCaption("new caption")
        whenever(api.getPostDetails("token123", postIdentifier)).thenReturn(
            Response.success(Post(postIdentifier, "url", "edited elsewhere", "testuser", 1, editedTime = "2024-01-03T00:00:00Z"))
        )

        own.refresh()

        assertEquals("edited elsewhere", own.postDetail.value?.caption)
    }

    @Test
    fun `a refresh that returns the pre-edit comment keeps the saved edit`() = runTest {
        val own = ownPostViewModel()
        val comment = own.commentThreads.value.single().comments.single()
        whenever(api.editComment("token123", postIdentifier, "t1", "c1", EditCommentRequest("edited", null))).thenReturn(
            Response.success(EditCommentResponse("edited", null, "2024-01-02T00:00:00Z"))
        )
        own.editComment(comment, "edited", null)

        own.refresh()

        val reloaded = own.commentThreads.value.single().comments.single()
        assertEquals("edited", reloaded.body)
        assertTrue(reloaded.isEdited)
    }

    @Test
    fun `an edit saved while a refresh is still loading other threads survives it`() = runTest {
        val ownComment = CommentDto("c1", "my comment", "testuser", "2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z", 0)
        val otherComment = CommentDto("c2", "theirs", "someone", "2024-01-01T01:00:00Z", "2024-01-01T01:00:00Z", 0)
        whenever(api.getCommentsForPost("token123", postIdentifier, 0)).thenReturn(
            Response.success(listOf(CommentThreadDto("t1"), CommentThreadDto("t2")))
        )
        whenever(api.getCommentsForThread("token123", "t1", 0, null)).thenReturn(Response.success(listOf(ownComment)))
        whenever(api.getCommentsForThread("token123", "t2", 0, null)).thenReturn(Response.success(listOf(otherComment)))
        val vm = PostDetailViewModel(postIdentifier, api, keychainHelper)
        val comment = vm.commentThreads.value.flatMap { it.comments }.single { it.id == "c1" }

        // Refresh: t1 comes back at once (pre-edit), t2 is held.
        val releaseT2 = kotlinx.coroutines.CompletableDeferred<Unit>()
        whenever(api.getCommentsForThread("token123", "t2", 0, null)).doSuspendableAnswer {
            releaseT2.await()
            Response.success(listOf(otherComment))
        }
        vm.refresh()
        assertTrue(vm.isRefreshing.value)

        whenever(api.editComment("token123", postIdentifier, "t1", "c1", EditCommentRequest("edited", null))).thenReturn(
            Response.success(EditCommentResponse("edited", null, "2024-01-02T00:00:00Z"))
        )
        vm.editComment(comment, "edited", null)
        releaseT2.complete(Unit)
        advanceUntilIdle()

        assertFalse(vm.isRefreshing.value)
        assertEquals("edited", vm.commentThreads.value.flatMap { it.comments }.single { it.id == "c1" }.body)
    }

    @Test
    fun `a slow caption save landing after a refresh showed a later edit changes nothing`() = runTest {
        val own = ownPostViewModel()
        val respond = kotlinx.coroutines.CompletableDeferred<Unit>()
        whenever(api.editPost("token123", postIdentifier, EditPostRequest("new caption"))).doSuspendableAnswer {
            respond.await()
            Response.success(EditPostResponse("new caption", "2024-01-02T00:00:00Z", emptyList()))
        }
        own.editCaption("new caption")

        // Before the save's response arrives, a refresh shows a later edit.
        whenever(api.getPostDetails("token123", postIdentifier)).thenReturn(
            Response.success(Post(postIdentifier, "url", "edited elsewhere", "testuser", 1, editedTime = "2024-01-03T00:00:00Z"))
        )
        own.refresh()
        assertEquals("edited elsewhere", own.postDetail.value?.caption)

        respond.complete(Unit)
        advanceUntilIdle()

        assertEquals("edited elsewhere", own.postDetail.value?.caption)
    }

    @Test
    fun `a failed comment lock keeps a caption saved while it was in flight`() = runTest {
        val own = ownPostViewModel()
        val respond = kotlinx.coroutines.CompletableDeferred<Unit>()
        whenever(api.lockComments("token123", postIdentifier)).doSuspendableAnswer {
            respond.await()
            Response.error(500, "{\"error\":\"Server error\"}".toResponseBody())
        }
        own.lockComments()

        whenever(api.editPost("token123", postIdentifier, EditPostRequest("new caption"))).thenReturn(
            Response.success(EditPostResponse("new caption", "2024-01-02T00:00:00Z", emptyList()))
        )
        own.editCaption("new caption")
        respond.complete(Unit)
        advanceUntilIdle()

        assertEquals(false, own.postDetail.value?.commentsDisabled)
        assertEquals("new caption", own.postDetail.value?.caption)
    }

    @Test
    fun `a slow comment save landing after a refresh showed a later edit changes nothing`() = runTest {
        val own = ownPostViewModel()
        val comment = own.commentThreads.value.single().comments.single()
        val respond = kotlinx.coroutines.CompletableDeferred<Unit>()
        whenever(api.editComment("token123", postIdentifier, "t1", "c1", EditCommentRequest("edited", null))).doSuspendableAnswer {
            respond.await()
            Response.success(EditCommentResponse("edited", null, "2024-01-02T00:00:00Z"))
        }
        own.editComment(comment, "edited", null)

        whenever(api.getCommentsForThread("token123", "t1", 0, null)).thenReturn(Response.success(listOf(
            CommentDto("c1", "edited elsewhere", "testuser", "2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z", 0,
                editedTime = "2024-01-03T00:00:00Z")
        )))
        own.refresh()
        assertEquals("edited elsewhere", own.commentThreads.value.single().comments.single().body)

        respond.complete(Unit)
        advanceUntilIdle()

        assertEquals("edited elsewhere", own.commentThreads.value.single().comments.single().body)
    }
}
