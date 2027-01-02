package com.example.positiveonlysocial.api

import com.example.positiveonlysocial.data.model.*
import retrofit2.Response
import retrofit2.http.*

interface PositiveOnlySocialAPI {

    // =============================================================================
    // AUTHENTICATION
    // =============================================================================

    @POST("login/")
    suspend fun loginUser(@Body request: LoginRequest): Response<LoginResponse>

    /**
     * Exchange a Google ID token for a session, creating the account on the
     * first sign-in (issue #10). Answers with a two-factor challenge for an
     * enrolled account, exactly like [loginUser].
     */
    @POST("login/google/")
    suspend fun loginWithGoogle(@Body request: GoogleLoginRequest): Response<LoginResponse>

    @POST("login/remember/")
    suspend fun loginUserWithRememberMe(@Body request: TokenRefreshRequest): Response<TokenRefreshResponse>

    // =============================================================================
    // TWO-FACTOR AUTHENTICATION (issue #348)
    // =============================================================================

    @POST("login/2fa/")
    suspend fun loginUser2FA(@Body request: LoginTwoFactorRequest): Response<AuthResponse>

    @POST("2fa/totp/setup/")
    suspend fun setupTotp(@Header("Authorization") token: String): Response<TotpSetupResponse>

    @POST("2fa/totp/confirm/")
    suspend fun confirmTotp(
        @Header("Authorization") token: String,
        @Body request: ConfirmTotpRequest
    ): Response<ConfirmTotpResponse>

    @POST("2fa/disable/")
    suspend fun disableTotp(
        @Header("Authorization") token: String,
        @Body request: DisableTotpRequest
    ): Response<DisableTotpResponse>

    // =============================================================================
    // PASSKEYS (issue #694)
    // =============================================================================

    @POST("login/passkey/options/")
    suspend fun getPasskeyLoginOptions(): Response<PasskeyOptionsResponse>

    /** Never answers with a two-factor challenge: a passkey counts as both factors. */
    @POST("login/passkey/")
    suspend fun loginWithPasskey(@Body request: PasskeyLoginRequest): Response<AuthResponse>

    @GET("passkeys/")
    suspend fun getPasskeys(@Header("Authorization") token: String): Response<PasskeysResponse>

    /** What an account with no password has Google sign before [startAddingPasskey]. Works once. */
    @POST("passkeys/google-nonce/")
    suspend fun getPasskeyGoogleNonce(@Header("Authorization") token: String): Response<PasskeyGoogleNonceResponse>

    @POST("passkeys/register/options/")
    suspend fun startAddingPasskey(
        @Header("Authorization") token: String,
        @Body request: StartAddingPasskeyRequest
    ): Response<PasskeyOptionsResponse>

    @POST("passkeys/register/")
    suspend fun finishAddingPasskey(
        @Header("Authorization") token: String,
        @Body request: FinishAddingPasskeyRequest
    ): Response<AddPasskeyResponse>

    @POST("passkeys/{passkey_id}/delete/")
    suspend fun deletePasskey(
        @Header("Authorization") token: String,
        @Path("passkey_id") passkeyId: String
    ): Response<GenericResponse>

    @POST("register/")
    suspend fun register(@Body request: RegisterRequest): Response<AuthResponse>

    @POST("logout/")
    suspend fun logout(@Header("Authorization") token: String): Response<GenericResponse>

    @POST("user/delete/")
    suspend fun deleteUser(@Header("Authorization") token: String): Response<GenericResponse>

    @POST("verify-identity/")
    suspend fun verifyIdentity(
        @Header("Authorization") token: String,
        @Body request: IdentityVerificationRequest
    ): Response<GenericResponse>

    // =============================================================================
    // ACCOUNT / CONTACT (issue #197/#194)
    // =============================================================================

    // The signed-in account's own username + email, for the Settings "Contact
    // Information" section.
    @GET("me/")
    suspend fun getCurrentUser(@Header("Authorization") token: String): Response<CurrentUserResponse>

    // Where the account is signed in, this device first (issue #699).
    @GET("me/devices/")
    suspend fun getSignedInDevices(@Header("Authorization") token: String): Response<SignedInDevicesResponse>

    // Sign one other device out. The current one is refused: use logout.
    @POST("me/devices/{device_identifier}/sign-out/")
    suspend fun signOutDevice(
        @Header("Authorization") token: String,
        @Path("device_identifier") deviceIdentifier: String
    ): Response<GenericResponse>

    @POST("me/devices/sign-out-others/")
    suspend fun signOutOtherDevices(@Header("Authorization") token: String): Response<GenericResponse>

    // Record that the signed-in user accepted the privacy policy re-accept
    // prompt (issue #620), and which version: the one this build bundles
    // (Constants.POLICY_VERSION). getCurrentUser reads it back.
    @POST("policies/accept/")
    suspend fun acceptPolicies(
        @Header("Authorization") token: String,
        @Body request: AcceptPoliciesRequest
    ): Response<AcceptPoliciesResponse>

    // Change the account password. Requires the current password as well as the
    // session, so a stolen session alone can't change it; the backend evicts the
    // account's other sessions on success.
    @POST("password/change/")
    suspend fun changePassword(
        @Header("Authorization") token: String,
        @Body request: ChangePasswordRequest
    ): Response<GenericResponse>

    // Rename the account (issue #594). Checked like a registration name, once
    // per cooldown; the old name stays reserved for this account for a while
    // and still resolves to it.
    @POST("me/username/")
    suspend fun changeUsername(
        @Header("Authorization") token: String,
        @Body request: ChangeUsernameRequest
    ): Response<ChangeUsernameResponse>

    // Ask to move to a new email (issue #594); it applies once the link sent to
    // the new address is followed (on the website).
    @POST("me/email/")
    suspend fun requestEmailChange(
        @Header("Authorization") token: String,
        @Body request: RequestEmailChangeRequest
    ): Response<RequestEmailChangeResponse>

    // Withdraw a pending email change; its link stops working.
    @POST("me/email/cancel/")
    suspend fun cancelEmailChange(@Header("Authorization") token: String): Response<GenericResponse>

    // ============================================================================================
    // EMAIL VERIFICATION
    // ============================================================================================

    @POST("verify-email/")
    suspend fun verifyEmail(@Body request: VerifyEmailRequest): Response<GenericResponse>

    @POST("resend-verification-email/")
    suspend fun resendVerificationEmail(@Body request: ResendVerificationEmailRequest): Response<GenericResponse>

    // ============================================================================================
    // PASSWORD RESET
    // ============================================================================================

    @POST("password/request-reset/")
    suspend fun requestReset(@Body request: ResetRequest): Response<GenericResponse>

    @POST("password/verify-reset/")
    suspend fun verifyReset(@Body request: VerificationRequest): Response<VerifyResetResponse>

    @POST("password/reset/")
    suspend fun resetPassword(@Body request: PasswordResetSubmitRequest): Response<GenericResponse>

    // ============================================================================================
    // FEED / RETRIEVAL
    // ============================================================================================

    @GET("feed/{batch}/")
    suspend fun getPostsInFeed(
        @Header("Authorization") token: String,
        @Path("batch") batch: Int
    ): Response<List<Post>>

    @GET("feed/followed/{batch}/")
    suspend fun getFollowedPosts(
        @Header("Authorization") token: String,
        @Path("batch") batch: Int,
        // Optional group filter (issue #392). Retrofit omits the query when null,
        // so the whole following feed is returned by default.
        @Query("category") category: String? = null
    ): Response<List<Post>>

    /** The Top posts scoreboard (issue #558): the most-liked public posts across
     * the app created within [period] (a [TopPostPeriod] value), capped at the top 100. */
    @GET("feed/top/{batch}/")
    suspend fun getTopPosts(
        @Header("Authorization") token: String,
        @Path("batch") batch: Int,
        @Query("period") period: String
    ): Response<List<Post>>

    /** The Top profiles scoreboard (issue #588): public accounts with the most
     * followers, all-time, capped at the top 100. */
    @GET("feed/top/profiles/{batch}/")
    suspend fun getTopProfiles(
        @Header("Authorization") token: String,
        @Path("batch") batch: Int
    ): Response<List<TopProfile>>

    @GET("users/{username}/posts/{batch}/")
    suspend fun getPostsForUser(
        @Header("Authorization") token: String,
        @Path("username") username: String,
        @Path("batch") batch: Int
    ): Response<List<Post>>

    // Posts carrying a given #hashtag, newest first, batched (issue #379).
    @GET("tags/{tag}/posts/{batch}/")
    suspend fun getPostsByTag(
        @Header("Authorization") token: String,
        @Path("tag") tag: String,
        @Path("batch") batch: Int
    ): Response<List<Post>>

    @GET("posts/{post_id}/details/")
    suspend fun getPostDetails(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String
    ): Response<Post>

    // Classification status of one of the signed-in user's own posts (issue
    // #282): pending, approved, rejected, or rejected_final.
    @GET("posts/{post_id}/status/")
    suspend fun getPostStatus(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String
    ): Response<PostStatusResponse>

    // ============================================================================================
    // POSTS
    // ============================================================================================

    @POST("posts/upload-url/")
    suspend fun createUploadUrl(
        @Header("Authorization") token: String
    ): Response<CreateUploadUrlResponse>

    @GET("posts/uncompressed-quota/")
    suspend fun getUncompressedQuota(
        @Header("Authorization") token: String
    ): Response<UncompressedQuota>

    @POST("posts/create/")
    suspend fun makePost(
        @Header("Authorization") token: String,
        @Body request: CreatePostRequest
    ): Response<CreatePostResponse>

    @POST("posts/{post_id}/delete/")
    suspend fun deletePost(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String
    ): Response<GenericResponse>

    // Owner-only: replaces a live post's caption (issue #462). The backend
    // classifies the new caption first; a rejection is an error response and
    // leaves the original in place.
    @POST("posts/{post_id}/edit/")
    suspend fun editPost(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Body request: EditPostRequest
    ): Response<EditPostResponse>

    // Owner-only: swaps the post's photo for an uploaded uncompressed original
    // once the backend has checked it (issue #651).
    @POST("posts/{post_id}/replace-image/")
    suspend fun replacePostImage(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Body request: ReplacePostImageRequest
    ): Response<ReplacePostImageResponse>

    // Owner-only: changes who may see an existing post (issue #650).
    @POST("posts/{post_id}/audience/")
    suspend fun setPostAudience(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Body request: SetAudienceRequest
    ): Response<SetAudienceResponse>

    // Owner-only: stops new comments/replies on a post (issue #492). Existing
    // comments stay visible.
    @POST("posts/{post_id}/comments/lock/")
    suspend fun lockComments(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String
    ): Response<SetCommentsDisabledResponse>

    // Owner-only: re-allows new comments on a post previously locked (issue #492).
    @POST("posts/{post_id}/comments/unlock/")
    suspend fun unlockComments(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String
    ): Response<SetCommentsDisabledResponse>

    @POST("posts/{post_id}/report/")
    suspend fun reportPost(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Body request: ReportRequest
    ): Response<GenericResponse>

    @POST("posts/{post_id}/report/retract/")
    suspend fun retractReportPost(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String
    ): Response<GenericResponse>

    @POST("posts/{post_id}/like/")
    suspend fun likePost(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String
    ): Response<GenericResponse>

    @POST("posts/{post_id}/unlike/")
    suspend fun unlikePost(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String
    ): Response<GenericResponse>

    // Who liked one of the signed-in user's own posts, newest like first,
    // batched (issue #478). Owner-only: asking about somebody else's post is
    // answered exactly like asking about one that does not exist, so who liked
    // a post is never revealed to a third party.
    @GET("posts/{post_id}/likes/{batch}/")
    suspend fun getPostLikers(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("batch") batch: Int
    ): Response<List<User>>

    // Save / unsave a post to the viewer's saved collection (issue #193/#412).
    @POST("posts/{post_id}/save/")
    suspend fun savePost(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String
    ): Response<GenericResponse>

    @POST("posts/{post_id}/unsave/")
    suspend fun unsavePost(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String
    ): Response<GenericResponse>

    // ============================================================================================
    // COMMENTS
    // ============================================================================================

    @POST("posts/{post_id}/comment/")
    suspend fun commentOnPost(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Body request: CommentRequest
    ): Response<CommentResponse>

    @POST("posts/{post_id}/threads/{thread_id}/reply/")
    suspend fun replyToThread(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("thread_id") threadId: String,
        @Body request: CommentRequest
    ): Response<CommentResponse>

    @POST("posts/{post_id}/threads/{thread_id}/comments/{comment_id}/like/")
    suspend fun likeComment(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("thread_id") threadId: String,
        @Path("comment_id") commentId: String
    ): Response<GenericResponse>

    @POST("posts/{post_id}/threads/{thread_id}/comments/{comment_id}/unlike/")
    suspend fun unlikeComment(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("thread_id") threadId: String,
        @Path("comment_id") commentId: String
    ): Response<GenericResponse>

    // Who liked one of the signed-in user's own comments (issue #478).
    // Owner-only, like getPostLikers — owning the post is not owning the comment.
    @GET("posts/{post_id}/threads/{thread_id}/comments/{comment_id}/likes/{batch}/")
    suspend fun getCommentLikers(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("thread_id") threadId: String,
        @Path("comment_id") commentId: String,
        @Path("batch") batch: Int
    ): Response<List<User>>

    @POST("posts/{post_id}/threads/{thread_id}/comments/{comment_id}/delete/")
    suspend fun deleteComment(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("thread_id") threadId: String,
        @Path("comment_id") commentId: String
    ): Response<GenericResponse>

    // Author-only: replaces a comment's text and formatting (issue #462). Like
    // editPost, a rejected edit leaves the original in place.
    @POST("posts/{post_id}/threads/{thread_id}/comments/{comment_id}/edit/")
    suspend fun editComment(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("thread_id") threadId: String,
        @Path("comment_id") commentId: String,
        @Body request: EditCommentRequest
    ): Response<EditCommentResponse>

    // Author-only: changes who may see an existing comment (issue #650).
    @POST("posts/{post_id}/threads/{thread_id}/comments/{comment_id}/audience/")
    suspend fun setCommentAudience(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("thread_id") threadId: String,
        @Path("comment_id") commentId: String,
        @Body request: SetAudienceRequest
    ): Response<SetAudienceResponse>

    @POST("posts/{post_id}/threads/{thread_id}/comments/{comment_id}/report/")
    suspend fun reportComment(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("thread_id") threadId: String,
        @Path("comment_id") commentId: String,
        @Body request: ReportRequest
    ): Response<GenericResponse>

    @POST("posts/{post_id}/threads/{thread_id}/comments/{comment_id}/report/retract/")
    suspend fun retractReportComment(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("thread_id") threadId: String,
        @Path("comment_id") commentId: String
    ): Response<GenericResponse>

    @GET("posts/{post_id}/comments/{batch}/")
    suspend fun getCommentsForPost(
        @Header("Authorization") token: String,
        @Path("post_id") postId: String,
        @Path("batch") batch: Int,
        // Optional group filter (issue #445), mirroring the followed feed.
        // Retrofit omits the query when null, returning all visible threads.
        @Query("category") category: String? = null
    ): Response<List<CommentThreadDto>>

    @GET("threads/{thread_id}/comments/{batch}/")
    suspend fun getCommentsForThread(
        @Header("Authorization") token: String,
        @Path("thread_id") threadId: String,
        @Path("batch") batch: Int,
        // Optional group filter (issue #445); null returns all visible comments.
        @Query("category") category: String? = null
    ): Response<List<CommentDto>>

    // ============================================================================================
    // USER / PROFILE
    // ============================================================================================

    @GET("users/search/{fragment}/")
    suspend fun searchUsers(
        @Header("Authorization") token: String,
        @Path("fragment") fragment: String,
        @Query("batch") batch: Int = 0
    ): Response<List<User>>

    @POST("users/{username}/follow/")
    suspend fun followUser(
        @Header("Authorization") token: String,
        @Path("username") username: String
    ): Response<GenericResponse>

    @POST("users/{username}/unfollow/")
    suspend fun unfollowUser(
        @Header("Authorization") token: String,
        @Path("username") username: String
    ): Response<GenericResponse>

    // Re-categorize an existing follow relationship (issue #392).
    @POST("users/{username}/category/")
    suspend fun setFollowCategory(
        @Header("Authorization") token: String,
        @Path("username") username: String,
        @Body request: SetCategoryRequest
    ): Response<GenericResponse>

    @POST("users/{username}/block/")
    suspend fun toggleBlock(
        @Header("Authorization") token: String,
        @Path("username") username: String
    ): Response<GenericResponse>

    // Report an account — its username, bio or profile photo (issue #602). Like
    // a post report, it opens a moderation review and hides nothing by itself.
    @POST("users/{username}/report/")
    suspend fun reportAccount(
        @Header("Authorization") token: String,
        @Path("username") username: String,
        @Body request: ReportRequest
    ): Response<GenericResponse>

    @POST("users/{username}/report/retract/")
    suspend fun retractReportAccount(
        @Header("Authorization") token: String,
        @Path("username") username: String
    ): Response<GenericResponse>

    @GET("users/blocked/")
    suspend fun getBlockedUsers(
        @Header("Authorization") token: String
    ): Response<List<User>>

    // Own lists only — the endpoints take no username, so another user's
    // followers/following can't be requested (issue #8).
    @GET("users/followers/")
    suspend fun getFollowers(
        @Header("Authorization") token: String
    ): Response<List<User>>

    @GET("users/following/")
    suspend fun getFollowing(
        @Header("Authorization") token: String
    ): Response<List<User>>

    // Private accounts & follow requests (issue #96). Following a private account
    // files a request (followUser's followRequestPending); its owner lists,
    // approves and denies them, and the requester can cancel.
    // One page of incoming requests, newest first (a popular account's backlog
    // is unbounded, so the list is paginated). Pass the last row's requestId as
    // `after` for the next, older page; null is the first page, an empty page
    // the end. Retrofit omits the query when null.
    @GET("users/follow-requests/")
    suspend fun getFollowRequests(
        @Header("Authorization") token: String,
        @Query("after") after: Long? = null
    ): Response<List<User>>

    @POST("users/{username}/follow-request/approve/")
    suspend fun approveFollowRequest(
        @Header("Authorization") token: String,
        @Path("username") username: String
    ): Response<GenericResponse>

    @POST("users/{username}/follow-request/deny/")
    suspend fun denyFollowRequest(
        @Header("Authorization") token: String,
        @Path("username") username: String
    ): Response<GenericResponse>

    @POST("users/{username}/follow-request/cancel/")
    suspend fun cancelFollowRequest(
        @Header("Authorization") token: String,
        @Path("username") username: String
    ): Response<GenericResponse>

    // Turns the signed-in user's private account setting on or off. Going
    // public approves every pending request.
    @POST("profile/private/")
    suspend fun setAccountPrivacy(
        @Header("Authorization") token: String,
        @Body request: SetAccountPrivacyRequest
    ): Response<SetAccountPrivacyResponse>

    @GET("users/{username}/profile/")
    suspend fun getProfileDetails(
        @Header("Authorization") token: String,
        @Path("username") username: String
    ): Response<ProfileDetailsResponse>

    // Sets the signed-in user's profile photo (issue #7). The JPEG bytes are
    // uploaded via the presigned post-image pipeline first; this hands over the
    // canonical object URL. Returns HTTP 202 with a "pending" status — the photo
    // is classified asynchronously.
    @POST("profile/photo/")
    suspend fun setProfilePhoto(
        @Header("Authorization") token: String,
        @Body request: SetProfilePhotoRequest
    ): Response<SetProfilePhotoResponse>

    @POST("profile/photo/remove/")
    suspend fun removeProfilePhoto(
        @Header("Authorization") token: String
    ): Response<RemoveProfilePhotoResponse>

    // Sets (or clears, with an empty string) the signed-in user's bio (issue
    // #380). Unlike a photo, a bio is plain text moderated synchronously, so a
    // non-positive bio comes back as a 4xx and is never stored.
    @POST("profile/bio/")
    suspend fun setBio(
        @Header("Authorization") token: String,
        @Body request: SetBioRequest
    ): Response<SetBioResponse>

    // Sets (or clears, with an empty string) the signed-in user's mood (issue
    // #628): one of Constants.MOOD_PRESETS, or free text moderated like a bio.
    @POST("profile/mood/")
    suspend fun setMood(
        @Header("Authorization") token: String,
        @Body request: SetMoodRequest
    ): Response<SetMoodResponse>

    // =============================================================================
    // PUSH NOTIFICATIONS (issues #342/#343)
    // =============================================================================

    // Registers (or refreshes) this device's FCM token so the backend can send
    // best-effort push notifications (e.g. a post rejected off the request path).
    // Upserts on (platform, token) server-side; platform is "android".
    @POST("devices/register/")
    suspend fun registerDevice(
        @Header("Authorization") token: String,
        @Body request: RegisterDeviceRequest
    ): Response<GenericResponse>

    // The per-type push toggles shown in Settings → Notifications.
    @GET("notifications/preferences/")
    suspend fun getNotificationPreferences(
        @Header("Authorization") token: String
    ): Response<NotificationPreferencesResponse>

    // Turns one push type on or off. The {type, enabled} body is echoed back;
    // the caller only needs success/failure, so GenericResponse suffices.
    @POST("notifications/preferences/")
    suspend fun setNotificationPreference(
        @Header("Authorization") token: String,
        @Body request: SetNotificationPreferenceRequest
    ): Response<GenericResponse>

    // ============================================================================================
    // POSITIVE INTEREST TAGS (issues #446/#35)
    // ============================================================================================

    // Public (no auth): the curated preset bucket vocabulary the picker renders.
    @GET("interests/options/")
    suspend fun getInterestOptions(): Response<InterestOptionsResponse>

    // The signed-in user's current interest selection, to prefill the picker.
    @GET("interests/")
    suspend fun getInterests(@Header("Authorization") token: String): Response<InterestsResponse>

    // Replace the signed-in user's interest selection (full-replace/set
    // semantics — anything omitted is removed). Freeform terms are
    // positivity-checked and mapped to buckets server-side.
    @POST("interests/set/")
    suspend fun setInterests(
        @Header("Authorization") token: String,
        @Body request: SetInterestsRequest
    ): Response<SetInterestsResponse>

    // ============================================================================================
    // APPEALS
    // ============================================================================================

    @GET("appeals/hidden/posts/{batch}/")
    suspend fun getHiddenPosts(
        @Header("Authorization") token: String,
        @Path("batch") batch: Int
    ): Response<List<HiddenPost>>

    @GET("appeals/hidden/comments/{batch}/")
    suspend fun getHiddenComments(
        @Header("Authorization") token: String,
        @Path("batch") batch: Int
    ): Response<List<HiddenComment>>

    @GET("appeals/mine/{batch}/")
    suspend fun getMyAppeals(
        @Header("Authorization") token: String,
        @Path("batch") batch: Int
    ): Response<List<MyAppeal>>

    @POST("appeals/submit/")
    suspend fun submitAppeal(
        @Header("Authorization") token: String,
        @Body request: SubmitAppealRequest
    ): Response<SubmitAppealResponse>
}