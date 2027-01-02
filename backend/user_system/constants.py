# Whether a verification report has been run at all
# for a user
NEVER_RUN = "never_run"

# Types of bans that can be applied to a user
BAN_TYPE_OUTRIGHT = "outright"
BAN_TYPE_SHADOW = "shadow"

# Why a post or comment is hidden. Empty string means no hide reason is
# recorded — the content may still be hidden (e.g. report-based hiding that
# predates this field) but without a recorded cause. "reports" is set when a
# human moderator hides content after reviewing user reports about it (a report
# count alone never hides anything — see issue #467); "classifier" is set when
# the AI classifier rejected it but the rejection is appealable, including a
# rejection from the report-triggered re-review. "pending_classification" marks a post
# that has been created but not yet classified (nothing to appeal yet);
# "classifier_final" is a terminal, non-appealable rejection kept as a
# tombstone until the sweep purges it.
HIDDEN_REASON_NONE = ""
HIDDEN_REASON_REPORTS = "reports"
HIDDEN_REASON_CLASSIFIER = "classifier"
HIDDEN_REASON_PENDING_CLASSIFICATION = "pending_classification"
HIDDEN_REASON_CLASSIFIER_FINAL = "classifier_final"

# Hidden reasons that can never be appealed: a pending post has not been
# rejected yet, and a final classifier rejection is terminal by definition.
NON_APPEALABLE_HIDDEN_REASONS = (
    HIDDEN_REASON_PENDING_CLASSIFICATION,
    HIDDEN_REASON_CLASSIFIER_FINAL,
)

# Hidden reasons in which a post has NOT (yet) passed classification, so there
# is nothing meaningful to categorize into interest buckets (issues #446/#35):
# it is still pending, or it was rejected — its content will never surface, and
# a final rejection has had its image deleted. Report-hiding is deliberately
# absent: such a post already passed classification and can return to the feed.
NON_CATEGORIZABLE_HIDDEN_REASONS = frozenset({
    HIDDEN_REASON_PENDING_CLASSIFICATION,
    HIDDEN_REASON_CLASSIFIER,
    HIDDEN_REASON_CLASSIFIER_FINAL,
})

# Classification lifecycle of a post as reported to its author (the `status`
# field of make_post/get_post_status). Derived from hidden_reason; see
# Post.classification_status.
POST_STATUS_PENDING = "pending"
POST_STATUS_APPROVED = "approved"
POST_STATUS_REJECTED = "rejected"
POST_STATUS_REJECTED_FINAL = "rejected_final"

# Relationship categories on a follow edge (issue #392). The follower labels
# the person they follow, and the same label drives both feed filtering (whose
# posts I browse) and post audience (who may see my posts). Ordered by
# closeness: FOLLOWING (the default "people I like" bucket) < FRIEND < FAMILY.
# You can only categorize someone you follow — the label lives on the follow
# relationship, so unfollowing drops the category too.
FOLLOW_CATEGORY_FOLLOWING = "following"
FOLLOW_CATEGORY_FRIEND = "friend"
FOLLOW_CATEGORY_FAMILY = "family"
FOLLOW_CATEGORY_CHOICES = [
    (FOLLOW_CATEGORY_FOLLOWING, "Following"),
    (FOLLOW_CATEGORY_FRIEND, "Friend"),
    (FOLLOW_CATEGORY_FAMILY, "Family"),
]
FOLLOW_CATEGORIES = frozenset(value for value, _ in FOLLOW_CATEGORY_CHOICES)

# Per-post audience (issue #392). Nested circles, each a subset of the one
# before it: PUBLIC (anyone, even people who do not follow the author) ⊃
# FOLLOWING (everyone the author follows) ⊃ FRIENDS (people the author labeled
# friend or family) ⊃ FAMILY (family only). The author always sees their own
# post regardless of audience.
POST_AUDIENCE_PUBLIC = "public"
POST_AUDIENCE_FOLLOWING = "following"
POST_AUDIENCE_FRIENDS = "friends"
POST_AUDIENCE_FAMILY = "family"
POST_AUDIENCE_CHOICES = [
    (POST_AUDIENCE_PUBLIC, "Public"),
    (POST_AUDIENCE_FOLLOWING, "People I follow"),
    (POST_AUDIENCE_FRIENDS, "Friends"),
    (POST_AUDIENCE_FAMILY, "Family"),
]
POST_AUDIENCES = frozenset(value for value, _ in POST_AUDIENCE_CHOICES)

# Which follow-edge categories satisfy each non-public audience. Because the
# circles nest, a tighter audience is admitted by the closer categories only:
# a "friends" post reaches friends and family, a "family" post reaches family
# alone. PUBLIC is intentionally absent — it needs no follow edge at all.
AUDIENCE_ALLOWED_CATEGORIES = {
    POST_AUDIENCE_FOLLOWING: [
        FOLLOW_CATEGORY_FOLLOWING, FOLLOW_CATEGORY_FRIEND, FOLLOW_CATEGORY_FAMILY,
    ],
    POST_AUDIENCE_FRIENDS: [FOLLOW_CATEGORY_FRIEND, FOLLOW_CATEGORY_FAMILY],
    POST_AUDIENCE_FAMILY: [FOLLOW_CATEGORY_FAMILY],
}

# After this many worker attempts a post stuck in pending_classification is no
# longer re-enqueued by the sweep; it stays hidden (fail closed) and the sweep
# logs an error so an operator is alerted.
CLASSIFICATION_MAX_ATTEMPTS = 5

# Classification lifecycle of a user's profile photo (issue #7). A photo is
# uploaded to S3, stored on the user as pending, and classified off the request
# path by the same async pipeline posts use. Only an approved photo is ever
# shown to others; a rejected one is dropped (its S3 object cleaned up) and the
# owner is told in-app via profile_image_status/profile_image_reason_code so
# they can pick a different picture. "none" means the user has no photo (never
# set one, or removed it). Profile photos are not appealable — unlike a post,
# the fix is simply to choose another image — so there is no appealable/final
# split and no tombstone.
PROFILE_IMAGE_STATUS_NONE = "none"
PROFILE_IMAGE_STATUS_PENDING = "pending"
PROFILE_IMAGE_STATUS_APPROVED = "approved"
PROFILE_IMAGE_STATUS_REJECTED = "rejected"

# Native push notifications (issues #342/#343). A DeviceToken row is one device
# a user has registered to receive pop-up notifications on. The platform picks
# the delivery provider: iOS goes through APNs directly, Android and web through
# FCM. Push is best-effort and never the source of truth — a user who never
# receives it still learns the outcome via in-app reconciliation (#282).
DEVICE_PLATFORM_IOS = "ios"
DEVICE_PLATFORM_ANDROID = "android"
DEVICE_PLATFORM_WEB = "web"
DEVICE_PLATFORM_CHOICES = [
    (DEVICE_PLATFORM_IOS, "iOS"),
    (DEVICE_PLATFORM_ANDROID, "Android"),
    (DEVICE_PLATFORM_WEB, "Web"),
]
DEVICE_PLATFORMS = frozenset(value for value, _ in DEVICE_PLATFORM_CHOICES)

# Upper bound on a stored device token. APNs tokens are 64 hex chars; FCM
# registration tokens (Android and FCM-for-web) run ~150–350 chars. 1024 leaves
# generous headroom over any real provider token while staying well under
# PostgreSQL's ~2704-byte btree row limit — the token participates in the
# (platform, token) UNIQUE index, so a larger value could pass validation only
# to fail the insert at the index level.
MAX_DEVICE_TOKEN_LENGTH = 1024

# Machine-readable "type" on a push payload's data dict so a client can branch
# on why it was notified and deep-link accordingly. The post kinds carry a
# post_identifier the client opens on tap: the rejected post, the new post, or
# the post a comment, like or mention landed on. The follow kinds below carry a username.
PUSH_TYPE_POST_REJECTED = "post_rejected"
PUSH_TYPE_NEW_POST = "new_post"
PUSH_TYPE_NEW_COMMENT = "new_comment"
PUSH_TYPE_NEW_LIKE = "new_like"
# Someone tagged the recipient with @username in a post or comment (issue #635).
PUSH_TYPE_NEW_MENTION = "new_mention"
# Follow activity (issue #604): a follow request to a private account, a new
# follower of a public one, and a request's approval. These are about a person, not a post, so their data
# map carries the actor's `username` instead of a post_identifier.
PUSH_TYPE_FOLLOW_REQUEST = "follow_request"
PUSH_TYPE_NEW_FOLLOWER = "new_follower"
# The requester's side of an approved follow request: the owner accepted it.
PUSH_TYPE_FOLLOW_ACCEPTED = "follow_accepted"

# The master switch (issue #444): off silences every push type below it. It is
# a preference type only — no payload is ever sent with it.
PUSH_TYPE_ALL = "all"

# Who an interaction came from, from the recipient's side (issue #444): the
# category the recipient gave the actor on their own follow edge, or "other"
# when the recipient does not follow the actor at all. New posts only ever
# reach followers, so they have no "other" source; comments, mentions, likes, follow
# requests and new followers can come from anyone (for the last two, "other" is
# someone the recipient does not follow back). An accepted follow request always
# leaves the recipient following the owner, so it has no "other" source either.
PUSH_SOURCE_OTHER = "other"
PUSH_SOURCE_LABELS = {
    FOLLOW_CATEGORY_FOLLOWING: "From people I follow",
    FOLLOW_CATEGORY_FRIEND: "From friends",
    FOLLOW_CATEGORY_FAMILY: "From family",
    PUSH_SOURCE_OTHER: "From everyone else",
}
_FOLLOW_SOURCES = [FOLLOW_CATEGORY_FOLLOWING, FOLLOW_CATEGORY_FRIEND, FOLLOW_CATEGORY_FAMILY]
_ANY_SOURCE = _FOLLOW_SOURCES + [PUSH_SOURCE_OTHER]


def push_source_type(kind, source):
    """The per-source preference type under a push kind, e.g. new_post_friend."""
    return f"{kind}_{source}"


def _push_kind_rows(kind, label, sources):
    return [(kind, label, PUSH_TYPE_ALL)] + [
        (push_source_type(kind, source), PUSH_SOURCE_LABELS[source], kind) for source in sources]


# Registry of user-toggleable push notification types, as a tree (issue #444):
# (type, label, parent) in display order, every parent before its children.
# Each label is what the clients' Settings "Notifications" toggles show; the
# preferences endpoint returns one {type, label, parent, enabled} row per entry,
# and the clients render a toggle per row, indented under its parent and hidden
# while any ancestor is off. A push is delivered only when its type and every
# ancestor are on, so the master switch and each kind's switch silence
# everything beneath them without touching the children's own settings.
# Preferences default to enabled; send_push skips a type a user has turned off.
PUSH_TYPE_TREE = [
    (PUSH_TYPE_ALL, "Push notifications", None),
    (PUSH_TYPE_POST_REJECTED, "Post moderation", PUSH_TYPE_ALL),
    *_push_kind_rows(PUSH_TYPE_NEW_POST, "New posts", _FOLLOW_SOURCES),
    *_push_kind_rows(PUSH_TYPE_NEW_COMMENT, "Comments and replies", _ANY_SOURCE),
    *_push_kind_rows(PUSH_TYPE_NEW_MENTION, "Mentions", _ANY_SOURCE),
    *_push_kind_rows(PUSH_TYPE_NEW_LIKE, "Likes", _ANY_SOURCE),
    *_push_kind_rows(PUSH_TYPE_NEW_FOLLOWER, "New followers", _ANY_SOURCE),
    *_push_kind_rows(PUSH_TYPE_FOLLOW_REQUEST, "Follow requests", _ANY_SOURCE),
    *_push_kind_rows(PUSH_TYPE_FOLLOW_ACCEPTED, "Accepted follow requests", _FOLLOW_SOURCES),
]
PUSH_TYPE_PARENTS = {value: parent for value, _, parent in PUSH_TYPE_TREE}
PUSH_TYPES = frozenset(PUSH_TYPE_PARENTS)

# Lifecycle of an appeal a user files against hidden content or a ban.
APPEAL_STATUS_PENDING = "pending"
APPEAL_STATUS_APPROVED = "approved"
APPEAL_STATUS_DENIED = "denied"

# What an appeal can target.
APPEAL_TARGET_POST = "post"
APPEAL_TARGET_COMMENT = "comment"
APPEAL_TARGET_BAN = "ban"
APPEAL_TARGET_TYPES = (APPEAL_TARGET_POST, APPEAL_TARGET_COMMENT, APPEAL_TARGET_BAN)

# Error code returned when an outright-banned user attempts to authenticate
ACCOUNT_BANNED = "account_banned"

# Age policy. Registration and identity verification refuse anyone under
# MINIMUM_AGE outright (issue #337); an account is only ever created/verified
# for someone MINIMUM_AGE or older, so any identity-verified non-adult is
# necessarily between MINIMUM_AGE and ADULT_AGE. is_adult is set at/above
# ADULT_AGE. Verified minors (MINIMUM_AGE..ADULT_AGE-1) are segregated from
# adults and unverified accounts (issue #329).
MINIMUM_AGE = 16
ADULT_AGE = 18

# Error code returned when someone under MINIMUM_AGE tries to register or
# verify their identity. A stable machine-readable code (like ACCOUNT_BANNED)
# so clients can branch on it rather than parsing prose.
AGE_RESTRICTED = "age_restricted"

# Error code returned when a user whose email address has not been verified
# attempts to authenticate or call an authenticated endpoint
EMAIL_NOT_VERIFIED = "email_not_verified"

# The 401 error for a token whose session has ended: signed out from another
# device (issue #699), or evicted by a password change. Clients match it to drop
# their own copy of the session, so don't reword it.
INVALID_SESSION_TOKEN = "Invalid session token"

# How long an email verification link stays valid
EMAIL_VERIFICATION_TOKEN_HOURS = 24

# Two-factor authentication (TOTP). login_user returns a short-lived challenge
# instead of a session when the account has 2FA enabled; the challenge is
# exchanged for a session at login/2fa/ with a valid authenticator or recovery
# code.
TWO_FACTOR_CHALLENGE_MINUTES = 5
TWO_FACTOR_MAX_ATTEMPTS = 5
NUM_RECOVERY_CODES = 10
LEN_RECOVERY_CODE_HEX = 10

# Issuer label shown next to the account in authenticator apps
TOTP_ISSUER = "Positive Only Social"

# Error code returned by login/2fa/ when the challenge is gone — expired, already
# used, or invalidated. Clients branch on this to send the user back to the
# password step, so it is a stable machine-readable code (like ACCOUNT_BANNED)
# rather than prose that could be reworded or localized.
INVALID_TWO_FACTOR_CHALLENGE = "invalid_two_factor_challenge"

# Google sign-in (issue #10). Clients obtain a Google ID token natively and
# post it to login/google/; the server verifies it against Google's public keys
# and exchanges it for an ordinary session.
#
# Returned when the deployment has no GOOGLE_OAUTH_CLIENT_IDS configured. With
# no audience to check against, no ID token could ever be trusted, so the
# endpoint refuses rather than accepting tokens minted for someone else's app.
# Clients hide the Google button when their own client ID is unset, so this is
# the belt-and-braces case of a client that asks anyway.
GOOGLE_SIGN_IN_UNAVAILABLE = "google_sign_in_unavailable"

# Returned when the presented token is not a valid, unexpired Google ID token
# issued for one of our OAuth clients. Deliberately one code for every failure
# mode (bad signature, wrong audience, expired, malformed): telling a caller
# *which* check failed only helps someone probing the endpoint.
INVALID_GOOGLE_TOKEN = "invalid_google_token"

# Returned when the token is genuine but Google has not verified the address on
# it. The whole basis for linking a Google identity to an existing account — and
# for skipping our own verification email on a new one — is that Google has
# proven the user owns that mailbox, so an unverified claim is worth nothing.
GOOGLE_EMAIL_UNVERIFIED = "google_email_unverified"

# Returned when more than one account already holds the address on the token, so
# there is no single account to link the Google identity to. Nothing enforces
# email uniqueness in the database, so this is possible (two accounts registered
# with addresses differing only in case), and picking one arbitrarily is not a
# guess worth making. A stable code like the two above rather than prose, so
# clients can show their own copy without depending on backend wording.
GOOGLE_EMAIL_AMBIGUOUS = "google_email_ambiguous"

# Returned by login/google/ when the token belongs to nobody yet — so the call
# would create an account — but the request did not carry
# `accepted_policies: true`. Signing in to an existing account needs no consent
# step, but creating one does: a first Google sign-in from a login screen would
# otherwise make a member who never saw the privacy policy or the terms. Clients
# answer this code by showing both and retrying with the same ID token (Google's
# tokens stay valid for an hour) plus the flag. A stable code, like those above.
POLICY_ACCEPTANCE_REQUIRED = "policy_acceptance_required"

# Passkeys (issue #694). A WebAuthn ceremony starts with a random challenge from
# the server and has to finish with that same challenge signed by the device.
PASSKEY_CHALLENGE_MINUTES = 5
# Bounds what one account can store. Far more devices than anyone signs in on.
MAX_PASSKEYS_PER_USER = 20
MAX_PASSKEY_NAME_LENGTH = 50
DEFAULT_PASSKEY_NAME = "Passkey"
# The name the device shows for this site while saving or using a passkey.
PASSKEY_RP_NAME = "Vibes"

# Returned when a passkey response does not check out: unknown or removed
# passkey, expired or reused challenge, wrong site, bad signature. One code for
# all of them, for the same reason as INVALID_GOOGLE_TOKEN.
INVALID_PASSKEY = "invalid_passkey"

# Returned when adding a passkey to an account already at MAX_PASSKEYS_PER_USER.
PASSKEY_LIMIT_REACHED = "passkey_limit_reached"

# Returned when adding a passkey to an account with two-factor authentication
# on, without a valid authenticator or recovery code. Signing in with a passkey
# skips the code, so creating one has to ask for it.
INVALID_TWO_FACTOR_CODE = "invalid_two_factor_code"

# The current version of the privacy policy and terms of service, as the date of
# the last material change to either. Every client bundles its own copy of both
# texts and sends the version of the copy it actually showed (`policy_version`),
# and that is what PositiveOnlySocialUser.policies_accepted_version records — an
# old app build showing older text records the older date, not this one. Bump it,
# and the matching constant on each client (website/src/privacyPolicy.ts,
# GVOAppConstants.policyVersion, Constants.POLICY_VERSION), with every material
# change, so accounts that agreed to an older version can be told apart.
POLICY_VERSION = "2027-01-01"

# A Google account carries no username, so the first sign-in generates one from
# the email local part. Generated names must still satisfy Patterns.username
# (at least 10 word characters), so a short local part is padded and a taken name
# gets a numeric suffix. GENERATED_USERNAME_FALLBACK_PREFIX is used when the
# local part yields nothing usable — or when the text classifier rejects what it
# yielded, which must not block a sign-in over a name the user never chose.
GENERATED_USERNAME_FALLBACK_PREFIX = "friend"
MIN_GENERATED_USERNAME_LENGTH = 10
MAX_GENERATED_USERNAME_ATTEMPTS = 20

# The username column's max_length (Django's AbstractUser). Patterns.username
# must not allow more, or registration fails at the database.
MIN_USERNAME_LENGTH = 10
MAX_USERNAME_LENGTH = 150

# Regex Patterns to check against
class Patterns:
    password = r"^(?=.*[0-9])(?=.*[a-z])(?=.*[A-Z])(?=\S+$).{8,}$"
    login_password = r"^(?=\S+$).{8,}$"
    double = r"^\d{1,100}[.,]{0,1}\d{0,100}$"
    paragraph_of_chars = r"^[\w \n]{5,3000}$"
    # Opaque tokens (session management, login cookie). Not for usernames — see
    # `username` below, which is capped at the database column's length.
    alphanumeric = r"^\w{10,500}$"
    # Usernames: 10-150 word characters. The upper bound is the username
    # column's max_length (AbstractUser, 150); a longer name would pass a looser
    # pattern and then fail at the database instead of as a validation error.
    # \Z, not $: is_valid_pattern uses re.findall, and $ also matches before a
    # trailing newline, which would let a 151-character name ending in a newline through.
    username = r"^\w{%d,%d}\Z" % (MIN_USERNAME_LENGTH, MAX_USERNAME_LENGTH)
    # A user-search prefix. Capped at the longest possible username, since a
    # longer fragment cannot match anyone.
    short_alphanumeric = r"^\w{3,%d}\Z" % MAX_USERNAME_LENGTH
    single_letter = r"^[a-zA-Z]{1}$"
    name = r"^[a-zA-Z]{3,100}$"
    digits_only = r"^\d{1,100}$"
    slash_date = r"[\d+/]{3,100}$"
    digits_and_dashes = r"^[\d-]{3,100}$"
    phone_number = r"^(\+\d{1,2}\s?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}$"
    alphanumeric_with_spaces = r"^[\w ]{5,100}$"
    email = r"^[^@]+@[^@]+\.[^@]+$"
    # A policy version: the YYYY-MM-DD date of the policies a client displayed.
    policy_version = r"^\d{4}-\d{2}-\d{2}\Z"
    uuid4 = r"^[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}\Z$"
    boolean = r"^(?i)(true|false)$"
    json_dict_of_upper_and_lower_case_chars = r"^[\]\[{}:\"\\, a-zA-Z]{2,5000}$"
    ipv6 = r"(([0-9a-fA-F]{1,4}:){7,7}[0-9a-fA-F]{1,4}|([0-9a-fA-F]{1,4}:){1,7}:|([0-9a-fA-F]{1,4}:){1,6}:[0-9a-fA-F]{1,4}|([0-9a-fA-F]{1,4}:){1,5}(:[0-9a-fA-F]{1,4}){1,2}|([0-9a-fA-F]{1,4}:){1,4}(:[0-9a-fA-F]{1,4}){1,3}|([0-9a-fA-F]{1,4}:){1,3}(:[0-9a-fA-F]{1,4}){1,4}|([0-9a-fA-F]{1,4}:){1,2}(:[0-9a-fA-F]{1,4}){1,5}|[0-9a-fA-F]{1,4}:((:[0-9a-fA-F]{1,4}){1,6})|:((:[0-9a-fA-F]{1,4}){1,7}|:)|fe80:(:[0-9a-fA-F]{0,4}){0,4}%[0-9a-zA-Z]{1,}|::(ffff(:0{1,4}){0,1}:){0,1}((25[0-5]|(2[0-4]|1{0,1}[0-9]){0,1}[0-9])\.){3,3}(25[0-5]|(2[0-4]|1{0,1}[0-9]){0,1}[0-9])|([0-9a-fA-F]{1,4}:){1,4}:((25[0-5]|(2[0-4]|1{0,1}[0-9]){0,1}[0-9])\.){3,3}(25[0-5]|(2[0-4]|1{0,1}[0-9]){0,1}[0-9]))"
    ipv4 = r"^((25[0-5]|(2[0-4]|1\d|[1-9]|)\d)\.?\b){4}$"
    image_url = (
        r"^https://(?:(?:[A-Za-z0-9.-]+)\.s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com/"
        r"|s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com/[A-Za-z0-9.-]+/)[^\s?#]+(?:\?[^\s#]*)?$"
    )
    alphanumeric_with_special_chars = r"^[\w\W]+$"
    totp_code = r"^\d{6}$"
    recovery_code = r"^[0-9a-f]{10}$"
    # A JWS in compact serialization — three base64url segments — which is the
    # shape of a Google ID token. This is only a cheap "don't bother Google with
    # obvious junk" gate; the signature, issuer, audience and expiry are all
    # checked properly by google.oauth2.id_token during verification. The upper
    # bound keeps an attacker from making us hash a megabyte of base64.
    google_id_token = r"^[A-Za-z0-9_-]{4,2048}\.[A-Za-z0-9_-]{4,4096}\.[A-Za-z0-9_-]{4,2048}$"
    hex_token = r"^[0-9a-f]{64}$"
    # A single hashtag, without the leading '#'. Word characters only (unicode
    # letters, digits, underscore), matching what extract_tag_names harvests
    # from a caption. The upper bound is MAX_TAG_LENGTH (defined below): it is
    # inlined as 100 because that constant is declared after this class — keep
    # the two in sync if MAX_TAG_LENGTH ever changes.
    tag = r"^\w{1,100}$"

class Params:
    username = "USERNAME"
    email = "EMAIL"
    password = "PASSWORD"
    new_password = "NEW_PASSWORD"
    username_or_email = f"{username}_OR_{email}"
    user_id = "USER_ID"
    image_url = "IMAGE_URL"
    comment = "COMMENT"
    reset_token = "RESET_TOKEN"
    verification_token = "VERIFICATION_TOKEN"
    ip = "IP"
    session_management_token = "SESSION_MANAGEMENT_TOKEN"
    series_identifier = "SERIES_IDENTIFIER"
    login_cookie_token = "LOGIN_COOKIE_TOKEN"
    remember_me = "REMEMBER_ME"
    accepted_policies = "ACCEPTED_POLICIES"
    policy_version = "POLICY_VERSION"
    caption = "CAPTION"
    caption_font = "CAPTION_FONT"
    background_color = "BACKGROUND_COLOR"
    body_formatting = "BODY_FORMATTING"
    image = "IMAGE_URL"
    post_identifier = "POST_IDENTIFIER"
    reason = "REASON"
    comment_text = "COMMENT_TEXT"
    comment_thread_identifier = "COMMENT_THREAD_IDENTIFIER"
    comment_identifier = "COMMENT_IDENTIFIER"
    username_fragment = "USERNAME_FRAGMENT"
    tag = "TAG"
    challenge_token = "CHALLENGE_TOKEN"
    totp_code = "TOTP_CODE"
    recovery_code = "RECOVERY_CODE"
    bio = "BIO"
    mood = "MOOD"
    platform = "PLATFORM"
    token = "TOKEN"
    notification_type = "TYPE"
    enabled = "ENABLED"
    id_token = "ID_TOKEN"
    comments_disabled = "COMMENTS_DISABLED"
    uncompressed = "UNCOMPRESSED"
    image_sha256 = "IMAGE_SHA256"
    credential = "CREDENTIAL"
    name = "NAME"

class Fields:
    is_adult = 'is_adult'
    user_id = "user_id"
    series_identifier = "series_identifier"
    login_cookie_token = "login_cookie_token"
    # Set by the website to keep the remember-me credentials in an HttpOnly
    # cookie instead of the JSON body (issue #268).
    remember_me_cookie = "remember_me_cookie"
    session_management_token = "session_management_token"
    # The random ID an app install sends with every login (issue #693).
    device_id = "device_id"
    post_identifier = "post_identifier"
    image_url = "image_url"
    original_image_url = "original_image_url"
    # A short BlurHash string the clients decode into a blurred preview shown
    # while the image loads (issue #387). Null for text-only posts and until the
    # classification worker has computed it.
    image_blurhash = "image_blurhash"
    upload_url = "upload_url"
    # Uncompressed post images (issue #651). `uncompressed` asks for one when
    # posting; `is_uncompressed` marks one in every post payload.
    uncompressed = "uncompressed"
    is_uncompressed = "is_uncompressed"
    image_sha256 = "image_sha256"
    uncompressed_images_used = "uncompressed_images_used"
    uncompressed_image_limit = "uncompressed_image_limit"
    max_uncompressed_image_bytes = "max_uncompressed_image_bytes"
    # On the post's own page, author only: the swap of its photo for the
    # original that is being checked or didn't go through, else null.
    image_replacement = "image_replacement"
    message = "message"
    # A user's own profile photo (the approved, live one) and, for the owner,
    # the pending/rejected state of a photo still under async review.
    profile_image_url = "profile_image_url"
    profile_image_original_url = "profile_image_original_url"
    # The avatar's BlurHash (issue #460) — the profile counterpart of
    # image_blurhash. Null until the worker has computed one (or when it failed).
    profile_image_blurhash = "profile_image_blurhash"
    pending_profile_image_url = "pending_profile_image_url"
    profile_image_status = "profile_image_status"
    profile_image_reason_code = "profile_image_reason_code"
    # An author's approved profile photo, threaded through every list/detail
    # payload next to author_username (compressed variant + full-res fallback,
    # mirroring image_url/original_image_url for posts).
    author_profile_image_url = "author_profile_image_url"
    author_profile_image_original_url = "author_profile_image_original_url"
    author_profile_image_blurhash = "author_profile_image_blurhash"
    # The author's mood (issue #628), shown beside their name on posts and
    # comments; "" when they have none.
    author_mood = "author_mood"
    caption = "caption"
    caption_font = "caption_font"
    background_color = "background_color"
    body_formatting = "body_formatting"
    post_likes = "post_likes"
    comment_count = "comment_count"
    comment_thread_identifier = "comment_thread_identifier"
    comment_identifier = "comment_identifier"
    username = "username"
    post_count = "post_count"
    following_count = "following_count"
    follower_count = "follower_count"
    is_following = "is_following"
    # The viewer's relationship category for a profile user (null when not
    # following), and the group/audience selectors introduced in issue #392.
    follow_category = "follow_category"
    # Private accounts (issue #96): whether a profile is private, whether the
    # viewer has a follow request pending on it, and (owner-only) how many
    # incoming requests are waiting for a decision.
    is_private = "is_private"
    # Account settings for changing the username or email (issue #594): the
    # address waiting on its confirmation link, whether the account has a
    # password to re-enter (a Google-only account re-authenticates with Google
    # instead), and when the next rename is allowed (null when it is now).
    pending_email = "pending_email"
    has_password = "has_password"
    next_username_change_time = "next_username_change_time"
    # The name this account gave up whose hold is still running, and until when
    # (issue #594); both null when there is no such hold. Clients count that
    # exact name — not whatever name they had cached — as the user's own only
    # until then: after it, or for any other old name, someone else may hold it.
    former_username = "former_username"
    former_username_held_until = "former_username_held_until"
    follow_request_pending = "follow_request_pending"
    follow_request_count = "follow_request_count"
    # Each incoming follow request row's id, the keyset cursor for paging the
    # list (`?after=<request_id>` returns older requests).
    request_id = "request_id"
    category = "category"
    # Time window for the Top posts scoreboard (issue #558): one of TOP_POST_PERIODS.
    period = "period"
    audience = "audience"
    # Whether the post's author has turned off commenting (issue #492) — set at
    # creation or toggled afterward via lock_comments/unlock_comments. Existing
    # comments stay visible; only new top-level comments and replies are blocked.
    comments_disabled = "comments_disabled"
    is_liked = "is_liked"
    is_saved = "is_saved"
    is_reported = "is_reported"
    report_reason = "report_reason"
    author_username = "author_username"
    email = "email"
    password = "password"
    new_password = "new_password"
    remember_me = "remember_me"
    ip = "ip"
    # The signed-in devices list (issue #699).
    devices = "devices"
    device_identifier = "device_identifier"
    device_name = "device_name"
    login_time = "login_time"
    last_active_time = "last_active_time"
    is_current = "is_current"
    username_or_email = "username_or_email"
    reason = "reason"
    comment_text = "comment_text"
    body = "body"
    creation_time = "creation_time"
    updated_time = "updated_time"
    # When a caption or comment was last edited by its author (issue #462);
    # null when it never was.
    edited_time = "edited_time"
    comment_likes = "comment_likes"
    identity_is_verified = "identity_is_verified"
    membership_number = "membership_number"
    bio = "bio"
    mood = "mood"
    reset_token = "reset_token"
    verification_token = "verification_token"
    hidden = "hidden"
    hidden_reason = "hidden_reason"
    reason_code = "reason_code"
    appealable = "appealable"
    appeal_identifier = "appeal_identifier"
    status = "status"
    resolution_note = "resolution_note"
    resolved_time = "resolved_time"
    content_snapshot = "content_snapshot"
    target_type = "target_type"
    target_identifier = "target_identifier"
    has_appeal = "has_appeal"
    two_factor_required = "two_factor_required"
    challenge_token = "challenge_token"
    # The Google ID token a client posts to login/google/, and the flag the
    # response sets when that sign-in created the account rather than logging
    # in to an existing one (so clients can greet a brand-new member).
    id_token = "id_token"
    created_account = "created_account"
    # Sent by a client once the user has agreed to the privacy policy and terms
    # of service. Required by login/google/ before it will create an account
    # (see POLICY_ACCEPTANCE_REQUIRED); recorded, when sent, by register/.
    accepted_policies = "accepted_policies"
    # Which version (a POLICY_VERSION-style date) of the policies the client
    # showed when the user agreed. Recorded as-is alongside accepted_policies.
    policy_version = "policy_version"
    # The version the signed-in user last agreed to, as recorded in
    # PositiveOnlySocialUser.policies_accepted_version; null when nothing is on
    # record. Returned by me/ and policies/accept/ so clients can skip the
    # terms and privacy-policy re-accept prompt (issues #620/#632) when it is
    # current.
    policies_accepted_version = "policies_accepted_version"
    totp_code = "totp_code"
    recovery_code = "recovery_code"
    totp_secret = "totp_secret"
    otpauth_uri = "otpauth_uri"
    recovery_codes = "recovery_codes"
    totp_enabled = "totp_enabled"
    # Passkeys (issue #694). `public_key` carries the WebAuthn options a client
    # hands to its platform API and `credential` the response it gets back, both
    # in the JSON forms the WebAuthn spec defines.
    public_key = "public_key"
    credential = "credential"
    passkey = "passkey"
    passkeys = "passkeys"
    passkey_id = "passkey_id"
    nonce = "nonce"
    last_used_time = "last_used_time"
    tags = "tags"
    # Positive interest tags (issues #446/#35). `categories`/`freeform` are the
    # POST /interests/set/ and GET /interests/ body keys; `interest_categories`/
    # `interest_freeform` are the distinct keys interests ride under in the
    # register payload (so they don't collide with anything else there).
    categories = "categories"
    freeform = "freeform"
    interest_categories = "interest_categories"
    interest_freeform = "interest_freeform"
    options = "options"
    slug = "slug"
    name = "name"
    accepted = "accepted"
    rejected = "rejected"
    text = "text"
    platform = "platform"
    token = "token"
    # Push notification preferences (Settings toggles).
    notification_type = "type"
    enabled = "enabled"
    label = "label"
    parent = "parent"
    preferences = "preferences"

# Lengths of things
LEN_LOGIN_COOKIE_TOKEN = 32
LEN_SESSION_MANAGEMENT_TOKEN = 32

# The website's remember-me cookie (issue #268), holding
# "<series identifier>.<login cookie token>". Browsers only accept a __Host-
# name from the API host itself, over HTTPS, so no sibling subdomain can plant
# one. Every remember-me login renews the year.
REMEMBER_ME_COOKIE_NAME = "__Host-remember_me"
REMEMBER_ME_COOKIE_MAX_AGE_SECONDS = 365 * 24 * 60 * 60

# Size of post batches
POST_BATCH_SIZE = 10

# Size of comment batches
COMMENT_BATCH_SIZE = 30

# Size of comment thread batches
COMMENT_THREAD_BATCH_SIZE = 10

# Size of "who liked this" batches (issue #478). Larger than a post batch
# because a liker row is a single line of text and an avatar, so a scroll
# through them costs far less than a screen of images.
LIKE_BATCH_SIZE = 30
# Incoming follow requests per page (issue #96): a popular private account can
# accumulate an unbounded backlog, so the list is paginated like likers.
FOLLOW_REQUEST_BATCH_SIZE = 30

# Top posts scoreboard (issue #558): the selectable windows, as rolling
# lookbacks in days from now, and how deep the ranking goes. Batches past
# TOP_POSTS_LIMIT come back empty — it is a "top N" board, not a second
# endless feed. The limit caps what is returned, not the ranking work: each
# request still filters the whole window and counts every candidate's likes
# before slicing, which grows with the window (year especially). Pre-computing
# the boards to bound that is issue #559.
TOP_POST_PERIOD_DAY = "day"
TOP_POST_PERIOD_WEEK = "week"
TOP_POST_PERIOD_MONTH = "month"
TOP_POST_PERIOD_YEAR = "year"
TOP_POST_PERIOD_DAYS = {
    TOP_POST_PERIOD_DAY: 1,
    TOP_POST_PERIOD_WEEK: 7,
    TOP_POST_PERIOD_MONTH: 30,
    TOP_POST_PERIOD_YEAR: 365,
}
TOP_POST_DEFAULT_PERIOD = TOP_POST_PERIOD_WEEK
TOP_POSTS_LIMIT = 100

# Top profiles scoreboard (issue #588): the public accounts with the most
# followers, shown beside Top posts. All-time rather than per period — it ranks
# the current follower total, not followers gained in a window. Batched and
# capped like Top posts; batches past TOP_PROFILES_LIMIT come back empty.
TOP_PROFILES_BATCH_SIZE = 20
TOP_PROFILES_LIMIT = 100

# Maximum lengths for user-authored text, counted as unicode code points
# (Python's len() on a str is code-point based, so these limits are unicode
# aware rather than restricted to ASCII bytes).
MAX_CAPTION_LENGTH = 125
MAX_COMMENT_LENGTH = 500
MAX_APPEAL_REASON_LENGTH = 1000
MAX_BIO_LENGTH = 500

# Uncompressed post images (issue #651). How many an account may hold at once
# unless its own `uncompressed_image_limit` says otherwise, and how large one
# may be. The pixel cap leaves room for a 48 MP phone photo while keeping what
# the workers have to decode bounded.
DEFAULT_UNCOMPRESSED_IMAGE_LIMIT = 25
# Where swapping an existing post's photo for the original stands. There is no
# "approved": the swap is then done and its record deleted.
IMAGE_REPLACEMENT_PENDING = 'pending'
IMAGE_REPLACEMENT_DIFFERENT = 'different_photo'
IMAGE_REPLACEMENT_REJECTED = 'rejected'
IMAGE_REPLACEMENT_FAILED = 'failed'
MAX_UNCOMPRESSED_IMAGE_BYTES = 25 * 1024 * 1024
MAX_UNCOMPRESSED_IMAGE_PIXELS = 50_000_000
# What every client compresses an ordinary post image down to before uploading.
MAX_COMPRESSED_IMAGE_BYTES = 10 * 1024 * 1024

# Profile "mood" (issue #628): a short line — usually an emoji and a word —
# shown next to the username on a profile and beside the author's name on
# every post and comment, which is why the cap is so tight. A user either picks one of
# MOOD_PRESETS or writes their own. A preset is already known to be positive, so
# it is stored without a classifier call; anything else is free text and is
# moderated synchronously, exactly like a bio. Every client mirrors this list
# and MAX_MOOD_LENGTH; a client whose list drifts only costs a classifier call,
# since a string that is not an exact preset is simply treated as free text.
# Each emoji is a single code point (no variation selectors or ZWJ sequences)
# so the strings compare equal on every platform.
MAX_MOOD_LENGTH = 10
MOOD_PRESETS = (
    "😊 Happy",
    "🥰 Grateful",
    "😌 Calm",
    "🤩 Excited",
    "💪 Driven",
    "😎 Chill",
    "🎉 Festive",
    "🤗 Loved",
    "🌱 Growing",
    "🌞 Sunny",
    "✨ Inspired",
    "🧘 Peaceful",
)

# Hashtags (#tag) harvested from a caption. A tag is at most MAX_TAG_LENGTH
# code points (matching Patterns.tag) and a single post keeps at most
# MAX_TAGS_PER_POST of them — a caption is already capped at
# MAX_CAPTION_LENGTH, so this is a belt-and-suspenders bound on abuse.
MAX_TAG_LENGTH = 100
MAX_TAGS_PER_POST = 30

# How many distinct @username mentions in one caption or comment notify someone
# (issue #635); any after that are plain text.
MAX_MENTIONS_PER_TEXT = 10

# =============================================================================
# POSITIVE INTEREST TAGS (issues #446 / #35)
# =============================================================================
# The curated, closed vocabulary of "positive interest" buckets a user can pick
# from (in Settings and at registration) and that the offline categorizer
# assigns to posts. This is the single source of truth: the seed data migration
# and the GET /interests/options/ endpoint both read it, and both the freeform
# mapper and the post categorizer intersect the model's output against these
# slugs. `slug` is the stable machine key (sent over the wire, stored on the
# InterestCategory row); the name is the human label the clients display.
#
# Kept deliberately separate from the open-vocabulary hashtag Tag table: a
# hashtag is whatever a user typed in a caption, whereas an interest bucket is a
# controlled label the feed-weighting join relies on being finite and stable.
INTEREST_CATEGORY_CHOICES = [
    ("nature", "Nature"),
    ("animals", "Animals"),
    ("sports", "Sports"),
    ("art", "Art"),
    ("music", "Music"),
    ("food", "Food"),
    ("travel", "Travel"),
    ("science", "Science"),
    ("technology", "Technology"),
    ("fitness", "Fitness"),
    ("family", "Family"),
    ("friends", "Friends"),
    ("humor", "Humor"),
    ("gratitude", "Gratitude"),
    ("kindness", "Kindness"),
    ("community", "Community"),
    ("learning", "Learning"),
    ("achievement", "Achievement"),
    ("faith", "Faith"),
    ("wellness", "Wellness"),
    ("outdoors", "Outdoors"),
    ("books", "Books"),
    ("gaming", "Gaming"),
    ("photography", "Photography"),
]
# Frozenset of the valid slugs, for cheap membership checks when validating an
# incoming payload or a model's raw output.
INTEREST_CATEGORY_SLUGS = frozenset(slug for slug, _ in INTEREST_CATEGORY_CHOICES)

# A user keeps at most this many freeform interest terms (each a short phrase
# they typed that passed the positivity check). Bounds the synchronous
# classifier work a single /interests/ write can trigger.
MAX_FREEFORM_INTERESTS = 20
# Max length (unicode code points) of a single freeform interest term.
MAX_FREEFORM_INTEREST_LENGTH = 100
# How much of a rejected (over-length) term is echoed back to the client so it
# can show the user what they typed. Deliberately well above
# MAX_FREEFORM_INTEREST_LENGTH so an elided term still reads as clearly too
# long, while bounding the response for a crafted payload whose single term is
# as large as the request body allows.
REJECTED_TEXT_ECHO_LIMIT = MAX_FREEFORM_INTEREST_LENGTH * 2
# Most interest buckets the offline categorizer assigns to one post — a handful
# of "what this is about" labels, not an exhaustive tagging.
MAX_INTEREST_TAGS_PER_POST = 3
# Feed weighting: a post's hot-rank score is multiplied by
# (1 + INTEREST_BOOST * overlap), where overlap is the number of interest
# buckets the post shares with the viewer — a LINEAR boost in the overlap, not
# (1 + INTEREST_BOOST) applied per bucket. 0 would disable the feature; a larger
# value surfaces on-interest posts more aggressively. Tunable.
INTEREST_BOOST = 0.5

# =============================================================================
# USER REPORTS & MODERATION REVIEW (issue #467)
# =============================================================================
# Reports used to hide content by headcount: past N reports a post or comment
# was hidden automatically. That is trivially abusable — a coordinated group
# could take down anything, and a user could be spammed off the platform — so
# a report count now hides nothing at all. Instead the first report on a piece
# of content opens a ModerationReview, which drives two stages:
#
#   1. Automated re-review. The same classifier cascade that gated the content
#      at creation is re-run on the CONTENT ALONE — the number of reports and
#      the reporters' own words are never shown to the model, so nothing a
#      reporter does can influence the verdict. Only a rejection hides the
#      content (appealably, reason "classifier"). A provider outage escalates
#      to a human instead of hiding: reports can never fail closed.
#   2. Human review. Content the re-review cleared is escalated to the admin
#      queue once REPORTS_AFTER_CLEAR_BEFORE_ESCALATION further reports arrive.
#      A moderator hides it (reason "reports") or dismisses the reports, and a
#      dismissal is terminal — the content is immune to further review, so a
#      brigade cannot reopen it by piling on.
#
# Lifecycle of a ModerationReview. "pending" is queued for automated review;
# "cleared" means the re-review found nothing (content stays visible);
# "escalated" is waiting on a human; "hidden" and "dismissed" are the terminal
# outcomes of a decision (by the classifier or a moderator).
REVIEW_STATUS_PENDING = "pending"
REVIEW_STATUS_CLEARED = "cleared"
REVIEW_STATUS_ESCALATED = "escalated"
REVIEW_STATUS_HIDDEN = "hidden"
REVIEW_STATUS_DISMISSED = "dismissed"

# Statuses no further report can move a review out of: a decision has been made
# about this content, so piling on more reports achieves nothing.
TERMINAL_REVIEW_STATUSES = (REVIEW_STATUS_HIDDEN, REVIEW_STATUS_DISMISSED)

# What a ModerationReview is about. A post or a comment reuses the appeal target
# names; an account (issue #602) is reviewed as its username, bio and approved
# profile photo together.
REVIEW_TARGET_ACCOUNT = "account"

# How many reports arriving AFTER an automated re-review cleared the content
# escalate it to a human moderator. Deliberately small: escalating costs a queue
# entry, never a hide, so there is no harm in a low bar — and no benefit to a
# brigade in crossing it, since the outcome is a person looking at the content.
REPORTS_AFTER_CLEAR_BEFORE_ESCALATION = 3

# Most reports one account may file per rolling 24 hours, counted across posts,
# comments and accounts together. Well above what a genuine user files and far below what
# mass-reporting needs, so one account cannot flood the review queue. Enforced
# on top of the per-endpoint rate limits.
MAX_REPORTS_PER_USER_PER_DAY = 30

# =============================================================================
# TEXT FORMATTING (issue #318)
# =============================================================================
# Post captions carry a whole-caption font choice and a whole-tile background
# color; comments carry inline formatting as a list of range "spans". All of
# these are curated allow-lists rather than free-form values so every client
# (web, iOS, Android) can map a key to a concrete, legible font/color and the
# set of stored values stays bounded and safe. The default key reproduces the
# pre-#318 rendering, so absent/legacy values need no special handling.
DEFAULT_STYLE_KEY = "default"

# Font keys a caption may use. Each client maps the key to a real font family
# (e.g. "serif" -> a serif face); "default" is the platform's normal UI font.
ALLOWED_CAPTION_FONTS = frozenset({
    DEFAULT_STYLE_KEY, "serif", "monospace", "rounded", "handwriting",
})

# Background-color keys for a post tile. Each client maps the key to a concrete
# (contrast-checked) color; "default" is the normal tile background.
ALLOWED_BACKGROUND_COLORS = frozenset({
    DEFAULT_STYLE_KEY, "sky", "mint", "blush", "lemon", "lavender",
})

# Text-size keys an inline comment span may use.
ALLOWED_TEXT_SIZES = frozenset({"small", "normal", "large", "xlarge"})

# Cap on the number of formatting spans on a single comment, so a crafted
# request cannot attach an unbounded amount of range metadata.
MAX_COMMENT_FORMAT_SPANS = 100

# verify_reset lockout: lock the account after this many consecutive failures
VERIFY_RESET_MAX_ATTEMPTS = 5
VERIFY_RESET_LOCKOUT_MINUTES = 15

# Changing a username or email (issue #594).
#
# A username can be changed once per USERNAME_CHANGE_COOLDOWN_DAYS, so renaming
# cannot be used to churn through names to dodge reports and blocks, or to
# cycle impersonation names. The name given up stays reserved for its former
# owner for USERNAME_HOLD_DAYS (see UsernameHold): nobody else can take it, and
# profile routes still resolve it, so old links keep working.
USERNAME_CHANGE_COOLDOWN_DAYS = 30
USERNAME_HOLD_DAYS = 30

# Returned when the requested username is in use or held for someone else. A
# stable code (like ACCOUNT_BANNED) so clients can show their own copy.
USERNAME_TAKEN = "username_taken"

# Returned when the account renamed less than USERNAME_CHANGE_COOLDOWN_DAYS ago;
# the response carries next_username_change_time.
USERNAME_CHANGE_TOO_SOON = "username_change_too_soon"

# Returned when another account already holds the requested email address
# (compared case-insensitively — see request_email_change).
EMAIL_IN_USE = "email_in_use"

# Returned when changing the email cannot prove the caller is the owner: the
# password (or, for a Google-only account, a fresh Google ID token for the
# linked Google account) is missing or wrong.
REAUTHENTICATION_REQUIRED = "reauthentication_required"

# How long the link confirming a new email address stays valid.
EMAIL_CHANGE_TOKEN_HOURS = 24
