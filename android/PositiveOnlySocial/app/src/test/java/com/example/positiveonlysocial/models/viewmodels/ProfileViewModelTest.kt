package com.example.positiveonlysocial.models.viewmodels

import com.example.positiveonlysocial.MainDispatcherRule
import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.example.positiveonlysocial.data.model.GenericResponse
import com.example.positiveonlysocial.data.model.Post
import com.example.positiveonlysocial.data.model.PostStatusResponse
import com.example.positiveonlysocial.data.model.ProfileDetailsResponse
import com.example.positiveonlysocial.data.model.ReportRequest
import com.example.positiveonlysocial.data.model.SetBioResponse
import com.example.positiveonlysocial.data.model.SetMoodRequest
import com.example.positiveonlysocial.data.model.SetMoodResponse
import com.example.positiveonlysocial.data.model.UserSession
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import com.example.positiveonlysocial.util.PostEvents
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.advanceTimeBy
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
import org.mockito.kotlin.stub
import org.mockito.kotlin.times
import org.mockito.kotlin.verify
import org.mockito.kotlin.whenever
import retrofit2.Response

@OptIn(ExperimentalCoroutinesApi::class)
class ProfileViewModelTest {

    @get:Rule
    val mainDispatcherRule = MainDispatcherRule()

    private lateinit var viewModel: ProfileViewModel
    private lateinit var api: PositiveOnlySocialAPI
    private lateinit var keychainHelper: KeychainHelperProtocol

    private val mockUserSession = UserSession("token123", "testuser", "1", false, null, null)

    @Before
    fun setup() {
        api = mock()
        keychainHelper = mock()
        
        whenever(keychainHelper.load(any<Class<UserSession>>(), any(), any())).thenReturn(mockUserSession)
        
        viewModel = ProfileViewModel(api, keychainHelper)
    }

    @Test
    fun `fetchProfile success updates profileDetails and userPosts`() = runTest {
        val mockProfile = ProfileDetailsResponse("user1", 1, 1, 2, true)
        val mockPosts = listOf(Post("1", "url", "caption", "user1", 1))
        
        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(mockPosts))

        viewModel.fetchProfile("user1")

        assertEquals(mockProfile, viewModel.profileDetails.value)
        assertEquals(mockPosts, viewModel.userPosts.value)
        assertFalse(viewModel.isLoading.value)
    }

    @Test
    fun `fetchProfile surfaces the membership number (issue 198)`() = runTest {
        val mockProfile = ProfileDetailsResponse("user1", 1, 1, 2, true, membershipNumber = 42)

        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))

        viewModel.fetchProfile("user1")

        assertEquals(42, viewModel.profileDetails.value?.membershipNumber)
    }

    @Test
    fun `toggleFollow calls api and updates state optimistically`() = runTest {
        val mockProfile = ProfileDetailsResponse("user1", 1, 10, 3, false)
        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))
        
        viewModel.fetchProfile("user1")
        
        whenever(api.followUser("token123", "user1")).thenReturn(Response.success(GenericResponse("Success", "None")))
        // A confirmed follow reloads the profile (issue #96); the server reports it.
        whenever(api.getProfileDetails("token123", "user1"))
            .thenReturn(Response.success(mockProfile.copy(isFollowing = true, followerCount = 11)))

        viewModel.toggleFollow("user1")

        // Verify optimistic update
        assertTrue(viewModel.profileDetails.value!!.isFollowing)
        assertEquals(11, viewModel.profileDetails.value!!.followerCount)
        
        verify(api).followUser("token123", "user1")
    }

    @Test
    fun testToggleBlock() = runTest {
        // Arrange
        val userId = "testUser"
        var mockProfileDetailsResponse = ProfileDetailsResponse(userId, 1, 10, 3, false, isBlocked = false)
        
        whenever(api.toggleBlock(any(), any())).thenReturn(Response.success(GenericResponse("Success", "None")))
        
        // Initially not blocked, but following
        mockProfileDetailsResponse = mockProfileDetailsResponse.copy(isBlocked = false, isFollowing = true)
        whenever(api.getProfileDetails(any(), eq(userId))).thenReturn(Response.success(mockProfileDetailsResponse))
        whenever(api.getPostsForUser(any(), eq(userId), any())).thenReturn(Response.success(emptyList()))

        viewModel.fetchProfile(userId)

        assertFalse(viewModel.isBlocked.value)
        assertTrue(viewModel.isFollowing.value)

        // A block now reloads the profile (issue #96), so the server reports the
        // block and the severed follow from here on.
        whenever(api.getProfileDetails(any(), eq(userId))).thenReturn(
            Response.success(mockProfileDetailsResponse.copy(isBlocked = true, isFollowing = false)))

        // Act - Block
        viewModel.toggleBlock(userId)

        // Assert - Blocked & Unfollowed (optimistically)
        verify(api).toggleBlock(eq("token123"), eq(userId))
        assertTrue(viewModel.isBlocked.value)
        assertFalse(viewModel.isFollowing.value)
        
        // Simulate API response for unblocking
        whenever(api.toggleBlock(any(), any())).thenReturn(Response.success(GenericResponse("Success", "None")))
        whenever(api.getProfileDetails(any(), eq(userId))).thenReturn(
            Response.success(mockProfileDetailsResponse.copy(isBlocked = false, isFollowing = false)))
        
        // Act - Unblock
        viewModel.toggleBlock(userId)
        
        // Assert - Unblocked (optimistically)
        assertFalse(viewModel.isBlocked.value)
    }

    @Test
    fun `follow then block then follow does not double-count followers`() = runTest {
        val userId = "user1"
        val mockProfile = ProfileDetailsResponse(userId, 1, 0, 3, isFollowing = false, isBlocked = false)
        whenever(api.getProfileDetails("token123", userId)).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", userId, 0)).thenReturn(Response.success(emptyList()))
        whenever(api.followUser("token123", userId)).thenReturn(Response.success(GenericResponse("Success", "None")))
        whenever(api.toggleBlock(any(), any())).thenReturn(Response.success(GenericResponse("Success", "None")))

        viewModel.fetchProfile(userId)

        // Follows and blocks reload the profile (issue #96), so the server
        // reports each resulting state.
        suspend fun serverSays(profile: ProfileDetailsResponse) =
            whenever(api.getProfileDetails("token123", userId)).thenReturn(Response.success(profile))

        // Follow -> count goes from 0 to 1
        serverSays(mockProfile.copy(isFollowing = true, followerCount = 1))
        viewModel.toggleFollow(userId)
        assertEquals(1, viewModel.profileDetails.value!!.followerCount)
        assertTrue(viewModel.isFollowing.value)

        // Block -> backend unfollows, so the count must drop back to 0
        serverSays(mockProfile.copy(isBlocked = true))
        viewModel.toggleBlock(userId)
        assertEquals(0, viewModel.profileDetails.value!!.followerCount)
        assertFalse(viewModel.isFollowing.value)

        // Unblock then follow again -> count is 1, not 2
        serverSays(mockProfile)
        viewModel.toggleBlock(userId)
        serverSays(mockProfile.copy(isFollowing = true, followerCount = 1))
        viewModel.toggleFollow(userId)
        assertEquals(1, viewModel.profileDetails.value!!.followerCount)
        assertTrue(viewModel.isFollowing.value)
    }

    @Test
    fun `fetchUserPosts is a no-op while a refresh is in progress`() = runTest {
        val mockProfile = ProfileDetailsResponse("user1", 1, 1, 2, true)
        val page0 = listOf(Post("1", "url", "caption", "user1", 1))

        // Park the refresh inside its first API call so _isRefreshing stays true
        // while we attempt to paginate.
        val gate = CompletableDeferred<Unit>()
        api.stub {
            onBlocking { getProfileDetails("token123", "user1") } doSuspendableAnswer {
                gate.await()
                Response.success(mockProfile)
            }
        }
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(page0))

        // Start a refresh (suspends at the gate), then try to paginate concurrently.
        viewModel.refreshProfile("user1")
        viewModel.fetchUserPosts("user1")

        // Let the refresh complete.
        gate.complete(Unit)
        advanceUntilIdle()

        // Pagination must have short-circuited: only the refresh's page-0 load
        // ran, and no page-1 fetch raced it.
        verify(api, times(1)).getPostsForUser("token123", "user1", 0)
        verify(api, never()).getPostsForUser("token123", "user1", 1)
        assertEquals(page0, viewModel.userPosts.value)
        assertFalse(viewModel.isRefreshing.value)
    }

    @Test
    fun `refreshProfile surfaces an error when profile details fail to load`() = runTest {
        // Profile details fail, posts succeed. The failure must be surfaced
        // rather than silently leaving follow/block state stale.
        whenever(api.getProfileDetails("token123", "user1"))
            .thenReturn(Response.error(500, "error".toResponseBody()))
        whenever(api.getPostsForUser("token123", "user1", 0))
            .thenReturn(Response.success(emptyList()))

        viewModel.refreshProfile("user1")

        assertNotNull(viewModel.errorMessage.value)
        assertFalse(viewModel.isRefreshing.value)
    }

    @Test
    fun testFetchProfileWithBlockedStatus() = runTest {
        // Arrange
        val userId = "testUser"
        val mockProfileDetailsResponse = ProfileDetailsResponse(userId, 1, 10, 3, false, isBlocked = true)
        
        whenever(api.getProfileDetails(any(), eq(userId))).thenReturn(Response.success(mockProfileDetailsResponse))
        whenever(api.getPostsForUser(any(), eq(userId), any())).thenReturn(Response.success(emptyList()))

        // Act
        viewModel.fetchProfile(userId)

        // Assert
        assertTrue(viewModel.isBlocked.value)
    }

    // --- Async classification reconciliation (#282) ---
    //
    // The bounded status poll lives in this view model rather than
    // HomeViewModel because the Profile tab's grid is this view model's
    // (issue #347). Only your own posts ever carry a status.

    // `suspend` because the API methods it stubs are themselves suspend
    // functions, which Mockito's whenever() can only be handed from a
    // coroutine context.
    private suspend fun stubOwnProfile(posts: List<Post>) {
        whenever(api.getProfileDetails("token123", "testuser"))
            .thenReturn(Response.success(ProfileDetailsResponse("testuser", posts.size, 0, 0, false)))
        whenever(api.getPostsForUser("token123", "testuser", 0))
            .thenReturn(Response.success(posts))
    }

    @Test
    fun `pending post polls status and reloads grid when approved`() = runTest {
        val pendingPost = Post("1", null, "caption", "testuser", status = "pending", hidden = true, hiddenReason = "pending_classification")
        stubOwnProfile(listOf(pendingPost))
        // Deliberately no advanceUntilIdle() here: it would advance virtual time
        // through the poll's own delay, firing a round before getPostStatus is
        // stubbed below and burning the attempt budget. The unconfined test
        // dispatcher has already run the fetch to completion.
        viewModel.fetchUserPosts("testuser")
        assertEquals("pending", viewModel.userPosts.value.first().status)

        // The worker approves it; the bounded poll notices and reloads.
        whenever(api.getPostStatus("token123", "1"))
            .thenReturn(Response.success(PostStatusResponse("1", "approved")))
        val approvedPost = Post("1", null, "caption", "testuser", status = "approved", hidden = false, hiddenReason = "")
        stubOwnProfile(listOf(approvedPost))

        advanceTimeBy(3100)
        advanceUntilIdle()

        assertEquals("approved", viewModel.userPosts.value.first().status)
        assertEquals(null, viewModel.reviewNotice.value)
    }

    @Test
    fun `pending post that resolves to rejected surfaces a review notice`() = runTest {
        val pendingPost = Post("1", null, "caption", "testuser", status = "pending", hidden = true, hiddenReason = "pending_classification")
        stubOwnProfile(listOf(pendingPost))
        // See the note above: advancing here would spend the poll budget.
        viewModel.fetchUserPosts("testuser")

        whenever(api.getPostStatus("token123", "1")).thenReturn(
            Response.success(
                PostStatusResponse(
                    postIdentifier = "1",
                    status = "rejected",
                    reasonCode = "guidelines",
                    appealable = true,
                    hidden = true,
                    hiddenReason = "classifier",
                    message = "Your post did not pass automated review. It is hidden for now but you can appeal the decision."
                )
            )
        )
        val rejectedPost = Post("1", null, "caption", "testuser", status = "rejected", hidden = true, hiddenReason = "classifier", appealable = true)
        stubOwnProfile(listOf(rejectedPost))

        advanceTimeBy(3100)
        advanceUntilIdle()

        assertTrue(viewModel.reviewNotice.value!!.contains("appeal"))
        assertEquals("rejected", viewModel.userPosts.value.first().status)

        viewModel.dismissReviewNotice()
        assertEquals(null, viewModel.reviewNotice.value)
    }

    @Test
    fun `no status poll when no post is pending`() = runTest {
        stubOwnProfile(listOf(Post("1", "url1", "caption1", "testuser", status = "approved")))
        viewModel.fetchUserPosts("testuser")

        advanceTimeBy(60_000)
        advanceUntilIdle()

        verify(api, never()).getPostStatus(any(), any())
    }

    // --- Bio (issue #380) ---

    @Test
    fun `updateBio saves the bio and updates it from the response without reloading`() = runTest {
        whenever(api.getProfileDetails("token123", "user1"))
            .thenReturn(Response.success(ProfileDetailsResponse("user1", 0, 0, 0, false, bio = "")))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))
        viewModel.fetchProfile("user1")

        whenever(api.setBio(eq("token123"), any()))
            .thenReturn(Response.success(SetBioResponse("Kind and curious.", "Your bio has been updated.")))

        var succeeded = false
        viewModel.updateBio("Kind and curious.") { succeeded = true }
        advanceUntilIdle()

        verify(api).setBio(eq("token123"), any())
        // The new bio comes straight from the setBio response — the profile is not
        // reloaded (a reload failure would otherwise surface as a photo error).
        verify(api, times(1)).getProfileDetails(any(), any())
        assertEquals("Kind and curious.", viewModel.profileDetails.value!!.bio)
        assertNull(viewModel.bioErrorMessage.value)
        assertTrue(succeeded)
    }

    @Test
    fun `updateBio surfaces a rejection inline and does not call onSuccess`() = runTest {
        whenever(api.getProfileDetails("token123", "user1"))
            .thenReturn(Response.success(ProfileDetailsResponse("user1", 0, 0, 0, false, bio = "Kindness matters.")))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))
        viewModel.fetchProfile("user1")

        whenever(api.setBio(eq("token123"), any()))
            .thenReturn(Response.error(400, "{\"error\":\"Text is not positive\"}".toResponseBody()))

        var succeeded = false
        viewModel.updateBio("a negative bio") { succeeded = true }
        advanceUntilIdle()

        assertNotNull(viewModel.bioErrorMessage.value)
        assertFalse(succeeded)
        // The rejected edit never overwrote the loaded bio.
        assertEquals("Kindness matters.", viewModel.profileDetails.value!!.bio)
    }

    // --- Mood (issue #628) ---

    @Test
    fun `updateMood saves the mood and updates it from the response without reloading`() = runTest {
        whenever(api.getProfileDetails("token123", "user1"))
            .thenReturn(Response.success(ProfileDetailsResponse("user1", 0, 0, 0, false)))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))
        viewModel.fetchProfile("user1")

        whenever(api.setMood(eq("token123"), any()))
            .thenReturn(Response.success(SetMoodResponse("Calm", "Your mood has been updated.")))

        var succeeded = false
        viewModel.updateMood("Calm") { succeeded = true }
        advanceUntilIdle()

        verify(api).setMood(eq("token123"), eq(SetMoodRequest("Calm")))
        verify(api, times(1)).getProfileDetails(any(), any())
        assertEquals("Calm", viewModel.profileDetails.value!!.mood)
        assertNull(viewModel.moodErrorMessage.value)
        assertTrue(succeeded)
    }

    @Test
    fun `a refresh in flight when the mood is saved cannot put the old mood back`() = runTest {
        whenever(api.getProfileDetails("token123", "user1"))
            .thenReturn(Response.success(ProfileDetailsResponse("user1", 0, 0, 0, false, mood = "Sunny")))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))
        viewModel.fetchProfile("user1")
        advanceUntilIdle()

        // A refresh whose profile response predates the save, parked on the wire.
        val gate = CompletableDeferred<Unit>()
        api.stub {
            onBlocking { getProfileDetails("token123", "user1") } doSuspendableAnswer {
                gate.await()
                Response.success(ProfileDetailsResponse("user1", 0, 0, 0, false, mood = "Sunny"))
            }
        }
        viewModel.refreshProfile("user1")

        whenever(api.setMood(eq("token123"), any()))
            .thenReturn(Response.success(SetMoodResponse("Calm", "Your mood has been updated.")))
        viewModel.updateMood("Calm")
        advanceUntilIdle()
        assertEquals("Calm", viewModel.profileDetails.value!!.mood)

        gate.complete(Unit)
        advanceUntilIdle()

        assertEquals("Calm", viewModel.profileDetails.value!!.mood)
        assertFalse(viewModel.isRefreshing.value)
    }

    @Test
    fun `updateMood surfaces a rejection inline and does not call onSuccess`() = runTest {
        whenever(api.getProfileDetails("token123", "user1"))
            .thenReturn(Response.success(ProfileDetailsResponse("user1", 0, 0, 0, false, mood = "Sunny")))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))
        viewModel.fetchProfile("user1")

        whenever(api.setMood(eq("token123"), any()))
            .thenReturn(Response.error(400, "{\"error\":\"Text is not positive\"}".toResponseBody()))

        var succeeded = false
        viewModel.updateMood("negative") { succeeded = true }
        advanceUntilIdle()

        assertNotNull(viewModel.moodErrorMessage.value)
        assertFalse(succeeded)
        assertEquals("Sunny", viewModel.profileDetails.value!!.mood)

        viewModel.clearMoodError()
        assertNull(viewModel.moodErrorMessage.value)
    }

    // --- Posts stat backed by the backend post_count (issue #437) ---

    @Test
    fun `post count reflects the backend total not the loaded grid size`() = runTest {
        // The backend reports 5 posts but only the first page (2) is loaded into
        // the grid; the Posts stat must show 5, not 2.
        val mockProfile = ProfileDetailsResponse("user1", 5, 0, 0, false)
        val firstPage = listOf(
            Post("1", "url1", "cap1", "user1", 1),
            Post("2", "url2", "cap2", "user1", 1),
        )
        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(firstPage))

        viewModel.fetchProfile("user1")
        advanceUntilIdle()

        assertEquals(2, viewModel.userPosts.value.size)
        assertEquals(5, viewModel.profileDetails.value?.postCount)
    }

    @Test
    fun `deleting a post from your own profile grid decrements the post count`() = runTest {
        // The session user ("testuser") is viewing their own profile, so a delete
        // is for one of their posts and must drop the count. Driven through the
        // real UI path (postActions.deletePost) — PostListActions removes the tile
        // from the shared list *before* it emits PostEvents.postDeleted, so the
        // decrement must not depend on the grid still holding the id (#437).
        val mockProfile = ProfileDetailsResponse("testuser", 2, 0, 0, false)
        val posts = listOf(
            Post("1", "url1", "cap1", "testuser", 1),
            Post("2", "url2", "cap2", "testuser", 1),
        )
        whenever(api.getProfileDetails("token123", "testuser")).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", "testuser", 0)).thenReturn(Response.success(posts))
        whenever(api.deletePost("token123", "1")).thenReturn(Response.success(GenericResponse("Deleted", null)))

        viewModel.fetchProfile("testuser")
        advanceUntilIdle()
        assertTrue(viewModel.isOwnProfile.value)
        assertEquals(2, viewModel.profileDetails.value?.postCount)

        viewModel.postActions.deletePost(posts[0])
        advanceUntilIdle()

        assertEquals(1, viewModel.userPosts.value.size)
        assertEquals(1, viewModel.profileDetails.value?.postCount)
    }

    @Test
    fun `refreshProfile picks up the incremented post count after a new post`() = runTest {
        // Android has no post-created event; a new post reconciles on the next
        // mount / pull-to-refresh reload. Because the Posts stat is backed by the
        // backend's post_count (not the paginated grid size), that reload reflects
        // the new post even though the first page is unchanged in length (#437).
        whenever(api.getProfileDetails("token123", "user1"))
            .thenReturn(Response.success(ProfileDetailsResponse("user1", 1, 0, 0, false)))
        whenever(api.getPostsForUser("token123", "user1", 0))
            .thenReturn(Response.success(listOf(Post("1", "url1", "cap1", "user1", 1))))

        viewModel.fetchProfile("user1")
        advanceUntilIdle()
        assertEquals(1, viewModel.profileDetails.value?.postCount)

        // The user posts elsewhere; the backend now reports 2 (an author's own
        // pending posts are counted). A pull-to-refresh reload reflects it.
        whenever(api.getProfileDetails("token123", "user1"))
            .thenReturn(Response.success(ProfileDetailsResponse("user1", 2, 0, 0, false)))
        whenever(api.getPostsForUser("token123", "user1", 0))
            .thenReturn(
                Response.success(
                    listOf(
                        Post("2", "url2", "cap2", "user1", 1),
                        Post("1", "url1", "cap1", "user1", 1),
                    )
                )
            )

        viewModel.refreshProfile("user1")
        advanceUntilIdle()
        assertEquals(2, viewModel.profileDetails.value?.postCount)
    }

    @Test
    fun `a link to a name you gave up still opens as your own profile`() = runTest {
        // The session user ("testuser") follows an old link to their pre-rename
        // handle. The backend resolves it to their account under its current
        // name, so owner controls must show (issue #594).
        val mockProfile = ProfileDetailsResponse("testuser", 0, 0, 0, false)
        whenever(api.getProfileDetails("token123", "old_handle")).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", "old_handle", 0)).thenReturn(Response.success(emptyList()))

        viewModel.fetchProfile("old_handle")
        advanceUntilIdle()

        assertTrue(viewModel.isOwnProfile.value)
    }

    @Test
    fun `ownership follows a rename that lands after the profile loaded`() = runTest {
        // The account was renamed elsewhere; the profile already reports the new
        // name, but the stored session still holds "testuser" until the launch
        // sync catches up and announces the rename (issue #594).
        val mockProfile = ProfileDetailsResponse("renamed_user", 0, 0, 0, false)
        whenever(api.getProfileDetails("token123", "testuser")).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", "testuser", 0)).thenReturn(Response.success(emptyList()))

        viewModel.fetchProfile("testuser")
        advanceUntilIdle()
        assertFalse(viewModel.isOwnProfile.value)

        com.example.positiveonlysocial.util.SessionEvents.usernameChanged("renamed_user")
        advanceUntilIdle()

        assertTrue(viewModel.isOwnProfile.value)
    }

    @Test
    fun `your loaded profile stays yours after a rename in Settings`() = runTest {
        // Loaded under the old name, then renamed here: the cached details
        // still say "testuser" until renamed in place (issue #594).
        val mockProfile = ProfileDetailsResponse("testuser", 0, 0, 0, false)
        whenever(api.getProfileDetails("token123", "testuser")).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", "testuser", 0)).thenReturn(Response.success(emptyList()))
        viewModel.fetchProfile("testuser")
        advanceUntilIdle()
        assertTrue(viewModel.isOwnProfile.value)

        com.example.positiveonlysocial.util.SessionEvents.usernameChanged(
            "renamed_user", "testuser", System.currentTimeMillis() + 86_400_000L
        )
        advanceUntilIdle()

        assertTrue(viewModel.isOwnProfile.value)
        assertEquals("renamed_user", viewModel.profileDetails.value?.username)
    }

    @Test
    fun `a response requested before a rename still counts as yours while the old name is held`() = runTest {
        // Your profile's request goes out as "testuser"; the rename lands while
        // it is in flight, so the response still carries the old name.
        whenever(api.getPostsForUser("token123", "testuser", 0)).thenReturn(Response.success(emptyList()))
        api.stub {
            onBlocking { getProfileDetails("token123", "testuser") } doSuspendableAnswer {
                com.example.positiveonlysocial.util.SessionEvents.usernameChanged(
                    "renamed_user", "testuser", System.currentTimeMillis() + 86_400_000L
                )
                // Let the rename be handled before this response is applied.
                kotlinx.coroutines.delay(1)
                Response.success(ProfileDetailsResponse("testuser", 0, 0, 0, false))
            }
        }

        viewModel.fetchProfile("testuser")
        advanceUntilIdle()

        assertTrue(viewModel.isOwnProfile.value)
    }

    @Test
    fun `a missed rename does not claim a profile under the stale name`() = runTest {
        // This device missed A -> B -> C: it still holds "testuser" (A), which
        // now belongs to someone else, and loads their profile as if it were
        // its own. The launch sync then reports C, with B as the held name.
        whenever(api.getPostsForUser(any(), any(), any())).thenReturn(Response.success(emptyList()))
        whenever(api.getProfileDetails("token123", "testuser")).thenReturn(
            Response.success(ProfileDetailsResponse("testuser", 0, 0, 0, false))
        )
        viewModel.fetchProfile("testuser")
        advanceUntilIdle()

        whenever(keychainHelper.load(any<Class<UserSession>>(), any(), any()))
            .thenReturn(mockUserSession.copy(username = "name_c_now"))
        com.example.positiveonlysocial.util.SessionEvents.usernameChanged(
            "name_c_now", "name_b_held", System.currentTimeMillis() + 86_400_000L
        )
        advanceUntilIdle()

        assertFalse(viewModel.isOwnProfile.value)
        assertEquals("testuser", viewModel.profileDetails.value?.username)
    }

    @Test
    fun `retargeting drops the old name's data and loads the new name`() = runTest {
        // The Profile tab loaded "testuser" (a stale name now someone else's),
        // then the launch sync moved the session to "name_c_now".
        whenever(api.getPostsForUser(any(), any(), any())).thenReturn(Response.success(emptyList()))
        whenever(api.getProfileDetails("token123", "testuser")).thenReturn(
            Response.success(ProfileDetailsResponse("testuser", 7, 0, 0, false))
        )
        whenever(api.getProfileDetails("token123", "name_c_now")).thenReturn(
            Response.success(ProfileDetailsResponse("name_c_now", 1, 0, 0, false))
        )
        viewModel.fetchProfile("testuser")
        advanceUntilIdle()
        assertFalse(viewModel.hasLoadedOtherThan("testuser"))
        assertTrue(viewModel.hasLoadedOtherThan("name_c_now"))

        whenever(keychainHelper.load(any<Class<UserSession>>(), any(), any()))
            .thenReturn(mockUserSession.copy(username = "name_c_now"))
        viewModel.retarget("name_c_now")
        advanceUntilIdle()

        assertEquals("name_c_now", viewModel.profileDetails.value?.username)
        assertTrue(viewModel.isOwnProfile.value)
        assertFalse(viewModel.hasLoadedOtherThan("name_c_now"))
    }

    @Test
    fun `retargeting drops a refresh queued for the old name`() = runTest {
        // A load for the old name is in flight and a refresh for it is queued
        // behind that load when the tab retargets to the new name.
        val gate = kotlinx.coroutines.CompletableDeferred<Unit>()
        whenever(api.getPostsForUser(any(), any(), any())).thenReturn(Response.success(emptyList()))
        api.stub {
            onBlocking { getProfileDetails("token123", "testuser") } doSuspendableAnswer {
                gate.await()
                Response.success(ProfileDetailsResponse("testuser", 7, 0, 0, false))
            }
        }
        whenever(api.getProfileDetails("token123", "name_c_now")).thenReturn(
            Response.success(ProfileDetailsResponse("name_c_now", 1, 0, 0, false))
        )
        viewModel.fetchProfile("testuser")
        advanceUntilIdle()
        viewModel.refreshProfile("testuser")

        whenever(keychainHelper.load(any<Class<UserSession>>(), any(), any()))
            .thenReturn(mockUserSession.copy(username = "name_c_now"))
        viewModel.retarget("name_c_now")
        advanceUntilIdle()
        gate.complete(Unit)
        advanceUntilIdle()

        assertEquals("name_c_now", viewModel.profileDetails.value?.username)
        verify(api, times(1)).getProfileDetails("token123", "testuser")
    }

    @Test
    fun `a former name past its hold no longer counts as yours`() = runTest {
        whenever(api.getPostsForUser(any(), any(), any())).thenReturn(Response.success(emptyList()))
        whenever(api.getProfileDetails("token123", "testuser")).thenReturn(
            Response.success(ProfileDetailsResponse("testuser", 0, 0, 0, false))
        )
        viewModel.fetchProfile("testuser")
        advanceUntilIdle()
        // Renamed, but the server reports the old name's hold already over. The
        // stored session is rewritten before the event goes out, as in the app.
        whenever(keychainHelper.load(any<Class<UserSession>>(), any(), any()))
            .thenReturn(mockUserSession.copy(username = "renamed_user"))
        com.example.positiveonlysocial.util.SessionEvents.usernameChanged(
            "renamed_user", "testuser", System.currentTimeMillis() - 1_000L
        )
        advanceUntilIdle()

        // Someone else now holds "testuser"; their profile is not yours.
        whenever(api.getProfileDetails("token123", "testuser")).thenReturn(
            Response.success(ProfileDetailsResponse("testuser", 0, 0, 0, false))
        )
        viewModel.fetchProfile("testuser")
        advanceUntilIdle()

        assertFalse(viewModel.isOwnProfile.value)
    }

    @Test
    fun `a delete while viewing another user's profile leaves the post count unchanged`() = runTest {
        // The session user ("testuser") is viewing someone else's profile
        // ("user1"). A user can only delete their own posts, so a delete event
        // here is for a post not counted on this profile and must not move it.
        val mockProfile = ProfileDetailsResponse("user1", 2, 0, 0, false)
        val posts = listOf(
            Post("1", "url1", "cap1", "user1", 1),
            Post("2", "url2", "cap2", "user1", 1),
        )
        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(posts))

        viewModel.fetchProfile("user1")
        advanceUntilIdle()
        assertFalse(viewModel.isOwnProfile.value)

        PostEvents.postDeleted("some-own-post-deleted-elsewhere")
        advanceUntilIdle()

        assertEquals(2, viewModel.profileDetails.value?.postCount)
    }

    @Test
    fun `reachedEnd turns on once the grid's pages run out (issue 528)`() = runTest {
        val mockProfile = ProfileDetailsResponse("user1", 1, 1, 2, true)
        val page0 = listOf(Post("1", "url", "caption", "user1", 1))
        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(mockProfile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(page0))
        whenever(api.getPostsForUser("token123", "user1", 1)).thenReturn(Response.success(emptyList()))

        viewModel.fetchProfile("user1")
        assertFalse(viewModel.reachedEnd.value)

        viewModel.fetchUserPosts("user1")
        assertTrue(viewModel.reachedEnd.value)

        // Opening the profile again starts the grid over.
        viewModel.fetchProfile("user1")
        assertFalse(viewModel.reachedEnd.value)
    }

    // --- Reporting an account (issue #602) ---

    @Test
    fun `fetchProfile reads the viewer's own report of the account`() = runTest {
        val profile = ProfileDetailsResponse("user1", 1, 1, 2, false, isReported = true, reportReason = "Unkind bio")
        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(profile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))

        viewModel.fetchProfile("user1")

        assertTrue(viewModel.isAccountReported.value)
        assertEquals("Unkind bio", viewModel.accountReportReason.value)
    }

    @Test
    fun `reportAccount then retract updates state after the backend accepts`() = runTest {
        val profile = ProfileDetailsResponse("user1", 1, 1, 2, false)
        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(profile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))
        whenever(api.reportAccount(any(), any(), any())).thenReturn(Response.success(GenericResponse("Account reported", null)))
        whenever(api.retractReportAccount(any(), any())).thenReturn(Response.success(GenericResponse("Account report retracted", null)))
        viewModel.fetchProfile("user1")
        assertFalse(viewModel.isAccountReported.value)

        viewModel.reportAccount("user1", "  Unkind bio  ")
        advanceUntilIdle()

        verify(api).reportAccount(eq("token123"), eq("user1"), eq(ReportRequest("Unkind bio")))
        assertTrue(viewModel.isAccountReported.value)
        assertEquals("Unkind bio", viewModel.accountReportReason.value)

        viewModel.retractAccountReport("user1")
        advanceUntilIdle()

        verify(api).retractReportAccount(eq("token123"), eq("user1"))
        assertFalse(viewModel.isAccountReported.value)
        assertNull(viewModel.accountReportReason.value)
    }

    @Test
    fun `a refused account report surfaces an error and changes nothing`() = runTest {
        val profile = ProfileDetailsResponse("user1", 1, 1, 2, false)
        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(profile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))
        whenever(api.reportAccount(any(), any(), any())).thenReturn(
            Response.error(400, "{\"error\": \"Daily report limit reached\"}".toResponseBody(null)))
        viewModel.fetchProfile("user1")

        viewModel.reportAccount("user1", "Unkind bio")
        advanceUntilIdle()

        assertFalse(viewModel.isAccountReported.value)
        assertNotNull(viewModel.reportErrorMessage.value)
        viewModel.clearReportError()
        assertNull(viewModel.reportErrorMessage.value)
    }

    @Test
    fun `a blank reason is not sent`() = runTest {
        viewModel.reportAccount("user1", "   ")
        advanceUntilIdle()

        verify(api, never()).reportAccount(any(), any(), any())
    }

    @Test
    fun `a profile read started before a report cannot undo it`() = runTest {
        val profile = ProfileDetailsResponse("user1", 1, 1, 2, false, isReported = false)
        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(profile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))
        whenever(api.reportAccount(any(), any(), any())).thenReturn(Response.success(GenericResponse("Account reported", null)))
        viewModel.fetchProfile("user1")

        // A refresh whose profile read is still in flight when the report lands.
        val gate = CompletableDeferred<Unit>()
        api.stub {
            onBlocking { getProfileDetails("token123", "user1") } doSuspendableAnswer {
                gate.await()
                Response.success(profile)
            }
        }
        viewModel.refreshProfile("user1")
        viewModel.reportAccount("user1", "Unkind bio")
        advanceUntilIdle()
        assertTrue(viewModel.isAccountReported.value)

        gate.complete(Unit)
        advanceUntilIdle()

        assertTrue(viewModel.isAccountReported.value)
        assertEquals("Unkind bio", viewModel.accountReportReason.value)
    }

    @Test
    fun `a retraction cannot overlap a report whose response is still pending`() = runTest {
        val profile = ProfileDetailsResponse("user1", 1, 1, 2, false, isReported = false)
        whenever(api.getProfileDetails("token123", "user1")).thenReturn(Response.success(profile))
        whenever(api.getPostsForUser("token123", "user1", 0)).thenReturn(Response.success(emptyList()))
        whenever(api.retractReportAccount(any(), any())).thenReturn(Response.success(GenericResponse("Account report retracted", null)))
        viewModel.fetchProfile("user1")

        // The report has reached the backend but its response is delayed.
        val gate = CompletableDeferred<Unit>()
        api.stub {
            onBlocking { reportAccount(any(), any(), any()) } doSuspendableAnswer {
                gate.await()
                Response.success(GenericResponse("Account reported", null))
            }
        }
        viewModel.reportAccount("user1", "Unkind bio")
        advanceUntilIdle()
        assertTrue(viewModel.isAccountReportBusy.value)

        // Neither a second report nor a retraction is sent meanwhile, so the
        // slow report response cannot land after a retraction and undo it.
        viewModel.retractAccountReport("user1")
        viewModel.reportAccount("user1", "Unkind bio")
        advanceUntilIdle()
        verify(api, never()).retractReportAccount(any(), any())
        verify(api, times(1)).reportAccount(any(), any(), any())

        gate.complete(Unit)
        advanceUntilIdle()
        assertFalse(viewModel.isAccountReportBusy.value)
        assertTrue(viewModel.isAccountReported.value)

        // Once it settles, the retraction goes through and sticks.
        viewModel.retractAccountReport("user1")
        advanceUntilIdle()
        verify(api).retractReportAccount(eq("token123"), eq("user1"))
        assertFalse(viewModel.isAccountReported.value)
        assertFalse(viewModel.isAccountReportBusy.value)
    }
}
