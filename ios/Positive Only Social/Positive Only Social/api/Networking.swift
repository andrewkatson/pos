//
//  Networking.swift
//  Vibes
//
//  Created by Andrew Katson on 10/5/25.
//

import Foundation

/// A protocol defining the network service layer for the API.
///
/// Each method corresponds to a specific endpoint and is designed to be asynchronous,
/// throwing an error if the network request fails.
protocol Networking {

    // MARK: - User & Session Management

    /// Creates a user if they do not exist. `interestCategories` and
    /// `interestFreeform` (issues #446/#35) are optional positive-interest
    /// picks that ride along in the register payload, since the account has no
    /// usable session until email verification.
    func register(username: String, email: String, password: String, rememberMe: String, ip: String, dateOfBirth: String, interestCategories: [String], interestFreeform: [String]) async throws -> Data

    /// Logs the user in if they exist.
    func loginUser(usernameOrEmail: String, password: String, rememberMe: String, ip: String) async throws -> Data

    /// Exchanges a Google ID token for a session, creating the account on the
    /// first sign-in (issue #10). Answers with a two-factor challenge for an
    /// enrolled account, exactly like `loginUser`.
    ///
    /// `acceptedPolicies` says the user has agreed to the privacy policy and
    /// terms of service. The backend refuses to create an account without it,
    /// answering `policy_acceptance_required` instead, so the caller can ask
    /// and retry with the same token.
    func loginWithGoogle(idToken: String, rememberMe: String, acceptedPolicies: Bool, ip: String) async throws -> Data

    /// Logs the user in using a "remember me" token.
    /// This is used if the user's series identifier and login cookie token exist and match what is on record.
    func loginUserWithRememberMe(sessionManagementToken: String, seriesIdentifier: String, loginCookieToken: String, ip: String) async throws -> Data

    // MARK: - Two-Factor Authentication (issue #348)

    /// Second step of a two-factor login: exchanges the challenge token from
    /// loginUser plus exactly one of `totpCode` / `recoveryCode` for a session.
    func loginUser2FA(challengeToken: String, totpCode: String?, recoveryCode: String?, ip: String) async throws -> Data

    // MARK: - Passkeys (issue #694)

    /// Options for a passkey sign-in, which needs no username.
    func getPasskeyLoginOptions() async throws -> Data

    /// Exchanges a used passkey for a session. Never answers with a two-factor
    /// challenge: a passkey counts as both factors.
    func loginWithPasskey(credential: PasskeyCredential, rememberMe: String) async throws -> Data

    /// The account's passkeys, and what adding one will ask for.
    func getPasskeys(sessionManagementToken: String) async throws -> Data

    /// What an account with no password has Google sign before
    /// `startAddingPasskey`. Works once.
    func getPasskeyGoogleNonce(sessionManagementToken: String) async throws -> Data

    /// Proves it's the owner asking and returns the options for creating a
    /// passkey: the password, or for an account without one a Google ID token
    /// carrying that nonce, plus exactly one of the codes when two-factor is on.
    func startAddingPasskey(sessionManagementToken: String, password: String?, idToken: String?, totpCode: String?, recoveryCode: String?) async throws -> Data

    /// Saves the passkey the device made.
    func finishAddingPasskey(sessionManagementToken: String, credential: PasskeyCredential, name: String) async throws -> Data

    func deletePasskey(sessionManagementToken: String, passkeyId: String) async throws -> Data

    /// Starts TOTP enrollment: generates a secret and returns it with the
    /// otpauth:// provisioning URI. Nothing is enforced until confirmTotp.
    func setupTotp(sessionManagementToken: String) async throws -> Data

    /// Finishes TOTP enrollment by proving the account password and one code
    /// from the authenticator. Returns the single batch of recovery codes. The
    /// password is required so a stolen session cannot bind an attacker's
    /// authenticator and lock the real owner out.
    func confirmTotp(sessionManagementToken: String, password: String, totpCode: String) async throws -> Data

    /// Turns two-factor authentication off. Requires the account password plus
    /// exactly one of `totpCode` / `recoveryCode`.
    func disableTotp(sessionManagementToken: String, password: String, totpCode: String?, recoveryCode: String?) async throws -> Data

    // MARK: - Account (issues #194 / #197)

    /// Fetches the signed-in account's own username and email for the Settings
    /// "Contact Information" section. Scoped to the caller on the backend, so it
    /// can only ever reveal the requester's own address.
    func getCurrentUser(sessionManagementToken: String) async throws -> Data

    /// Where the account is signed in, this device first (issue #699).
    func getSignedInDevices(sessionManagementToken: String) async throws -> Data

    /// Signs one other device out. The current one is refused: use `logoutUser`.
    func signOutDevice(sessionManagementToken: String, deviceIdentifier: String) async throws -> Data

    /// Signs out every device except this one.
    func signOutOtherDevices(sessionManagementToken: String) async throws -> Data

    /// Records that the signed-in user accepted the privacy policy re-accept
    /// prompt (issue #620), and which version: the one this build bundles
    /// (`GVOAppConstants.policyVersion`). `getCurrentUser` reads it back.
    func acceptPolicies(sessionManagementToken: String, policyVersion: String) async throws -> Data

    /// Changes the signed-in account's password. Requires the current password
    /// as well as the session, so a stolen session alone cannot change it. On
    /// success the backend evicts every *other* session and all remember-me
    /// cookies, keeping only the caller's current session.
    func changePassword(sessionManagementToken: String, currentPassword: String, newPassword: String) async throws -> Data

    /// Renames the signed-in account (issue #594). The backend checks the name
    /// like a registration one and allows one rename per cooldown; the old name
    /// stays reserved for this account for a while and still resolves to it.
    func changeUsername(sessionManagementToken: String, newUsername: String) async throws -> Data

    /// Asks to move the signed-in account to a new email (issue #594). Nothing
    /// changes until the link sent to the new address is followed (on the
    /// website). Proof of ownership is the password, or — for a Google-only
    /// account, which has none — a fresh Google ID token for the linked account.
    func requestEmailChange(sessionManagementToken: String, email: String, password: String?, idToken: String?) async throws -> Data

    /// Withdraws a pending email change; its link stops working.
    func cancelEmailChange(sessionManagementToken: String) async throws -> Data

    /// Resets the user's password. Requires a reset token issued by verifyPasswordReset.
    func resetPassword(username: String, email: String, newPassword: String, resetToken: String) async throws -> Data

    /// Requests a password reset and sends the user an email with instructions.
    func requestPasswordReset(usernameOrEmail: String) async throws -> Data

    /// Verifies the password reset by submitting the opaque verification token received via email.
    func verifyPasswordReset(usernameOrEmail: String, verificationToken: String) async throws -> Data

    /// Verifies the account's email address by submitting the token from the
    /// verification link in the welcome email. Until this succeeds, login and
    /// every authenticated endpoint reject the account with `email_not_verified`.
    func verifyEmail(verificationToken: String) async throws -> Data

    /// Sends a fresh email-verification link, invalidating the previous one.
    func resendVerificationEmail(usernameOrEmail: String) async throws -> Data

    func logoutUser(sessionManagementToken: String) async throws -> Data

    /// Deletes the user account.
    func deleteUser(sessionManagementToken: String) async throws -> Data
    
    /// Verifies the identity of the user
    func verifyIdentity(sessionManagementToken: String, dateOfBirth: String) async throws -> Data
    
    /// Follow a user, optionally categorizing the relationship at the same
    /// time (issue #392). A nil `category` uses the default "following" bucket.
    func followUser(sessionManagementToken: String, username: String, category: String?) async throws -> Data

    /// Unfollow a user
    func unfollowUser(sessionManagementToken: String, username: String) async throws -> Data

    /// Re-categorize an existing follow relationship (issue #392).
    func setFollowCategory(sessionManagementToken: String, username: String, category: String) async throws -> Data

    /// Block or unblock a user
    func toggleBlock(sessionManagementToken: String, username: String) async throws -> Data

    /// Report an account — its username, bio or profile photo (issue #602).
    /// Like a post report, it opens a moderation review and hides nothing.
    func reportAccount(sessionManagementToken: String, username: String, reason: String) async throws -> Data

    /// Withdraw the current user's report of an account (issue #602).
    func retractReportAccount(sessionManagementToken: String, username: String) async throws -> Data
    
    // MARK: - Post Management

    /// Requests a backend-issued presigned S3 PUT URL for a new post image
    /// (the backend scopes the object key to the authenticated user).
    func createUploadUrl(sessionManagementToken: String) async throws -> Data

    /// The caller's uncompressed photo allowance (issue #651).
    func getUncompressedQuota(sessionManagementToken: String) async throws -> Data

    /// Creates and stores a new post. A nil `imageURL` creates a text-only post
    /// (#307). A nil `audience` defaults to public (issue #392). `captionFont` /
    /// `backgroundColor` are curated style keys (issue #318). `commentsDisabled`
    /// turns off commenting from the moment the post is created (issue #492).
    /// `uncompressed` says the uploaded image is the author's original, which
    /// uses one of their slots, and `imageSHA256` is that original's hash
    /// whichever version was uploaded (issue #651).
    func makePost(sessionManagementToken: String, imageURL: String?, caption: String, audience: String?, captionFont: String, backgroundColor: String, commentsDisabled: Bool, uncompressed: Bool, imageSHA256: String?) async throws -> Data

    /// Deletes a post.
    func deletePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data

    /// Owner-only: replaces a live post's caption (issue #462). The backend
    /// classifies the new caption first; a rejection throws and leaves the
    /// original in place.
    func editPost(sessionManagementToken: String, postIdentifier: String, caption: String) async throws -> Data

    /// Owner-only: swaps the post's photo for an uploaded uncompressed original
    /// once the backend has checked it (issue #651).
    func replacePostImage(sessionManagementToken: String, postIdentifier: String, imageURL: String, imageSHA256: String?) async throws -> Data

    /// Owner-only: changes who may see an existing post (issue #650).
    func setPostAudience(sessionManagementToken: String, postIdentifier: String, audience: String) async throws -> Data

    /// Owner-only: stops new comments/replies on a post (issue #492). Existing
    /// comments stay visible.
    func lockComments(sessionManagementToken: String, postIdentifier: String) async throws -> Data

    /// Owner-only: re-allows new comments on a post previously locked with
    /// `lockComments` (issue #492).
    func unlockComments(sessionManagementToken: String, postIdentifier: String) async throws -> Data

    /// Reports a post for a specific reason.
    func reportPost(sessionManagementToken: String, postIdentifier: String, reason: String) async throws -> Data

    /// Retracts the current user's report against a post (issue #176).
    func retractReportPost(sessionManagementToken: String, postIdentifier: String) async throws -> Data

    /// Likes a post.
    func likePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data

    /// Unlikes a post.
    func unlikePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data

    /// Gets a batch of the users who liked one of the signed-in user's own
    /// posts, newest like first (issue #478). Owner-only: asking about somebody
    /// else's post is answered exactly like asking about one that does not
    /// exist, so who liked a post is never revealed to a third party.
    func getPostLikers(sessionManagementToken: String, postIdentifier: String, batch: Int) async throws -> Data

    /// Saves a post to the viewer's saved collection (issue #193/#412).
    func savePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data

    /// Removes a post from the viewer's saved collection (issue #193/#412).
    func unsavePost(sessionManagementToken: String, postIdentifier: String) async throws -> Data

    /// Gets all posts for the user's feed in batches.
    func getPostsInFeed(sessionManagementToken: String, batch: Int) async throws -> Data

    /// Get all posts for a user's feed in batches for anyone they follow,
    /// optionally narrowed to one relationship category (issue #392). A nil
    /// `category` returns the whole following feed.
    func getPostsForFollowedUsers(sessionManagementToken: String, batch: Int, category: String?) async throws -> Data

    /// The Top posts scoreboard (issue #558): the most-liked public posts across
    /// the app created within `period`, in batches, capped at the top 100.
    func getTopPosts(sessionManagementToken: String, batch: Int, period: String) async throws -> Data

    /// Gets a batch of the Top profiles scoreboard (issue #588): public accounts
    /// with the most followers, all-time, capped at the top 100.
    func getTopProfiles(sessionManagementToken: String, batch: Int) async throws -> Data

    /// Gets a batch of posts for another user.
    func getPostsForUser(sessionManagementToken: String, username: String, batch: Int) async throws -> Data

    /// Gets a batch of posts carrying a given #hashtag, newest first (issue #379).
    func getPostsForTag(sessionManagementToken: String, tag: String, batch: Int) async throws -> Data

    /// Gets the details for a single post. Requires auth so the response can
    /// include whether the current user has liked the post.
    func getPostDetails(sessionManagementToken: String, postIdentifier: String) async throws -> Data

    /// Gets the classification status of one of the signed-in user's own posts
    /// (issue #282): pending, approved, rejected, or rejected_final.
    func getPostStatus(sessionManagementToken: String, postIdentifier: String) async throws -> Data
    
    // MARK: - Comment Management

    /// Adds a direct comment to a post. `formatting` carries optional inline
    /// styling spans (issue #318); `audience` scopes who may see it (issue #445,
    /// nil = public).
    func commentOnPost(sessionManagementToken: String, postIdentifier: String, commentText: String, formatting: [CommentFormatSpan]?, audience: String?) async throws -> Data

    /// Likes a specific comment within a post.
    func likeComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data

    /// Unlikes a specific comment.
    /// Note: Corrected a typo from the original URL pattern `/str:comment_identifier` to `/<str:comment_identifier>`.
    func unlikeComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data

    /// Gets a batch of the users who liked one of the signed-in user's own
    /// comments, newest like first (issue #478). Owner-only, like
    /// `getPostLikers` — owning the post is not owning the comment.
    func getCommentLikers(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, batch: Int) async throws -> Data

    /// Deletes a comment.
    func deleteComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data

    /// Author-only: replaces a comment's text and formatting (issue #462). Like
    /// `editPost`, a rejected edit throws and leaves the original in place.
    func editComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, commentText: String, formatting: [CommentFormatSpan]?) async throws -> Data

    /// Author-only: changes who may see an existing comment (issue #650).
    func setCommentAudience(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, audience: String) async throws -> Data

    /// Reports a comment for a specific reason.
    func reportComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String, reason: String) async throws -> Data

    /// Retracts the current user's report against a comment (issue #176).
    func retractReportComment(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentIdentifier: String) async throws -> Data

    /// Gets a batch of comment threads for a post. Requires auth. `category`
    /// optionally narrows to authors the viewer labeled with exactly that
    /// relationship category (issue #445); nil returns all visible threads.
    func getCommentsForPost(sessionManagementToken: String, postIdentifier: String, batch: Int, category: String?) async throws -> Data

    /// Gets a batch of comments for a specific comment thread (i.e., replies to a comment).
    /// Requires auth so each comment can include whether the current user has liked it.
    /// `category` optionally narrows to that relationship group (issue #445).
    func getCommentsForThread(sessionManagementToken: String, commentThreadIdentifier: String, batch: Int, category: String?) async throws -> Data

    /// Replies to a comment thread. `formatting` carries optional inline
    /// styling spans (issue #318); `audience` scopes who may see it (issue #445,
    /// nil = public).
    func replyToCommentThread(sessionManagementToken: String, postIdentifier: String, commentThreadIdentifier: String, commentText: String, formatting: [CommentFormatSpan]?, audience: String?) async throws -> Data

    // MARK: - User Discovery

    /// Gets users with a username matching the provided fragment.
    func getUsersMatchingFragment(sessionManagementToken: String, usernameFragment: String) async throws -> Data

    /// Gets every user the signed-in user has blocked.
    func getBlockedUsers(sessionManagementToken: String) async throws -> Data

    /// Gets the signed-in user's own followers. There is no username parameter,
    /// so another user's follower list can't be requested (issue #8).
    func getFollowers(sessionManagementToken: String) async throws -> Data

    /// Gets the users the signed-in user follows. There is no username
    /// parameter, so another user's following list can't be requested (issue #8).
    func getFollowing(sessionManagementToken: String) async throws -> Data

    /// Gets the details of a profile
    func getProfileDetails(sessionManagementToken: String, username: String) async throws -> Data

    // MARK: - Private accounts & follow requests (issue #96)

    /// Gets one page of the signed-in user's incoming follow requests, newest
    /// first. Pass the last row's `requestId` as `after` for the next (older)
    /// page; an empty page is the end. Like the follower list there is no
    /// username parameter.
    func getFollowRequests(sessionManagementToken: String, after: Int?) async throws -> Data

    /// Approves the follow request `username` sent the signed-in user.
    func approveFollowRequest(sessionManagementToken: String, username: String) async throws -> Data

    /// Denies the follow request `username` sent the signed-in user.
    func denyFollowRequest(sessionManagementToken: String, username: String) async throws -> Data

    /// Withdraws the signed-in user's own pending request to follow `username`.
    func cancelFollowRequest(sessionManagementToken: String, username: String) async throws -> Data

    /// Turns the signed-in user's private account setting on or off. Going
    /// public approves every pending request.
    func setAccountPrivacy(sessionManagementToken: String, isPrivate: Bool) async throws -> Data

    // MARK: - Profile Photo (issue #7)

    /// Sets the signed-in user's profile photo. The JPEG bytes are uploaded
    /// first to a presigned S3 URL (reusing `createUploadUrl` + `S3Uploader`,
    /// exactly like a post image); `imageURL` is the canonical object URL that
    /// upload returned. The photo is classified asynchronously, so the response
    /// reports a "pending" status until review approves it.
    func setProfilePhoto(sessionManagementToken: String, imageURL: String) async throws -> Data

    /// Removes the signed-in user's profile photo, reverting them to the
    /// neutral placeholder everywhere.
    func removeProfilePhoto(sessionManagementToken: String) async throws -> Data

    // MARK: - Bio (issue #380)

    /// Sets (or clears, with an empty string) the signed-in user's bio. Unlike a
    /// photo, a bio is plain text moderated synchronously, so a non-positive bio
    /// is rejected inline and never stored; there is no pending/approved state.
    func setBio(sessionManagementToken: String, bio: String) async throws -> Data

    // MARK: - Mood (issue #628)

    /// Sets (or clears, with an empty string) the signed-in user's mood: one of
    /// `GVOAppConstants.moodPresets`, or free text moderated synchronously like
    /// a bio (rejected inline, never stored, when it is not positive).
    func setMood(sessionManagementToken: String, mood: String) async throws -> Data

    // MARK: - Positive interest tags (issues #446/#35)

    /// The curated preset interest-bucket vocabulary. Public (no session) so the
    /// registration screen can render the picker.
    func getInterestOptions() async throws -> Data

    /// The signed-in user's current interest selection (preset slugs + freeform
    /// terms), for prefilling the Settings picker.
    func getInterests(sessionManagementToken: String) async throws -> Data

    /// Replaces the signed-in user's interest selection (full-replace/set
    /// semantics — anything omitted is removed). Freeform terms are
    /// positivity-checked and mapped to buckets on the backend; the response
    /// reports which were accepted/rejected.
    func setInterests(sessionManagementToken: String, categories: [String], freeform: [String]) async throws -> Data
    // MARK: - Push notifications (issue #342/#343)

    /// Registers (or refreshes) this device's APNs token so the backend can send
    /// best-effort push notifications (e.g. a post rejected off the request
    /// path). Upserts on (platform, token) server-side; `platform` is "ios".
    func registerDevice(sessionManagementToken: String, platform: String, token: String) async throws -> Data

    /// The per-type push toggles shown in Settings → Notifications.
    func getNotificationPreferences(sessionManagementToken: String) async throws -> Data

    /// Turns one push type on or off.
    func setNotificationPreference(sessionManagementToken: String, notificationType: String, enabled: Bool) async throws -> Data

    // MARK: - Appeals

    /// Gets a batch of the signed-in user's own hidden posts.
    func getHiddenPosts(sessionManagementToken: String, batch: Int) async throws -> Data

    /// Gets a batch of the signed-in user's own hidden comments.
    func getHiddenComments(sessionManagementToken: String, batch: Int) async throws -> Data

    /// Gets a batch of the appeals the signed-in user has filed.
    func getMyAppeals(sessionManagementToken: String, batch: Int) async throws -> Data

    /// Files an appeal against a hidden post or comment. `targetType` is
    /// "post" or "comment"; ban appeals go through the email-reply flow.
    func submitAppeal(sessionManagementToken: String, targetType: String, targetIdentifier: String, reason: String) async throws -> Data
}

extension Networking {
    /// Backward-compatible register without interests (issues #446/#35): existing
    /// call sites and tests that don't collect interests keep working while the
    /// registration screen uses the full method. Defaults to empty picks.
    func register(username: String, email: String, password: String, rememberMe: String, ip: String, dateOfBirth: String) async throws -> Data {
        try await register(username: username, email: email, password: password, rememberMe: rememberMe, ip: ip, dateOfBirth: dateOfBirth, interestCategories: [], interestFreeform: [])
    }

    /// A Google sign-in that does not claim consent: enough for an existing
    /// member, refused with `policy_acceptance_required` if it would create an
    /// account.
    func loginWithGoogle(idToken: String, rememberMe: String, ip: String) async throws -> Data {
        try await loginWithGoogle(idToken: idToken, rememberMe: rememberMe, acceptedPolicies: false, ip: ip)
    }
}
