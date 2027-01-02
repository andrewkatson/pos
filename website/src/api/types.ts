// Types mirroring the Django backend in backend/user_system/views.py.
// Field names match the `Fields` constants in backend/user_system/constants.py.

export interface RegisterRequest {
  username: string
  email: string
  password: string
  remember_me?: boolean
  /** YYYY-MM-DD. When provided, the account is identity-verified on creation. */
  date_of_birth?: string
  /** Positive interest buckets picked during sign-up (issues #446/#35). Ride
   * along here because the account has no usable session until email
   * verification. Best-effort — never blocks registration. */
  interest_categories?: string[]
  /** Freeform interest terms typed during sign-up; each is positivity-checked
   * server-side and silently dropped if rejected. */
  interest_freeform?: string[]
  /** The user agreed to the privacy policy and terms of service before
   * submitting; the backend records when. */
  accepted_policies?: boolean
  /** The version (POLICY_VERSION) of the policies the user was shown. */
  policy_version?: string
}

export interface AuthResponse {
  session_management_token: string
  /** UUID string matching PositiveOnlySocialUser.id (UUIDField on the backend). */
  user_id: string
  username?: string
  /**
   * Sequential join number (#198). Present on the /register/ response so the
   * client can greet a new member with "You're member #n!". Null in the rare
   * case the backend couldn't assign one at signup.
   */
  membership_number?: number | null
  /**
   * Set by the Google sign-in response (issue #10): true when that sign-in
   * created the account rather than logging in to an existing one, so a
   * brand-new member can be greeted rather than dropped straight into a feed.
   * Absent on every other auth response.
   */
  created_account?: boolean
}

export interface LoginRequest {
  username_or_email: string
  password: string
  remember_me?: boolean
}

/**
 * Google sign-in (issue #10). `id_token` is the JWT Google Identity Services
 * hands back in its credential callback; the backend verifies it against
 * Google's public keys and exchanges it for an ordinary session.
 */
export interface GoogleLoginRequest {
  id_token: string
  remember_me?: boolean
  /**
   * The user has agreed to the privacy policy and terms of service. Required
   * when the sign-in would create an account: without it the backend answers
   * `policy_acceptance_required` instead, and the client shows both documents
   * and retries with the same token plus this flag.
   */
  accepted_policies?: boolean
  /** The version (POLICY_VERSION) of the policies the user was shown. */
  policy_version?: string
}

/**
 * Returned by login instead of a session when the account has two-factor
 * authentication enabled. The challenge is exchanged (with a code) for the
 * real session at login/2fa/ within a few minutes, before it expires.
 */
export interface TwoFactorRequiredResponse {
  two_factor_required: true
  challenge_token: string
}

/** login can answer with a session or, for 2FA-enrolled accounts, a challenge. */
export type LoginResponse = AuthResponse | TwoFactorRequiredResponse

/** Type guard for the two-factor branch of a login response. */
export function isTwoFactorRequired(
  response: LoginResponse,
): response is TwoFactorRequiredResponse {
  return 'two_factor_required' in response && response.two_factor_required === true
}

/** One of the two mutually-exclusive code kinds a 2FA step accepts. The `never`
 * on the opposite field makes "exactly one of" a compile-time guarantee. */
type OneOfTwoFactorCode =
  | { totp_code: string; recovery_code?: never }
  | { recovery_code: string; totp_code?: never }

/** Second login step: challenge token plus exactly one of totp_code / recovery_code. */
export type LoginTwoFactorRequest = { challenge_token: string } & OneOfTwoFactorCode

export interface TwoFactorSetupResponse {
  /** Base32 TOTP secret, for manual entry into an authenticator app. */
  totp_secret: string
  /** otpauth:// provisioning URI, rendered as a QR code for scanning. */
  otpauth_uri: string
}

export interface ConfirmTotpRequest {
  /** Required: a stolen session alone must not be able to enrol an
   * authenticator, which would hand the thief the recovery codes and lock the
   * real owner out for good. */
  password: string
  totp_code: string
}

export interface ConfirmTotpResponse {
  totp_enabled: boolean
  /** Single-use recovery codes, shown exactly once at enrollment. */
  recovery_codes: string[]
}

/** Disabling requires the password plus exactly one of the two code kinds. */
export type DisableTotpRequest = { password: string } & OneOfTwoFactorCode

export interface DisableTotpResponse {
  totp_enabled: boolean
}

/** What the browser answers a passkey request with, in the WebAuthn spec's JSON
 * form. Passed to the backend as it is; TypeScript's DOM types don't cover it. */
export interface PasskeyCredentialJSON {
  id: string
  rawId: string
  type: string
  response: { clientDataJSON: string; [field: string]: unknown }
  [field: string]: unknown
}

/** A passkey as Settings lists it (issue #694). */
export interface Passkey {
  passkey_id: string
  name: string
  creation_time: string
  /** When it last signed in, or null if it never has. */
  last_used_time: string | null
}

export interface PasskeyList {
  passkeys: Passkey[]
  /** What adding another will ask for: a password (or Google, without one), and
   * a two-factor code if that is on. */
  has_password: boolean
  totp_enabled: boolean
}

/** Proof that it's the owner adding a passkey, not just someone with their session. */
export interface StartAddingPasskeyRequest {
  password?: string
  /** From an account with no password, carrying a nonce from getPasskeyGoogleNonce. */
  id_token?: string
  totp_code?: string
  recovery_code?: string
}

export interface FinishAddingPasskeyRequest {
  credential: PasskeyCredentialJSON
  name?: string
}

export interface PasskeyLoginRequest {
  credential: PasskeyCredentialJSON
  remember_me?: boolean
}

/** The remember-me credentials travel in an HttpOnly cookie (issue #268). */
export interface LoginWithRememberMeRequest {
  session_management_token: string
  /** Only sent once, to move credentials an older version of the site kept in
   * localStorage into the cookie. */
  series_identifier?: string
  login_cookie_token?: string
}

export interface LoginWithRememberMeResponse {
  session_management_token: string
}

export interface MessageResponse {
  message: string
  /** Echoed by the follow / set-category endpoints (issue #392). Null when a
   * follow call filed a request instead (issue #96). */
  follow_category?: FollowCategory | null
  /** Echoed by the follow endpoint (issue #96): true when the target is a
   * private account, so the call filed a follow request rather than following. */
  follow_request_pending?: boolean
}

/** Register (or refresh) this browser's Web-push token (issues #342/#343).
 * `platform` is always 'web' from this client; the backend keys the device on
 * (platform, token) and upserts. */
export interface RegisterDeviceRequest {
  platform: 'web'
  token: string
}

/** One push notification type the user can toggle in Settings (issues
 * #342/#343). `label` is human-facing; the client renders a toggle per row, so
 * new types added on the backend appear here automatically. The types form a
 * tree (issue #444): `parent` names the row this one sits under (null or
 * absent at the top), and `enabled` is this row's own setting — a push is only
 * delivered when it and every ancestor are on. */
export interface NotificationPreference {
  type: string
  label: string
  parent?: string | null
  enabled: boolean
}

export interface NotificationPreferencesResponse {
  preferences: NotificationPreference[]
}

export interface SetNotificationPreferenceResponse {
  type: string
  enabled: boolean
}

export interface RequestResetRequest {
  username_or_email: string
}

export interface VerifyEmailRequest {
  /** The raw token from the verification link in the welcome email. */
  verification_token: string
}

export interface ResendVerificationEmailRequest {
  username_or_email: string
}

export interface VerifyResetRequest {
  username_or_email: string
  verification_token: string
}

export interface VerifyResetResponse {
  message: string
  reset_token: string
}

export interface ResetPasswordRequest {
  username: string
  email: string
  password: string
  reset_token: string
}

/** One place the account is signed in, from `GET /me/devices/` (issue #699). */
export interface SignedInDevice {
  device_identifier: string
  /** Ready to show, e.g. "Chrome on macOS" or "Vibes for iOS". */
  device_name: string
  /** These three are null when the backend doesn't know. */
  ip: string | null
  login_time: string | null
  last_active_time: string | null
  is_current: boolean
}

export interface SignedInDevicesResponse {
  devices: SignedInDevice[]
}

/** The signed-in account's own contact details, from `GET /me/`. */
export interface CurrentUser {
  username: string
  email: string
  /** Whether the account is private (issue #96). Absent on older backends. */
  is_private?: boolean
  /** A new address waiting on its confirmation link (issue #594), or null. */
  pending_email?: string | null
  /** False for a Google-only account, which re-authenticates with Google
   * instead of a password to change its email (issue #594). */
  has_password?: boolean
  /** When the next rename is allowed (ISO time), or null if it is now. */
  next_username_change_time?: string | null
  /** The name this account gave up that is still reserved for it, and until
   * when (ISO time); both null when there is none. Content under that name
   * counts as the user's own only until then. */
  former_username?: string | null
  former_username_held_until?: string | null
  /**
   * The POLICY_VERSION the user last accepted (issue #620); null when nothing
   * is on record, absent on older backends.
   */
  policies_accepted_version?: string | null
}

/** `POST /me/username/` (issue #594). */
export interface ChangeUsernameRequest {
  username: string
}

export interface ChangeUsernameResponse {
  username: string
  next_username_change_time: string | null
  former_username?: string | null
  former_username_held_until?: string | null
  message: string
}

/** `POST /me/email/` (issue #594): the new address plus proof it is the owner
 * asking — the password, or for a Google-only account a fresh Google ID token. */
export interface RequestEmailChangeRequest {
  email: string
  password?: string
  id_token?: string
}

export interface RequestEmailChangeResponse {
  pending_email: string
  message: string
}

/** `POST /policies/accept/`: the user accepted the terms and privacy policy re-accept prompt. */
export interface AcceptPoliciesRequest {
  /** The version (POLICY_VERSION) of the policies the user was shown. */
  policy_version: string
}

export interface AcceptPoliciesResponse {
  policies_accepted_version: string
}

export interface ChangePasswordRequest {
  /** The account's current password, re-confirmed for the change. */
  password: string
  /** The new password; must satisfy the registration strength policy. */
  new_password: string
}

/** The caller's uncompressed photo allowance (issue #651). */
export interface UncompressedQuota {
  uncompressed_images_used: number
  uncompressed_image_limit: number
  max_uncompressed_image_bytes: number
}

export interface CreateUploadUrlResponse {
  /** Short-lived presigned S3 PUT URL to send the JPEG bytes to. */
  upload_url: string
  /** The canonical object URL (no signing query) to pass to createPost. */
  image_url: string
}

/**
 * Relationship category the follower assigns to someone they follow, from
 * broadest to closest (issue #392). Drives both feed filtering and post
 * audience. A plain follow starts in 'following'.
 */
export type FollowCategory = 'following' | 'friend' | 'family'

/**
 * Who may see a post (issue #392). Nested circles: 'public' ⊃ 'following'
 * (everyone the author follows) ⊃ 'friends' (friends + family) ⊃ 'family'.
 * Defaults to 'public' when omitted.
 */
export type PostAudience = 'public' | 'following' | 'friends' | 'family'

/**
 * Rolling window for the Top posts scoreboard (issue #558): posts created in
 * the last day / 7 days / 30 days / 365 days, ranked by likes.
 */
export type TopPostPeriod = 'day' | 'week' | 'month' | 'year'

// ---------------------------------------------------------------------------
// Text formatting (issue #318)
// ---------------------------------------------------------------------------

/** Curated whole-caption font keys. `default` is the normal UI font. */
export type CaptionFont = 'default' | 'serif' | 'monospace' | 'rounded' | 'handwriting'

/** Curated whole-tile background color keys. `default` is the normal tile. */
export type BackgroundColor =
  | 'default'
  | 'sky'
  | 'mint'
  | 'blush'
  | 'lemon'
  | 'lavender'

/** Inline text-size keys for a comment span. */
export type TextSize = 'small' | 'normal' | 'large' | 'xlarge'

/**
 * One inline-formatting span over a comment's plain `body` (issue #318).
 * Offsets are UTF-16 code-unit indices (matching JS string indexing);
 * `0 <= start < end <= body.length`. Spans are sorted and non-overlapping.
 */
export interface CommentFormatSpan {
  start: number
  end: number
  bold: boolean
  italic: boolean
  size: TextSize
}

export interface CreatePostRequest {
  /** Omitted for a text-only post (#307). */
  image_url?: string
  caption: string
  /** Who may see the post (issue #392). Omitted means 'public'. */
  audience?: PostAudience
  /** Whole-caption font (issue #318); omitted/`default` renders normally. */
  caption_font?: CaptionFont
  /** Whole-tile background color (issue #318); omitted/`default` is normal. */
  background_color?: BackgroundColor
  /** Turn off commenting on this post from the moment it's created (issue
   * #492). Omitted/false means comments are allowed, matching prior clients. */
  comments_disabled?: boolean
  /** The uploaded photo is an uncompressed original (issue #651); uses one of
   * the author's slots. */
  uncompressed?: boolean
  /** SHA-256 (hex) of the original photo without its metadata, so it can be
   * recognized if uploaded again later (issue #651). */
  image_sha256?: string
}

/**
 * Moderation lifecycle of a user's own profile photo (issue #7). A newly
 * uploaded photo is 'pending' (classified asynchronously, shown to nobody else
 * until approved), then resolves to 'approved' (live) or 'rejected' (dropped,
 * with a reason so the owner can pick another). 'none' means no photo set.
 */
export type ProfileImageStatus = 'none' | 'pending' | 'approved' | 'rejected'

export interface SetProfilePhotoRequest {
  /** Canonical S3 object URL from createUploadUrl (the client uploads the JPEG
   * via the presigned PUT first, exactly like a post image). */
  image_url: string
}

export interface SetProfilePhotoResponse {
  /** 'pending' — the photo is under async review and not yet shown to others. */
  profile_image_status: ProfileImageStatus
  message?: string
}

export interface RemoveProfilePhotoResponse {
  profile_image_status: ProfileImageStatus
  message?: string
}

export interface SetBioRequest {
  /** The new bio text. An empty (or whitespace-only) string clears it. */
  bio: string
}

export interface SetBioResponse {
  /** The stored bio after the update (empty string when cleared). */
  bio: string
  message?: string
}

export interface SetMoodRequest {
  /** One of MOOD_PRESETS, or free text (moderated like a bio). An empty (or
   * whitespace-only) string clears it. */
  mood: string
}

export interface SetMoodResponse {
  /** The stored mood after the update (empty string when cleared). */
  mood: string
  message?: string
}

// --- Positive interest tags (issues #446/#35) -----------------------------

/** One preset interest bucket the user can pick from. */
export interface InterestOption {
  slug: string
  name: string
}

export interface InterestOptionsResponse {
  options: InterestOption[]
}

/** The user's current interest selection (Settings picker prefill). */
export interface InterestsResponse {
  /** Preset bucket slugs contributing to feed weighting. */
  categories: string[]
  /** Freeform terms the user typed, lowercased. */
  freeform: string[]
}

/** A freeform term the classifier rejected, for inline display. */
export interface RejectedInterest {
  text: string
  reason_code?: string
  reason?: string
}

/** Full-replace: the complete desired interest state. Anything omitted is
 * removed (empty arrays clear everything). */
export interface SetInterestsRequest {
  categories: string[]
  freeform: string[]
}

export interface SetInterestsResponse {
  /** The weighting bucket slugs after the update (picks ∪ mapped freeform). */
  categories: string[]
  freeform: {
    accepted: string[]
    rejected: RejectedInterest[]
  }
  message?: string
}

/** The approved profile photo of an author, threaded next to author_username
 * through every list/detail payload. Compressed variant with a full-resolution
 * fallback, mirroring a post's image_url/original_image_url (and null when the
 * author has no approved photo). Older responses that predate the field omit
 * it. */
export interface AuthorAvatarFields {
  author_profile_image_url?: string | null
  author_profile_image_original_url?: string | null
  /** BlurHash of the avatar (issue #460), decoded into a blurred preview shown
   * while the photo loads — the avatar counterpart of a post's `image_blurhash`.
   * Null when the author has no photo or the hash could not be computed. */
  author_profile_image_blurhash?: string | null
  /** The author's mood (issue #628), shown beside their name on posts and
   * comments. Empty string when they have none; absent on older backends. */
  author_mood?: string
}

/**
 * Classification lifecycle of a post as reported to its author (issue #282).
 * Classification runs asynchronously: a new post starts 'pending' (hidden from
 * everyone but its author) and later resolves to 'approved' (live),
 * 'rejected' (hidden but appealable), or 'rejected_final' (removed, terminal).
 */
export type PostClassificationStatus = 'pending' | 'approved' | 'rejected' | 'rejected_final'

export interface CreatePostResponse {
  post_identifier: string
  /** 'pending' on current backends: classification is asynchronous (issue
   * #282) and the outcome arrives via getPostStatus / refresh. Absent on older
   * backends, which classified inline. */
  status?: PostClassificationStatus
  /** True when the post was created hidden — pending classification on current
   * backends, or hidden pending appeal on older inline-classifying ones. */
  hidden?: boolean
  hidden_reason?: string
  appealable?: boolean
  /** Whether comments were disabled for this post at creation (issue #492). */
  comments_disabled?: boolean
  /** User-facing explanation of the hidden state. */
  message?: string
}

/** Response of the author-only post-status endpoint (issue #282). */
export interface PostStatusResponse {
  post_identifier: string
  status: PostClassificationStatus
  /** Public reason code of a rejection ('profanity', 'gore', ...), else null. */
  reason_code: string | null
  appealable: boolean
  hidden: boolean
  hidden_reason: string
  /** User-facing explanation for pending/rejected states; absent when approved. */
  message?: string
}

/** A post as returned by the feed/listing endpoints. */
export interface FeedPost extends AuthorAvatarFields {
  post_identifier: string
  /** Null for a text-only post (#307), which renders as a caption tile. */
  image_url: string | null
  /** The full-resolution original image URL, used as a fallback when the
   * compressed `image_url` fails to load. The compressed copy is produced by an
   * async Lambda, so a just-posted (or recently hidden-pending-appeal) image may
   * not exist in the compressed bucket yet; without this fallback those grid
   * tiles render as broken images until the user re-logs in (issues #252/#254).
   * Older responses that predate the field omit it. */
  original_image_url?: string | null
  /** A BlurHash string (issue #387) decoded client-side into a blurred preview
   * shown while the image loads, so a feed tile is a soft blur of the real photo
   * instead of a grey square. Null for text-only posts and until the async
   * classification worker has computed it; older responses omit it. */
  image_blurhash?: string | null
  /** Whether the photo was kept uncompressed (issue #651), in which case
   * `original_image_url` is the author's original. Older responses omit it. */
  is_uncompressed?: boolean
  author_username: string
  caption: string
  /** Hashtags parsed from the caption (issue #379), normalized to lowercase and
   * sorted. Rendered as links to the tag feed. Older responses that predate the
   * field omit it. */
  tags?: string[]
  /** Whole-caption font key (issue #318); absent/`default` renders normally. */
  caption_font?: CaptionFont
  /** Whole-tile background color key (issue #318); absent/`default` is normal. */
  background_color?: BackgroundColor
  /** Total likes on the post. Present so a grid tile can show a like control
   * without opening the post first (issue #267). Older responses that predate
   * the field omit it. */
  post_likes?: number
  /** Whether the requesting user has liked this post (issue #267). */
  is_liked?: boolean
  /** Whether the requesting user has saved this post, so a row can show its
   * bookmark filled without opening the post first (issue #193). Older
   * responses that predate the field omit it. */
  is_saved?: boolean
  /** Whether the requesting user has an active report against this post,
   * so a grid tile can offer "retract report" instead of "report" (#267). */
  is_reported?: boolean
  /** The requesting user's own report reason, shown pre-populated in the
   * retract dialog. Null/absent when they haven't reported it (#267). */
  report_reason?: string | null
  /** How many comments the post has that are visible to the requesting user,
   * shown as a tappable indicator on each feed row (issue #249). */
  comment_count?: number
  /** ISO-8601 creation timestamp, rendered as "3 hours ago" under a feed row
   * (issue #249). The backend column is nullable, so this can be null; older
   * responses that predate the field omit it entirely. */
  creation_time?: string | null
  /** ISO-8601 timestamp of the author's last caption edit (issue #462); null
   * when never edited. Lets a list tell whether a refreshed row is newer than
   * a caption saved locally. Older responses omit it. */
  edited_time?: string | null
  /** Who may see the post (issue #392). Absent on older responses; treat a
   * missing value as 'public'. */
  audience?: PostAudience
  /** Whether the author has turned off commenting on this post (issue #492),
   * either at creation or afterward via lockComments. Absent on older
   * responses; treat a missing value as comments allowed. */
  comments_disabled?: boolean
  /** Author-only (issue #282): present on the viewer's own posts so the client
   * can render pending/rejected states; other users' posts never carry these
   * (their pending/hidden posts are filtered out server-side entirely). */
  status?: PostClassificationStatus
  hidden?: boolean
  hidden_reason?: string
  reason_code?: string | null
  appealable?: boolean
  /** Added by the client, never sent by the server: when this row was read,
   * relative to audience saves (issue #650, see utils/audienceSaves). */
  audience_mark?: number
}

/** A post as returned by the post-details endpoint. */
export interface PostDetails extends AuthorAvatarFields {
  post_identifier: string
  /** Null for a text-only post (#307), which renders as a caption tile. */
  image_url: string | null
  /** The full-resolution original image URL, used as a fallback when the
   * compressed `image_url` fails to load (see `FeedPost.original_image_url`).
   * Older responses that predate the field omit it. */
  original_image_url?: string | null
  /** A BlurHash string decoded into a blurred preview shown while the image
   * loads (issue #387; see `FeedPost.image_blurhash`). */
  image_blurhash?: string | null
  /** Whether the photo was kept uncompressed (issue #651), in which case
   * `original_image_url` is the author's original. Older responses omit it. */
  is_uncompressed?: boolean
  /** The latest attempt to swap the photo for the original, null when there is
   * nothing to report. Sent to the author only; older responses omit it. */
  image_replacement?: ImageReplacement | null
  caption: string
  /** ISO-8601 timestamp of when the post was created. The backend column is
   * nullable, so this can be null; older responses that predate the field
   * omit it entirely. */
  creation_time?: string | null
  /** ISO-8601 timestamp of the author's last caption edit (issue #462); null
   * when it was never edited. Older responses omit it. */
  edited_time?: string | null
  /** Whole-caption font key (issue #318); absent/`default` renders normally. */
  caption_font?: CaptionFont
  /** Whole-tile background color key (issue #318); absent/`default` is normal. */
  background_color?: BackgroundColor
  post_likes: number
  /** Whether the requesting user has liked this post. */
  is_liked?: boolean
  /** Whether the requesting user has saved this post (issue #193). */
  is_saved?: boolean
  /** Whether the requesting user has an active report against this post. */
  is_reported?: boolean
  /** The requesting user's own report reason, so a retract dialog can show it
   * pre-populated (issue #176). Null/absent when they haven't reported it. */
  report_reason?: string | null
  author_username: string
  /** Who may see the post (issue #392). Absent on older responses; treat a
   * missing value as 'public'. */
  audience?: PostAudience
  /** Whether the author has turned off commenting on this post (issue #492),
   * either at creation or afterward via lockComments. Absent on older
   * responses; treat a missing value as comments allowed. */
  comments_disabled?: boolean
  /** Hashtags parsed from the caption (issue #379), normalized to lowercase and
   * sorted. Older responses that predate the field omit it. */
  tags?: string[]
  /** Author-only (issue #282): present when viewing one's own post. */
  status?: PostClassificationStatus
  hidden?: boolean
  hidden_reason?: string
  reason_code?: string | null
  appealable?: boolean
}

/** Response of editPost (issue #462): the caption as saved. */
export interface EditPostResponse {
  caption: string
  edited_time: string | null
  tags: string[]
}

/** Response of editComment (issue #462): the comment as saved. */
export interface EditCommentResponse {
  body: string
  body_formatting: CommentFormatSpan[] | null
  edited_time: string | null
}

/** An attempt to swap a post's photo for the uncompressed original (issue
 * #651). `pending` while it is being checked; any other status means it didn't
 * go through and the post kept its photo. */
export interface ImageReplacement {
  status: 'pending' | 'different_photo' | 'rejected' | 'failed'
  /** Ready to show the author. */
  message: string
}

/** Response of replacePostImage; null means the original is already in place. */
export interface ReplacePostImageResponse {
  image_replacement: ImageReplacement | null
}

/** Response of setPostAudience/setCommentAudience (issue #650). */
export interface SetAudienceResponse {
  audience: PostAudience
}

/** Response of lockComments/unlockComments (issue #492). */
export interface SetCommentsDisabledResponse {
  comments_disabled: boolean
}

export interface CommentOnPostResponse {
  comment_thread_identifier: string
  comment_identifier: string
}

export interface ReplyResponse {
  comment_identifier: string
}

export interface CommentThreadRef {
  comment_thread_identifier: string
}

export interface Comment extends AuthorAvatarFields {
  comment_identifier: string
  body: string
  /** Inline formatting spans over `body` (issue #318). Absent/null = plain. */
  body_formatting?: CommentFormatSpan[] | null
  /** Who may see this comment (issue #445). Omitted means 'public'. */
  audience?: PostAudience
  author_username: string
  creation_time: string
  updated_time: string
  /** ISO-8601 timestamp of the author's last edit (issue #462); null/absent
   * when it was never edited. */
  edited_time?: string | null
  comment_likes: number
  /** Whether the requesting user has liked this comment. */
  is_liked?: boolean
  /** Whether the requesting user has an active report against this comment. */
  is_reported?: boolean
  /** The requesting user's own report reason, so a retract dialog can show it
   * pre-populated (issue #176). Null/absent when they haven't reported it. */
  report_reason?: string | null
}

export interface UserSearchResult extends AuthorAvatarFields {
  username: string
  identity_is_verified: boolean
}

/** One row of the Top profiles scoreboard (issue #588): an account and how
 * many followers the viewer can see it has, matching its profile page. */
export interface TopProfile extends UserSearchResult {
  follower_count: number
}

/** One incoming follow request (issue #96): the requester plus the request's
 * id, which is the keyset cursor for the next page (`?after=<request_id>`). */
export interface FollowRequestRow extends UserSearchResult {
  request_id: number
}

/**
 * The part of a profile that is about the profile's owner rather than about
 * whoever is looking: what `GET /public/profiles/<username>/details/` serves for
 * a shared profile link opened by someone with no account (issue #510). The
 * signed-in `ProfileDetails` extends it with the viewer's relationship and the
 * owner-only photo-review state.
 */
export interface PublicProfileDetails {
  username: string
  post_count: number
  follower_count: number
  following_count: number
  identity_is_verified: boolean
  /** The user's approved profile photo (compressed) with a full-resolution
   * fallback, or null when they have none. Shown to everyone. */
  profile_image_url?: string | null
  profile_image_original_url?: string | null
  /** BlurHash of that photo (issue #460), rendered as a blurred preview while it
   * loads. Null when there is no photo (or the viewer is blocked by them). */
  profile_image_blurhash?: string | null
  /**
   * Public join number (#198) — the member's "I'm #n on the app!" position,
   * shown on every profile. Null for accounts a backfill hasn't numbered yet.
   */
  membership_number: number | null
  /** The user's free-text bio (#380), already moderated on write and shown to
   * everyone. Empty string when they have not set one. */
  bio: string
  /** The user's mood (#628) — a preset or moderated free text, shown next to
   * their name. Empty string when unset; absent on older backends. */
  mood?: string
  /** Private account (issue #96): only approved followers see its posts and
   * counts. The counts above are zeroed for anyone else, so clients hide them
   * rather than show zeros. Absent on older backends (treated as public). */
  is_private?: boolean
}

export interface ProfileDetails extends PublicProfileDetails {
  is_following: boolean
  /** The viewer's relationship category for this user (issue #392); null when
   * not following. Absent on older backends. */
  follow_category?: FollowCategory | null
  is_blocked: boolean
  /** The viewer has asked to follow this private account and is waiting on
   * an answer (issue #96). Absent on older backends. */
  follow_request_pending?: boolean
  /** Owner-only: incoming follow requests awaiting a decision (issue #96). */
  follow_request_count?: number
  is_adult: boolean
  /** Owner-only: the moderation state of a photo still under review (or the
   * last rejected upload). Present only when viewing your own profile, so your
   * client can show a "reviewing" / "not approved" affordance; never returned
   * for other users. */
  profile_image_status?: ProfileImageStatus
  profile_image_reason_code?: string | null
  pending_profile_image_url?: string | null
  /** Whether the viewer has a standing report of this account, and their
   * reason (issue #602). Absent on your own profile and on older backends. */
  is_reported?: boolean
  report_reason?: string | null
}

// ---------------------------------------------------------------------------
// Appeals (backend/user_system/views.py appeal endpoints)
// ---------------------------------------------------------------------------

/** What a content appeal can target in-app. Ban appeals go via email. */
export type AppealTargetType = 'post' | 'comment'

/** One of the signed-in user's hidden posts. */
export interface HiddenPost {
  post_identifier: string
  /** Null for a text-only post (#307). */
  image_url: string | null
  caption: string
  /** Whole-caption font key (issue #318); absent/`default` renders normally. */
  caption_font?: CaptionFont
  /** Whole-tile background color key (issue #318); absent/`default` is normal. */
  background_color?: BackgroundColor
  /** Why it was hidden: 'classifier', 'reports', or '' (unspecified). */
  hidden_reason: string
  creation_time: string
  /** True once an appeal has been filed for it (it can only be appealed once). */
  has_appeal: boolean
}

/** One of the signed-in user's hidden comments. */
export interface HiddenComment {
  comment_identifier: string
  body: string
  /** Inline formatting spans over `body` (issue #318). Absent/null = plain. */
  body_formatting?: CommentFormatSpan[] | null
  hidden_reason: string
  creation_time: string
  has_appeal: boolean
}

/** An appeal the signed-in user has filed, with its current status. */
export interface MyAppeal {
  appeal_identifier: string
  /** 'post' | 'comment' | 'ban', or null once a resolved target was removed. */
  target_type: AppealTargetType | 'ban' | null
  target_identifier: string | null
  /** 'pending' | 'approved' | 'denied'. */
  status: string
  reason: string
  /** Snapshot of the appealed content, kept when the target was removed. */
  content_snapshot: string | null
  resolution_note: string | null
  creation_time: string
  resolved_time: string | null
}

export interface SubmitAppealRequest {
  target_type: AppealTargetType
  target_identifier: string
  reason: string
}

export interface SubmitAppealResponse {
  appeal_identifier: string
}
