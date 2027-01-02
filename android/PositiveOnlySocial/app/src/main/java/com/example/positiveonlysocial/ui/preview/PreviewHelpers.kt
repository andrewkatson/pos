package com.example.positiveonlysocial.ui.preview

import com.example.positiveonlysocial.api.PositiveOnlySocialAPI
import com.google.gson.JsonObject
import com.example.positiveonlysocial.data.auth.AuthenticationManager
import com.example.positiveonlysocial.data.constants.Constants
import com.example.positiveonlysocial.data.model.*
import com.example.positiveonlysocial.data.security.KeychainHelperProtocol
import retrofit2.Response

class MockKeychainHelper : KeychainHelperProtocol {
    private val storage = mutableMapOf<String, Any>()

    override fun <T> save(value: T, service: String, account: String) {
        storage["$service:$account"] = value as Any
    }

    override fun <T> load(type: Class<T>, service: String, account: String): T? {
        return storage["$service:$account"] as? T
    }

    override fun delete(service: String, account: String) {
        storage.remove("$service:$account")
    }
}

class MockPositiveOnlySocialAPI : PositiveOnlySocialAPI {
    override suspend fun loginUser(request: LoginRequest): Response<LoginResponse> {
        return Response.success(
            LoginResponse(
                sessionToken = "mock_session_token",
                username = request.usernameOrEmail,
                userId = "00000000-0000-0000-0000-000000000001",
                seriesIdentifier = "mock_series_id",
                loginCookieToken = "mock_login_cookie"
            )
        )
    }

    override suspend fun loginWithGoogle(request: GoogleLoginRequest): Response<LoginResponse> {
        return Response.success(
            LoginResponse(
                sessionToken = "mock_session_token",
                username = "mockgoogleuser",
                userId = "00000000-0000-0000-0000-000000000001",
                seriesIdentifier = "mock_series_id",
                loginCookieToken = "mock_login_cookie",
                createdAccount = true,
                membershipNumber = 1
            )
        )
    }

    // --- Two-Factor Authentication (issue #348) ---

    override suspend fun loginUser2FA(request: LoginTwoFactorRequest): Response<AuthResponse> {
        return Response.success(
            AuthResponse(
                sessionToken = "mock_session_token",
                username = "mock_user",
                userId = "00000000-0000-0000-0000-000000000001",
                seriesIdentifier = "mock_series_id",
                loginCookieToken = "mock_login_cookie"
            )
        )
    }

    override suspend fun getPasskeyLoginOptions(): Response<PasskeyOptionsResponse> =
        Response.success(PasskeyOptionsResponse(JsonObject()))

    override suspend fun loginWithPasskey(request: PasskeyLoginRequest): Response<AuthResponse> =
        Response.success(AuthResponse("mock_session_token", "preview_user", "1", null, null))

    override suspend fun getPasskeys(token: String): Response<PasskeysResponse> =
        Response.success(PasskeysResponse(listOf(previewPasskey), hasPassword = true, totpEnabled = false))

    override suspend fun getPasskeyGoogleNonce(token: String): Response<PasskeyGoogleNonceResponse> =
        Response.success(PasskeyGoogleNonceResponse("nonce"))

    override suspend fun startAddingPasskey(token: String, request: StartAddingPasskeyRequest): Response<PasskeyOptionsResponse> =
        Response.success(PasskeyOptionsResponse(JsonObject()))

    override suspend fun finishAddingPasskey(token: String, request: FinishAddingPasskeyRequest): Response<AddPasskeyResponse> =
        Response.success(AddPasskeyResponse(previewPasskey))

    override suspend fun deletePasskey(token: String, passkeyId: String): Response<GenericResponse> =
        Response.success(GenericResponse("ok", null))

    private val previewPasskey = Passkey("1", "My phone", "2027-01-02T12:00:00+00:00")

    override suspend fun setupTotp(token: String): Response<TotpSetupResponse> {
        return Response.success(
            TotpSetupResponse(
                totpSecret = "PREVIEWSECRETBASE32PREVIEWSECRET",
                otpauthUri = "otpauth://totp/Positive%20Only%20Social:preview@example.com?secret=PREVIEWSECRETBASE32PREVIEWSECRET&issuer=Positive%20Only%20Social"
            )
        )
    }

    override suspend fun confirmTotp(token: String, request: ConfirmTotpRequest): Response<ConfirmTotpResponse> {
        return Response.success(
            ConfirmTotpResponse(
                totpEnabled = true,
                recoveryCodes = (0 until 10).map { "recover${it}ab" }
            )
        )
    }

    override suspend fun disableTotp(token: String, request: DisableTotpRequest): Response<DisableTotpResponse> {
        return Response.success(DisableTotpResponse(totpEnabled = false))
    }

    override suspend fun loginUserWithRememberMe(request: TokenRefreshRequest): Response<TokenRefreshResponse> {
        return Response.success(
            TokenRefreshResponse(
                newLoginCookieToken = "new_mock_cookie",
                newSessionToken = "new_mock_session"
            )
        )
    }

    override suspend fun register(request: RegisterRequest): Response<AuthResponse> {
        return Response.success(
            AuthResponse(
                sessionToken = "mock_session_token",
                username = request.username,
                userId = "00000000-0000-0000-0000-000000000001",
                seriesIdentifier = "mock_series_id",
                loginCookieToken = "mock_login_cookie"
            )
        )
    }

    override suspend fun logout(token: String): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Logged out successfully",
                error = null
            )
        )
    }

    override suspend fun deleteUser(token: String): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "User deleted successfully",
                error = null
            )
        )
    }

    override suspend fun verifyIdentity(
        token: String,
        request: IdentityVerificationRequest
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Identity verified successfully",
                error = null
            )
        )
    }

    // --- Account / Contact (issue #197/#194) ---

    override suspend fun getSignedInDevices(token: String): Response<SignedInDevicesResponse> =
        Response.success(
            SignedInDevicesResponse(
                listOf(
                    SignedInDevice("1", "Vibes for Android", "203.0.113.7", "2026-03-03T12:00:00Z", "2026-03-20T12:00:00Z", true),
                    SignedInDevice("2", "Chrome on macOS", "198.51.100.1", "2026-03-10T12:00:00Z", "2026-03-19T12:00:00Z", false),
                    SignedInDevice("3", "Earlier sign-ins", null, null, null, false)
                )
            )
        )

    override suspend fun signOutDevice(token: String, deviceIdentifier: String): Response<GenericResponse> =
        Response.success(GenericResponse("Signed out", null))

    override suspend fun signOutOtherDevices(token: String): Response<GenericResponse> =
        Response.success(GenericResponse("Signed out", null))

    override suspend fun getCurrentUser(token: String): Response<CurrentUserResponse> {
        return Response.success(
            CurrentUserResponse(
                username = "mock_user",
                email = "mock_user@example.com",
                policiesAcceptedVersion = Constants.POLICY_VERSION
            )
        )
    }

    override suspend fun changeUsername(
        token: String,
        request: ChangeUsernameRequest
    ): Response<ChangeUsernameResponse> {
        return Response.success(ChangeUsernameResponse(username = request.username))
    }

    override suspend fun requestEmailChange(
        token: String,
        request: RequestEmailChangeRequest
    ): Response<RequestEmailChangeResponse> {
        return Response.success(RequestEmailChangeResponse(pendingEmail = request.email))
    }

    override suspend fun cancelEmailChange(token: String): Response<GenericResponse> {
        return Response.success(GenericResponse(message = "ok", error = null))
    }

    override suspend fun acceptPolicies(
        token: String,
        request: AcceptPoliciesRequest
    ): Response<AcceptPoliciesResponse> {
        return Response.success(AcceptPoliciesResponse(request.policyVersion))
    }

    override suspend fun changePassword(
        token: String,
        request: ChangePasswordRequest
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Password changed successfully",
                error = null
            )
        )
    }

    override suspend fun requestReset(request: ResetRequest): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Reset email sent",
                error = null
            )
        )
    }

    override suspend fun verifyReset(request: VerificationRequest): Response<VerifyResetResponse> {
        return Response.success(
            VerifyResetResponse(
                message = "Reset verified",
                error = null,
                resetToken = "preview_stub_token"
            )
        )
    }

    override suspend fun resetPassword(request: PasswordResetSubmitRequest): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Password reset successfully",
                error = null
            )
        )
    }

    override suspend fun verifyEmail(request: VerifyEmailRequest): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Email verified",
                error = null
            )
        )
    }

    override suspend fun resendVerificationEmail(request: ResendVerificationEmailRequest): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Verification email sent",
                error = null
            )
        )
    }

    override suspend fun getPostsInFeed(token: String, batch: Int): Response<List<Post>> {
        return Response.success(
            listOf(
                Post(
                    postIdentifier = "1",
                    imageUrl = "https://example.com/image1.jpg",
                    caption = "Beautiful sunset!",
                    authorUsername = "nature_lover",
                    likeCount = 120
                ),
                Post(
                    postIdentifier = "2",
                    imageUrl = "https://example.com/image2.jpg",
                    caption = "My new puppy",
                    authorUsername = "dog_fan",
                    likeCount = 350
                ),
                // A text-only post (#307) so previews exercise the caption tile.
                Post(
                    postIdentifier = "5",
                    imageUrl = null,
                    caption = "Words only today — feeling grateful!",
                    authorUsername = "text_poster",
                    likeCount = 12
                )
            )
        )
    }

    override suspend fun getFollowedPosts(token: String, batch: Int, category: String?): Response<List<Post>> {
        return Response.success(
            listOf(
                Post(
                    postIdentifier = "3",
                    imageUrl = "https://example.com/image3.jpg",
                    caption = "Coffee time",
                    authorUsername = "coffee_addict",
                    likeCount = 45
                )
            )
        )
    }

    override suspend fun getTopProfiles(token: String, batch: Int): Response<List<TopProfile>> {
        // One page only, for the same reason as getTopPosts below.
        if (batch > 0) return Response.success(emptyList())
        return Response.success(
            listOf(
                TopProfile("popular_pal", identityIsVerified = true, followerCount = 1200),
                TopProfile("coffee_addict", identityIsVerified = false, followerCount = 87)
            )
        )
    }

    override suspend fun getTopPosts(token: String, batch: Int, period: String): Response<List<Post>> {
        // One page only: TopPostsViewModel pages past repeat-only pages, so the
        // same rows on every batch would make a preview request forever.
        if (batch > 0) return Response.success(emptyList())
        return Response.success(
            listOf(
                Post(
                    postIdentifier = "7",
                    imageUrl = "https://example.com/image7.jpg",
                    caption = "Crowd favorite",
                    authorUsername = "popular_pal",
                    likeCount = 120
                )
            )
        )
    }

    override suspend fun getPostsForUser(
        token: String,
        username: String,
        batch: Int
    ): Response<List<Post>> {
        return Response.success(
            listOf(
                Post(
                    postIdentifier = "4",
                    imageUrl = "https://example.com/user_post.jpg",
                    caption = "Just me",
                    authorUsername = username,
                    likeCount = 10
                )
            )
        )
    }

    override suspend fun getPostsByTag(
        token: String,
        tag: String,
        batch: Int
    ): Response<List<Post>> {
        return Response.success(
            listOf(
                Post(
                    postIdentifier = "6",
                    imageUrl = "https://example.com/tagged.jpg",
                    caption = "Tagged #$tag",
                    authorUsername = "tag_fan",
                    likeCount = 7,
                    tags = listOf(tag)
                )
            )
        )
    }

    override suspend fun getPostDetails(token: String, postId: String): Response<Post> {
        return Response.success(
            Post(
                postIdentifier = postId,
                imageUrl = "https://example.com/detail.jpg",
                caption = "Detailed view of the post",
                authorUsername = "mock_author",
                likeCount = 100,
                isLiked = false
            )
        )
    }

    override suspend fun createUploadUrl(token: String): Response<CreateUploadUrlResponse> {
        return Response.success(
            CreateUploadUrlResponse(
                uploadUrl = "https://example-bucket.s3.us-east-2.amazonaws.com/mock-user/mock-image.jpeg?X-Amz-Signature=mock",
                imageUrl = "https://example-bucket.s3.us-east-2.amazonaws.com/mock-user/mock-image.jpeg"
            )
        )
    }

    override suspend fun getUncompressedQuota(token: String): Response<UncompressedQuota> {
        return Response.success(UncompressedQuota(used = 3, limit = 25, maxBytes = 25L * 1024 * 1024))
    }

    override suspend fun makePost(
        token: String,
        request: CreatePostRequest
    ): Response<CreatePostResponse> {
        return Response.success(
            CreatePostResponse(
                postIdentifier = "new_post_id_123"
            )
        )
    }

    override suspend fun getPostStatus(token: String, postId: String): Response<PostStatusResponse> {
        // Previews treat every post as already approved (issue #282).
        return Response.success(
            PostStatusResponse(
                postIdentifier = postId,
                status = "approved"
            )
        )
    }

    override suspend fun deletePost(token: String, postId: String): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Post deleted",
                error = null
            )
        )
    }

    override suspend fun editPost(token: String, postId: String, request: EditPostRequest): Response<EditPostResponse> {
        return Response.success(EditPostResponse(request.caption, null, emptyList()))
    }

    override suspend fun replacePostImage(token: String, postId: String, request: ReplacePostImageRequest): Response<ReplacePostImageResponse> {
        return Response.success(ReplacePostImageResponse(null))
    }

    override suspend fun setPostAudience(token: String, postId: String, request: SetAudienceRequest): Response<SetAudienceResponse> {
        return Response.success(SetAudienceResponse(request.audience))
    }

    override suspend fun setCommentAudience(
        token: String,
        postId: String,
        threadId: String,
        commentId: String,
        request: SetAudienceRequest
    ): Response<SetAudienceResponse> {
        return Response.success(SetAudienceResponse(request.audience))
    }

    override suspend fun lockComments(token: String, postId: String): Response<SetCommentsDisabledResponse> {
        return Response.success(SetCommentsDisabledResponse(commentsDisabled = true))
    }

    override suspend fun unlockComments(token: String, postId: String): Response<SetCommentsDisabledResponse> {
        return Response.success(SetCommentsDisabledResponse(commentsDisabled = false))
    }

    override suspend fun reportPost(
        token: String,
        postId: String,
        request: ReportRequest
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Post reported",
                error = null
            )
        )
    }

    override suspend fun retractReportPost(
        token: String,
        postId: String
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Post report retracted",
                error = null
            )
        )
    }

    override suspend fun getPostLikers(
        token: String,
        postId: String,
        batch: Int
    ): Response<List<User>> {
        // One batch only, so the preview shows the list without a Load more.
        if (batch > 0) return Response.success(emptyList())
        return Response.success(
            listOf(
                User(username = "liker_1", identityIsVerified = true),
                User(username = "liker_2", identityIsVerified = false)
            )
        )
    }

    override suspend fun getCommentLikers(
        token: String,
        postId: String,
        threadId: String,
        commentId: String,
        batch: Int
    ): Response<List<User>> {
        if (batch > 0) return Response.success(emptyList())
        return Response.success(listOf(User(username = "liker_1", identityIsVerified = false)))
    }

    override suspend fun likePost(token: String, postId: String): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Post liked",
                error = null
            )
        )
    }

    override suspend fun unlikePost(token: String, postId: String): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Post unliked",
                error = null
            )
        )
    }

    override suspend fun savePost(token: String, postId: String): Response<GenericResponse> {
        return Response.success(GenericResponse(message = "Post saved", error = null))
    }

    override suspend fun unsavePost(token: String, postId: String): Response<GenericResponse> {
        return Response.success(GenericResponse(message = "Post unsaved", error = null))
    }

    override suspend fun commentOnPost(
        token: String,
        postId: String,
        request: CommentRequest
    ): Response<CommentResponse> {
        return Response.success(
            CommentResponse(
                threadIdentifier = "thread_1",
                commentIdentifier = "comment_new"
            )
        )
    }

    override suspend fun replyToThread(
        token: String,
        postId: String,
        threadId: String,
        request: CommentRequest
    ): Response<CommentResponse> {
        return Response.success(
            CommentResponse(
                threadIdentifier = threadId,
                commentIdentifier = "reply_new"
            )
        )
    }

    override suspend fun likeComment(
        token: String,
        postId: String,
        threadId: String,
        commentId: String
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Comment liked",
                error = null
            )
        )
    }

    override suspend fun unlikeComment(
        token: String,
        postId: String,
        threadId: String,
        commentId: String
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Comment unliked",
                error = null
            )
        )
    }

    override suspend fun editComment(
        token: String,
        postId: String,
        threadId: String,
        commentId: String,
        request: EditCommentRequest
    ): Response<EditCommentResponse> {
        return Response.success(EditCommentResponse(request.commentText, request.bodyFormatting, null))
    }

    override suspend fun deleteComment(
        token: String,
        postId: String,
        threadId: String,
        commentId: String
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Comment deleted",
                error = null
            )
        )
    }

    override suspend fun reportComment(
        token: String,
        postId: String,
        threadId: String,
        commentId: String,
        request: ReportRequest
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Comment reported",
                error = null
            )
        )
    }

    override suspend fun retractReportComment(
        token: String,
        postId: String,
        threadId: String,
        commentId: String
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Comment report retracted",
                error = null
            )
        )
    }

    override suspend fun getCommentsForPost(
        token: String,
        postId: String,
        batch: Int,
        category: String?
    ): Response<List<CommentThreadDto>> {
        return Response.success(
            listOf(
                CommentThreadDto(threadIdentifier = "thread_1"),
                CommentThreadDto(threadIdentifier = "thread_2")
            )
        )
    }

    override suspend fun getCommentsForThread(
        token: String,
        threadId: String,
        batch: Int,
        category: String?
    ): Response<List<CommentDto>> {
        return Response.success(
            listOf(
                CommentDto(
                    commentIdentifier = "c1",
                    body = "Great post!",
                    authorUsername = "fan_1",
                    creationTime = "2023-01-01T12:00:00Z",
                    updatedTime = "2023-01-01T12:00:00Z",
                    likeCount = 5,
                    isLiked = false
                ),
                CommentDto(
                    commentIdentifier = "c2",
                    body = "I agree!",
                    authorUsername = "fan_2",
                    creationTime = "2023-01-01T12:05:00Z",
                    updatedTime = "2023-01-01T12:05:00Z",
                    likeCount = 2,
                    isLiked = true
                )
            )
        )
    }

    override suspend fun searchUsers(
        token: String,
        fragment: String,
        batch: Int
    ): Response<List<User>> {
        return Response.success(
            listOf(
                User(username = "search_result_1", identityIsVerified = true),
                User(username = "search_result_2", identityIsVerified = false)
            )
        )
    }

    override suspend fun followUser(
        token: String,
        username: String
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Followed user",
                error = null
            )
        )
    }

    override suspend fun setFollowCategory(
        token: String,
        username: String,
        request: SetCategoryRequest
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Category updated",
                error = null,
                followCategory = request.category
            )
        )
    }

    override suspend fun unfollowUser(
        token: String,
        username: String
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "Unfollowed user",
                error = null
            )
        )
    }

    override suspend fun reportAccount(
        token: String,
        username: String,
        request: ReportRequest
    ): Response<GenericResponse> {
        return Response.success(GenericResponse(message = "Account reported", error = null))
    }

    override suspend fun retractReportAccount(
        token: String,
        username: String
    ): Response<GenericResponse> {
        return Response.success(GenericResponse(message = "Account report retracted", error = null))
    }

    override suspend fun toggleBlock(
        token: String,
        username: String
    ): Response<GenericResponse> {
        return Response.success(
            GenericResponse(
                message = "User blocked/unblocked",
                error = null
            )
        )
    }

    override suspend fun getBlockedUsers(
        token: String
    ): Response<List<User>> {
        return Response.success(
            listOf(
                User(username = "blocked_user_1", identityIsVerified = true),
                User(username = "blocked_user_2", identityIsVerified = false)
            )
        )
    }

    override suspend fun getFollowers(
        token: String
    ): Response<List<User>> {
        return Response.success(
            listOf(
                User(username = "follower_1", identityIsVerified = true),
                User(username = "follower_2", identityIsVerified = false)
            )
        )
    }

    override suspend fun getFollowing(
        token: String
    ): Response<List<User>> {
        return Response.success(
            listOf(
                User(username = "following_1", identityIsVerified = true),
                User(username = "following_2", identityIsVerified = false)
            )
        )
    }

    override suspend fun getFollowRequests(token: String, after: Long?): Response<List<User>> {
        if (after != null) return Response.success(emptyList())
        // Newest first, with request ids so the view model gets a cursor and
        // "Load more" reaches the empty page above.
        return Response.success(
            listOf(
                User(username = "requester_1", identityIsVerified = true, requestId = 2),
                User(username = "requester_2", identityIsVerified = false, requestId = 1)
            )
        )
    }

    override suspend fun approveFollowRequest(token: String, username: String): Response<GenericResponse> {
        return Response.success(GenericResponse(message = "Follow request approved", error = null))
    }

    override suspend fun denyFollowRequest(token: String, username: String): Response<GenericResponse> {
        return Response.success(GenericResponse(message = "Follow request denied", error = null))
    }

    override suspend fun cancelFollowRequest(token: String, username: String): Response<GenericResponse> {
        return Response.success(GenericResponse(message = "Follow request cancelled", error = null))
    }

    override suspend fun setAccountPrivacy(
        token: String,
        request: SetAccountPrivacyRequest
    ): Response<SetAccountPrivacyResponse> {
        return Response.success(SetAccountPrivacyResponse(isPrivate = request.isPrivate))
    }

    override suspend fun getProfileDetails(
        token: String,
        username: String
    ): Response<ProfileDetailsResponse> {
        return Response.success(
            ProfileDetailsResponse(
                username = username,
                postCount = 10,
                followerCount = 100,
                followingCount = 50,
                isFollowing = false
            )
        )
    }

    override suspend fun setProfilePhoto(
        token: String,
        request: SetProfilePhotoRequest
    ): Response<SetProfilePhotoResponse> {
        return Response.success(
            SetProfilePhotoResponse(
                profileImageStatus = "pending",
                message = "Your photo is being reviewed and will be shown once it is approved."
            )
        )
    }

    override suspend fun removeProfilePhoto(token: String): Response<RemoveProfilePhotoResponse> {
        return Response.success(
            RemoveProfilePhotoResponse(
                profileImageStatus = "none",
                message = "Your profile photo has been removed."
            )
        )
    }

    override suspend fun setBio(token: String, request: SetBioRequest): Response<SetBioResponse> {
        return Response.success(SetBioResponse(bio = request.bio, message = "Your bio has been updated."))
    }

    override suspend fun setMood(token: String, request: SetMoodRequest): Response<SetMoodResponse> {
        return Response.success(SetMoodResponse(mood = request.mood.trim(), message = "Your mood has been updated."))
    }

    override suspend fun getInterestOptions(): Response<InterestOptionsResponse> =
        Response.success(InterestOptionsResponse(options = InterestVocabulary.options))

    override suspend fun getInterests(token: String): Response<InterestsResponse> =
        Response.success(InterestsResponse(categories = emptyList(), freeform = emptyList()))

    override suspend fun setInterests(
        token: String,
        request: SetInterestsRequest
    ): Response<SetInterestsResponse> = Response.success(
        SetInterestsResponse(
            categories = request.categories,
            freeform = InterestFreeformResult(accepted = request.freeform, rejected = emptyList()),
            message = "Your interests have been updated."
        )
    )
    override suspend fun registerDevice(
        token: String,
        request: RegisterDeviceRequest
    ): Response<GenericResponse> {
        return Response.success(GenericResponse(message = "Device registered.", error = null))
    }

    override suspend fun getNotificationPreferences(
        token: String
    ): Response<NotificationPreferencesResponse> {
        return Response.success(
            NotificationPreferencesResponse(
                preferences = listOf(
                    NotificationPreference(type = "all", label = "Push notifications", enabled = true),
                    NotificationPreference(type = "post_rejected", label = "Post moderation", enabled = true, parent = "all"),
                    NotificationPreference(type = "new_like", label = "Likes", enabled = true, parent = "all"),
                    NotificationPreference(type = "new_like_friend", label = "From friends", enabled = true, parent = "new_like")
                )
            )
        )
    }

    override suspend fun setNotificationPreference(
        token: String,
        request: SetNotificationPreferenceRequest
    ): Response<GenericResponse> {
        return Response.success(GenericResponse(message = "Preference saved.", error = null))
    }

    override suspend fun getHiddenPosts(token: String, batch: Int): Response<List<HiddenPost>> =
        Response.success(emptyList())

    override suspend fun getHiddenComments(token: String, batch: Int): Response<List<HiddenComment>> =
        Response.success(emptyList())

    override suspend fun getMyAppeals(token: String, batch: Int): Response<List<MyAppeal>> =
        Response.success(emptyList())

    override suspend fun submitAppeal(token: String, request: SubmitAppealRequest): Response<SubmitAppealResponse> =
        Response.success(SubmitAppealResponse("preview-appeal"))
}

object PreviewHelpers {
    val mockKeychainHelper = MockKeychainHelper()
    val mockApi = MockPositiveOnlySocialAPI()
    val mockAuthManager = AuthenticationManager(mockKeychainHelper)
}
