// The API surface shared by the real HTTP client (ApiClient) and the in-memory
// StatefulStubbedAPI, mirroring the iOS `PositiveOnlySocialAPI` protocol and the
// Android `PositiveOnlySocialAPI` interface. Endpoints correspond to
// backend/user_system/urls.py.

import type {
  AuthResponse,
  Comment,
  CommentFormatSpan,
  CommentOnPostResponse,
  CommentThreadRef,
  ChangePasswordRequest,
  ChangeUsernameRequest,
  ChangeUsernameResponse,
  ConfirmTotpRequest,
  ConfirmTotpResponse,
  CreatePostRequest,
  CreatePostResponse,
  CreateUploadUrlResponse,
  UncompressedQuota,
  CurrentUser,
  AcceptPoliciesRequest,
  AcceptPoliciesResponse,
  DisableTotpRequest,
  DisableTotpResponse,
  EditCommentResponse,
  EditPostResponse,
  FeedPost,
  FollowCategory,
  FollowRequestRow,
  FinishAddingPasskeyRequest,
  Passkey,
  PasskeyList,
  PasskeyLoginRequest,
  StartAddingPasskeyRequest,
  GoogleLoginRequest,
  HiddenComment,
  HiddenPost,
  LoginRequest,
  LoginResponse,
  LoginTwoFactorRequest,
  LoginWithRememberMeRequest,
  LoginWithRememberMeResponse,
  MessageResponse,
  MyAppeal,
  NotificationPreference,
  PostAudience,
  PostDetails,
  PostStatusResponse,
  ProfileDetails,
  PublicProfileDetails,
  RegisterDeviceRequest,
  SignedInDevicesResponse,
  RegisterRequest,
  SetNotificationPreferenceResponse,
  RemoveProfilePhotoResponse,
  ReplyResponse,
  RequestEmailChangeRequest,
  RequestEmailChangeResponse,
  RequestResetRequest,
  ResendVerificationEmailRequest,
  ResetPasswordRequest,
  ReplacePostImageResponse,
  SetAudienceResponse,
  SetCommentsDisabledResponse,
  SetProfilePhotoRequest,
  SetProfilePhotoResponse,
  SetBioRequest,
  SetBioResponse,
  SetMoodRequest,
  SetMoodResponse,
  InterestOptionsResponse,
  InterestsResponse,
  SetInterestsRequest,
  SetInterestsResponse,
  SubmitAppealRequest,
  SubmitAppealResponse,
  TopPostPeriod,
  TopProfile,
  TwoFactorSetupResponse,
  UserSearchResult,
  VerifyEmailRequest,
  VerifyResetRequest,
  VerifyResetResponse,
} from './types'

export interface PositiveOnlySocialAPI {
  // Session token management. The token is stored on the client and sent as
  // `Authorization: Bearer <token>` on authenticated calls.
  setToken(token: string | null): void
  getToken(): string | null
  isAuthenticated(): boolean

  // Authentication
  register(body: RegisterRequest): Promise<AuthResponse>
  login(body: LoginRequest): Promise<LoginResponse>
  /** Exchange a Google ID token for a session, creating the account on first
   * use (issue #10). Can answer with a two-factor challenge just like login. */
  loginWithGoogle(body: GoogleLoginRequest): Promise<LoginResponse>
  loginWithRememberMe(body: LoginWithRememberMeRequest): Promise<LoginWithRememberMeResponse>
  logout(): Promise<MessageResponse>
  verifyIdentity(dateOfBirth: string): Promise<MessageResponse>
  deleteAccount(): Promise<MessageResponse>
  /** The signed-in account's own username and registered email (Settings). */
  getCurrentUser(): Promise<CurrentUser>
  /** Where the account is signed in, this device first (issue #699). */
  getSignedInDevices(): Promise<SignedInDevicesResponse>
  /** Sign one other device out. The current one is refused: use logout(). */
  signOutDevice(deviceIdentifier: string): Promise<MessageResponse>
  signOutOtherDevices(): Promise<MessageResponse>
  /** Rename the signed-in account (issue #594). */
  changeUsername(body: ChangeUsernameRequest): Promise<ChangeUsernameResponse>
  /** Ask to move to a new email; applies once the emailed link is followed. */
  requestEmailChange(body: RequestEmailChangeRequest): Promise<RequestEmailChangeResponse>
  /** Withdraw a pending email change. */
  cancelEmailChange(): Promise<MessageResponse>
  /** Confirm a new email from the link sent to it (no session needed). */
  confirmEmailChange(body: VerifyEmailRequest): Promise<MessageResponse>
  /** Records that the signed-in user accepted the terms and privacy policy (issue #620). */
  acceptPolicies(body: AcceptPoliciesRequest): Promise<AcceptPoliciesResponse>

  // Two-factor authentication (TOTP)
  loginWithTwoFactor(body: LoginTwoFactorRequest): Promise<AuthResponse>
  setupTotp(): Promise<TwoFactorSetupResponse>
  confirmTotp(body: ConfirmTotpRequest): Promise<ConfirmTotpResponse>
  disableTotp(body: DisableTotpRequest): Promise<DisableTotpResponse>

  // Passkeys (issue #694)
  getPasskeyLoginOptions(): Promise<PublicKeyCredentialRequestOptionsJSON>
  loginWithPasskey(body: PasskeyLoginRequest): Promise<AuthResponse>
  getPasskeys(): Promise<PasskeyList>
  /** What an account with no password has Google sign before startAddingPasskey. Works once. */
  getPasskeyGoogleNonce(): Promise<string>
  /** Proves it's the owner and returns what the browser makes the passkey from. */
  startAddingPasskey(body: StartAddingPasskeyRequest): Promise<PublicKeyCredentialCreationOptionsJSON>
  finishAddingPasskey(body: FinishAddingPasskeyRequest): Promise<Passkey>
  deletePasskey(passkeyId: string): Promise<MessageResponse>

  // Email verification
  verifyEmail(body: VerifyEmailRequest): Promise<MessageResponse>
  resendVerificationEmail(body: ResendVerificationEmailRequest): Promise<MessageResponse>

  // Password reset
  requestReset(body: RequestResetRequest): Promise<MessageResponse>
  verifyReset(body: VerifyResetRequest): Promise<VerifyResetResponse>
  resetPassword(body: ResetPasswordRequest): Promise<MessageResponse>
  /** Change the signed-in account's password (requires the current one). */
  changePassword(body: ChangePasswordRequest): Promise<MessageResponse>

  // Posts
  createUploadUrl(): Promise<CreateUploadUrlResponse>
  getUncompressedQuota(): Promise<UncompressedQuota>
  createPost(body: CreatePostRequest): Promise<CreatePostResponse>
  deletePost(postIdentifier: string): Promise<MessageResponse>
  /** Owner-only: replace a live post's caption (issue #462). The new caption is
   * classified first; a rejection throws and leaves the original in place. */
  editPost(postIdentifier: string, caption: string): Promise<EditPostResponse>
  /** Owner-only: change who may see an existing post (issue #650). */
  // Owner-only: swaps the post's photo for an uploaded uncompressed original
  // once the backend has checked it (issue #651).
  replacePostImage(
    postIdentifier: string,
    imageUrl: string,
    imageSha256?: string,
  ): Promise<ReplacePostImageResponse>
  setPostAudience(postIdentifier: string, audience: PostAudience): Promise<SetAudienceResponse>
  /** Owner-only: stop new comments/replies on a post (issue #492). Existing
   * comments stay visible. */
  lockComments(postIdentifier: string): Promise<SetCommentsDisabledResponse>
  /** Owner-only: re-allow new comments on a post previously locked (issue #492). */
  unlockComments(postIdentifier: string): Promise<SetCommentsDisabledResponse>
  reportPost(postIdentifier: string, reason: string): Promise<MessageResponse>
  retractReportPost(postIdentifier: string): Promise<MessageResponse>
  likePost(postIdentifier: string): Promise<MessageResponse>
  unlikePost(postIdentifier: string): Promise<MessageResponse>
  /** Who liked one of the signed-in user's own posts, newest like first,
   * batched (issue #478). Owner-only: asking about somebody else's post is
   * answered exactly like asking about one that does not exist. */
  getPostLikers(postIdentifier: string, batch: number): Promise<UserSearchResult[]>
  /** Bookmark a post so it appears on the Saved Posts screen (issue #193). */
  savePost(postIdentifier: string): Promise<MessageResponse>
  unsavePost(postIdentifier: string): Promise<MessageResponse>

  // Feeds & post retrieval
  getFeed(batch: number): Promise<FeedPost[]>
  /** The following feed, optionally narrowed to one relationship category
   * (issue #392). Omitting `category` returns the whole following feed. */
  getFollowedFeed(batch: number, category?: FollowCategory): Promise<FeedPost[]>
  /** The Top posts scoreboard (issue #558): the most-liked public posts across
   * the app created within `period`, batched and capped at the top 100. */
  getTopPosts(batch: number, period: TopPostPeriod): Promise<FeedPost[]>
  /** The Top profiles scoreboard (issue #588): public accounts with the most
   * followers, all-time, batched and capped at the top 100. */
  getTopProfiles(batch: number): Promise<TopProfile[]>
  getPostsForUser(username: string, batch: number): Promise<FeedPost[]>
  /** Posts carrying a given #hashtag, newest first, batched (issue #379). */
  getPostsByTag(tag: string, batch: number): Promise<FeedPost[]>
  /** The signed-in user's saved posts, newest save first (issue #193). */
  getSavedPosts(batch: number): Promise<FeedPost[]>
  getPostDetails(postIdentifier: string): Promise<PostDetails>
  /** Classification status of one of the caller's own posts (issue #282). */
  getPostStatus(postIdentifier: string): Promise<PostStatusResponse>

  // Public share endpoints (issue #381). These need no session: they back a
  // shared https://smiling.social/post/<id> link opened by someone who is not
  // logged in. They serve only genuinely public content (not hidden, not
  // pending, author not shadow banned, audience 'public', author not a verified
  // minor) and carry no per-viewer state — `is_liked` / `is_saved` /
  // `is_reported` / `report_reason` are absent, since there is no viewer to
  // have them. Anything else 404s exactly like a post that never existed.
  getPublicPostDetails(postIdentifier: string): Promise<PostDetails>
  getPublicCommentsForPost(postIdentifier: string, batch: number): Promise<CommentThreadRef[]>
  getPublicCommentsForThread(
    commentThreadIdentifier: string,
    batch: number,
  ): Promise<Comment[]>
  // A shared profile link, https://smiling.social/profile/<username>, for a
  // signed-out recipient (issue #510): the profile header without any viewer
  // relationship, and the user's public posts serialized like
  // getPublicPostDetails. An account that is shadow banned or a verified minor
  // 404s exactly like an unregistered name.
  getPublicProfile(username: string): Promise<PublicProfileDetails>
  getPublicPostsForUser(username: string, batch: number): Promise<FeedPost[]>

  // Comments. `formatting` carries optional inline styling spans (issue #318);
  // `audience` scopes who may see the comment (issue #445, omitted = 'public').
  commentOnPost(
    postIdentifier: string,
    commentText: string,
    formatting?: CommentFormatSpan[],
    audience?: PostAudience,
  ): Promise<CommentOnPostResponse>
  replyToCommentThread(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentText: string,
    formatting?: CommentFormatSpan[],
    audience?: PostAudience,
  ): Promise<ReplyResponse>
  /** Top-level comment threads for a post, optionally narrowed to one
   * relationship category (issue #445). Omitting `category` returns all
   * threads the viewer may see. */
  getCommentsForPost(
    postIdentifier: string,
    batch: number,
    category?: FollowCategory,
  ): Promise<CommentThreadRef[]>
  /** Comments within a thread, optionally narrowed to one relationship
   * category (issue #445). Omitting `category` returns all visible comments. */
  getCommentsForThread(
    commentThreadIdentifier: string,
    batch: number,
    category?: FollowCategory,
  ): Promise<Comment[]>
  likeComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse>
  unlikeComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse>
  /** Who liked one of the signed-in user's own comments, newest like first,
   * batched (issue #478). Owner-only, like getPostLikers. */
  getCommentLikers(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    batch: number,
  ): Promise<UserSearchResult[]>
  deleteComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse>
  /** Author-only: replace a comment's text and formatting (issue #462). Like
   * editPost, a rejected edit throws and leaves the original in place. */
  editComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    commentText: string,
    formatting?: CommentFormatSpan[],
  ): Promise<EditCommentResponse>
  /** Author-only: change who may see an existing comment (issue #650). */
  setCommentAudience(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    audience: PostAudience,
  ): Promise<SetAudienceResponse>
  reportComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    reason: string,
  ): Promise<MessageResponse>
  retractReportComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse>

  // Users & profiles
  searchUsers(usernameFragment: string, batch?: number): Promise<UserSearchResult[]>
  /** Follow a user, optionally categorizing them at the same time (issue
   * #392). Omitting `category` uses the default 'following' bucket. */
  followUser(username: string, category?: FollowCategory): Promise<MessageResponse>
  unfollowUser(username: string): Promise<MessageResponse>
  /** Re-categorize an existing follow relationship (issue #392). */
  setFollowCategory(username: string, category: FollowCategory): Promise<MessageResponse>
  toggleBlock(username: string): Promise<MessageResponse>
  /** Report an account — its username, bio or profile photo (issue #602). Like
   * a post report, it opens a moderation review and hides nothing by itself. */
  reportAccount(username: string, reason: string): Promise<MessageResponse>
  retractReportAccount(username: string): Promise<MessageResponse>
  getBlockedUsers(): Promise<UserSearchResult[]>
  getFollowers(): Promise<UserSearchResult[]>
  getFollowing(): Promise<UserSearchResult[]>
  /** Private accounts (issue #96). Following a private account files a
   * request (see followUser's follow_request_pending); its owner lists, approves
   * and denies them, and the requester can cancel. */
  /** One page of incoming requests, newest first. Pass the last row's
   * `request_id` as `after` for the next (older) page; an empty page is the end. */
  getFollowRequests(after?: number): Promise<FollowRequestRow[]>
  approveFollowRequest(username: string): Promise<MessageResponse>
  denyFollowRequest(username: string): Promise<MessageResponse>
  cancelFollowRequest(username: string): Promise<MessageResponse>
  /** Turn the signed-in account's private setting on or off. Going public
   * approves every pending request. */
  setAccountPrivacy(isPrivate: boolean): Promise<{ is_private: boolean }>
  getProfile(username: string): Promise<ProfileDetails>
  /** Set the signed-in user's profile photo to an already-uploaded image
   * (issue #7). The photo is classified asynchronously and shown to others only
   * once approved; the response reports the initial 'pending' state. */
  setProfilePhoto(body: SetProfilePhotoRequest): Promise<SetProfilePhotoResponse>
  /** Remove the signed-in user's profile photo entirely. */
  removeProfilePhoto(): Promise<RemoveProfilePhotoResponse>
  /** Set (or clear, with an empty string) the signed-in user's bio (issue #380).
   * The text is moderated synchronously; a non-positive bio is rejected and not
   * stored. Returns the stored bio. */
  setBio(body: SetBioRequest): Promise<SetBioResponse>
  /** Set (or clear, with an empty string) the signed-in user's mood (issue
   * #628): a preset, or free text moderated like a bio. Returns the stored mood. */
  setMood(body: SetMoodRequest): Promise<SetMoodResponse>

  // Positive interest tags (issues #446/#35)
  /** The curated preset bucket vocabulary. Public — the registration screen
   * (no session) renders the picker from it. */
  getInterestOptions(): Promise<InterestOptionsResponse>
  /** The signed-in user's current interest selection, to prefill the picker. */
  getInterests(): Promise<InterestsResponse>
  /** Replace the signed-in user's interest selection (full-replace/set
   * semantics — anything omitted is removed). Freeform terms are
   * positivity-checked and mapped to buckets server-side; the response reports
   * which were accepted/rejected. */
  setInterests(body: SetInterestsRequest): Promise<SetInterestsResponse>

  // Push notifications (issues #342/#343). Register or refresh this browser's
  // Web-push token so the backend can notify the user of async outcomes.
  registerDevice(body: RegisterDeviceRequest): Promise<MessageResponse>
  /** The per-type push toggles shown in Settings → Notifications. */
  getNotificationPreferences(): Promise<NotificationPreference[]>
  /** Turn one push type on or off. */
  setNotificationPreference(type: string, enabled: boolean): Promise<SetNotificationPreferenceResponse>

  // Appeals
  getHiddenPosts(batch: number): Promise<HiddenPost[]>
  getHiddenComments(batch: number): Promise<HiddenComment[]>
  getMyAppeals(batch: number): Promise<MyAppeal[]>
  submitAppeal(body: SubmitAppealRequest): Promise<SubmitAppealResponse>
}
