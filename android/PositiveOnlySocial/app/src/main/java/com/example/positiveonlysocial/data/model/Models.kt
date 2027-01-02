package com.example.positiveonlysocial.data.model

import com.google.gson.JsonObject
import com.google.gson.annotations.SerializedName
import java.util.Date

// --- Authentication DTOs ---

data class RegisterRequest(
    val username: String,
    val email: String,
    val password: String,
    @SerializedName("remember_me") val rememberMe: String,
    val ip: String,
    @SerializedName("date_of_birth") val dateOfBirth: String,
    // Positive interest picks collected during sign-up (issues #446/#35).
    // Nullable so Gson omits them when absent; the backend skips empty picks.
    @SerializedName("interest_categories") val interestCategories: List<String>? = null,
    @SerializedName("interest_freeform") val interestFreeform: List<String>? = null,
    // The user agreed to the privacy policy and terms before submitting; the
    // backend records when, and which version. Nullable so Gson omits it.
    @SerializedName("accepted_policies") val acceptedPolicies: Boolean? = null,
    // The version (Constants.POLICY_VERSION) of the policies the user was shown.
    @SerializedName("policy_version") val policyVersion: String? = null,
    // DependencyProvider.installId(). Nullable so Gson omits it when there is none.
    @SerializedName("device_id") val deviceId: String? = null
)

data class IdentityVerificationRequest(
    @SerializedName("date_of_birth") val dateOfBirth: String
)

data class AuthResponse(
    @SerializedName("session_management_token") val sessionToken: String,
    val username: String?,
    @SerializedName("user_id") val userId: String?,
    @SerializedName("series_identifier") val seriesIdentifier: String?,
    @SerializedName("login_cookie_token") val loginCookieToken: String?,
    // The new member's sequential join number, returned by register (issue
    // #198). Nullable/defaulted since only registration carries it.
    @SerializedName("membership_number") val membershipNumber: Int? = null
)

data class LoginRequest(
    @SerializedName("username_or_email") val usernameOrEmail: String,
    val password: String,
    @SerializedName("remember_me") val rememberMe: String,
    val ip: String,
    // DependencyProvider.installId(). Nullable so Gson omits it when there is none.
    @SerializedName("device_id") val deviceId: String? = null
)

// --- Two-Factor Authentication DTOs (issue #348) ---

/**
 * The login response, which is one of two shapes: a session (same fields as
 * AuthResponse) for ordinary accounts, or — when the account has two-factor
 * authentication enabled — `twoFactorRequired` plus a short-lived
 * `challengeToken` to exchange at login/2fa/. Every field is nullable so Gson
 * can decode either shape safely.
 */
data class LoginResponse(
    @SerializedName("two_factor_required") val twoFactorRequired: Boolean = false,
    @SerializedName("challenge_token") val challengeToken: String? = null,
    @SerializedName("session_management_token") val sessionToken: String? = null,
    val username: String? = null,
    @SerializedName("user_id") val userId: String? = null,
    @SerializedName("series_identifier") val seriesIdentifier: String? = null,
    @SerializedName("login_cookie_token") val loginCookieToken: String? = null,
    // Only sent by login/google/ (issue #10): whether that sign-in created the
    // account rather than logging in to an existing one, and the new member's
    // join number. Nullable like everything else here — Gson ignores Kotlin
    // defaults for absent JSON, so a non-null field would decode to null anyway.
    @SerializedName("created_account") val createdAccount: Boolean? = null,
    @SerializedName("membership_number") val membershipNumber: Int? = null
)

/**
 * A passkey as Settings lists it (issue #694). Passkey options and credentials
 * are the WebAuthn spec's own JSON and pass between the backend and Credential
 * Manager untouched, hence the [JsonObject]s below.
 */
data class Passkey(
    @SerializedName("passkey_id") val passkeyId: String,
    val name: String,
    @SerializedName("creation_time") val creationTime: String? = null,
    @SerializedName("last_used_time") val lastUsedTime: String? = null
)

/** `GET passkeys/`: the list, and what adding one will ask for. */
data class PasskeysResponse(
    val passkeys: List<Passkey>,
    @SerializedName("has_password") val hasPassword: Boolean,
    @SerializedName("totp_enabled") val totpEnabled: Boolean
)

data class PasskeyGoogleNonceResponse(val nonce: String)

data class PasskeyOptionsResponse(
    @SerializedName("public_key") val publicKey: JsonObject
)

data class PasskeyLoginRequest(
    val credential: JsonObject,
    @SerializedName("remember_me") val rememberMe: String,
    // DependencyProvider.installId(). Nullable so Gson omits it when there is none.
    @SerializedName("device_id") val deviceId: String? = null
)

/**
 * Proof that the owner is asking: the password, or a fresh Google ID token for
 * an account without one (carrying a nonce from `passkeys/google-nonce/`), plus exactly one of the codes when two-factor is on.
 * Gson omits a null field, so only what applies is sent.
 */
data class StartAddingPasskeyRequest(
    val password: String? = null,
    @SerializedName("id_token") val idToken: String? = null,
    @SerializedName("totp_code") val totpCode: String? = null,
    @SerializedName("recovery_code") val recoveryCode: String? = null
)

data class FinishAddingPasskeyRequest(
    val credential: JsonObject,
    val name: String
)

data class AddPasskeyResponse(val passkey: Passkey)

/**
 * Google sign-in (issue #10). `idToken` is what Credential Manager hands back;
 * the backend verifies it against Google's public keys and exchanges it for an
 * ordinary session.
 */
data class GoogleLoginRequest(
    @SerializedName("id_token") val idToken: String,
    @SerializedName("remember_me") val rememberMe: String,
    val ip: String,
    // The user agreed to the privacy policy and terms. The backend refuses to
    // create an account without it, answering `policy_acceptance_required`, so
    // the login screen asks and retries with the same token. Nullable so Gson
    // omits it on a plain sign-in.
    @SerializedName("accepted_policies") val acceptedPolicies: Boolean? = null,
    // The version (Constants.POLICY_VERSION) of the policies the user was shown.
    @SerializedName("policy_version") val policyVersion: String? = null,
    // DependencyProvider.installId(). Nullable so Gson omits it when there is none.
    @SerializedName("device_id") val deviceId: String? = null
)

/** Second login step: exactly one of totpCode / recoveryCode is set (Gson omits nulls). */
data class LoginTwoFactorRequest(
    @SerializedName("challenge_token") val challengeToken: String,
    @SerializedName("totp_code") val totpCode: String? = null,
    @SerializedName("recovery_code") val recoveryCode: String? = null,
    // DependencyProvider.installId(). Nullable so Gson omits it when there is none.
    @SerializedName("device_id") val deviceId: String? = null
)

data class TotpSetupResponse(
    // Base32 TOTP secret, for manual entry into an authenticator app.
    @SerializedName("totp_secret") val totpSecret: String,
    // otpauth:// provisioning URI, rendered as a QR code for scanning.
    @SerializedName("otpauth_uri") val otpauthUri: String
)

/**
 * Confirming requires the password as well as the code: a stolen session alone
 * must not be able to bind an attacker's authenticator, which would hand them
 * the recovery codes and lock the real owner out for good.
 */
data class ConfirmTotpRequest(
    @SerializedName("password") val password: String,
    @SerializedName("totp_code") val totpCode: String
)

data class ConfirmTotpResponse(
    @SerializedName("totp_enabled") val totpEnabled: Boolean,
    // Single-use recovery codes, shown exactly once at enrollment.
    @SerializedName("recovery_codes") val recoveryCodes: List<String>
)

/** Disabling requires the password plus exactly one of the two code kinds. */
data class DisableTotpRequest(
    val password: String,
    @SerializedName("totp_code") val totpCode: String? = null,
    @SerializedName("recovery_code") val recoveryCode: String? = null
)

data class DisableTotpResponse(
    @SerializedName("totp_enabled") val totpEnabled: Boolean
)

/**
 * One place the account is signed in, from `GET /me/devices/` (issue #699).
 * [deviceName] is ready to show, e.g. "Chrome on macOS"; [ip] and the times
 * (ISO) are null when the backend doesn't know them.
 */
data class SignedInDevice(
    @SerializedName("device_identifier") val deviceIdentifier: String,
    @SerializedName("device_name") val deviceName: String,
    @SerializedName("ip") val ip: String?,
    @SerializedName("login_time") val loginTime: String?,
    @SerializedName("last_active_time") val lastActiveTime: String?,
    @SerializedName("is_current") val isCurrent: Boolean
)

data class SignedInDevicesResponse(
    @SerializedName("devices") val devices: List<SignedInDevice>
)

/** The signed-in account's own contact details, from `GET /me/` (issue #197/#194). */
data class CurrentUserResponse(
    @SerializedName("username") val username: String,
    @SerializedName("email") val email: String,
    // The private account setting (issue #96), shown as a Settings toggle.
    // Nullable so a response from an older backend still parses.
    @SerializedName("is_private") val isPrivate: Boolean? = null,
    // Changing the username or email (issue #594): an address waiting on its
    // confirmation link, whether the account has a password to re-enter (a
    // Google-only account confirms with Google instead), and when the next
    // rename is allowed (ISO time; null when it is now). All nullable so an
    // older backend's response still parses; `hasPassword == null` is how the
    // client tells the feature isn't there.
    @SerializedName("pending_email") val pendingEmail: String? = null,
    @SerializedName("has_password") val hasPassword: Boolean? = null,
    @SerializedName("next_username_change_time") val nextUsernameChangeTime: String? = null,
    // The policy version the user last accepted (issue #620); null when
    // nothing is on record or the backend predates it.
    @SerializedName("policies_accepted_version") val policiesAcceptedVersion: String? = null,
    // The name this account gave up that is still held for it, and until when
    // (ISO time); both null when there is none (issue #594).
    @SerializedName("former_username") val formerUsername: String? = null,
    @SerializedName("former_username_held_until") val formerUsernameHeldUntil: String? = null
)

/** `POST me/username/` (issue #594). */
data class ChangeUsernameRequest(
    @SerializedName("username") val username: String
)

data class ChangeUsernameResponse(
    @SerializedName("username") val username: String,
    @SerializedName("next_username_change_time") val nextUsernameChangeTime: String? = null,
    // The name this account gave up that is still reserved for it, and until
    // when (ISO time). Content under exactly that name counts as the user's own
    // only until then.
    @SerializedName("former_username") val formerUsername: String? = null,
    @SerializedName("former_username_held_until") val formerUsernameHeldUntil: String? = null
)

/**
 * `POST me/email/` (issue #594): the new address plus proof that the owner is
 * asking — the password, or for a Google-only account a fresh Google ID token.
 * Gson omits a null field, so only the one in use is sent.
 */
data class RequestEmailChangeRequest(
    @SerializedName("email") val email: String,
    @SerializedName("password") val password: String? = null,
    @SerializedName("id_token") val idToken: String? = null
)

data class RequestEmailChangeResponse(
    @SerializedName("pending_email") val pendingEmail: String
)

/** POST policies/accept/: the user accepted the privacy policy re-accept prompt (issue #620). */
data class AcceptPoliciesRequest(
    // The version (Constants.POLICY_VERSION) of the policies the user was shown.
    @SerializedName("policy_version") val policyVersion: String
)

data class AcceptPoliciesResponse(
    @SerializedName("policies_accepted_version") val policiesAcceptedVersion: String?
)

/**
 * Changing the password requires the current password as well as the session,
 * mirroring the backend (issue #197): a stolen session alone must not be able to
 * change it. On success the backend evicts the account's other sessions.
 */
data class ChangePasswordRequest(
    @SerializedName("password") val password: String,
    @SerializedName("new_password") val newPassword: String
)

data class TokenRefreshRequest(
    @SerializedName("session_management_token") val sessionToken: String,
    @SerializedName("series_identifier") val seriesIdentifier: String,
    @SerializedName("login_cookie_token") val loginCookieToken: String,
    val ip: String,
    // DependencyProvider.installId(). Nullable so Gson omits it when there is none.
    @SerializedName("device_id") val deviceId: String? = null
)

data class TokenRefreshResponse(
    @SerializedName("login_cookie_token") val newLoginCookieToken: String,
    @SerializedName("session_management_token") val newSessionToken: String
)

// --- Password Reset DTOs ---

data class ResetRequest(
    @SerializedName("username_or_email") val usernameOrEmail: String
)

data class VerificationRequest(
    @SerializedName("username_or_email") val usernameOrEmail: String,
    @SerializedName("verification_token") val verificationToken: String
)

data class PasswordResetSubmitRequest(
    val username: String,
    val email: String,
    val password: String,
    @SerializedName("reset_token") val resetToken: String
)

data class VerifyResetResponse(
    val message: String?,
    val error: String?,
    @SerializedName("reset_token") val resetToken: String?
)

// --- Email Verification DTOs ---

data class VerifyEmailRequest(
    @SerializedName("verification_token") val verificationToken: String
)

data class ResendVerificationEmailRequest(
    @SerializedName("username_or_email") val usernameOrEmail: String
)

// --- Post DTOs ---

/**
 * One inline-formatting span over a comment's plain `body` (issue #318).
 * Offsets are UTF-16 code-unit indices (matching Kotlin/JS string indexing and
 * the backend contract): `0 <= start < end <= body.length`. Spans are sorted
 * and non-overlapping. The plain `body` is never modified — formatting is
 * separate metadata, so moderation still classifies plain text.
 */
data class CommentFormatSpan(
    val start: Int,
    val end: Int,
    val bold: Boolean = false,
    val italic: Boolean = false,
    // One of "small", "normal", "large", "xlarge".
    val size: String = "normal"
)

data class CreatePostRequest(
    // Null for a text-only post (#307); Gson omits null fields from the body.
    @SerializedName("image_url") val imageUrl: String? = null,
    val caption: String,
    // Who may see the post (issue #392). Null defaults to public on the
    // backend; Gson omits it from the body when null.
    val audience: String? = null,
    // Whole-caption font + whole-tile background color keys (issue #318).
    @SerializedName("caption_font") val captionFont: String = "default",
    @SerializedName("background_color") val backgroundColor: String = "default",
    // Turns off commenting from the moment the post is created (issue #492).
    // False (the historical default) keeps comments allowed.
    @SerializedName("comments_disabled") val commentsDisabled: Boolean = false,
    // The uploaded image is the author's original, which uses one of their
    // slots (issue #651).
    val uncompressed: Boolean = false,
    // That original's hash, whichever version was uploaded, so it can be
    // recognized later. Gson omits it when null.
    @SerializedName("image_sha256") val imageSha256: String? = null
)

/** The caller's uncompressed photo allowance (issue #651). */
data class UncompressedQuota(
    @SerializedName("uncompressed_images_used") val used: Int,
    @SerializedName("uncompressed_image_limit") val limit: Int,
    // The largest file accepted.
    @SerializedName("max_uncompressed_image_bytes") val maxBytes: Long
) {
    val remaining: Int get() = maxOf(0, limit - used)
}

data class CreatePostResponse(
    @SerializedName("post_identifier") val postIdentifier: String,
    // "pending" on current backends: classification runs asynchronously
    // (issue #282) and the outcome is reconciled via getPostStatus or a grid
    // refresh. Null on older backends, which classified inline.
    val status: String? = null,
    // True when the post was created hidden — pending classification on
    // current backends, or hidden pending appeal on older inline-classifying
    // ones.
    val hidden: Boolean = false,
    @SerializedName("hidden_reason") val hiddenReason: String? = null,
    // Whether comments were disabled for this post at creation (issue #492).
    // Nullable because Gson ignores Kotlin defaults for absent JSON.
    @SerializedName("comments_disabled") val commentsDisabled: Boolean? = false,
    val message: String? = null
)

/** Response of lockComments/unlockComments (issue #492). */
data class SetCommentsDisabledResponse(
    @SerializedName("comments_disabled") val commentsDisabled: Boolean
)

/**
 * Response of the author-only post-status endpoint (issue #282): "pending",
 * "approved", "rejected", or "rejected_final", with a user-facing message for
 * the non-approved states.
 */
data class PostStatusResponse(
    @SerializedName("post_identifier") val postIdentifier: String,
    val status: String,
    @SerializedName("reason_code") val reasonCode: String? = null,
    val appealable: Boolean = false,
    val hidden: Boolean = false,
    @SerializedName("hidden_reason") val hiddenReason: String? = null,
    val message: String? = null
)

data class CreateUploadUrlResponse(
    // Short-lived presigned S3 PUT URL to send the JPEG bytes to.
    @SerializedName("upload_url") val uploadUrl: String,
    // The canonical object URL (no signing query) to pass to makePost.
    @SerializedName("image_url") val imageUrl: String
)

data class ReportRequest(
    val reason: String
)

// Renamed from PostDto to Post to match Swift
data class Post(
    @SerializedName("post_identifier") val postIdentifier: String,
    // Null for a text-only post (#307), which renders as a caption tile.
    @SerializedName("image_url") val imageUrl: String? = null,
    val caption: String,
    @SerializedName("author_username") val authorUsername: String,
    // The like count, and whether the current user has liked / reported this post
    // (plus their own report reason, so the retract dialog can show it
    // pre-populated — issue #176).
    //
    // The post-details endpoint has always returned these; the three post-listing
    // endpoints (feed, followed feed, a user's posts) now return them too, so a
    // post can be liked, reported, un-reported and deleted straight from a list
    // (issue #267). They stay nullable/defaulted so a response from an older
    // server, which omits them, still parses.
    @SerializedName("post_likes") val likeCount: Int? = 0,
    @SerializedName("is_liked") val isLiked: Boolean = false,
    @SerializedName("is_reported") val isReported: Boolean = false,
    @SerializedName("report_reason") val reportReason: String? = null,
    // How many comments on this post are visible to the viewer. Shown on the feed
    // rows, where tapping it opens the post (issue #249). Defaults to 0 for
    // responses that predate the field.
    @SerializedName("comment_count") val commentCount: Int? = 0,
    // The full-resolution original image URL, used as a fallback when the
    // compressed `imageUrl` fails to load. The compressed copy is produced by an
    // async Lambda, so a just-posted (or recently hidden-pending-appeal) image may
    // not exist in the compressed bucket yet; without this fallback those grid
    // tiles render as empty black boxes until the user re-logs in (issues #252/#254).
    // Feed/details endpoints that predate the field omit it, so it defaults to null.
    @SerializedName("original_image_url") val originalImageUrl: String? = null,
    // When the post was created (ISO-8601 from the real backend, epoch-millis
    // from the stub — see parseBackendDate). Returned by the post-details
    // endpoint and, since issue #249, by the post-listing endpoints too, so the
    // feed rows can show how long ago a post was made. Null for responses that
    // predate the field, in which case the label is simply omitted.
    @SerializedName("creation_time") val creationTime: String? = null,
    // Author-only classification state (issue #282): present on the viewer's
    // own posts so grids can render pending/rejected states. Other users'
    // posts never carry these (their pending/hidden posts are filtered out
    // server-side entirely). One of "pending", "approved", "rejected",
    // "rejected_final"; null on older backends or others' posts.
    val status: String? = null,
    val hidden: Boolean? = null,
    @SerializedName("hidden_reason") val hiddenReason: String? = null,
    val appealable: Boolean? = null,
    // The author's approved profile photo (issue #7), threaded next to
    // author_username through every list/detail payload. Compressed variant with
    // a full-resolution fallback, mirroring image_url/original_image_url; both
    // null when the author has no approved photo, and absent (defaulting to null)
    // on responses that predate the field.
    @SerializedName("author_profile_image_url") val authorProfileImageUrl: String? = null,
    @SerializedName("author_profile_image_original_url") val authorProfileImageOriginalUrl: String? = null,
    // Whole-caption font + whole-tile background color keys (issue #318). At the
    // end of the list so existing positional constructions are unaffected.
    // Nullable because Gson does not apply Kotlin default values for absent JSON
    // fields (an older response omitting them yields null); the render layer
    // treats null as "default".
    @SerializedName("caption_font") val captionFont: String? = null,
    @SerializedName("background_color") val backgroundColor: String? = null,
    // Hashtags parsed from the caption (issue #379), normalized to lowercase and
    // sorted. Nullable because Gson does not apply Kotlin default values for
    // absent JSON fields (an older response omitting them yields null, not an
    // empty list) — same as captionFont/backgroundColor above. Read via
    // `tags.orEmpty()`. At the end of the list so positional constructions in
    // tests keep compiling.
    @SerializedName("tags") val tags: List<String>? = null,
    // Who may see the post (issue #392): "public", "following", "friends",
    // "family". Nullable so a response that predates it still parses (Gson
    // ignores Kotlin defaults for absent JSON), treated as public. Appended last
    // so positional constructions are unaffected.
    val audience: String? = null,
    // Whether the viewer has saved this post (issue #193/#412), so a row can
    // offer Save/Unsave in place. Nullable because Gson ignores Kotlin defaults
    // for absent JSON (an older response omitting it yields null); read as
    // `isSaved == true`. Appended last so positional constructions are unaffected.
    @SerializedName("is_saved") val isSaved: Boolean? = false,
    // A BlurHash string (issue #387) decoded into a blurred placeholder shown
    // while the image loads, so a grid tile is a soft blur of the real photo
    // instead of a black box. Nullable because Gson ignores Kotlin defaults for
    // absent JSON (older backends and text-only posts omit it → null). Appended
    // last so positional constructions are unaffected.
    @SerializedName("image_blurhash") val blurHash: String? = null,
    // The author avatar's BlurHash (issue #460) — the profile counterpart of
    // blurHash above, decoded into a blurred preview shown while the avatar
    // loads. Nullable for the same Gson reason (absent on older backends and
    // when the author has no photo). Appended last.
    @SerializedName("author_profile_image_blurhash") val authorProfileImageBlurHash: String? = null,
    // Whether the author has turned off commenting on this post (issue #492),
    // either at creation or afterward via lockComments/unlockComments.
    // Nullable because Gson ignores Kotlin defaults for absent JSON (an older
    // response omitting it yields null); read as `commentsDisabled == true`.
    // Appended last so positional constructions are unaffected.
    @SerializedName("comments_disabled") val commentsDisabled: Boolean? = false,
    // When the author last edited the caption (issue #462); null if never, and
    // absent on older responses. Appended last so positional constructions are
    // unaffected.
    @SerializedName("edited_time") val editedTime: String? = null,
    // The author's mood (issue #628), shown beside their name. Nullable (Gson
    // ignores Kotlin defaults for absent JSON) and appended last.
    @SerializedName("author_mood") val authorMood: String? = null,
    // Whether the photo was kept uncompressed (issue #651), in which case
    // originalImageUrl is the author's original. Nullable because Gson ignores
    // Kotlin defaults for absent JSON; read as `isUncompressed == true`.
    // Appended last so positional constructions are unaffected.
    @SerializedName("is_uncompressed") val isUncompressed: Boolean? = false,
    // The latest attempt to swap the photo for the original (issue #651): being
    // checked, or why it didn't go through. Only on the author's own post page.
    @SerializedName("image_replacement") val imageReplacement: ImageReplacement? = null
)

// --- Swapping a post's photo for the original (issue #651) ---

/** An attempt to swap a post's photo for the uncompressed original. */
data class ImageReplacement(
    // "pending" while it is being checked. Any other value means it didn't go
    // through and the post kept its photo.
    val status: String,
    // Ready to show the author.
    val message: String
) {
    val isPending: Boolean get() = status == "pending"
}

/** This post with the photo, and any replacement of it, that [other] has. */
fun Post.withPhotoOf(other: Post) = copy(
    imageUrl = other.imageUrl,
    originalImageUrl = other.originalImageUrl,
    blurHash = other.blurHash,
    isUncompressed = other.isUncompressed,
    imageReplacement = other.imageReplacement
)

data class ReplacePostImageRequest(
    @SerializedName("image_url") val imageUrl: String,
    @SerializedName("image_sha256") val imageSha256: String
)

/** Null means the original is already in place. */
data class ReplacePostImageResponse(
    @SerializedName("image_replacement") val imageReplacement: ImageReplacement?
)

// --- Changing the audience (issue #650) ---

/** Values: "public"/"following"/"friends"/"family" ([PostAudience.value]). */
data class SetAudienceRequest(
    val audience: String
)

/** The audience as setPostAudience/setCommentAudience saved it. */
data class SetAudienceResponse(
    val audience: String
)

// --- Editing (issue #462) ---

data class EditPostRequest(
    val caption: String
)

/** The caption as editPost saved it, with its hashtags re-parsed. */
data class EditPostResponse(
    val caption: String,
    @SerializedName("edited_time") val editedTime: String? = null,
    val tags: List<String>? = null
)

data class EditCommentRequest(
    @SerializedName("comment_text") val commentText: String,
    // Null omits the field, which the backend reads as a plain comment.
    @SerializedName("body_formatting") val bodyFormatting: List<CommentFormatSpan>? = null
)

/** The comment as editComment saved it. */
data class EditCommentResponse(
    val body: String,
    @SerializedName("body_formatting") val bodyFormatting: List<CommentFormatSpan>? = null,
    @SerializedName("edited_time") val editedTime: String? = null
)

// --- Comment DTOs ---

data class CommentRequest(
    @SerializedName("comment_text") val commentText: String,
    // Inline formatting spans (issue #318); null omits the field from the body.
    @SerializedName("body_formatting") val bodyFormatting: List<CommentFormatSpan>? = null,
    // Who may see the comment (issue #445); null omits the field so the backend
    // defaults to public. Values: "public"/"following"/"friends"/"family".
    @SerializedName("audience") val audience: String? = null
)

data class CommentResponse(
    @SerializedName("comment_thread_identifier") val threadIdentifier: String? = null,
    @SerializedName("comment_identifier") val commentIdentifier: String
)

data class CommentThreadDto(
    @SerializedName("comment_thread_identifier") val threadIdentifier: String
)

data class CommentDto(
    @SerializedName("comment_identifier") val commentIdentifier: String,
    val body: String,
    @SerializedName("author_username") val authorUsername: String,
    @SerializedName("creation_time") val creationTime: String,
    @SerializedName("updated_time") val updatedTime: String,
    @SerializedName("comment_likes") val likeCount: Int,
    @SerializedName("is_liked") val isLiked: Boolean = false,
    // Whether the current user has an active report against this comment, plus
    // their own report reason for the pre-populated retract dialog (issue #176).
    @SerializedName("is_reported") val isReported: Boolean = false,
    @SerializedName("report_reason") val reportReason: String? = null,
    // The comment author's approved profile photo (issue #7), same
    // compressed→original convention as posts; null when they have no photo.
    @SerializedName("author_profile_image_url") val authorProfileImageUrl: String? = null,
    @SerializedName("author_profile_image_original_url") val authorProfileImageOriginalUrl: String? = null,
    // Inline formatting spans over `body` (issue #318); null = plain text. At
    // the end with a default so existing positional constructions are unaffected.
    @SerializedName("body_formatting") val bodyFormatting: List<CommentFormatSpan>? = null,
    // Who may see this comment (issue #445); null/absent is treated as public.
    // Nullable so responses that predate the field still deserialize (Gson
    // ignores Kotlin defaults for absent JSON).
    @SerializedName("audience") val audience: String? = null,
    // The comment author avatar's BlurHash (issue #460), shown blurred while the
    // avatar loads. Nullable (Gson ignores Kotlin defaults for absent JSON) and
    // appended last so positional constructions are unaffected.
    @SerializedName("author_profile_image_blurhash") val authorProfileImageBlurHash: String? = null,
    // When the author last edited it (issue #462); null if never. Appended last.
    @SerializedName("edited_time") val editedTime: String? = null,
    // The author's mood (issue #628), shown beside their name. Nullable (Gson
    // ignores Kotlin defaults for absent JSON) and appended last.
    @SerializedName("author_mood") val authorMood: String? = null
)

// --- User/Profile DTOs ---

// Renamed from UserSearchDto to User to match Swift
data class User(
    val username: String,
    @SerializedName("identity_is_verified") val identityIsVerified: Boolean,
    // The user's approved profile photo (issue #7), returned by search and the
    // blocked-users list so their avatar shows next to the name; null when they
    // have no approved photo, and absent on responses that predate the field.
    @SerializedName("author_profile_image_url") val authorProfileImageUrl: String? = null,
    @SerializedName("author_profile_image_original_url") val authorProfileImageOriginalUrl: String? = null,
    // That photo's BlurHash (issue #460), shown blurred while the avatar loads.
    @SerializedName("author_profile_image_blurhash") val authorProfileImageBlurHash: String? = null,
    // Present only on follow-request rows (issue #96): the request's id, the
    // keyset cursor for loading the next page.
    @SerializedName("request_id") val requestId: Long? = null
)

// Renamed from ProfileDto to ProfileDetailsResponse to match Swift
data class ProfileDetailsResponse(
    val username: String,
    @SerializedName("post_count") val postCount: Int,
    @SerializedName("follower_count") val followerCount: Int,
    @SerializedName("following_count") val followingCount: Int,
    @SerializedName("is_following") val isFollowing: Boolean,
    // The viewer's relationship category for this user (issue #392): one of
    // "following", "friend", "family", or null when not following. Nullable so
    // a response that predates it still parses.
    @SerializedName("follow_category") val followCategory: String? = null,
    @SerializedName("is_blocked") val isBlocked: Boolean = false,
    @SerializedName("identity_is_verified") val identityIsVerified: Boolean = false,
    @SerializedName("is_adult") val isAdult: Boolean = false,
    // The user's join number (issue #198), shown as "Member #N". Nullable so a
    // profile from a server that predates the field still deserializes.
    @SerializedName("membership_number") val membershipNumber: Int? = null,
    // The profile owner's approved photo (issue #7): compressed variant with a
    // full-resolution fallback, shown as the large header avatar and (for
    // others) everywhere their name appears. Null when there is no approved photo.
    @SerializedName("profile_image_url") val profileImageUrl: String? = null,
    @SerializedName("profile_image_original_url") val profileImageOriginalUrl: String? = null,
    // That photo's BlurHash (issue #460), shown blurred while the header avatar
    // loads. Null when there is no photo, on older backends, or for a requester
    // this profile has blocked.
    @SerializedName("profile_image_blurhash") val profileImageBlurHash: String? = null,
    // Owner-only moderation state, present only when viewing your own profile
    // (the backend omits these for everyone else). profileImageStatus is one of
    // "none"|"pending"|"approved"|"rejected"; pendingProfileImageUrl is the
    // not-yet-approved upload the owner previews immediately.
    @SerializedName("profile_image_status") val profileImageStatus: String? = null,
    @SerializedName("profile_image_reason_code") val profileImageReasonCode: String? = null,
    @SerializedName("pending_profile_image_url") val pendingProfileImageUrl: String? = null,
    // The user's free-text bio (issue #380), shown to everyone. Already moderated
    // on write, so it is safe to display. Nullable (like membershipNumber) so a
    // profile from a server that predates the field still deserializes — Gson
    // leaves a missing field null rather than applying a default; callers treat
    // null and "" the same ("no bio set").
    @SerializedName("bio") val bio: String? = null,
    // The user's mood (issue #628) — a preset or moderated free text, shown on
    // their profile. Nullable for the same Gson reason as bio; null and "" both
    // mean "no mood".
    @SerializedName("mood") val mood: String? = null,
    // Private account (issue #96): only approved followers see its posts and
    // counts. The counts above are zeroed for anyone else, so the screen hides
    // them rather than show zeros. Null on older backends (treated as public).
    @SerializedName("is_private") val isPrivate: Boolean? = null,
    // The viewer has asked to follow this private account and is waiting on an
    // answer (issue #96).
    @SerializedName("follow_request_pending") val followRequestPending: Boolean? = null,
    // Owner-only: incoming follow requests awaiting a decision (issue #96).
    @SerializedName("follow_request_count") val followRequestCount: Int? = null,
    // The viewer's own standing report of this account, and their reason
    // (issue #602). Absent on your own profile and on older backends.
    @SerializedName("is_reported") val isReported: Boolean? = null,
    @SerializedName("report_reason") val reportReason: String? = null
)

// --- Private accounts (issue #96) ---

data class SetAccountPrivacyRequest(
    @SerializedName("is_private") val isPrivate: Boolean
)

data class SetAccountPrivacyResponse(
    @SerializedName("is_private") val isPrivate: Boolean
)

// --- Profile Photo DTOs (issue #7) ---

/**
 * Sets the signed-in user's profile photo. The JPEG bytes are uploaded first
 * via the presigned post-image pipeline (createUploadUrl + ImageUploader), and
 * this carries the canonical object URL that flow returns.
 */
data class SetProfilePhotoRequest(
    @SerializedName("image_url") val imageUrl: String
)

/**
 * Response of `POST profile/photo/` (HTTP 202). The photo is classified
 * asynchronously, so this always reports the initial "pending" state; the
 * approved/rejected outcome is read back from a subsequent getProfileDetails.
 */
data class SetProfilePhotoResponse(
    @SerializedName("profile_image_status") val profileImageStatus: String,
    val message: String? = null
)

/** Response of `POST profile/photo/remove/` (HTTP 200): status returns to "none". */
data class RemoveProfilePhotoResponse(
    @SerializedName("profile_image_status") val profileImageStatus: String,
    val message: String? = null
)

// --- Bio DTOs (issue #380) ---

/** Sets (or clears, with an empty string) the signed-in user's bio. */
data class SetBioRequest(
    @SerializedName("bio") val bio: String
)

// --- Mood DTOs (issue #628) ---

/** Sets (or clears, with an empty string) the signed-in user's mood. */
data class SetMoodRequest(
    @SerializedName("mood") val mood: String
)

/**
 * Response of `POST profile/mood/` (HTTP 200): the stored mood ("" when
 * cleared). A free-form mood that is not positive is a 4xx and never stored.
 * Nullable so a body without the field cannot NPE (Gson bypasses defaults).
 */
data class SetMoodResponse(
    @SerializedName("mood") val mood: String? = null,
    val message: String? = null
)

// Body of POST devices/register/ — registers this device's FCM token for push
// (issues #342/#343). `platform` is always "android" from this client.
data class RegisterDeviceRequest(
    @SerializedName("platform") val platform: String,
    @SerializedName("token") val token: String
)

// One push type the user can toggle in Settings → Notifications (#342/#343).
// Fields are nullable because Gson ignores Kotlin defaults for absent JSON keys
// (see the other DTOs in this file); callers treat a null as its safe default.
// `parent` places the row in the preference tree (issue #444): null for the
// master switch, or from an older backend that sends no tree. `enabled` is the
// row's own setting; a push is delivered only when every ancestor is on too.
data class NotificationPreference(
    @SerializedName("type") val type: String? = null,
    @SerializedName("label") val label: String? = null,
    @SerializedName("enabled") val enabled: Boolean? = null,
    @SerializedName("parent") val parent: String? = null
)

/** A Settings → Notifications row with how deep it is indented. */
data class NotificationRow(val pref: NotificationPreference, val depth: Int)

/**
 * The toggles to show, in order (issue #444). The backend lists every parent
 * before its children; a row is indented under its parent and hidden while any
 * ancestor is off, since an off parent silences everything beneath it. A row
 * whose parent is missing shows at the top level.
 */
fun visibleNotificationRows(prefs: List<NotificationPreference>): List<NotificationRow> {
    val byType = prefs.filter { it.type != null }.associateBy { it.type }
    val shownDepth = mutableMapOf<String, Int>()
    val rows = mutableListOf<NotificationRow>()
    for (pref in prefs) {
        val type = pref.type ?: continue
        val parent = pref.parent?.let { byType[it] }
        var depth = 0
        if (parent != null) {
            val parentDepth = shownDepth[parent.type] ?: continue
            if (parent.enabled == false) continue
            depth = parentDepth + 1
        }
        shownDepth[type] = depth
        rows.add(NotificationRow(pref, depth))
    }
    return rows
}

data class NotificationPreferencesResponse(
    @SerializedName("preferences") val preferences: List<NotificationPreference>? = null
)

// Body of POST notifications/preferences/ — turn one type on or off.
data class SetNotificationPreferenceRequest(
    @SerializedName("type") val type: String,
    @SerializedName("enabled") val enabled: Boolean
)

/**
 * Response of `POST profile/bio/` (HTTP 200). The bio is moderated synchronously,
 * so this carries the stored bio directly (a non-positive bio is a 4xx and is
 * never stored); "" when cleared.
 */
data class SetBioResponse(
    @SerializedName("bio") val bio: String,
    val message: String? = null
)

// --- Positive interest tags (issues #446/#35) ---

/** One preset interest bucket the user can pick. slug/name are always present
 * in the vocabulary endpoint's response, so they are non-null. */
data class InterestOption(
    @SerializedName("slug") val slug: String,
    @SerializedName("name") val name: String
)

/** GET interests/options/. `options` nullable per the Gson-default rule; read
 * via `.orEmpty()`. */
data class InterestOptionsResponse(
    @SerializedName("options") val options: List<InterestOption>? = null
)

/** GET interests/ — the caller's current selection. */
data class InterestsResponse(
    @SerializedName("categories") val categories: List<String>? = null,
    @SerializedName("freeform") val freeform: List<String>? = null
)

/** A freeform term the classifier rejected, for inline display. */
data class RejectedInterest(
    @SerializedName("text") val text: String,
    @SerializedName("reason_code") val reasonCode: String? = null,
    @SerializedName("reason") val reason: String? = null
)

data class InterestFreeformResult(
    @SerializedName("accepted") val accepted: List<String>? = null,
    @SerializedName("rejected") val rejected: List<RejectedInterest>? = null
)

/** Full-replace: the complete desired interest state. */
data class SetInterestsRequest(
    @SerializedName("categories") val categories: List<String>,
    @SerializedName("freeform") val freeform: List<String>
)

data class SetInterestsResponse(
    @SerializedName("categories") val categories: List<String>? = null,
    @SerializedName("freeform") val freeform: InterestFreeformResult? = null,
    val message: String? = null
)

/**
 * The curated interest-bucket vocabulary and limits (issues #446/#35),
 * mirroring backend/user_system/constants.py. The backend's
 * GET interests/options/ is the source of truth at runtime; this local copy
 * backs the in-memory StatefulStubbedAPI and the picker's freeform helpers.
 */
object InterestVocabulary {
    val options: List<InterestOption> = listOf(
        InterestOption("nature", "Nature"),
        InterestOption("animals", "Animals"),
        InterestOption("sports", "Sports"),
        InterestOption("art", "Art"),
        InterestOption("music", "Music"),
        InterestOption("food", "Food"),
        InterestOption("travel", "Travel"),
        InterestOption("science", "Science"),
        InterestOption("technology", "Technology"),
        InterestOption("fitness", "Fitness"),
        InterestOption("family", "Family"),
        InterestOption("friends", "Friends"),
        InterestOption("humor", "Humor"),
        InterestOption("gratitude", "Gratitude"),
        InterestOption("kindness", "Kindness"),
        InterestOption("community", "Community"),
        InterestOption("learning", "Learning"),
        InterestOption("achievement", "Achievement"),
        InterestOption("faith", "Faith"),
        InterestOption("wellness", "Wellness"),
        InterestOption("outdoors", "Outdoors"),
        InterestOption("books", "Books"),
        InterestOption("gaming", "Gaming"),
        InterestOption("photography", "Photography"),
    )

    val slugs: Set<String> = options.map { it.slug }.toSet()

    const val MAX_FREEFORM_INTERESTS = 20
    const val MAX_FREEFORM_INTEREST_LENGTH = 100
    /** How much of a rejected (over-length) term the backend echoes back, so the
     * stub can bound it identically. Well above the length limit, so an elided
     * term still reads as clearly too long. */
    const val REJECTED_TEXT_ECHO_LIMIT = MAX_FREEFORM_INTEREST_LENGTH * 2

    /** Split a freeform entry (possibly comma-separated) into trimmed, non-empty
     * terms, deduped case-insensitively, preserving order. */
    fun parseFreeform(raw: String): List<String> {
        val out = mutableListOf<String>()
        val seen = mutableSetOf<String>()
        for (piece in raw.split(",")) {
            val term = piece.trim()
            if (term.isEmpty()) continue
            val key = term.lowercase()
            if (seen.contains(key)) continue
            seen.add(key)
            out.add(term)
        }
        return out
    }

    /** Deterministic keyword mapper mirroring the backend TESTING categorizer:
     * a bucket matches when its slug appears as a word in the text. */
    fun matchSlugs(text: String): List<String> {
        val words = text.lowercase().split(Regex("[^a-z0-9]+")).toSet()
        return options.map { it.slug }.filter { words.contains(it) }
    }
}

// Generic success/error response
data class GenericResponse(
    val message: String?,
    val error: String?,
    // Echoed by the follow / set-category endpoints (issue #392).
    @SerializedName("follow_category") val followCategory: String? = null,
    // Echoed by the follow endpoint (issue #96): true when the target is a
    // private account, so the call filed a follow request rather than following.
    @SerializedName("follow_request_pending") val followRequestPending: Boolean? = null
)

// --- Relationship categories & post audience (issue #392) ---

/**
 * Relationship category a follower assigns to someone they follow. Drives feed
 * filtering and post audience; a plain follow is [FOLLOWING]. Raw values match
 * the backend.
 */
enum class FollowCategory(val value: String, val displayName: String) {
    FOLLOWING("following", "Following"),
    FRIEND("friend", "Friend"),
    FAMILY("family", "Family");

    companion object {
        fun from(value: String?): FollowCategory =
            entries.firstOrNull { it.value == value } ?: FOLLOWING
    }
}

/**
 * Rolling window for the Top posts scoreboard (issue #558): posts created in the
 * last day / 7 days / 30 days / 365 days, ranked by likes. Values match the
 * backend's `period` query parameter.
 */
enum class TopPostPeriod(val value: String, val displayName: String) {
    DAY("day", "Today"),
    WEEK("week", "This week"),
    MONTH("month", "This month"),
    YEAR("year", "This year")
}

/**
 * Which scoreboard the Feed tab's Top segment shows: posts ranked by likes
 * (issue #558) or profiles ranked by followers (issue #588).
 */
enum class TopBoard(val displayName: String) {
    POSTS("Posts"),
    PROFILES("Profiles")
}

/**
 * One row of the Top profiles scoreboard (issue #588): an account and how many
 * followers the viewer can see it has, matching its profile page. Every field
 * but the username is nullable: Gson ignores Kotlin defaults for absent keys.
 */
data class TopProfile(
    val username: String,
    @SerializedName("identity_is_verified") val identityIsVerified: Boolean? = null,
    @SerializedName("author_profile_image_url") val authorProfileImageUrl: String? = null,
    @SerializedName("author_profile_image_original_url") val authorProfileImageOriginalUrl: String? = null,
    @SerializedName("author_profile_image_blurhash") val authorProfileImageBlurHash: String? = null,
    @SerializedName("follower_count") val followerCount: Int? = null
) {
    /** "1 follower" / "1,200 followers". */
    val followerCountLabel: String
        get() {
            val count = followerCount ?: 0
            val number = java.text.NumberFormat.getIntegerInstance().format(count)
            return if (count == 1) "$number follower" else "$number followers"
        }
}

/**
 * Who may see a post. Nested circles from broadest to closest; raw values match
 * the backend.
 */
enum class PostAudience(val value: String, val displayName: String, val hint: String) {
    PUBLIC("public", "Public", "Anyone can see this post"),
    FOLLOWING("following", "People I follow", "Everyone you follow"),
    FRIENDS("friends", "Friends", "Friends and family only"),
    FAMILY("family", "Family", "Family only");

    /** Short visible label for the author-only audience badge (issue #518).
     * [displayName] reads "People I follow" for the picker; the badge wants one
     * word next to the like count. */
    val badgeLabel: String
        get() = when (this) {
            PUBLIC -> "Public"
            FOLLOWING -> "Following"
            FRIENDS -> "Friends"
            FAMILY -> "Family"
        }

    /** What the badge announces, spelling out who is admitted. */
    val badgeDescription: String
        get() = when (this) {
            PUBLIC -> "Visible to anyone"
            FOLLOWING -> "Visible to people you follow"
            FRIENDS -> "Visible to friends and family"
            FAMILY -> "Visible to family only"
        }

    companion object {
        /** The tier for a raw backend value, or null when unknown/absent. */
        fun fromValue(value: String?): PostAudience? =
            entries.firstOrNull { it.value == value }

        /** The tier the audience badge (issue #518) shows for a raw backend
         * value. Null (older responses) or an unrecognised tier is public — the
         * backend's default and how it treats an omitted audience — so the badge
         * never comes up empty. */
        fun badgeTier(value: String?): PostAudience = fromValue(value) ?: PUBLIC
    }
}

// A CreatePostRequest body's audience, and a set-category request body.
data class SetCategoryRequest(
    val category: String
)

data class FollowRequest(
    // Null uses the backend's default "following" bucket (issue #392).
    val category: String? = null
)

/**
 * Represents the user's persisted session data.
 * Updated to match Swift's UserSession struct.
 */
data class UserSession(
    val sessionToken: String,
    val username: String,
    val userId: String,
    val isIdentityVerified: Boolean,
    // Kept for internal Android logic if needed, but nullable
    val seriesIdentifier: String? = null,
    val loginCookieToken: String? = null
)

/**
 * "Remember Me" tokens persisted to the keychain after a successful login so the
 * app can silently re-authenticate via the remember-me endpoint on next launch.
 *
 * The field names are part of the persisted (gson) format and are read back in
 * [com.example.positiveonlysocial.ui.auth.WelcomeScreen] — keep them in sync.
 */
data class RememberMeTokens(val seriesId: String, val cookieToken: String)

// --- View Data Models (Matching Swift) ---

data class PostDisplayData(
    val id: String, // postIdentifier
    // Null for a text-only post (#307).
    val imageURL: String?,
    val caption: String,
    val likeCount: Int,
    val authorUsername: String,
    // Caption font + background color keys (issue #318); "default" is normal.
    val captionFont: String = "default",
    val backgroundColor: String = "default"
)

data class CommentViewData(
    val id: String, // commentIdentifier
    val threadId: String, // commentThreadIdentifier
    val authorUsername: String,
    val body: String,
    val likeCount: Int,
    val isLiked: Boolean, // Whether the current user has liked this comment
    val createdDate: Date, // Using Date for now, might need conversion from String
    // Whether the current user has an active report against this comment, and
    // their reason so the retract dialog can pre-populate it (issue #176).
    val isReported: Boolean = false,
    val reportReason: String? = null,
    // The comment author's approved profile photo (issue #7), for the avatar in
    // the comment row; null when they have no photo.
    val authorProfileImageUrl: String? = null,
    val authorProfileImageOriginalUrl: String? = null,
    // Inline formatting spans over `body` (issue #318); null = plain text. At
    // the end with a default so existing positional constructions are unaffected.
    val formatting: List<CommentFormatSpan>? = null,
    // Who may see this comment (issue #445); null/"public" shows no scope badge.
    val audience: String? = null,
    // That avatar's BlurHash (issue #460), shown blurred while the photo loads.
    val authorProfileImageBlurHash: String? = null,
    // Whether the author changed it after posting (issue #462).
    val isEdited: Boolean = false,
    // When it was last edited, as the server sent it (issue #462) — what a
    // reload is compared against before it may replace an edit saved here.
    val editedTime: String? = null,
    // The author's mood (issue #628), shown beside their name; "" when none.
    val authorMood: String = ""
)

data class CommentThreadViewData(
    val id: String,
    val comments: List<CommentViewData>
) {
    /** Ids of the comments that have a later reply in this thread — every
     * comment but the last. Only these get a collapse control: there is nothing
     * below the last one to fold away (issue #537). */
    val commentIdsWithReplies: Set<String>
        get() = comments.dropLast(1).map { it.id }.toSet()
}
// =============================================================================
// APPEALS (backend appeal endpoints)
// =============================================================================

/** One of the signed-in user's hidden posts, from the appeals endpoint. */
data class HiddenPost(
    @SerializedName("post_identifier") val postIdentifier: String,
    // Null for a text-only post (#307).
    @SerializedName("image_url") val imageUrl: String? = null,
    val caption: String,
    @SerializedName("hidden_reason") val hiddenReason: String = "",
    @SerializedName("has_appeal") val hasAppeal: Boolean = false,
    // Caption font + background color keys (issue #318); nullable because Gson
    // does not apply Kotlin defaults for absent JSON fields. The render layer
    // treats null as "default".
    @SerializedName("caption_font") val captionFont: String? = null,
    @SerializedName("background_color") val backgroundColor: String? = null
)

/** One of the signed-in user's hidden comments. */
data class HiddenComment(
    @SerializedName("comment_identifier") val commentIdentifier: String,
    val body: String,
    @SerializedName("hidden_reason") val hiddenReason: String = "",
    @SerializedName("has_appeal") val hasAppeal: Boolean = false,
    // Inline formatting spans over `body` (issue #318); null = plain text.
    @SerializedName("body_formatting") val bodyFormatting: List<CommentFormatSpan>? = null
)

/** An appeal the signed-in user has filed, with its current status. */
data class MyAppeal(
    @SerializedName("appeal_identifier") val appealIdentifier: String,
    @SerializedName("target_type") val targetType: String?,
    val status: String,
    val reason: String,
    @SerializedName("content_snapshot") val contentSnapshot: String?,
    @SerializedName("resolution_note") val resolutionNote: String?
)

data class SubmitAppealRequest(
    @SerializedName("target_type") val targetType: String,
    @SerializedName("target_identifier") val targetIdentifier: String,
    val reason: String
)

data class SubmitAppealResponse(
    @SerializedName("appeal_identifier") val appealIdentifier: String
)
