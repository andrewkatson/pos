//
//  Models.swift
//  Vibes
//
//  Created by Andrew Katson on 10/7/25.
//

import Foundation

// MARK: - API Response Models

/// The actual data fields returned by the login/register endpoints.
/// Properties are optional since "remember me" tokens may not be present.
struct LoginResponseFields: Codable {
    let sessionManagementToken: String
    let username: String?
    let userId: String?
    let seriesIdentifier: String?
    let loginCookieToken: String?
    /// Only sent by login/google/ (issue #10): true when that sign-in created
    /// the account rather than logging in to an existing one. Optional, like
    /// every other field here, so a response without it still decodes.
    let createdAccount: Bool?
    /// The new member's join number, sent alongside `createdAccount`.
    let membershipNumber: Int?

    enum CodingKeys: String, CodingKey {
        case sessionManagementToken = "session_management_token"
        case username
        case userId = "user_id"
        case seriesIdentifier = "series_identifier"
        case loginCookieToken = "login_cookie_token"
        case createdAccount = "created_account"
        case membershipNumber = "membership_number"
    }

    /// Spelled out rather than left to the synthesized memberwise init so the
    /// Google-only fields can default to nil, and the mocks that build a plain
    /// login response don't have to mention them. Decoding is unaffected —
    /// `init(from:)` is still synthesized.
    init(
        sessionManagementToken: String,
        username: String?,
        userId: String?,
        seriesIdentifier: String?,
        loginCookieToken: String?,
        createdAccount: Bool? = nil,
        membershipNumber: Int? = nil
    ) {
        self.sessionManagementToken = sessionManagementToken
        self.username = username
        self.userId = userId
        self.seriesIdentifier = seriesIdentifier
        self.loginCookieToken = loginCookieToken
        self.createdAccount = createdAccount
        self.membershipNumber = membershipNumber
    }
}

/// Returned by login instead of a session when the account has two-factor
/// authentication enabled (issue #348). The challenge is exchanged (with a
/// TOTP or recovery code) for the real session at `login/2fa/` before it
/// expires a few minutes later.
struct TwoFactorRequiredFields: Codable {
    let twoFactorRequired: Bool
    let challengeToken: String

    enum CodingKeys: String, CodingKey {
        case twoFactorRequired = "two_factor_required"
        case challengeToken = "challenge_token"
    }
}

/// The response from starting TOTP enrollment: the shared secret (for manual
/// entry) and the otpauth:// provisioning URI (rendered as a QR code).
struct TotpSetupFields: Codable {
    let totpSecret: String
    let otpauthUri: String

    enum CodingKeys: String, CodingKey {
        case totpSecret = "totp_secret"
        case otpauthUri = "otpauth_uri"
    }
}

/// The response from confirming TOTP enrollment. The recovery codes are
/// single-use and shown exactly once.
struct ConfirmTotpFields: Codable {
    let totpEnabled: Bool
    let recoveryCodes: [String]

    enum CodingKeys: String, CodingKey {
        case totpEnabled = "totp_enabled"
        case recoveryCodes = "recovery_codes"
    }
}

/// The response from disabling two-factor authentication.
struct DisableTotpFields: Codable {
    let totpEnabled: Bool

    enum CodingKeys: String, CodingKey {
        case totpEnabled = "totp_enabled"
    }
}

/// One place the account is signed in, from GET /me/devices/ (issue #699).
struct SignedInDevice: Codable, Identifiable, Equatable {
    let id: String
    /// Ready to show, e.g. "Chrome on macOS" or "Vibes for iOS".
    let deviceName: String
    /// These three are nil when the backend doesn't know. The times are ISO.
    let ip: String?
    let loginTime: String?
    let lastActiveTime: String?
    let isCurrent: Bool

    enum CodingKeys: String, CodingKey {
        case id = "device_identifier"
        case deviceName = "device_name"
        case ip
        case loginTime = "login_time"
        case lastActiveTime = "last_active_time"
        case isCurrent = "is_current"
    }

    /// "Last active 3 hr ago · Signed in March 3, 2027 · 203.0.113.7", leaving
    /// out whatever isn't known.
    func details(now: Date = Date()) -> String {
        var parts: [String] = []
        if let lastActive = lastActiveTime.flatMap(RelativeTime.date(from:)) {
            parts.append("Last active \(RelativeTime.string(from: lastActive, now: now)) ago")
        }
        if let signedIn = loginTime.flatMap(RelativeTime.date(from:)) {
            parts.append("Signed in \(signedIn.formatted(date: .long, time: .omitted))")
        }
        if let ip { parts.append(ip) }
        return parts.joined(separator: " · ")
    }
}

struct SignedInDevicesResponse: Codable {
    let devices: [SignedInDevice]
}

/// A passkey as Settings lists it (issue #694).
struct Passkey: Codable, Identifiable, Equatable {
    let passkeyId: String
    let name: String
    let creationTime: String
    let lastUsedTime: String?

    var id: String { passkeyId }

    enum CodingKeys: String, CodingKey {
        case passkeyId = "passkey_id"
        case name
        case creationTime = "creation_time"
        case lastUsedTime = "last_used_time"
    }

    /// "Added Jan 2, 2027 · Last used Jan 5, 2027". A time that can't be read is left out.
    var details: String {
        func day(_ time: String?) -> String? {
            time.flatMap(RelativeTime.date(from:))?.formatted(date: .abbreviated, time: .omitted)
        }
        return [day(creationTime).map { "Added \($0)" }, day(lastUsedTime).map { "Last used \($0)" }]
            .compactMap { $0 }
            .joined(separator: " · ")
    }
}

/// GET passkeys/: the list, and what adding one will ask for.
struct PasskeyListFields: Codable {
    let passkeys: [Passkey]
    let hasPassword: Bool
    let totpEnabled: Bool

    enum CodingKeys: String, CodingKey {
        case passkeys
        case hasPassword = "has_password"
        case totpEnabled = "totp_enabled"
    }
}

/// The response from saving a new passkey.
struct AddPasskeyFields: Codable {
    let passkey: Passkey
}

/// The signed-in account's own username and registered email, from GET /me/
/// (issues #194/#197). Shown in the Settings "Contact Information" section.
struct CurrentUserFields: Codable {
    let username: String
    let email: String
    /// The private account setting (issue #96), shown as a Settings toggle.
    /// Optional so a response from an older backend still decodes.
    let isPrivate: Bool?
    /// Changing the username or email (issue #594): an address waiting on its
    /// confirmation link, whether the account has a password to re-enter (a
    /// Google-only account confirms with Google instead), and when the next
    /// rename is allowed (ISO time; nil when it is now). All optional so an
    /// older backend's response still decodes — `hasPassword` being nil is how
    /// the client tells that the feature isn't there.
    let pendingEmail: String?
    let hasPassword: Bool?
    let nextUsernameChangeTime: String?
    /// The policy version the user last accepted (issue #620); nil when
    /// nothing is on record or the backend predates it.
    let policiesAcceptedVersion: String?
    /// The name this account gave up that is still held for it, and until when
    /// (ISO time); both nil when there is none (issue #594). `var` with a
    /// default so existing memberwise callers (stubs, previews) still compile.
    var formerUsername: String? = nil
    var formerUsernameHeldUntil: String? = nil

    enum CodingKeys: String, CodingKey {
        case username
        case email
        case isPrivate = "is_private"
        case pendingEmail = "pending_email"
        case hasPassword = "has_password"
        case nextUsernameChangeTime = "next_username_change_time"
        case policiesAcceptedVersion = "policies_accepted_version"
        case formerUsername = "former_username"
        case formerUsernameHeldUntil = "former_username_held_until"
    }
}

/// `POST me/username/` (issue #594).
struct ChangeUsernameFields: Codable {
    let username: String
    let nextUsernameChangeTime: String?
    /// The name this account gave up that is still reserved for it, and until
    /// when (ISO time). Content under exactly that name counts as the user's
    /// own only until then.
    let formerUsername: String?
    let formerUsernameHeldUntil: String?

    enum CodingKeys: String, CodingKey {
        case username
        case nextUsernameChangeTime = "next_username_change_time"
        case formerUsername = "former_username"
        case formerUsernameHeldUntil = "former_username_held_until"
    }
}

/// `POST me/email/` (issue #594).
struct RequestEmailChangeFields: Codable {
    let pendingEmail: String

    enum CodingKeys: String, CodingKey {
        case pendingEmail = "pending_email"
    }
}

/// The follow endpoint's reply (issue #96). `followRequestPending` is true when
/// the target is a private account, so the call filed a request instead of
/// following; nil on older backends, which only ever follow outright.
struct FollowResponse: Codable {
    var followRequestPending: Bool? = nil

    enum CodingKeys: String, CodingKey {
        case followRequestPending = "follow_request_pending"
    }
}

// Represents a single post in the user's grid.
// Conforms to Identifiable and Hashable to be used in grids and lists.
struct Post: Codable, Identifiable, Hashable {
    var id: String { postIdentifier }
    let postIdentifier: String
    /// Nil for a text-only post (#307), which renders as a caption tile.
    let imageUrl: String?
    /// The full-resolution original image URL, used as a fallback when the
    /// compressed `imageUrl` fails to load. The compressed copy is produced by
    /// an async Lambda, so a just-posted (or recently hidden-pending-appeal)
    /// image may not exist in the compressed bucket yet — without this fallback
    /// those grid tiles render as empty grey boxes until the user re-logs in.
    /// Optional for backward compatibility with responses that predate the field.
    let originalImageUrl: String?
    /// A BlurHash string (issue #387) decoded into a blurred placeholder shown
    /// while the image loads, so a grid tile is a soft blur of the real photo
    /// rather than a grey square. Nil for text-only posts, until the async
    /// classification worker has computed it, and on older backends.
    let blurHash: String?
    let caption: String
    /// Whole-caption font + whole-tile background color keys (issue #318).
    /// "default" reproduces the original rendering. Defaulted on decode so
    /// responses that predate the fields still decode.
    var captionFont: String = "default"
    var backgroundColor: String = "default"
    let authorUsername: String
    /// The post author's approved profile photo (issue #7), rendered as a
    /// circular avatar next to their name in the feed rows. Compressed variant
    /// with a full-resolution fallback, mirroring `imageUrl`/`originalImageUrl`;
    /// both nil when the author has no approved photo or on older responses.
    let authorProfileImageUrl: String?
    let authorProfileImageOriginalUrl: String?
    /// A BlurHash for that avatar (issue #460), decoded into a blurred preview
    /// shown while the photo loads — the avatar counterpart of `blurHash` above.
    /// Nil when the author has no photo, on older backends, or when the hash
    /// could not be computed.
    let authorProfileImageBlurHash: String?
    /// The author's mood (issue #628), shown beside their name. Nil on older
    /// backends; "" when they have none.
    var authorMood: String? = nil
    /// Author-only classification state (issue #282): present on the viewer's
    /// own posts so grids can render pending/rejected states. Other users'
    /// posts never carry these (their pending/hidden posts are filtered out
    /// server-side entirely). One of "pending", "approved", "rejected",
    /// "rejected_final"; nil on older backends or others' posts.
    var status: String? = nil
    var hidden: Bool? = nil
    var hiddenReason: String? = nil
    var appealable: Bool? = nil

    /// Who may see the post (issue #392): one of "public", "following",
    /// "friends", "family". Optional/nil on older backends, treated as public.
    var audience: String? = nil

    /// Whether the author has turned off commenting on this post (issue #492),
    /// either at creation or afterward via lockComments/unlockComments.
    /// Defaulted so a response from an older backend (which omits it) still
    /// decodes as comments allowed.
    var commentsDisabled: Bool = false

    /// Whether the photo was kept uncompressed (issue #651), in which case
    /// `originalImageUrl` is the author's original.
    var isUncompressed: Bool = false

    /// Hashtags parsed from the caption (issue #379), normalized to lowercase
    /// and sorted. Rendered as tappable links to the tag feed. Defaulted so a
    /// response from an older backend (which omits the field) still decodes.
    var tags: [String] = []

    /// The interaction state the post lists need to offer like / report /
    /// retract-report / delete in place, without opening the post (issue #267).
    /// These carry exactly what `get_post_details` returns, and the three
    /// listing endpoints now return them too. They're `var` so an action can
    /// optimistically update the cached post, and defaulted when decoding so a
    /// response from an older backend (which omits them) still decodes.
    var postLikes: Int
    var isLiked: Bool
    /// Whether the viewer has saved this post (issue #193/#412), so a row can
    /// offer Save/Unsave in place. `var` for optimistic updates; defaulted on
    /// decode so responses from an older backend still decode.
    var isSaved: Bool
    var isReported: Bool
    var reportReason: String?

    /// How many comments on this post are visible to the viewer, and when the
    /// post was made — the extra context the feed rows show (issue #249). Kept
    /// as the raw timestamp string so `Post` still round-trips through `Codable`
    /// unchanged; use `createdDate` to render it.
    var commentCount: Int
    var creationTime: String?
    /// When the author last edited the caption (issue #462); nil if never or
    /// on older backends. Lets a list tell whether a refreshed row is newer
    /// than a caption it saved locally.
    var editedTime: String? = nil

    /// When this row was read, relative to audience saves (issue #650, see
    /// `SavedAudience`). Never sent by the server or encoded.
    var audienceMark = 0

    /// When the post was made, or nil when the backend didn't send a timestamp
    /// (or sent one we can't parse) — in which case the feed omits the label.
    var createdDate: Date? {
        guard let creationTime else { return nil }
        return RelativeTime.date(from: creationTime)
    }

    enum CodingKeys: String, CodingKey {
        case postIdentifier = "post_identifier"
        case imageUrl = "image_url"
        case originalImageUrl = "original_image_url"
        case blurHash = "image_blurhash"
        case caption = "caption"
        case captionFont = "caption_font"
        case backgroundColor = "background_color"
        case authorUsername = "author_username"
        case authorProfileImageUrl = "author_profile_image_url"
        case authorProfileImageOriginalUrl = "author_profile_image_original_url"
        case authorProfileImageBlurHash = "author_profile_image_blurhash"
        case authorMood = "author_mood"
        case postLikes = "post_likes"
        case isLiked = "is_liked"
        case isSaved = "is_saved"
        case isReported = "is_reported"
        case reportReason = "report_reason"
        case commentCount = "comment_count"
        case creationTime = "creation_time"
        case editedTime = "edited_time"
        case status
        case hidden
        case hiddenReason = "hidden_reason"
        case appealable
        case audience
        case commentsDisabled = "comments_disabled"
        case isUncompressed = "is_uncompressed"
        case tags
    }

    init(
        postIdentifier: String,
        imageUrl: String?,
        originalImageUrl: String? = nil,
        blurHash: String? = nil,
        caption: String,
        captionFont: String = "default",
        backgroundColor: String = "default",
        authorUsername: String,
        authorProfileImageUrl: String? = nil,
        authorProfileImageOriginalUrl: String? = nil,
        authorProfileImageBlurHash: String? = nil,
        authorMood: String? = nil,
        postLikes: Int = 0,
        isLiked: Bool = false,
        isSaved: Bool = false,
        isReported: Bool = false,
        reportReason: String? = nil,
        commentCount: Int = 0,
        creationTime: String? = nil,
        editedTime: String? = nil,
        status: String? = nil,
        hidden: Bool? = nil,
        hiddenReason: String? = nil,
        appealable: Bool? = nil,
        audience: String? = nil,
        commentsDisabled: Bool = false,
        isUncompressed: Bool = false,
        tags: [String] = []
    ) {
        self.postIdentifier = postIdentifier
        self.imageUrl = imageUrl
        self.originalImageUrl = originalImageUrl
        self.blurHash = blurHash
        self.caption = caption
        self.captionFont = captionFont
        self.backgroundColor = backgroundColor
        self.authorUsername = authorUsername
        self.authorProfileImageUrl = authorProfileImageUrl
        self.authorProfileImageOriginalUrl = authorProfileImageOriginalUrl
        self.authorProfileImageBlurHash = authorProfileImageBlurHash
        self.authorMood = authorMood
        self.postLikes = postLikes
        self.isLiked = isLiked
        self.isSaved = isSaved
        self.isReported = isReported
        self.reportReason = reportReason
        self.commentCount = commentCount
        self.creationTime = creationTime
        self.editedTime = editedTime
        self.status = status
        self.hidden = hidden
        self.hiddenReason = hiddenReason
        self.appealable = appealable
        self.audience = audience
        self.commentsDisabled = commentsDisabled
        self.isUncompressed = isUncompressed
        self.tags = tags
    }

    // Decodes the interaction fields leniently so a response that predates them
    // (an older server, or a cached payload) still yields a usable post.
    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        postIdentifier = try container.decode(String.self, forKey: .postIdentifier)
        imageUrl = try container.decodeIfPresent(String.self, forKey: .imageUrl)
        originalImageUrl = try container.decodeIfPresent(String.self, forKey: .originalImageUrl)
        // BlurHash placeholder (#387); absent on older backends and text-only posts.
        blurHash = try container.decodeIfPresent(String.self, forKey: .blurHash)
        caption = try container.decode(String.self, forKey: .caption)
        captionFont = try container.decodeIfPresent(String.self, forKey: .captionFont) ?? "default"
        backgroundColor = try container.decodeIfPresent(String.self, forKey: .backgroundColor) ?? "default"
        authorUsername = try container.decode(String.self, forKey: .authorUsername)
        // Author avatar (issue #7); absent when the author has no approved photo
        // or on older backends.
        authorProfileImageUrl = try container.decodeIfPresent(String.self, forKey: .authorProfileImageUrl)
        authorProfileImageOriginalUrl = try container.decodeIfPresent(String.self, forKey: .authorProfileImageOriginalUrl)
        // The avatar's BlurHash (#460); absent on older backends and when the
        // author has no photo.
        authorProfileImageBlurHash = try container.decodeIfPresent(String.self, forKey: .authorProfileImageBlurHash)
        // The author's mood (#628); absent on older backends.
        authorMood = try container.decodeIfPresent(String.self, forKey: .authorMood)
        postLikes = try container.decodeIfPresent(Int.self, forKey: .postLikes) ?? 0
        isLiked = try container.decodeIfPresent(Bool.self, forKey: .isLiked) ?? false
        isSaved = try container.decodeIfPresent(Bool.self, forKey: .isSaved) ?? false
        isReported = try container.decodeIfPresent(Bool.self, forKey: .isReported) ?? false
        reportReason = try container.decodeIfPresent(String.self, forKey: .reportReason)
        commentCount = try container.decodeIfPresent(Int.self, forKey: .commentCount) ?? 0
        creationTime = try container.decodeIfPresent(String.self, forKey: .creationTime)
        editedTime = try container.decodeIfPresent(String.self, forKey: .editedTime)
        // Author-only classification state (#282); absent on others' posts.
        status = try container.decodeIfPresent(String.self, forKey: .status)
        hidden = try container.decodeIfPresent(Bool.self, forKey: .hidden)
        hiddenReason = try container.decodeIfPresent(String.self, forKey: .hiddenReason)
        appealable = try container.decodeIfPresent(Bool.self, forKey: .appealable)
        audience = try container.decodeIfPresent(String.self, forKey: .audience)
        // Whether the author has disabled commenting (#492); absent on older
        // backends, so default to comments allowed.
        commentsDisabled = try container.decodeIfPresent(Bool.self, forKey: .commentsDisabled) ?? false
        isUncompressed = try container.decodeIfPresent(Bool.self, forKey: .isUncompressed) ?? false
        // Hashtags (#379); absent on older backends, so default to none.
        tags = try container.decodeIfPresent([String].self, forKey: .tags) ?? []
    }
}

// MARK: - Editing (issue #462)

/// Whether an edit saved on this device is still newer than content just
/// fetched. A fetch whose request went out before the save can land after it
/// with the old text and an older (or no) `edited_time`, and must not undo the
/// edit; a fetch that already carries the edit, or a later one made elsewhere,
/// is at least as new and wins.
enum SavedEdit {
    static func isNewer(saved: String?, fetched: String?) -> Bool {
        guard let savedDate = saved.flatMap(RelativeTime.date(from:)) else { return false }
        guard let fetchedDate = fetched.flatMap(RelativeTime.date(from:)) else { return true }
        return fetchedDate < savedDate
    }
}

/// An audience saved on this device (issue #650), numbered so it can be ordered
/// against the reads that race it. The server puts no timestamp on an audience,
/// so a stale read can't be told from its content; what counts is whether it
/// was sent before the save finished.
@MainActor
struct SavedAudience: Equatable {
    /// The number of the latest save. Note it just before sending a read.
    private(set) static var mark = 0

    let audience: String
    let sequence: Int

    /// Call when a save succeeds.
    init(_ audience: String) {
        Self.mark += 1
        self.audience = audience
        self.sequence = Self.mark
    }

    /// Whether this save finished after a read noted `mark`. If not, the read
    /// is newer and may carry a later change made elsewhere.
    func isNewer(thanReadAt mark: Int) -> Bool { sequence > mark }

    /// The latest save of each post or comment changed this session, by id.
    private static var saves: [String: Task<Void, Never>] = [:]

    /// Tokens of the sessions that ended while the app was running. Kept in
    /// memory: deleting one from the Keychain and revoking it on the server can
    /// both fail, and a save still waiting must not be sent regardless.
    private static var endedSessions: Set<String> = []

    /// Call when a session ends.
    static func endSession(_ token: String) { endedSessions.insert(token) }

    static func hasEnded(session token: String) -> Bool { endedSessions.contains(token) }

    /// Runs `save`, the whole of an audience save, once any earlier one for the
    /// same post or comment has finished, from whichever screen it came.
    /// Overlapping saves could reach the server in one order and answer in
    /// another, leaving a badge that shows a narrower audience than the item
    /// really has.
    static func inOrder(_ identifier: String, _ save: @escaping @MainActor () async -> Void) {
        let previous = saves[identifier]
        saves[identifier] = Task {
            await previous?.value
            await save()
        }
    }
}

extension Array where Element == Post {
    /// The posts, each noting when it was read (see `SavedAudience.mark`).
    func readAt(_ mark: Int) -> [Post] {
        map { post in
            var post = post
            post.audienceMark = mark
            return post
        }
    }
}

/// The caption as `editPost` saved it, with the hashtags re-parsed from it.
struct EditPostResponse: Codable {
    let caption: String
    /// When the caption was last edited; nil only if the request changed nothing
    /// on a never-edited post.
    let editedTime: String?
    let tags: [String]

    enum CodingKeys: String, CodingKey {
        case caption
        case editedTime = "edited_time"
        case tags
    }
}

/// Response of `setPostAudience` / `setCommentAudience` (issue #650).
struct SetAudienceResponse: Codable {
    let audience: String
}

/// The comment as `editComment` saved it.
struct EditCommentResponse: Codable {
    let body: String
    let bodyFormatting: [CommentFormatSpan]?
    let editedTime: String?

    enum CodingKeys: String, CodingKey {
        case body
        case bodyFormatting = "body_formatting"
        case editedTime = "edited_time"
    }
}

// MARK: - Post Creation (upload-url and create endpoints)

/// The caller's uncompressed photo allowance (issue #651).
struct UncompressedQuota: Codable, Equatable {
    let used: Int
    let limit: Int
    /// The largest file accepted.
    let maxBytes: Int

    var remaining: Int { max(0, limit - used) }

    enum CodingKeys: String, CodingKey {
        case used = "uncompressed_images_used"
        case limit = "uncompressed_image_limit"
        case maxBytes = "max_uncompressed_image_bytes"
    }
}

/// An attempt to swap a post's photo for the uncompressed original (issue #651).
struct ImageReplacement: Codable, Equatable {
    /// "pending" while it is being checked. Any other value means it didn't go
    /// through and the post kept its photo.
    let status: String
    /// Ready to show the author.
    let message: String

    var isPending: Bool { status == "pending" }
}

/// The response from replacePostImage; nil means the original is already in place.
struct ReplacePostImageResponse: Codable {
    let imageReplacement: ImageReplacement?

    enum CodingKeys: String, CodingKey {
        case imageReplacement = "image_replacement"
    }
}

/// The response from createUploadUrl: a short-lived presigned S3 PUT URL to
/// send the JPEG bytes to, and the canonical object URL (no signing query)
/// to hand back to makePost.
struct UploadUrlResponse: Codable {
    let uploadUrl: String
    let imageUrl: String

    enum CodingKeys: String, CodingKey {
        case uploadUrl = "upload_url"
        case imageUrl = "image_url"
    }
}

/// The response from setProfilePhoto / removeProfilePhoto (issue #7). Setting a
/// photo reports "pending" (async review), removing reports "none".
struct ProfilePhotoResponse: Codable {
    /// One of "none"/"pending"/"approved"/"rejected".
    let profileImageStatus: String
    let message: String?

    enum CodingKeys: String, CodingKey {
        case profileImageStatus = "profile_image_status"
        case message
    }
}

/// The response from makePost. On current backends classification runs
/// asynchronously (issue #282): `status` is "pending" and the post is hidden
/// until review finishes, with the outcome reconciled via getPostStatus or a
/// grid refresh. On older inline-classifying backends `hidden` means the post
/// was flagged but is appealable.
struct MakePostResponse: Codable {
    let postIdentifier: String
    let status: String?
    let hidden: Bool?
    let hiddenReason: String?
    let message: String?

    enum CodingKeys: String, CodingKey {
        case postIdentifier = "post_identifier"
        case status
        case hidden
        case hiddenReason = "hidden_reason"
        case message
    }
}

/// The response from getPostStatus (issue #282): the author-only
/// classification state of one of the signed-in user's posts.
struct PostStatusResponse: Codable {
    let postIdentifier: String
    /// "pending", "approved", "rejected", or "rejected_final".
    let status: String
    /// Public reason code of a rejection ("profanity", "gore", ...), else nil.
    let reasonCode: String?
    let appealable: Bool
    let hidden: Bool
    let hiddenReason: String
    /// User-facing explanation for pending/rejected states; nil when approved.
    let message: String?

    enum CodingKeys: String, CodingKey {
        case postIdentifier = "post_identifier"
        case status
        case reasonCode = "reason_code"
        case appealable
        case hidden
        case hiddenReason = "hidden_reason"
        case message
    }
}

// MARK: - Push notification preferences (issues #342/#343)

/// One push type the user can toggle in Settings → Notifications. `label` is
/// human-facing; the view renders a toggle per row, so a new backend type shows
/// up with no client change. Identifiable by `type` for SwiftUI ForEach.
struct NotificationPreference: Codable, Identifiable {
    let type: String
    let label: String
    let enabled: Bool
    /// The type this row sits under in the preference tree (issue #444): nil
    /// for the master switch, or from an older backend that sends no tree.
    var parent: String? = nil

    var id: String { type }

    /// The toggles to show, in order, each with how deep it is indented. The
    /// backend lists every parent before its children; a row is hidden while
    /// any ancestor is off (an off parent silences everything beneath it), and
    /// a row whose parent is missing shows at the top level.
    static func visibleRows(_ prefs: [NotificationPreference]) -> [(pref: NotificationPreference, depth: Int)] {
        let byType = Dictionary(prefs.map { ($0.type, $0) }, uniquingKeysWith: { first, _ in first })
        var shownDepth: [String: Int] = [:]
        var rows: [(pref: NotificationPreference, depth: Int)] = []
        for pref in prefs {
            var depth = 0
            if let parentType = pref.parent, let parent = byType[parentType] {
                guard parent.enabled, let parentDepth = shownDepth[parentType] else { continue }
                depth = parentDepth + 1
            }
            shownDepth[pref.type] = depth
            rows.append((pref, depth))
        }
        return rows
    }
}

struct NotificationPreferencesResponse: Codable {
    let preferences: [NotificationPreference]?
}

// MARK: - Appeals (backend appeal endpoints)

/// One of the signed-in user's hidden posts, from the appeals endpoint.
struct HiddenPost: Codable, Identifiable, Hashable {
    var id: String { postIdentifier }
    let postIdentifier: String
    /// Nil for a text-only post (#307).
    let imageUrl: String?
    let caption: String
    /// Caption font + background color keys (issue #318); nil on older
    /// responses that predate the fields.
    let captionFont: String?
    let backgroundColor: String?
    let hiddenReason: String
    let hasAppeal: Bool

    enum CodingKeys: String, CodingKey {
        case postIdentifier = "post_identifier"
        case imageUrl = "image_url"
        case caption
        case captionFont = "caption_font"
        case backgroundColor = "background_color"
        case hiddenReason = "hidden_reason"
        case hasAppeal = "has_appeal"
    }
}

/// One of the signed-in user's hidden comments.
struct HiddenComment: Codable, Identifiable, Hashable {
    var id: String { commentIdentifier }
    let commentIdentifier: String
    let body: String
    /// Inline formatting spans over `body` (issue #318); nil = plain text.
    let bodyFormatting: [CommentFormatSpan]?
    let hiddenReason: String
    let hasAppeal: Bool

    enum CodingKeys: String, CodingKey {
        case commentIdentifier = "comment_identifier"
        case body
        case bodyFormatting = "body_formatting"
        case hiddenReason = "hidden_reason"
        case hasAppeal = "has_appeal"
    }
}

/// An appeal the signed-in user has filed, with its current status.
struct MyAppeal: Codable, Identifiable, Hashable {
    var id: String { appealIdentifier }
    let appealIdentifier: String
    let targetType: String?
    let status: String
    let reason: String
    let contentSnapshot: String?
    let resolutionNote: String?

    enum CodingKeys: String, CodingKey {
        case appealIdentifier = "appeal_identifier"
        case targetType = "target_type"
        case status
        case reason
        case contentSnapshot = "content_snapshot"
        case resolutionNote = "resolution_note"
    }
}

// Represents a user from the search results.
struct User: Codable, Identifiable, Hashable {
    var id: String { username }
    let username: String
    let identityIsVerified: Bool
    /// The user's approved profile photo (issue #7), shown as a circular avatar
    /// in search results and the blocked-users list. Compressed variant with a
    /// full-resolution fallback; both nil when the user has no approved photo or
    /// on older responses. Optional, so a `User` built client-side (e.g. from a
    /// tapped username) needs no avatar.
    var authorProfileImageUrl: String? = nil
    var authorProfileImageOriginalUrl: String? = nil
    /// The photo's BlurHash (issue #460), decoded into a blurred preview shown
    /// while it loads. Nil when there is no photo or on older responses.
    var authorProfileImageBlurHash: String? = nil
    /// Present only on follow-request rows (issue #96): the request's id, the
    /// keyset cursor for loading the next page.
    var requestId: Int? = nil

    init(username: String, identityIsVerified: Bool,
         authorProfileImageUrl: String? = nil, authorProfileImageOriginalUrl: String? = nil,
         authorProfileImageBlurHash: String? = nil, requestId: Int? = nil) {
        self.username = username
        self.identityIsVerified = identityIsVerified
        self.authorProfileImageUrl = authorProfileImageUrl
        self.authorProfileImageOriginalUrl = authorProfileImageOriginalUrl
        self.authorProfileImageBlurHash = authorProfileImageBlurHash
        self.requestId = requestId
    }

    enum CodingKeys: String, CodingKey {
        case username
        case identityIsVerified = "identity_is_verified"
        case authorProfileImageUrl = "author_profile_image_url"
        case authorProfileImageOriginalUrl = "author_profile_image_original_url"
        case authorProfileImageBlurHash = "author_profile_image_blurhash"
        case requestId = "request_id"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        username = try container.decode(String.self, forKey: .username)
        identityIsVerified = try container.decodeIfPresent(Bool.self, forKey: .identityIsVerified) ?? false
        authorProfileImageUrl = try container.decodeIfPresent(String.self, forKey: .authorProfileImageUrl)
        authorProfileImageOriginalUrl = try container.decodeIfPresent(String.self, forKey: .authorProfileImageOriginalUrl)
        authorProfileImageBlurHash = try container.decodeIfPresent(String.self, forKey: .authorProfileImageBlurHash)
        requestId = try container.decodeIfPresent(Int.self, forKey: .requestId)
    }
}

// Represents another user's profile
struct ProfileDetailsResponse: Codable, Identifiable, Hashable {
    var id: String { username }
    var username: String
    var postCount: Int
    var followerCount: Int
    var followingCount: Int
    var isFollowing: Bool
    /// The viewer's relationship category for this user (issue #392): one of
    /// "following", "friend", "family", or nil when not following / on older
    /// backends. Optional so the synthesized decoder tolerates its absence.
    var followCategory: String? = nil
    var isBlocked: Bool = false
    var identityIsVerified: Bool = false
    var isAdult: Bool = false
    // The user's sequential join number (issue #198), shown as "Member #N".
    // Optional so profiles from a server that predates the field still decode.
    var membershipNumber: Int? = nil
    /// The user's approved profile photo (issue #7), shown to everyone as the
    /// large header avatar. Compressed variant with a full-resolution fallback;
    /// both nil when they have no approved photo.
    var profileImageUrl: String? = nil
    var profileImageOriginalUrl: String? = nil
    /// The photo's BlurHash (issue #460), decoded into a blurred preview shown
    /// while the header avatar loads. Nil when there is no photo, on older
    /// backends, or for a requester this profile has blocked.
    var profileImageBlurHash: String? = nil
    /// Owner-only moderation state, present only when viewing your own profile
    /// (absent for anyone else). `profileImageStatus` is one of
    /// "none"/"pending"/"approved"/"rejected"; `pendingProfileImageUrl` lets the
    /// owner preview a not-yet-approved upload before it goes live for others.
    var profileImageStatus: String? = nil
    var profileImageReasonCode: String? = nil
    var pendingProfileImageUrl: String? = nil
    /// The user's free-text bio (issue #380), shown to everyone. Already
    /// moderated on write, so it is safe to display. Optional (like
    /// `membershipNumber`/`profileImageUrl`) so a profile from a server that
    /// predates the field still decodes — a non-optional property with a default
    /// would still make the synthesized decoder *require* the key. nil and "" are
    /// treated alike ("no bio set"); read it via the view model's `bio` accessor.
    var bio: String? = nil
    /// The user's mood (issue #628) — a preset or moderated free text, shown
    /// on their profile. Optional for the same decoding reason as `bio`; nil
    /// and "" both mean "no mood". Read it via the view model's `mood`.
    var mood: String? = nil
    /// Private account (issue #96): only approved followers see its posts and
    /// counts. The counts above are zeroed for anyone else, so the view hides
    /// them rather than show zeros. Nil on older backends (treated as public).
    var isPrivate: Bool? = nil
    /// The viewer has asked to follow this private account and is waiting on
    /// an answer (issue #96).
    var followRequestPending: Bool? = nil
    /// Owner-only: incoming follow requests awaiting a decision (issue #96).
    var followRequestCount: Int? = nil
    /// The viewer's own standing report of this account, and their reason
    /// (issue #602). Absent on your own profile and on older backends.
    var isReported: Bool? = nil
    var reportReason: String? = nil

    enum CodingKeys: String, CodingKey {
        case username
        case postCount = "post_count"
        case followerCount = "follower_count"
        case followingCount = "following_count"
        case isFollowing = "is_following"
        case followCategory = "follow_category"
        case isBlocked = "is_blocked"
        case identityIsVerified = "identity_is_verified"
        case isAdult = "is_adult"
        case membershipNumber = "membership_number"
        case profileImageUrl = "profile_image_url"
        case profileImageOriginalUrl = "profile_image_original_url"
        case profileImageBlurHash = "profile_image_blurhash"
        case profileImageStatus = "profile_image_status"
        case profileImageReasonCode = "profile_image_reason_code"
        case pendingProfileImageUrl = "pending_profile_image_url"
        case bio
        case mood
        case isPrivate = "is_private"
        case followRequestPending = "follow_request_pending"
        case followRequestCount = "follow_request_count"
        case isReported = "is_reported"
        case reportReason = "report_reason"
    }
}

/// The part of the register response the client keeps: the new member's
/// sequential membership number (issue #198), shown in a welcome message. The
/// session the response also carries is deliberately discarded — the account
/// can't act until the emailed verification link is used (issue #237). The
/// field is optional so a missing/absent value never fails the decode and
/// strands a successfully registered user.
struct RegisterResponse: Codable {
    let userId: String?
    let membershipNumber: Int?

    enum CodingKeys: String, CodingKey {
        case userId = "user_id"
        case membershipNumber = "membership_number"
    }
}

// MARK: - Positive interest tags (issues #446/#35)

/// One preset interest bucket the user can pick.
struct InterestOption: Codable, Identifiable, Hashable {
    let slug: String
    let name: String
    var id: String { slug }
}

/// GET /interests/options/ — the public bucket vocabulary. `options` is decoded
/// leniently (defaults to empty) so a partial payload never fails the decode.
struct InterestOptionsResponse: Codable {
    let options: [InterestOption]

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        options = try container.decodeIfPresent([InterestOption].self, forKey: .options) ?? []
    }

    enum CodingKeys: String, CodingKey { case options }
}

/// GET /interests/ — the caller's current selection.
struct InterestsResponse: Codable {
    let categories: [String]
    let freeform: [String]

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        categories = try container.decodeIfPresent([String].self, forKey: .categories) ?? []
        freeform = try container.decodeIfPresent([String].self, forKey: .freeform) ?? []
    }

    enum CodingKeys: String, CodingKey { case categories, freeform }
}

/// A freeform term the classifier rejected, for inline display.
struct RejectedInterest: Codable, Identifiable, Hashable {
    let text: String
    let reasonCode: String?
    let reason: String?
    var id: String { text }

    enum CodingKeys: String, CodingKey {
        case text
        case reasonCode = "reason_code"
        case reason
    }
}

struct InterestFreeformResult: Codable {
    let accepted: [String]
    let rejected: [RejectedInterest]

    init(accepted: [String], rejected: [RejectedInterest]) {
        self.accepted = accepted
        self.rejected = rejected
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        accepted = try container.decodeIfPresent([String].self, forKey: .accepted) ?? []
        rejected = try container.decodeIfPresent([RejectedInterest].self, forKey: .rejected) ?? []
    }

    enum CodingKeys: String, CodingKey { case accepted, rejected }
}

/// POST /interests/set/ response.
struct SetInterestsResponse: Codable {
    let categories: [String]
    let freeform: InterestFreeformResult
    let message: String?

    init(categories: [String], freeform: InterestFreeformResult, message: String?) {
        self.categories = categories
        self.freeform = freeform
        self.message = message
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        categories = try container.decodeIfPresent([String].self, forKey: .categories) ?? []
        freeform = try container.decode(InterestFreeformResult.self, forKey: .freeform)
        message = try container.decodeIfPresent(String.self, forKey: .message)
    }

    enum CodingKeys: String, CodingKey { case categories, freeform, message }
}

/// The curated interest-bucket vocabulary and limits (issues #446/#35),
/// mirroring backend/user_system/constants.py. The backend's
/// GET /interests/options/ is the source of truth at runtime; this local copy
/// backs the in-memory StatefulStubbedAPI and the picker's freeform helpers.
enum InterestVocabulary {
    static let options: [InterestOption] = [
        InterestOption(slug: "nature", name: "Nature"),
        InterestOption(slug: "animals", name: "Animals"),
        InterestOption(slug: "sports", name: "Sports"),
        InterestOption(slug: "art", name: "Art"),
        InterestOption(slug: "music", name: "Music"),
        InterestOption(slug: "food", name: "Food"),
        InterestOption(slug: "travel", name: "Travel"),
        InterestOption(slug: "science", name: "Science"),
        InterestOption(slug: "technology", name: "Technology"),
        InterestOption(slug: "fitness", name: "Fitness"),
        InterestOption(slug: "family", name: "Family"),
        InterestOption(slug: "friends", name: "Friends"),
        InterestOption(slug: "humor", name: "Humor"),
        InterestOption(slug: "gratitude", name: "Gratitude"),
        InterestOption(slug: "kindness", name: "Kindness"),
        InterestOption(slug: "community", name: "Community"),
        InterestOption(slug: "learning", name: "Learning"),
        InterestOption(slug: "achievement", name: "Achievement"),
        InterestOption(slug: "faith", name: "Faith"),
        InterestOption(slug: "wellness", name: "Wellness"),
        InterestOption(slug: "outdoors", name: "Outdoors"),
        InterestOption(slug: "books", name: "Books"),
        InterestOption(slug: "gaming", name: "Gaming"),
        InterestOption(slug: "photography", name: "Photography"),
    ]

    static let slugs: Set<String> = Set(options.map { $0.slug })

    /// Split a freeform entry (possibly a comma-separated list) into trimmed,
    /// non-empty terms, deduped case-insensitively, preserving order.
    static func parseFreeform(_ raw: String) -> [String] {
        var out: [String] = []
        var seen: Set<String> = []
        for piece in raw.split(separator: ",", omittingEmptySubsequences: false) {
            let term = piece.trimmingCharacters(in: .whitespacesAndNewlines)
            if term.isEmpty { continue }
            let key = term.lowercased()
            if seen.contains(key) { continue }
            seen.insert(key)
            out.append(term)
        }
        return out
    }

    /// Deterministic keyword mapper mirroring the backend TESTING categorizer:
    /// a bucket matches when its slug appears as a word in the text.
    static func matchSlugs(_ text: String) -> [String] {
        let words = Set(text.lowercased().split { !($0.isLetter || $0.isNumber) }.map(String.init))
        return options.map { $0.slug }.filter { words.contains($0) }
    }
}

/// Relationship category a follower assigns to someone they follow (issue
/// #392). Drives feed filtering and post audience; a plain follow is
/// `.following`. Raw values match the backend.
enum FollowCategory: String, CaseIterable, Identifiable {
    case following
    case friend
    case family

    var id: String { rawValue }

    var displayName: String {
        switch self {
        case .following: return "Following"
        case .friend: return "Friend"
        case .family: return "Family"
        }
    }
}

/// Rolling window for the Top posts scoreboard (issue #558): posts created in
/// the last day / 7 days / 30 days / 365 days, ranked by likes. Raw values
/// match the backend's `period` query parameter.
enum TopPostPeriod: String, CaseIterable, Identifiable {
    case day
    case week
    case month
    case year

    var id: String { rawValue }

    var displayName: String {
        switch self {
        case .day: return "Today"
        case .week: return "Week"
        case .month: return "Month"
        case .year: return "Year"
        }
    }
}

/// Which scoreboard the Feed tab's Top segment shows: posts ranked by likes
/// (issue #558) or profiles ranked by followers (issue #588).
enum TopBoard: String, CaseIterable, Identifiable {
    case posts
    case profiles

    var id: String { rawValue }

    var displayName: String {
        switch self {
        case .posts: return "Posts"
        case .profiles: return "Profiles"
        }
    }
}

/// One row of the Top profiles scoreboard (issue #588): an account and how
/// many followers the viewer can see it has, matching its profile page.
struct TopProfile: Codable, Identifiable, Hashable {
    var id: String { username }
    let username: String
    let identityIsVerified: Bool
    var authorProfileImageUrl: String? = nil
    var authorProfileImageOriginalUrl: String? = nil
    var authorProfileImageBlurHash: String? = nil
    let followerCount: Int

    init(username: String, identityIsVerified: Bool, followerCount: Int,
         authorProfileImageUrl: String? = nil, authorProfileImageOriginalUrl: String? = nil,
         authorProfileImageBlurHash: String? = nil) {
        self.username = username
        self.identityIsVerified = identityIsVerified
        self.followerCount = followerCount
        self.authorProfileImageUrl = authorProfileImageUrl
        self.authorProfileImageOriginalUrl = authorProfileImageOriginalUrl
        self.authorProfileImageBlurHash = authorProfileImageBlurHash
    }

    enum CodingKeys: String, CodingKey {
        case username
        case identityIsVerified = "identity_is_verified"
        case authorProfileImageUrl = "author_profile_image_url"
        case authorProfileImageOriginalUrl = "author_profile_image_original_url"
        case authorProfileImageBlurHash = "author_profile_image_blurhash"
        case followerCount = "follower_count"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        username = try container.decode(String.self, forKey: .username)
        identityIsVerified = try container.decodeIfPresent(Bool.self, forKey: .identityIsVerified) ?? false
        authorProfileImageUrl = try container.decodeIfPresent(String.self, forKey: .authorProfileImageUrl)
        authorProfileImageOriginalUrl = try container.decodeIfPresent(String.self, forKey: .authorProfileImageOriginalUrl)
        authorProfileImageBlurHash = try container.decodeIfPresent(String.self, forKey: .authorProfileImageBlurHash)
        followerCount = try container.decodeIfPresent(Int.self, forKey: .followerCount) ?? 0
    }

    /// "1 follower" / "1,200 followers".
    var followerCountLabel: String {
        let number = followerCount.formatted()
        return followerCount == 1 ? "\(number) follower" : "\(number) followers"
    }
}

/// Who may see a post (issue #392). Nested circles from broadest to closest;
/// raw values match the backend.
enum PostAudience: String, CaseIterable, Identifiable {
    case `public`
    case following
    case friends
    case family

    var id: String { rawValue }

    var displayName: String {
        switch self {
        case .public: return "Public"
        case .following: return "People I follow"
        case .friends: return "Friends"
        case .family: return "Family"
        }
    }

    var hint: String {
        switch self {
        case .public: return "Anyone can see this post"
        case .following: return "Everyone you follow"
        case .friends: return "Friends and family only"
        case .family: return "Family only"
        }
    }
}

// The user session we can save and load
struct UserSession: Codable, Equatable {
    let sessionToken: String
    let username: String
    let userId: String
    let isIdentityVerified: Bool

    init(sessionToken: String, username: String, userId: String, isIdentityVerified: Bool) {
        self.sessionToken = sessionToken
        self.username = username
        self.userId = userId
        self.isIdentityVerified = isIdentityVerified
    }

    // Decodes gracefully from older persisted sessions that lack `userId`.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionToken = try c.decode(String.self, forKey: .sessionToken)
        username = try c.decode(String.self, forKey: .username)
        userId = try c.decodeIfPresent(String.self, forKey: .userId) ?? ""
        isIdentityVerified = try c.decodeIfPresent(Bool.self, forKey: .isIdentityVerified) ?? false
    }
}

/// A post's photo as a list row shows it (issue #651).
struct PostPhoto: Equatable {
    var imageUrl: String?
    var originalImageUrl: String?
    var isUncompressed: Bool
}

// A simple, identifiable struct representing the post in the post detail view
struct PostDisplayData: Identifiable, Equatable {
    let id: String // postIdentifier
    /// Nil for a text-only post (#307).
    var imageURL: String?
    /// The full-resolution original image URL, used as a fallback when the
    /// compressed `imageURL` fails to load (see `Post.originalImageUrl`).
    /// Optional for backward compatibility with responses that predate the field.
    var originalImageURL: String?
    /// `var` so a saved caption edit (issue #462) can update it in place.
    var caption: String
    /// Caption font + background color keys (issue #318); "default" is normal.
    var captionFont: String = "default"
    var backgroundColor: String = "default"
    let likeCount: Int
    let isLiked: Bool // Whether the current user has liked this post
    let authorUsername: String // Added for context
    /// The post author's approved profile photo (issue #7), shown next to their
    /// name. Compressed variant with a full-resolution fallback; both nil when
    /// the author has no approved photo.
    var authorProfileImageURL: String? = nil
    var authorProfileImageOriginalURL: String? = nil
    /// That photo's BlurHash (issue #460), shown blurred while it loads.
    var authorProfileImageBlurHash: String? = nil
    /// The author's mood (issue #628), shown beside their name; "" when none.
    var authorMood: String = ""
    /// When the post was created. Optional for backward compatibility with
    /// backend responses that predate the field.
    let createdDate: Date?
    /// Whether the current user has an active report against this post, and
    /// their own report reason so the retract dialog can show it pre-populated
    /// (issue #176).
    var isReported: Bool = false
    var reportReason: String? = nil
    /// Who may see the post (issue #392), for the author-only audience badge
    /// (issue #518). Nil on older backends, treated as public.
    var audience: String? = nil
    /// Whether the author has turned off commenting on this post (issue #492),
    /// either at creation or afterward via lockComments/unlockComments.
    var commentsDisabled: Bool = false
    /// Whether the photo was kept uncompressed (issue #651).
    var isUncompressed: Bool = false
    /// Whether the caption was changed after posting (issue #462), so the view
    /// can say "edited".
    var isEdited: Bool = false
    /// Whether the post is hidden — pending review, rejected, or hidden by a
    /// moderator. Only ever true on the viewer's own post (nobody else is shown
    /// a hidden one), and such a post can't be edited (issue #462).
    var isHidden: Bool = false
    /// When the caption was last edited, as the server sent it (issue #462) —
    /// what a slow save response is compared against before it may replace it.
    var editedTime: String? = nil
}

// A struct representing a single comment, for use in the view
struct CommentViewData: Identifiable, Equatable {
    let id: String // commentIdentifier
    let threadId: String // commentThreadIdentifier
    let authorUsername: String
    /// The comment author's approved profile photo (issue #7), shown as a
    /// circular avatar to the left of the comment. Compressed variant with a
    /// full-resolution fallback; both nil when the author has no approved photo.
    var authorProfileImageURL: String? = nil
    var authorProfileImageOriginalURL: String? = nil
    /// That photo's BlurHash (issue #460), shown blurred while it loads.
    var authorProfileImageBlurHash: String? = nil
    /// The author's mood (issue #628), shown beside their name; "" when none.
    var authorMood: String = ""
    /// `var` so a saved edit (issue #462) can update it in place.
    var body: String
    /// Inline formatting spans over `body` (issue #318); nil = plain text.
    var formatting: [CommentFormatSpan]? = nil
    /// Who may see this comment (issue #445); nil/absent is treated as public.
    var audience: String? = nil
    let likeCount: Int
    let isLiked: Bool // Whether the current user has liked this comment
    let createdDate: Date
    /// Whether the current user has an active report against this comment, and
    /// their own report reason for the pre-populated retract dialog (issue #176).
    var isReported: Bool = false
    var reportReason: String? = nil
    /// Whether the author changed it after posting (issue #462).
    var isEdited: Bool = false
    /// When it was last edited, as the server sent it (issue #462) — what a
    /// reload is compared against before it may replace an edit saved here.
    var editedTime: String? = nil
    /// When it was read, relative to audience saves (see `SavedAudience.mark`).
    var audienceMark: Int = 0
}

// A struct representing a full thread, which is just a list of comments
// We make the *first* comment the ID for the thread
struct CommentThreadViewData: Identifiable, Equatable {
    var id: String { comments.first?.threadId ?? UUID().uuidString }
    var comments: [CommentViewData]

    /// Ids of the comments that have a later reply in this thread — every
    /// comment but the last. Only these get a collapse control: there is
    /// nothing below the last one to fold away (issue #537).
    var commentIdsWithReplies: Set<String> {
        Set(comments.dropLast().map(\.id))
    }
}

// MARK: - Text formatting (issue #318)

/// One inline-formatting span over a comment's plain `body` (issue #318).
/// Offsets are UTF-16 code-unit indices (matching the web/Android clients and
/// the backend contract): `0 <= start < end <= body.utf16.count`. The plain
/// `body` text is never modified — formatting is separate metadata, so
/// moderation still classifies plain text.
struct CommentFormatSpan: Codable, Equatable, Hashable {
    let start: Int
    let end: Int
    let bold: Bool
    let italic: Bool
    /// One of "small", "normal", "large", "xlarge".
    let size: String

    init(start: Int, end: Int, bold: Bool = false, italic: Bool = false, size: String = "normal") {
        self.start = start
        self.end = end
        self.bold = bold
        self.italic = italic
        self.size = size
    }

    // Decode leniently: the backend always sends bold/italic/size, but default
    // them so a hand-written or partial payload still decodes.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        start = try c.decode(Int.self, forKey: .start)
        end = try c.decode(Int.self, forKey: .end)
        bold = try c.decodeIfPresent(Bool.self, forKey: .bold) ?? false
        italic = try c.decodeIfPresent(Bool.self, forKey: .italic) ?? false
        size = try c.decodeIfPresent(String.self, forKey: .size) ?? "normal"
    }
}
