//
//  GVOAppConstants.swift
//  Vibes
//

import Foundation


//This ensusres interoperabilty with Kotlin
//So we can declare consnants here and expode then to Android.

@objc class GVOAppConstants : NSObject {
    
    static let accountBannedError = "account_banned"
    static let accountSuspendedMessage = "Your account has been suspended for violating our community guidelines."
    static let authHeaderField = "Authorization"
    static let badServerResponse = "The server returned an unsuccessful status code: "
    // Maximum lengths for user-authored text, mirroring MAX_CAPTION_LENGTH /
    // MAX_COMMENT_LENGTH / MAX_BIO_LENGTH in backend/user_system/constants.py.
    static let maxCaptionLength = 125
    static let maxCommentLength = 500
    static let maxBioLength = 500
    // Profile mood (issue #628), mirroring MAX_MOOD_LENGTH / MOOD_PRESETS in
    // backend/user_system/constants.py. The server stores a preset without a
    // classifier call and moderates anything else like a bio, so a drifted
    // list only costs a classification.
    static let maxMoodLength = 10
    static let moodPresets: [String] = [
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
    ]
    // Positive interest tags (issues #446/#35), mirroring
    // MAX_FREEFORM_INTEREST_LENGTH / MAX_FREEFORM_INTERESTS in the backend.
    static let maxFreeformInterestLength = 100
    static let maxFreeformInterests = 20
    // How much of a rejected (over-length) term the backend echoes back, so
    // the stub can bound it identically. Well above the length limit, so an
    // elided term still reads as clearly too long.
    static let rejectedTextEchoLimit = 200
    static let baseURL = "https://api.smiling.social/user_index/"
    static let bearer = "Bearer"
    static let decodingError = "Failed to decode the server response: "
    static let emailNotVerifiedError = "email_not_verified"
    /// The 401 error for a session that has ended: signed out from another
    /// device (issue #699), or evicted by a password change.
    static let invalidSessionTokenError = "Invalid session token"

    // Error codes from the username and email change endpoints (issue #594),
    // and the copy each maps to (see APIError.userFacingMessage).
    static let usernameTakenError = "username_taken"
    static let usernameChangeTooSoonError = "username_change_too_soon"
    static let emailInUseError = "email_in_use"
    static let reauthenticationRequiredError = "reauthentication_required"
    static let accountChangeMessages: [String: String] = [
        usernameTakenError: "That username is already taken.",
        usernameChangeTooSoonError: "You've changed your username recently. Please try again later.",
        emailInUseError: "Another account already uses that email address.",
        reauthenticationRequiredError: "That didn't confirm it's you. Please check your password or Google account and try again.",
    ]
    // Error codes from the passkey endpoints (issue #694), mapped the same way.
    static let invalidPasskeyError = "invalid_passkey"
    static let passkeyMessages: [String: String] = [
        invalidPasskeyError: "That passkey didn't work. Please try again or use another way to sign in.",
        "passkey_limit_reached": "You have the most passkeys an account can have. Remove one to add another.",
        "invalid_two_factor_code": "That two-factor code didn't work. Please try a new one.",
        googleSignInUnavailableError: "Google sign-in isn't available right now. Please try again later.",
    ]
    // Returned by login/2fa/ when the challenge is expired, used, or invalid.
    // A stable code (like the two above) rather than prose, so the login screen
    // can branch on it without depending on backend wording.
    static let invalidTwoFactorChallengeError = "invalid_two_factor_challenge"
    static let emailNotVerifiedMessage = "Please verify your email address first — check your inbox for the verification link."
    // Error codes login/google/ answers with (issue #10), and the copy each maps
    // to. The backend returns stable codes rather than prose (see
    // backend/user_system/constants.py), so the wording lives here.
    static let googleEmailUnverifiedError = "google_email_unverified"
    static let googleEmailUnverifiedMessage = "Google hasn't verified the email address on that account, so we can't use it to sign you in."
    static let googleEmailAmbiguousError = "google_email_ambiguous"
    static let googleEmailAmbiguousMessage = "More than one account already uses that email address. Please sign in with your password."
    static let invalidGoogleTokenError = "invalid_google_token"
    static let googleSignInUnavailableError = "google_sign_in_unavailable"
    static let googleSignInUnavailableMessage = "Google sign-in isn't available right now. Please sign in with your password."
    static let googleSignInFailedMessage = "Google sign-in failed. Please try again."
    // Not an error to show: login/google/ answers with this when the sign-in
    // would create an account and the user hasn't yet agreed to the privacy
    // policy and terms. LoginView asks, then retries with consent.
    static let policyAcceptanceRequiredError = "policy_acceptance_required"
    static let googleSignUpConsentTitle = "Create your account"
    static let googleSignUpConsentIntro = "There's no Vibes account for that Google account yet. Signing in will create one, so please read our Terms of Service and Privacy Policy to the end and agree to them first."
    static let encodingError = "Failed to encode the request body: "
    static let emptyString = ""
    static let get = "GET"
    static let httpHeaderField = "Content-Type"
    static let userAgentHeaderField = "User-Agent"
    static let invalidURL = "The URL provided was invalid."
    static let keychainService = "positive-only-social.Positive-Only-Social"
    /// The tab index of the signed-in user's own profile (issue #347). Tapping
    /// your own username anywhere in the app selects this tab instead of
    /// pushing a second copy of your profile.
    static let profileTabIndex = 0
    static let feedTabIndex = 1
    static let newPostTabIndex = 2
    static let settingsTabIndex = 3
    static let pathSegmenProfile = "profile"
    static let pathSegmenSearch = "search"
    static let pathSegmentAppeals = "appeals"
    static let pathSegmentBio = "bio"
    static let pathSegmentMood = "mood"
    static let pathSegmentBlock = "block"
    static let pathSegmentBlocked = "blocked"
    // POST /password/change/ — change the signed-in account's password (#197).
    static let pathSegmentChange = "change"
    static let pathSegmentConfirm = "confirm"
    static let pathSegmentDisable = "disable"
    static let pathSegmentSetup = "setup"
    static let pathSegmentTotp = "totp"
    static let pathSegmentTwoFactor = "2fa"
    static let pathSegmentHidden = "hidden"
    static let pathSegmentMine = "mine"
    static let pathSegmentSubmit = "submit"
    // Posting a comment hits the singular `comment/` route; the plural
    // `comments/` route is only the GET that fetches a batch of threads.
    static let pathSegmentComment = "comment"
    static let pathSegmentComments = "comments"
    static let pathSegmentCreate = "create"
    static let pathSegmentDelete = "delete"
    // POST posts/<id>/edit/ and .../comments/<id>/edit/ — author-only edits of
    // a caption or a comment (issue #462).
    static let pathSegmentEdit = "edit"
    // POST posts/<id>/audience/ and .../comments/<id>/audience/ — author-only
    // changes to who may see a post or comment (issue #650).
    static let pathSegmentAudience = "audience"
    // POST devices/register/ registers this device's APNs token (issue #342).
    static let pathSegmentDevices = "devices"
    static let pathSegmentDetails = "details"
    static let pathSegmentFollow = "follow"
    // Private accounts & follow requests (issue #96): users/follow-requests/,
    // users/<name>/follow-request/{approve,deny,cancel}/ and profile/private/.
    static let pathSegmentFollowRequests = "follow-requests"
    static let pathSegmentFollowRequest = "follow-request"
    static let pathSegmentApprove = "approve"
    static let pathSegmentDeny = "deny"
    static let pathSegmentCancel = "cancel"
    static let pathSegmentPrivate = "private"
    static let pathSegmentFollowed = "followed"
    // Relationship-category endpoint and query key (issue #392).
    static let pathSegmentCategory = "category"
    static let queryKeyCategory = "category"
    // Top posts scoreboard: GET feed/top/<batch>/?period=... (issue #558).
    static let pathSegmentTop = "top"
    static let queryKeyPeriod = "period"
    // Top profiles scoreboard: GET feed/top/profiles/<batch>/ (issue #588).
    static let pathSegmentProfiles = "profiles"

    // Keyset cursor for the follow-request list (issue #96): the request id
    // of the oldest row loaded so far.
    static let queryKeyAfter = "after"
    // POST login/google/ — exchange a Google ID token for a session (issue #10).
    static let pathSegmentGoogle = "google"
    static let pathSegmentPasskey = "passkey"
    static let pathSegmentPasskeys = "passkeys"
    static let pathSegmentGoogleNonce = "google-nonce"
    static let pathSegmentFollowers = "followers"
    static let pathSegmentFollowing = "following"
    static let pathSegmentLike = "like"
    // GET .../likes/<batch>/ — who liked one of your own posts/comments (#478).
    static let pathSegmentLikes = "likes"
    // POST posts/<id>/comments/lock/ and .../unlock/ — owner-only, turn
    // commenting on a post off/on after it's created (issue #492).
    static let pathSegmentLock = "lock"
    static let pathSegmentUnlock = "unlock"
    static let pathSegmentLogin = "login"
    static let pathSegmentLogout = "logout"
    // GET /me/ — the signed-in account's own username + email (#194/#197).
    static let pathSegmentMe = "me"
    static let pathSegmentSignOut = "sign-out"
    static let pathSegmentSignOutOthers = "sign-out-others"
    // POST me/username/, me/email/ and me/email/cancel/ — changing the
    // username or email from Settings (issue #594).
    static let pathSegmentUsername = "username"
    static let pathSegmentEmail = "email"
    // POST policies/accept/ — record the privacy policy re-accept (#620).
    static let pathSegmentPolicies = "policies"
    static let pathSegmentAccept = "accept"
    static let pathSegmentNotification = "notification"
    static let pathSegmentNotifications = "notifications"
    // GET/POST notifications/preferences/ — the Settings push toggles (#342/#343).
    static let pathSegmentPreferences = "preferences"
    static let pathSegmentPassword = "password"
    // Profile photo endpoints (issue #7): POST profile/photo/ sets the photo,
    // POST profile/photo/remove/ clears it. `pathSegmenProfile` supplies the
    // shared leading "profile" segment.
    static let pathSegmentPhoto = "photo"
    static let pathSegmentRemove = "remove"
    static let pathSegmentPost = "post"
    static let pathSegmentPosts = "posts"
    static let pathSegmentRegister = "register"
    static let pathSegmentRemember = "remember"
    static let pathSegmentReply = "reply"
    static let pathSegmentReport = "report"
    static let pathSegmentRequestReset = "request-reset"
    static let pathSegmentResendVerificationEmail = "resend-verification-email"
    static let pathSegmentReset = "reset"
    static let pathSegmentRetract = "retract"
    // Save / unsave a post to the viewer's collection (issue #193/#412).
    static let pathSegmentSave = "save"
    static let pathSegmentStatus = "status"
    static let pathSegmentTags = "tags"
    static let pathSegmentThreads = "threads"
    static let pathSegmentUnblock = "unblock"
    static let pathSegmentUploadUrl = "upload-url"
    static let pathSegmentUncompressedQuota = "uncompressed-quota"
    static let pathSegmentReplaceImage = "replace-image"
    static let pathSegmentUncomment = "uncomment"
    static let pathSegmentUnfollow = "unfollow"
    static let pathSegmentUnfollowed = "followed"
    static let pathSegmentUnlike = "unlike"
    static let pathSegmentUnsave = "unsave"
    static let pathSegmentUser = "user"
    static let pathSegmentUsers = "users"
    static let pathSegmentVerifyEmail = "verify-email"
    static let pathSegmentVerifyIdentity = "verify-identity"
    static let pathSegmentVerifyReset = "verify-reset"
    // Positive interest tags (issues #446/#35).
    static let pathSegmentInterests = "interests"
    static let pathSegmentOptions = "options"
    static let pathSegmentSet = "set"
    static let pathSregmenFeed = "feed"
    static let post = "POST"
    static let requesrFailed = "The network request failed."
    static let requestType = "application/json"
    /// One section of the terms of service (issue #493). Nested so the file
    /// adds no new top-level name — it is compiled into the test targets too.
    struct TermsSection: Identifiable {
        let heading: String
        let body: String
        var id: String { heading }
    }

    /// Shown above the terms so a reader can tell which version they accepted.
    static let termsOfServiceLastUpdated = "December 31, 2026"

    /// The terms of service, mirroring `website/src/termsOfService.ts` and
    /// `Constants.TERMS_OF_SERVICE_SECTIONS` on Android — the same duplication
    /// the privacy policy below already lives with. The canonical public copy
    /// is https://smiling.social/terms-of-service.
    static let termsOfServiceSections: [TermsSection] = [
        TermsSection(
            heading: "Agreeing to these terms",
            body: "Vibes is a positivity-only social network. By creating an account, signing in — including with Google — or otherwise using the website or the mobile apps, you agree to these terms. If you do not agree to them, please do not use the service."
        ),
        TermsSection(
            heading: "Who can use Vibes",
            body: "You must be at least 16 years old. Accounts belonging to 16- and 17-year-olds are kept in a separate visibility band from adult accounts, and the two never see each other’s posts, comments, or profiles. Give us accurate information, keep one account per person, and keep your password and any second factor to yourself — anything done from your account is treated as done by you. Tell us if you think someone else has got in."
        ),
        TermsSection(
            heading: "What you may post",
            body: "Every post, comment, username, bio, and photo has to be positive or neutral: no swearing, nudity, sexually suggestive material, gore, hate speech, harassment, bullying, or misinformation, and no photos of babies, children, or anyone under 18. Content that starts sad but ends on a happy or hopeful note is welcome. You must hold the rights to whatever you upload, and you may not impersonate anyone, spam, run bots, or try to break, overload, or reverse-engineer the service."
        ),
        TermsSection(
            heading: "How we moderate",
            body: "Submissions are checked automatically before they go up, and other users can report content and accounts. Anything that fails the guidelines is refused or hidden, and an account that breaks them can be warned, suspended for a time, banned permanently, or have its content hidden from other people without being told, where telling the holder would only help them evade enforcement. You can ask us to look again at anything of yours we hid from the “Hidden Content & Appeals” screen. Moderation is automated and imperfect in both directions, and the final call on what stays up is ours."
        ),
        TermsSection(
            heading: "Your content stays yours",
            body: "You keep ownership of everything you post. You give us permission to store, reproduce, and display it for the purpose of running the service and showing it to the audience you chose. That permission ends when the content is deleted, apart from copies still sitting in backups or anything we are required to keep by law."
        ),
        TermsSection(
            heading: "Signing in with Google",
            body: "If you sign in with Google, we receive the Google account’s verified email address and a permanent account identifier, and use them only to create or find your Vibes account. We never see your Google password and we ask for nothing else from your Google account. Your use of Google’s own services remains governed by Google’s terms and privacy policy; deleting your Vibes account ends the connection on our side."
        ),
        TermsSection(
            heading: "Ending your account",
            body: "You can delete your account at any time from Settings, or from the account & data deletion page on the website without opening an app. Deleting removes your posts and their images, comments, likes, saved posts, follows, blocks, appeals, and sessions, and cannot be undone. We may suspend or terminate an account that breaks these terms or the content guidelines."
        ),
        TermsSection(
            heading: "The service is provided as is",
            body: "Vibes is offered free of charge and as is, with no warranty of any kind. We may change, suspend, or discontinue any part of it, and to the fullest extent the law allows we are not liable for lost content or for any indirect or consequential loss. Nothing here takes away rights you have that cannot be given up under the law where you live."
        ),
        TermsSection(
            heading: "Changes to these terms",
            body: "These terms will change as the service does. The date above marks the current version. When we make a material change, we will ask you to accept the updated terms before you carry on using Vibes."
        ),
        TermsSection(
            heading: "Contact",
            body: "Questions about these terms, or anything else, can go to katsonsoftware@gmail.com."
        ),
    ]

    /// Shown by Register before it creates an account (issue #632).
    static let registerPoliciesTitle = "Terms and Privacy Policy"
    static let registerPoliciesIntro = "Please read our Terms of Service and Privacy Policy to the end. You need to agree to both to create an account."
    /// The re-accept prompt shown on opening the app (issues #620/#632).
    static let policiesUpdatedTitle = "Terms and Privacy Policy Updated"
    static let policiesUpdatedIntro = "We've updated our Terms of Service and Privacy Policy. Please read both to the end and accept them to keep using Vibes."
    /// Version of `privacyPolicyText` *and* the terms of service, as the date
    /// of the last material change to either. Sent as `policy_version` whenever
    /// the user agrees to them, so the backend records the version this build
    /// actually showed. Bump it with any material change to either text,
    /// together with POLICY_VERSION in backend/user_system/constants.py and the
    /// website and Android copies.
    static let policyVersion = "2027-01-01"
    static let privacyPolicyText = "We collect your username, email address, and password for authentication; your password is stored as a salted hash, never in plain text. If you add a passkey, we store its public key and identifier, the name you give it, the ways your device can connect to use it, and when it was added and last used; its private key stays with your device or password manager, and we never receive your fingerprint, face scan, or PIN. We do not store your date of birth itself, only whether you are an adult and whether your identity has been verified, derived from it at signup. We store your posts, comments, and related metadata such as like counts and reports. We also track follower/following relationships and blocked users to maintain the social environment. We also store the IP address, browser or app details, and sign-in and last-active times of your login sessions, and the IP address, browser or app details, and a random app install ID of your known devices, so we can show you where you're signed in and alert you to logins from a new device. To enforce our content guidelines, the content you submit (post captions and images, comments, and your username, bio, a mood you write yourself, profile photo, and interests) is sent to third-party AI providers for automated moderation and topic categorization: Google (Gemma), OpenAI (ChatGPT), Anthropic (Claude), and Mistral AI (Mistral), reached through the OpenRouter gateway. Your email address, password, date of birth, and IP address are not attached to these requests, but the content is sent as written, so any personal information you include in it is sent too. If you sign up with Google, the username we generate from the part of your email address before the @ is checked the same way."
    static let appIconName = "gvoiconnotransparency"
}

