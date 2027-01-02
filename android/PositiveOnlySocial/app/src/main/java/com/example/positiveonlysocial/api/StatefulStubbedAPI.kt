package com.example.positiveonlysocial.api

import com.example.positiveonlysocial.data.constants.Constants
import com.example.positiveonlysocial.data.model.*
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.ResponseBody.Companion.toResponseBody
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.POST
import java.time.LocalDate
import java.time.Period
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException
import java.util.UUID
import kotlin.random.Random

/**
 * A Stateful Stub that mimics the Django backend logic entirely in memory.
 * Useful for UI testing, Previews, or Offline/Demo modes.
 */
class StatefulStubbedAPI : PositiveOnlySocialAPI {

    companion object {
        // The stub has no clock-based TOTP; this fixed code is the one the
        // stub accepts, mirroring the fixed codes in the website/iOS stubs.
        const val STUB_TOTP_CODE = "123456"

        /** Mirrors USERNAME_CHANGE_COOLDOWN_DAYS in backend/user_system/constants.py. */
        const val USERNAME_CHANGE_COOLDOWN_MILLIS = 30L * 24 * 60 * 60 * 1000

        // Used for the credential-shaped stub values (TOTP secret), where
        // Kotlin's Random.Default would be an insecure generator.
        private val secureRandom = java.security.SecureRandom()
    }

    // ============================================================================================
    // INTERNAL STORAGE (The "Database")
    // ============================================================================================

    private val users = mutableListOf<UserMock>()
    private val sessions = mutableListOf<SessionMock>()
    private val loginCookies = mutableListOf<LoginCookieMock>()
    private val twoFactorChallenges = mutableListOf<TwoFactorChallengeMock>()
    private val posts = mutableListOf<PostMock>()
    private val commentThreads = mutableListOf<CommentThreadMock>()
    private val appeals = mutableListOf<AppealMock>()

    // Monotonic source for membership numbers (issue #198). A dedicated counter
    // rather than users.size so a delete + re-register never reuses a number,
    // matching the backend's "creation order, never reused" behavior.
    private var membershipCounter = 0

    // Simulates the "Authorization: Bearer <token>" header.
    // Set this variable before making authenticated calls.
    var simulatedAuthToken: String? = null

    // Stub-specific tuning values, matching the website/iOS StatefulStubbedAPI
    // stubs. These intentionally differ from backend/user_system/constants.py
    // (which uses larger batches — 30 for comments and likes); the stub favors
    // small, test-friendly numbers and is not the source of truth for the real
    // backend.
    private val POST_BATCH_SIZE = 10
    // The Top posts windows and depth, matching backend/user_system/constants.py.
    private val TOP_POST_PERIOD_DAYS = mapOf("day" to 1, "week" to 7, "month" to 30, "year" to 365)
    private val TOP_POSTS_LIMIT = 100
    // The Top profiles page size and depth (issue #588), matching the backend.
    var topProfilesPageSize = 20
    private val TOP_PROFILES_LIMIT = 100
    // Hidden reasons meaning the classifier hasn't approved a post.
    private val TOP_POST_UNAPPROVED_REASONS = setOf("pending_classification", "classifier", "classifier_final")

    /** Mirrors visibility.is_minor: verified and not adult (issue #329). */
    private fun isVerifiedMinor(user: UserMock?): Boolean =
        user != null && user.isVerified && !user.isAdult

    // Incoming follow requests per page (issue #96), matching the backend.
    var followRequestBatchSize = 30
    // Each pending request's id, keyed "ownerId|requesterId" — the keyset cursor
    // the backend pages the request list by.
    private val followRequestIds = mutableMapOf<String, Long>()
    private var nextFollowRequestId = 1L
    private val COMMENT_BATCH_SIZE = 10
    // Comments per thread-comments page, matching the backend.
    private val THREAD_COMMENT_BATCH_SIZE = 30
    private val LIKE_BATCH_SIZE = 10

    // ============================================================================================
    // MOCK DATA MODELS (Mirroring Django Models)
    // ============================================================================================

    private data class UserMock(
        val id: String = UUID.randomUUID().toString(),
        // var: renaming and changing the email both rewrite these (issue #594).
        var username: String,
        var email: String,
        var passwordHash: String, // Storing plain text for stub simplicity, or simple hash
        var verificationToken: String? = null,
        var resetToken: String? = null,
        // The real backend starts accounts unverified and gates everything on
        // the emailed link; the stub has no inbox, so accounts start verified
        // to keep offline/demo mode usable.
        var emailVerified: Boolean = true,
        var emailVerificationToken: String? = null,
        val following: MutableList<String> = mutableListOf(), // List of User IDs
        // Relationship category (issue #392) per followed user id; absent
        // entries default to "following".
        val followCategories: MutableMap<String, String> = mutableMapOf(),
        val followers: MutableList<String> = mutableListOf(),
        var isVerified: Boolean = false,
        var isAdult: Boolean = false,
        // Sequential join number (issue #198), assigned in registration order.
        var membershipNumber: Int? = null,
        val blocked: MutableList<String> = mutableListOf(),
        val blockedBy: MutableList<String> = mutableListOf(),
        // Standing reports of this account (issue #602): reporter id → reason.
        val accountReports: MutableMap<String, String> = mutableMapOf(),
        // Two-factor authentication (issue #348). A secret without the enabled
        // flag is a pending enrollment; recovery codes are removed as used.
        var totpSecret: String? = null,
        var totpEnabled: Boolean = false,
        val recoveryCodes: MutableList<String> = mutableListOf(),
        // Passkeys (issue #694), by the device's credential id.
        val passkeys: MutableMap<String, Passkey> = linkedMapOf(),
        // Profile photo (issue #7). Only the approved photo is ever exposed to
        // others; the pending upload is the owner's immediate preview. Status is
        // one of "none"|"pending"|"approved"|"rejected".
        var profileImageUrl: String? = null,
        var pendingProfileImageUrl: String? = null,
        var profileImageStatus: String = "none",
        var profileImageReasonCode: String? = null,
        // Free-text bio (issue #380); "" when unset.
        var bio: String = "",
        // Mood shown on the profile (issue #628); "" when unset.
        var mood: String = "",
        // Private account (issue #96): only approved followers see its posts.
        var isPrivate: Boolean = false,
        // The policy version last accepted through the re-accept prompt (issue
        // #620). Unlike the backend, the stub's register doesn't record one, so
        // a new or seeded account is asked once and remembered for the rest of
        // the run, as an existing member would be.
        var policiesAcceptedVersion: String? = null,
        // Incoming follow requests awaiting a decision, requester id -> the
        // category they asked for, in arrival order.
        val followRequests: LinkedHashMap<String, String> = linkedMapOf(),
        // Positive interest tags (issues #446/#35): weighting buckets (picks ∪
        // mapped freeform) and the freeform terms the user typed.
        val interestCategories: MutableList<String> = mutableListOf(),
        val freeformInterests: MutableList<String> = mutableListOf(),
        // Google's `sub` claim once this account is linked to a Google identity
        // (issue #10); null for password-only accounts.
        var googleSub: String? = null,
        // Changing the username or email (issue #594). The stub keeps no
        // username holds; it renames, enforces the cooldown, and parks a
        // requested address until confirmEmailChange.
        var usernameChangedAtMillis: Long? = null,
        var pendingEmail: String? = null,
        var pendingEmailToken: String? = null
    )

    // A pending two-factor login, issued by loginUser when the account has
    // TOTP enabled and consumed by loginUser2FA.
    private data class TwoFactorChallengeMock(
        val challengeToken: String,
        val userId: String,
        val rememberMe: Boolean,
        val ip: String
    )

    private data class SessionMock(
        val managementToken: String,
        val userId: String,
        val ip: String,
        // Shared by every session one sign-in was refreshed into (issue #699).
        val loginIdentifier: String = UUID.randomUUID().toString(),
        val loginTime: String = java.time.Instant.now().toString()
    )

    private data class LoginCookieMock(
        val seriesIdentifier: String,
        var token: String,
        val userId: String,
        // The same as on the login's sessions.
        val loginIdentifier: String
    )

    private data class PostMock(
        val postIdentifier: String = UUID.randomUUID().toString(),
        val authorId: String,
        // Null for a text-only post (#307). var so the original can replace it (#651).
        var imageUrl: String?,
        // var so a caption edit (issue #462) can replace it.
        var caption: String,
        // Whole-caption font + whole-tile background color keys (issue #318).
        val captionFont: String = "default",
        val backgroundColor: String = "default",
        val creationTime: Long = System.currentTimeMillis(),
        var hidden: Boolean = false,
        var hiddenReason: String = "",
        // Public reason code recorded by the (stubbed) async classifier (#282).
        var reasonCode: String? = null,
        // Who may see the post (issue #392).
        var audience: String = "public",
        // Whether the author has turned off commenting on this post (issue
        // #492), either at creation or afterward via lockComments/unlockComments.
        var commentsDisabled: Boolean = false,
        // Whether the photo was kept uncompressed (issue #651).
        var isUncompressed: Boolean = false,
        // The latest attempt to swap the photo for the original (issue #651).
        var imageReplacement: ImageReplacement? = null,
        val likes: MutableSet<String> = mutableSetOf(), // Set of User IDs
        // User ids who saved this post (issue #193/#412).
        val savers: MutableSet<String> = mutableSetOf(),
        // Reporting user id -> their reason, so retract flows can show the reason.
        val reports: MutableMap<String, String> = mutableMapOf(),
        // Hashtags parsed from the caption (issue #379), normalized and sorted.
        var tags: List<String> = emptyList(),
        // When the author last edited the caption (issue #462); null if never.
        var editedTime: Long? = null
    )

    private data class AppealMock(
        val appealIdentifier: String = UUID.randomUUID().toString(),
        val appellantId: String,
        val targetType: String, // "post" or "comment"
        val targetId: String,
        val reason: String,
        val contentSnapshot: String,
        val status: String = "pending"
    )

    private data class CommentThreadMock(
        val threadIdentifier: String = UUID.randomUUID().toString(),
        val postId: String,
        val comments: MutableList<CommentMock> = mutableListOf()
    )

    private data class CommentMock(
        val commentIdentifier: String = UUID.randomUUID().toString(),
        val authorId: String,
        // var so an edit (issue #462) can replace them.
        var body: String,
        // Inline formatting spans over `body` (issue #318); null = plain.
        var bodyFormatting: List<CommentFormatSpan>? = null,
        // Who may see this comment (issue #445).
        var audience: String = PostAudience.PUBLIC.value,
        val creationTime: Long = System.currentTimeMillis(),
        var hidden: Boolean = false,
        var hiddenReason: String = "",
        val likes: MutableSet<String> = mutableSetOf(),
        // Reporting user id -> their reason, so retract flows can show the reason.
        val reports: MutableMap<String, String> = mutableMapOf(),
        // When the author last edited it (issue #462); null if never.
        var editedTime: Long? = null
    )

    // ============================================================================================
    // HELPER FUNCTIONS
    // ============================================================================================

    private fun error(code: Int, message: String): Response<GenericResponse> {
        val errorBody = "{\"error\": \"$message\"}".toResponseBody("application/json".toMediaTypeOrNull())
        return Response.error(code, errorBody)
    }

    private fun <T> errorGeneric(code: Int, message: String): Response<T> {
        val errorBody = "{\"error\": \"$message\"}".toResponseBody("application/json".toMediaTypeOrNull())
        return Response.error(code, errorBody)
    }

    private fun getAuthorizedUser(token: String? = null): UserMock? {
        val tokenToUse = token ?: simulatedAuthToken ?: return null
        val session = sessions.find { it.managementToken == tokenToUse } ?: return null
        return users.find { it.id == session.userId }
    }

    // Simple regex validators matching backend Patterns
    private fun isValidAlphaNumeric(s: String) = s.matches(Regex("^[a-zA-Z0-9]*$"))
    private fun isValidEmail(s: String) = android.util.Patterns.EMAIL_ADDRESS.matcher(s).matches()

    // ============================================================================================
    // API IMPLEMENTATION
    // ============================================================================================

    override suspend fun register(request: RegisterRequest): Response<AuthResponse> {
        if (users.any { it.username == request.username || it.email == request.email }) {
            return errorGeneric(404, "User already exists")
        }

        // Create User. Assign the next sequential membership number (issue
        // #198), mirroring the backend which numbers accounts in creation order
        // and never reuses a number even after a delete.
        val newUser = UserMock(
            username = request.username,
            email = request.email,
            passwordHash = request.password, // Stub: Plain text
            membershipNumber = ++membershipCounter
        )
        users.add(newUser)

        // Interests picked during sign-up ride along in the register payload
        // (issues #446/#35). Best-effort, exactly like the backend.
        if (!request.interestCategories.isNullOrEmpty() || !request.interestFreeform.isNullOrEmpty()) {
            applyInterests(newUser, request.interestCategories.orEmpty(), request.interestFreeform.orEmpty())
        }

        // Create Session
        val sessionToken = UUID.randomUUID().toString()
        sessions.add(SessionMock(sessionToken, newUser.id, request.ip))

        // Handle Remember Me
        var seriesId: String? = null
        var cookieToken: String? = null
        if (request.rememberMe.toBoolean()) {
            seriesId = UUID.randomUUID().toString()
            cookieToken = UUID.randomUUID().toString()
            loginCookies.add(LoginCookieMock(seriesId, cookieToken, newUser.id, loginOf(sessionToken)!!))
        }

        return Response.success(AuthResponse(sessionToken, newUser.username, newUser.id, seriesId, cookieToken, newUser.membershipNumber))
    }

    override suspend fun loginUser(request: LoginRequest): Response<LoginResponse> {
        val user = users.find { it.username == request.usernameOrEmail || it.email == request.usernameOrEmail }

        if (user == null || user.passwordHash != request.password) {
            return errorGeneric(404, "No user exists with that information or password incorrect")
        }

        // 2FA-enrolled accounts get a challenge instead of a session, mirroring
        // login_user in backend/user_system/views.py.
        if (user.totpEnabled) {
            // Only one challenge is ever live per user, matching login_user in
            // the backend — otherwise the per-challenge attempt limit could be
            // multiplied, and the list would grow unbounded across retries.
            twoFactorChallenges.removeIf { it.userId == user.id }
            val challenge = TwoFactorChallengeMock(
                challengeToken = UUID.randomUUID().toString(),
                userId = user.id,
                rememberMe = request.rememberMe.toBoolean(),
                ip = request.ip
            )
            twoFactorChallenges.add(challenge)
            return Response.success(
                LoginResponse(twoFactorRequired = true, challengeToken = challenge.challengeToken)
            )
        }

        val sessionToken = UUID.randomUUID().toString()
        sessions.add(SessionMock(sessionToken, user.id, request.ip))

        var seriesId: String? = null
        var cookieToken: String? = null

        // Note: Backend logic handles strings or booleans for remember_me.
        // Since DTO defines it as String, we convert.
        if (request.rememberMe.toBoolean()) {
            seriesId = UUID.randomUUID().toString()
            cookieToken = UUID.randomUUID().toString()
            loginCookies.add(LoginCookieMock(seriesId, cookieToken, user.id, loginOf(sessionToken)!!))
        }

        // Auto-set the token for convenience in this stateful stub
        simulatedAuthToken = sessionToken

        return Response.success(
            LoginResponse(
                sessionToken = sessionToken,
                username = user.username,
                userId = user.id,
                seriesIdentifier = seriesId,
                loginCookieToken = cookieToken
            )
        )
    }

    override suspend fun loginWithGoogle(request: GoogleLoginRequest): Response<LoginResponse> {
        // The real backend verifies the token against Google's public keys; the
        // stub has neither a network nor the keys, so it reads the claims
        // straight out of the payload segment. See google_auth.py for the check
        // that actually matters.
        val claims = decodeIdTokenClaims(request.idToken)
        val sub = claims?.get("sub")
        val rawEmail = claims?.get("email")
        if (sub.isNullOrBlank() || rawEmail.isNullOrBlank()) {
            return errorGeneric(401, Constants.INVALID_GOOGLE_TOKEN)
        }
        // Verified has to be asserted, not merely not-denied: the backend
        // requires `email_verified is True`, so a missing or non-boolean claim
        // counts as unverified there and must here too, or the stub is more
        // permissive than production.
        if (claims["email_verified"] != "true") {
            return errorGeneric(403, Constants.GOOGLE_EMAIL_UNVERIFIED)
        }
        val email = rawEmail.lowercase()

        var createdAccount = false
        val linked = users.find { it.googleSub == sub }
            // Google has verified the address, so an account already holding it
            // is the same person: link rather than making a second account.
            ?: users.find { it.email.lowercase() == email }?.also {
                it.googleSub = sub
                it.emailVerified = true
                it.emailVerificationToken = null
            }

        if (linked == null && request.acceptedPolicies != true) {
            // Mirrors login_user_google: nobody becomes a member without
            // agreeing to the privacy policy and terms, and nothing is written
            // before then.
            return errorGeneric(403, Constants.POLICY_ACCEPTANCE_REQUIRED)
        }

        val user = linked ?: run {
            // Usernames need at least 10 word characters, so a short local part
            // is padded — mirroring _google_username_base in the backend.
            val stem = email.substringBefore('@').filter { it.isLetterOrDigit() || it == '_' }
                .ifEmpty { "friend" }
            var username = if (stem.length >= 10) stem else stem.padEnd(10, '0')
            var suffix = 1
            while (users.any { it.username == username }) {
                username = stem + "%04d".format(suffix)
                suffix += 1
            }

            val newUser = UserMock(
                username = username,
                email = email,
                // No password exists behind a Google account. The stub compares
                // passwords as plain strings, so this is a value nobody could
                // type rather than a readable placeholder somebody might.
                passwordHash = "no-password-${UUID.randomUUID()}",
                membershipNumber = ++membershipCounter,
                googleSub = sub,
            )
            users.add(newUser)
            createdAccount = true
            newUser
        }

        // Holding the Google account is a first factor, not a bypass of the second.
        if (user.totpEnabled) {
            twoFactorChallenges.removeIf { it.userId == user.id }
            val challenge = TwoFactorChallengeMock(
                challengeToken = UUID.randomUUID().toString(),
                userId = user.id,
                rememberMe = request.rememberMe.toBoolean(),
                ip = request.ip
            )
            twoFactorChallenges.add(challenge)
            return Response.success(
                LoginResponse(twoFactorRequired = true, challengeToken = challenge.challengeToken)
            )
        }

        val sessionToken = UUID.randomUUID().toString()
        sessions.add(SessionMock(sessionToken, user.id, request.ip))
        simulatedAuthToken = sessionToken

        var seriesId: String? = null
        var cookieToken: String? = null
        if (request.rememberMe.toBoolean()) {
            seriesId = UUID.randomUUID().toString()
            cookieToken = UUID.randomUUID().toString()
            loginCookies.add(LoginCookieMock(seriesId, cookieToken, user.id, loginOf(sessionToken)!!))
        }

        return Response.success(
            LoginResponse(
                sessionToken = sessionToken,
                username = user.username,
                userId = user.id,
                seriesIdentifier = seriesId,
                loginCookieToken = cookieToken,
                createdAccount = createdAccount,
                membershipNumber = if (createdAccount) user.membershipNumber else null
            )
        )
    }

    /**
     * The claims the stub reads out of an *unverified* ID token payload, as
     * strings so a boolean `email_verified` and a quoted one compare the same.
     * Null when the token is not three base64url segments carrying a JSON
     * object.
     *
     * java.util.Base64 rather than android.util.Base64 on purpose: this class
     * is exercised by JVM unit tests, where the Android framework stubs return
     * default values (unitTests.isReturnDefaultValues) and would silently
     * decode everything to null.
     *
     * No padding is restored before decoding, unlike the website stub. That is
     * not an oversight: java.util.Base64's decoder treats '=' as optional and
     * decodes an unpadded segment of any valid length, whereas the browser's
     * atob rejects a length of 4n+1 outright and so does need it. Verified
     * against every length mod 4. The trimEnd is only there to drop padding
     * that a token may or may not carry.
     */
    private fun decodeIdTokenClaims(idToken: String): Map<String, String>? {
        val segments = idToken.split(".")
        if (segments.size != 3) return null
        return try {
            val payload = String(
                java.util.Base64.getUrlDecoder().decode(segments[1].trimEnd('=')),
                Charsets.UTF_8,
            )
            com.google.gson.JsonParser.parseString(payload).asJsonObject.entrySet()
                .associate { (key, value) -> key to value.asString }
        } catch (e: Exception) {
            null
        }
    }

    override suspend fun loginUser2FA(request: LoginTwoFactorRequest): Response<AuthResponse> {
        val challenge = twoFactorChallenges.find { it.challengeToken == request.challengeToken }
            ?: return errorGeneric(400, Constants.INVALID_TWO_FACTOR_CHALLENGE)
        val user = users.find { it.id == challenge.userId }
            ?: return errorGeneric(400, Constants.INVALID_TWO_FACTOR_CHALLENGE)

        val totpCode = request.totpCode
        val recoveryCode = request.recoveryCode
        val codeOk = when {
            totpCode != null && recoveryCode == null -> totpCode == STUB_TOTP_CODE
            // Recovery codes are single-use: consume on success.
            recoveryCode != null && totpCode == null -> user.recoveryCodes.remove(recoveryCode)
            else -> return errorGeneric(400, "Invalid fields ['TOTP_CODE', 'RECOVERY_CODE']")
        }
        if (!codeOk) {
            return errorGeneric(400, "Invalid two-factor code")
        }

        twoFactorChallenges.remove(challenge)

        val sessionToken = UUID.randomUUID().toString()
        sessions.add(SessionMock(sessionToken, user.id, challenge.ip))
        simulatedAuthToken = sessionToken

        var seriesId: String? = null
        var cookieToken: String? = null
        if (challenge.rememberMe) {
            seriesId = UUID.randomUUID().toString()
            cookieToken = UUID.randomUUID().toString()
            loginCookies.add(LoginCookieMock(seriesId, cookieToken, user.id, loginOf(sessionToken)!!))
        }

        return Response.success(AuthResponse(sessionToken, user.username, user.id, seriesId, cookieToken))
    }

    // ============================================================================================
    // passkeys (issue #694)
    // ============================================================================================

    // The stub can't check signatures; it only tracks which credential ids
    // belong to whom and that each challenge is used once. The value is who a
    // challenge was issued to, null for a sign-in.
    private val passkeyChallenges = mutableMapOf<String, String?>()
    private val passkeyGoogleNonces = mutableMapOf<String, String>()

    private fun passkeyOptions(userId: String?, build: JsonObject.() -> Unit): Response<PasskeyOptionsResponse> {
        val challenge = UUID.randomUUID().toString()
        passkeyChallenges[challenge] = userId
        return Response.success(PasskeyOptionsResponse(JsonObject().apply {
            addProperty("challenge", challenge)
            build()
        }))
    }

    /** A new password, or turning on two-factor, cancels any passkey still being added, as on the backend. */
    private fun cancelPasskeyChallenges(userId: String) {
        passkeyChallenges.values.removeIf { it == userId }
        passkeyGoogleNonces.values.removeIf { it == userId }
    }

    private fun spendPasskeyChallenge(credential: JsonObject, userId: String?): Boolean {
        val challenge = try {
            val clientData = credential.getAsJsonObject("response")["clientDataJSON"].asString
            JsonParser.parseString(String(java.util.Base64.getUrlDecoder().decode(clientData)))
                .asJsonObject["challenge"].asString
        } catch (e: Exception) {
            return false
        }
        if (challenge !in passkeyChallenges || passkeyChallenges[challenge] != userId) return false
        passkeyChallenges.remove(challenge)
        return true
    }

    override suspend fun getPasskeyLoginOptions(): Response<PasskeyOptionsResponse> =
        passkeyOptions(null) { addProperty("rpId", "smiling.social") }

    override suspend fun loginWithPasskey(request: PasskeyLoginRequest): Response<AuthResponse> {
        if (!spendPasskeyChallenge(request.credential, null)) return errorGeneric(400, ApiErrors.INVALID_PASSKEY)
        val credentialId = request.credential["id"].asString
        val user = users.find { credentialId in it.passkeys } ?: return errorGeneric(400, ApiErrors.INVALID_PASSKEY)
        user.passkeys.computeIfPresent(credentialId) { _, passkey ->
            passkey.copy(lastUsedTime = System.currentTimeMillis().toString())
        }

        val sessionToken = UUID.randomUUID().toString()
        sessions.add(SessionMock(sessionToken, user.id, "127.0.0.1"))
        simulatedAuthToken = sessionToken

        var seriesId: String? = null
        var cookieToken: String? = null
        if (request.rememberMe.toBoolean()) {
            seriesId = UUID.randomUUID().toString()
            cookieToken = UUID.randomUUID().toString()
            loginCookies.add(LoginCookieMock(seriesId, cookieToken, user.id, loginOf(sessionToken)!!))
        }
        return Response.success(AuthResponse(sessionToken, user.username, user.id, seriesId, cookieToken))
    }

    override suspend fun getPasskeys(token: String): Response<PasskeysResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        return Response.success(
            PasskeysResponse(
                passkeys = user.passkeys.values.toList(),
                hasPassword = !user.passwordHash.startsWith("no-password-"),
                totpEnabled = user.totpEnabled
            )
        )
    }

    override suspend fun getPasskeyGoogleNonce(token: String): Response<PasskeyGoogleNonceResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        val nonce = UUID.randomUUID().toString()
        passkeyGoogleNonces[nonce] = user.id
        return Response.success(PasskeyGoogleNonceResponse(nonce))
    }

    override suspend fun startAddingPasskey(
        token: String,
        request: StartAddingPasskeyRequest
    ): Response<PasskeyOptionsResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        val isOwner = if (user.passwordHash.startsWith("no-password-")) {
            val claims = request.idToken?.let(::decodeIdTokenClaims)
            claims != null && claims["sub"] == user.googleSub &&
                claims["nonce"]?.let { passkeyGoogleNonces.remove(it, user.id) } == true
        } else {
            request.password == user.passwordHash
        }
        if (!isOwner) return errorGeneric(400, ApiErrors.REAUTHENTICATION_REQUIRED)
        // Recovery codes are single-use: consume on success.
        if (user.totpEnabled && request.totpCode != STUB_TOTP_CODE && !user.recoveryCodes.remove(request.recoveryCode)) {
            return errorGeneric(400, ApiErrors.INVALID_TWO_FACTOR_CODE)
        }
        return passkeyOptions(user.id) {
            add("rp", JsonObject().apply { addProperty("id", "smiling.social") })
        }
    }

    override suspend fun finishAddingPasskey(
        token: String,
        request: FinishAddingPasskeyRequest
    ): Response<AddPasskeyResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        if (!spendPasskeyChallenge(request.credential, user.id)) return errorGeneric(400, ApiErrors.INVALID_PASSKEY)
        val credentialId = request.credential["id"].asString
        if (users.any { credentialId in it.passkeys }) return errorGeneric(400, ApiErrors.INVALID_PASSKEY)
        val passkey = Passkey(
            passkeyId = UUID.randomUUID().toString(),
            name = request.name.ifBlank { "Passkey" },
            creationTime = System.currentTimeMillis().toString()
        )
        user.passkeys[credentialId] = passkey
        return Response.success(AddPasskeyResponse(passkey))
    }

    override suspend fun deletePasskey(token: String, passkeyId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Invalid session")
        if (!user.passkeys.values.removeIf { it.passkeyId == passkeyId }) {
            return error(404, "No passkey with that identifier")
        }
        return Response.success(GenericResponse("Passkey removed", null))
    }

    override suspend fun setupTotp(token: String): Response<TotpSetupResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        if (user.totpEnabled) {
            return errorGeneric(400, "Two-factor authentication is already enabled")
        }
        // Re-running setup before confirming simply replaces the pending secret.
        // Use the RFC 4648 Base32 alphabet (A-Z, 2-7) so the otpauth:// URI is a
        // valid TOTP secret that real authenticator apps and QR parsers accept.
        // The alphabet is exactly 32 characters, so indexing by a secure random
        // int over its length is unbiased. Kotlin's Random.Default is not
        // cryptographically secure, and this value is credential-shaped.
        val base32Alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
        val secret = (1..32).map { base32Alphabet[secureRandom.nextInt(base32Alphabet.length)] }.joinToString("")
        user.totpSecret = secret
        return Response.success(
            TotpSetupResponse(
                totpSecret = secret,
                otpauthUri = "otpauth://totp/Positive%20Only%20Social:${user.email}?secret=$secret&issuer=Positive%20Only%20Social"
            )
        )
    }

    override suspend fun confirmTotp(token: String, request: ConfirmTotpRequest): Response<ConfirmTotpResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        if (user.totpEnabled) {
            return errorGeneric(400, "Two-factor authentication is already enabled")
        }
        if (user.totpSecret == null) {
            return errorGeneric(400, "Two-factor setup has not been started")
        }
        if (user.passwordHash != request.password) {
            return errorGeneric(400, "Invalid password")
        }
        if (request.totpCode != STUB_TOTP_CODE) {
            return errorGeneric(400, "Invalid two-factor code")
        }
        user.totpEnabled = true
        cancelPasskeyChallenges(user.id)
        user.recoveryCodes.clear()
        repeat(10) {
            user.recoveryCodes.add(UUID.randomUUID().toString().replace("-", "").lowercase().take(10))
        }
        return Response.success(ConfirmTotpResponse(totpEnabled = true, recoveryCodes = user.recoveryCodes.toList()))
    }

    override suspend fun disableTotp(token: String, request: DisableTotpRequest): Response<DisableTotpResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        if (!user.totpEnabled) {
            return errorGeneric(400, "Two-factor authentication is not enabled")
        }
        if (user.passwordHash != request.password) {
            return errorGeneric(400, "Invalid password")
        }
        val totpCode = request.totpCode
        val recoveryCode = request.recoveryCode
        val codeOk = when {
            totpCode != null && recoveryCode == null -> totpCode == STUB_TOTP_CODE
            recoveryCode != null && totpCode == null -> user.recoveryCodes.remove(recoveryCode)
            else -> false
        }
        if (!codeOk) {
            return errorGeneric(400, "Invalid two-factor code")
        }
        user.totpSecret = null
        user.totpEnabled = false
        user.recoveryCodes.clear()
        twoFactorChallenges.removeIf { it.userId == user.id }
        return Response.success(DisableTotpResponse(totpEnabled = false))
    }

    override suspend fun loginUserWithRememberMe(request: TokenRefreshRequest): Response<TokenRefreshResponse> {
        val cookie = loginCookies.find { it.seriesIdentifier == request.seriesIdentifier }
            ?: return errorGeneric(404, "Series identifier does not exist")

        if (cookie.token != request.loginCookieToken) {
            return errorGeneric(404, "Login cookie token does not match")
        }

        // Only a live session of the cookie's own login can be refreshed: not
        // one that was signed out, or another login's.
        val oldSession = sessions.find {
            it.managementToken == request.sessionToken && it.loginIdentifier == cookie.loginIdentifier
        } ?: return errorGeneric(400, "Original session token is invalid")

        // Rotate tokens
        val newCookieToken = UUID.randomUUID().toString()
        cookie.token = newCookieToken

        val newSessionToken = UUID.randomUUID().toString()
        sessions.add(oldSession.copy(managementToken = newSessionToken, ip = request.ip))

        simulatedAuthToken = newSessionToken

        return Response.success(TokenRefreshResponse(newCookieToken, newSessionToken))
    }

    override suspend fun logout(token: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Invalid session")
        // The whole login, including sessions it was refreshed from
        val login = loginOf(token)
        sessions.removeIf { it.userId == user.id && it.loginIdentifier == login }
        return Response.success(GenericResponse("Logout successful", null))
    }

    override suspend fun deleteUser(token: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Invalid session")

        // Cascade delete
        posts.removeIf { it.authorId == user.id }
        sessions.removeIf { it.userId == user.id }
        loginCookies.removeIf { it.userId == user.id }
        // Pending follow requests both ways (issue #96), like the backend's
        // CASCADE foreign keys — otherwise an owner's request count keeps
        // counting a requester who no longer exists.
        users.forEach { it.followRequests.remove(user.id) }
        users.remove(user)

        return Response.success(GenericResponse("User deleted successfully", null))
    }

    override suspend fun verifyIdentity(token: String, request: IdentityVerificationRequest): Response<GenericResponse> {
        // 1. Authenticate User
        // We reuse your existing helper to find the user via the session token
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")

        // 2. Parse Date
        // Using java.time (Standard for Android API 26+)
        val formatter = DateTimeFormatter.ofPattern("yyyy-MM-dd")
        val birthDate: LocalDate = try {
            LocalDate.parse(request.dateOfBirth, formatter)
        } catch (e: DateTimeParseException) {
            return error(400, "Invalid Date Format. Please use yyyy-MM-dd")
        }

        // 3. Calculate Age
        // Period.between handles leap years and calendar math automatically
        val today = LocalDate.now()
        val age = Period.between(birthDate, today).years

        // 4. Update State
        // We modify the user object currently held in the 'users' mutable list
        user.isAdult = age >= 18
        user.isVerified = true

        return Response.success(GenericResponse("Identity verified successfully", null))
    }

    // ============================================================================================
    // ACCOUNT / CONTACT (issue #197/#194)
    // ============================================================================================

    private fun loginOf(token: String): String? =
        sessions.find { it.managementToken == token }?.loginIdentifier

    override suspend fun getSignedInDevices(token: String): Response<SignedInDevicesResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        val current = loginOf(token)
        val devices = sessions.filter { it.userId == user.id }
            .asReversed()
            .distinctBy { it.loginIdentifier }
            .map {
                SignedInDevice(
                    it.loginIdentifier, "Vibes for Android", it.ip, it.loginTime, it.loginTime,
                    it.loginIdentifier == current
                )
            }
        return Response.success(SignedInDevicesResponse(devices.sortedByDescending { it.isCurrent }))
    }

    override suspend fun signOutDevice(token: String, deviceIdentifier: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Invalid session")
        if (deviceIdentifier == loginOf(token)) {
            return error(400, "Use log out to sign out of this device")
        }
        sessions.removeIf { it.userId == user.id && it.loginIdentifier == deviceIdentifier }
        return Response.success(GenericResponse("Signed out", null))
    }

    override suspend fun signOutOtherDevices(token: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Invalid session")
        val current = loginOf(token)
        sessions.removeIf { it.userId == user.id && it.loginIdentifier != current }
        return Response.success(GenericResponse("Signed out", null))
    }

    override suspend fun getCurrentUser(token: String): Response<CurrentUserResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        return Response.success(
            CurrentUserResponse(
                username = user.username, email = user.email, isPrivate = user.isPrivate,
                pendingEmail = user.pendingEmail,
                hasPassword = !user.passwordHash.startsWith("no-password-"),
                nextUsernameChangeTime = nextUsernameChangeTime(user),
                policiesAcceptedVersion = user.policiesAcceptedVersion))
    }

    private fun nextUsernameChangeTime(user: UserMock): String? {
        val changedAt = user.usernameChangedAtMillis ?: return null
        val allowedAt = changedAt + USERNAME_CHANGE_COOLDOWN_MILLIS
        return if (allowedAt > System.currentTimeMillis()) java.time.Instant.ofEpochMilli(allowedAt).toString() else null
    }

    override suspend fun changeUsername(token: String, request: ChangeUsernameRequest): Response<ChangeUsernameResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        // Patterns.username: 10–150 word characters (Unicode letters, digits, _).
        if (!Regex("^[\\p{L}\\p{N}_]{10,150}$").matches(request.username)) {
            return errorGeneric(400, "Invalid fields ['USERNAME']")
        }
        if (request.username == user.username) {
            return errorGeneric(400, "New username must be different from the current one")
        }
        if (nextUsernameChangeTime(user) != null) {
            return errorGeneric(400, ApiErrors.USERNAME_CHANGE_TOO_SOON)
        }
        if (users.any { it.username == request.username }) {
            return errorGeneric(400, ApiErrors.USERNAME_TAKEN)
        }
        if (request.username.lowercase().contains("negative")) {
            return errorGeneric(400, "Username is not positive because it is negative.")
        }
        val formerUsername = user.username
        user.username = request.username
        user.usernameChangedAtMillis = System.currentTimeMillis()
        // The hold on the given-up name is as long as the cooldown (both 30 days).
        val heldUntil = nextUsernameChangeTime(user)
        return Response.success(ChangeUsernameResponse(user.username, heldUntil, formerUsername, heldUntil))
    }

    override suspend fun requestEmailChange(
        token: String,
        request: RequestEmailChangeRequest
    ): Response<RequestEmailChangeResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        if (!Regex("^[^@]+@[^@]+\\.[^@]+$").matches(request.email)) {
            return errorGeneric(400, "Invalid fields ['EMAIL']")
        }
        val hasPassword = !user.passwordHash.startsWith("no-password-")
        val reauthenticated = if (hasPassword) request.password == user.passwordHash else !request.idToken.isNullOrBlank()
        if (!reauthenticated) {
            return errorGeneric(400, ApiErrors.REAUTHENTICATION_REQUIRED)
        }
        if (request.email.equals(user.email, ignoreCase = true)) {
            return errorGeneric(400, "New email must be different from the current one")
        }
        if (users.any { it.id != user.id && it.email.equals(request.email, ignoreCase = true) }) {
            return errorGeneric(400, ApiErrors.EMAIL_IN_USE)
        }
        user.pendingEmail = request.email
        user.pendingEmailToken = "stub_email_change_token_${user.username}"
        return Response.success(RequestEmailChangeResponse(request.email))
    }

    override suspend fun cancelEmailChange(token: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Invalid session")
        user.pendingEmail = null
        user.pendingEmailToken = null
        return Response.success(GenericResponse("Email change cancelled", null))
    }

    /** The emailed link's confirmation (issue #594). Not on the API interface:
     * the link opens the website, so only tests drive this. Returns false for
     * an unknown token. */
    fun confirmEmailChange(token: String): Boolean {
        val user = users.find { it.pendingEmailToken == token } ?: return false
        val pending = user.pendingEmail ?: return false
        user.email = pending
        user.pendingEmail = null
        user.pendingEmailToken = null
        return true
    }

    override suspend fun acceptPolicies(
        token: String,
        request: AcceptPoliciesRequest
    ): Response<AcceptPoliciesResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Invalid session")
        // Same check as the backend: a real YYYY-MM-DD date.
        val version = request.policyVersion
        val isRealDate = Regex("^\\d{4}-\\d{2}-\\d{2}$").matches(version) &&
            runCatching { LocalDate.parse(version) }.isSuccess
        if (!isRealDate) return errorGeneric(400, "Invalid fields ['POLICY_VERSION']")
        user.policiesAcceptedVersion = version
        return Response.success(AcceptPoliciesResponse(version))
    }

    override suspend fun changePassword(token: String, request: ChangePasswordRequest): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Invalid session")
        // Field validation first, mirroring the backend: the new password must
        // meet the registration strength policy (Patterns.password) before the
        // current password is checked, so a weak password fails here exactly as
        // it would in production rather than silently succeeding against the stub.
        val strongPassword = Regex("^(?=.*[0-9])(?=.*[a-z])(?=.*[A-Z])(?=\\S+\$).{8,}\$")
        if (!strongPassword.matches(request.newPassword)) {
            return error(400, "Invalid fields ['NEW_PASSWORD']")
        }
        // The current password is required as well as the session, mirroring the
        // backend: a stolen session alone must not be able to change it.
        if (user.passwordHash != request.password) {
            return error(400, "Invalid password")
        }
        if (user.passwordHash == request.newPassword) {
            return error(400, "New password must be different from the current password")
        }
        user.passwordHash = request.newPassword
        cancelPasskeyChallenges(user.id)
        // Evict the account's other sessions (and any remember-me cookies) but
        // keep the current one, so a leaked session can't outlive the change.
        sessions.removeIf { it.userId == user.id && it.managementToken != token }
        loginCookies.removeIf { it.userId == user.id }
        return Response.success(GenericResponse("Password changed successfully", null))
    }

    // ============================================================================================
    // PASSWORD RESET

    override suspend fun requestReset(request: ResetRequest): Response<GenericResponse> {
        // 1. Check if the provided string matches EITHER the email OR the username
        val user = users.find { it.email == request.usernameOrEmail || it.username == request.usernameOrEmail }

        if (user != null) {
            val stubToken = "stub_verification_token_${user.username}"
            user.verificationToken = stubToken
            return Response.success(GenericResponse("Password reset token generated", null))
        }

        return error(404, "No user found with that username or email")
    }

    override suspend fun verifyReset(request: VerificationRequest): Response<VerifyResetResponse> {
        val user = users.find { it.username == request.usernameOrEmail || it.email == request.usernameOrEmail }
        if (user != null && user.verificationToken != null && user.verificationToken == request.verificationToken) {
            val resetToken = "stub_reset_token_${user.username}"
            user.verificationToken = null
            user.resetToken = resetToken
            return Response.success(VerifyResetResponse("Verification successful", null, resetToken))
        }
        return errorGeneric(400, "Invalid or expired verification token")
    }

    override suspend fun resetPassword(request: PasswordResetSubmitRequest): Response<GenericResponse> {
        val user = users.find { it.username == request.username && it.email == request.email }
        if (user != null && user.resetToken != null && user.resetToken == request.resetToken) {
            user.passwordHash = request.password
            user.resetToken = null
            user.passkeys.clear()
            cancelPasskeyChallenges(user.id)
            return Response.success(GenericResponse("Password reset successfully", null))
        }
        return error(400, "Invalid reset token or no user with that username or email")
    }

    // ============================================================================================
    // email verification
    // ============================================================================================

    override suspend fun verifyEmail(request: VerifyEmailRequest): Response<GenericResponse> {
        val user = users.find { it.emailVerificationToken != null && it.emailVerificationToken == request.verificationToken }
            ?: return errorGeneric(400, "Invalid or expired verification token")
        user.emailVerified = true
        user.emailVerificationToken = null
        return Response.success(GenericResponse("Email verified", null))
    }

    override suspend fun resendVerificationEmail(request: ResendVerificationEmailRequest): Response<GenericResponse> {
        val user = users.find { it.username == request.usernameOrEmail || it.email == request.usernameOrEmail }
            ?: return errorGeneric(400, "No user with that username or email")
        if (user.emailVerified) {
            return errorGeneric(400, "Email already verified")
        }
        user.emailVerificationToken = "stub_email_verification_token_${user.username}"
        return Response.success(GenericResponse("Verification email sent", null))
    }

    // ============================================================================================
    // posts
    // ============================================================================================

    override suspend fun createUploadUrl(token: String): Response<CreateUploadUrlResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        // Mirror the backend: a fresh key under the user's prefix, returned as
        // both a "presigned" upload URL and the canonical image URL.
        val key = "${user.id}/stub-${java.util.UUID.randomUUID()}.jpeg"
        val imageUrl = "https://stub-bucket.s3.us-east-2.amazonaws.com/$key"
        return Response.success(
            CreateUploadUrlResponse(
                uploadUrl = "$imageUrl?X-Amz-Signature=stub",
                imageUrl = imageUrl
            )
        )
    }

    // When true, makePost leaves new posts in pending_classification until
    // resolvePendingClassifications() is called, so tests can exercise the
    // clients' reconcile path (#282).
    var deferClassification = false

    /** Plays the async worker's role for tests: classifies every post still pending (#282). */
    fun resolvePendingClassifications() {
        posts.filter { it.hiddenReason == "pending_classification" }.forEach { classify(it) }
    }

    // Stubbed async classifier (#282): a caption containing "borderline"
    // becomes an appealable rejection; everything else is approved.
    private fun classify(post: PostMock) {
        if (post.caption.contains("borderline")) {
            post.hidden = true
            post.hiddenReason = "classifier"
            post.reasonCode = "guidelines"
        } else {
            post.hidden = false
            post.hiddenReason = ""
        }
    }

    // Author-facing classification status, mirroring Post.classification_status.
    private fun classificationStatus(post: PostMock): String = when (post.hiddenReason) {
        "pending_classification" -> "pending"
        "classifier" -> "rejected"
        "classifier_final" -> "rejected_final"
        else -> "approved"
    }

    private fun isAppealable(post: PostMock): Boolean =
        post.hidden && post.hiddenReason != "pending_classification" && post.hiddenReason != "classifier_final"

    /**
     * Mirrors visibility._audience_allows (issue #392): whether the post's
     * audience admits [viewerId]. Public admits everyone and the author always
     * sees their own posts; otherwise the author must have labeled the viewer
     * with a category close enough for the audience's nested tier — a "friends"
     * post reaches friends and family, "family" only family.
     */
    /** Mirrors visibility.privacy_admits (issue #96): a private account's posts
     * reach only the account itself and the people who follow it. */
    private fun privacyAdmits(authorId: String, viewer: UserMock): Boolean {
        val author = users.find { it.id == authorId } ?: return true
        return !author.isPrivate || authorId == viewer.id || viewer.following.contains(authorId)
    }

    /** [privacyAdmits] for the post a comment sits on: a comment on a private
     * account's post is out of reach for a non-follower (issue #96). */
    private fun postPrivacyAdmits(postId: String, viewer: UserMock): Boolean {
        val post = posts.find { it.postIdentifier == postId } ?: return false
        return privacyAdmits(post.authorId, viewer)
    }

    private fun audienceAdmits(post: PostMock, viewerId: String): Boolean {
        if (post.audience == PostAudience.PUBLIC.value || post.authorId == viewerId) return true
        val author = users.find { it.id == post.authorId } ?: return false
        val category = author.followCategories[viewerId] ?: return false
        val rank = mapOf("following" to 1, "friend" to 2, "family" to 3)
        val required = mapOf("following" to 1, "friends" to 2, "family" to 3)
        return (rank[category] ?: 0) >= (required[post.audience] ?: 0)
    }

    /** Comment mirror of [audienceAdmits] (issue #445): whether the comment's
     * audience admits [viewerId]. */
    private fun commentAudienceAdmits(comment: CommentMock, viewerId: String): Boolean {
        if (comment.audience == PostAudience.PUBLIC.value || comment.authorId == viewerId) return true
        val author = users.find { it.id == comment.authorId } ?: return false
        val category = author.followCategories[viewerId] ?: return false
        val rank = mapOf("following" to 1, "friend" to 2, "family" to 3)
        val required = mapOf("following" to 1, "friends" to 2, "family" to 3)
        return (rank[category] ?: 0) >= (required[comment.audience] ?: 0)
    }

    /** The followed-feed toggle applied to a comment author (issue #445):
     * whether [viewer] labeled the comment's author with exactly [category]. A
     * plain follow counts as "following"; own comments never match. */
    private fun commentMatchesCategory(comment: CommentMock, viewer: UserMock, category: String): Boolean {
        if (!viewer.following.contains(comment.authorId)) return false
        return (viewer.followCategories[comment.authorId] ?: "following") == category
    }

    /** Comments in [thread] the [viewer] may see (issue #445): not hidden
     * (unless their own), audience-admitted, and — when [category] is set — by
     * an author the viewer labeled with exactly that category. */
    private fun visibleComments(thread: CommentThreadMock, viewer: UserMock, category: String?): List<CommentMock> {
        return thread.comments.filter { c ->
            val isOwn = c.authorId == viewer.id
            if (category != null) {
                // The exact-category toggle drops your own comments.
                !isOwn && !c.hidden && commentAudienceAdmits(c, viewer.id) &&
                    commentMatchesCategory(c, viewer, category)
            } else {
                isOwn || (!c.hidden && commentAudienceAdmits(c, viewer.id))
            }
        }
    }

    // Uncompressed photos each account may hold (issue #651); tests can lower it.
    var uncompressedImageLimit = 25

    // An original still being checked holds its slot already (issue #651).
    private fun uncompressedUsed(userId: String): Int =
        posts.count { it.authorId == userId && (it.isUncompressed || it.imageReplacement?.isPending == true) }

    override suspend fun getUncompressedQuota(token: String): Response<UncompressedQuota> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        return Response.success(
            UncompressedQuota(uncompressedUsed(user.id), uncompressedImageLimit, 25L * 1024 * 1024)
        )
    }

    override suspend fun makePost(token: String, request: CreatePostRequest): Response<CreatePostResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")

        // Stub pre-filter, mirroring the backend's cheap inline check (#282): a
        // blatant hit is rejected immediately and the post is never created.
        // 400, matching the real backend's validation/moderation rejection.
        if (request.caption.contains("negative")) {
            return errorGeneric(400, "Text is not positive")
        }

        if (request.uncompressed && uncompressedUsed(user.id) >= uncompressedImageLimit) {
            return errorGeneric(400, "You are already using all $uncompressedImageLimit of your uncompressed photos. Delete one to free it up, or share this photo compressed.")
        }

        val newPost = PostMock(
            authorId = user.id,
            imageUrl = request.imageUrl,
            isUncompressed = request.uncompressed,
            caption = request.caption,
            tags = extractTags(request.caption),
            captionFont = request.captionFont,
            backgroundColor = request.backgroundColor
        )
        newPost.hidden = true
        newPost.hiddenReason = "pending_classification"
        // Nil / unknown audience falls back to public, matching the backend (#392).
        newPost.audience = PostAudience.entries.firstOrNull { it.value == request.audience }?.value
            ?: PostAudience.PUBLIC.value
        newPost.commentsDisabled = request.commentsDisabled
        // The real backend classifies asynchronously in a worker; the stub
        // resolves instantly (like the backend's eager dev mode) but still
        // returns the pending response, so clients exercise the reconcile path.
        if (!deferClassification) {
            classify(newPost)
        }
        posts.add(newPost)
        return Response.success(
            CreatePostResponse(
                postIdentifier = newPost.postIdentifier,
                status = "pending",
                hidden = true,
                hiddenReason = "pending_classification",
                commentsDisabled = newPost.commentsDisabled,
                message = "Your post is being reviewed and will be visible to others once it is approved."
            )
        )
    }

    override suspend fun getPostStatus(token: String, postId: String): Response<PostStatusResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val post = posts.find { it.postIdentifier == postId && it.authorId == user.id }
            ?: return errorGeneric(400, "No post with that identifier by that user")
        val status = classificationStatus(post)
        val message = when (status) {
            "pending" -> "Your post is being reviewed and will be visible to others once it is approved."
            "rejected" -> "Your post did not pass automated review. It is hidden for now but you can appeal the decision."
            "rejected_final" -> "Your post did not pass automated review. This decision is final and cannot be appealed."
            else -> null
        }
        return Response.success(
            PostStatusResponse(
                postIdentifier = post.postIdentifier,
                status = status,
                reasonCode = post.reasonCode,
                appealable = isAppealable(post),
                hidden = post.hidden,
                hiddenReason = post.hiddenReason,
                message = message
            )
        )
    }

    override suspend fun deletePost(token: String, postId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val post = posts.find { it.postIdentifier == postId }
            ?: return error(404, "No post with that identifier")

        if (post.authorId != user.id) {
            return error(404, "No post with that identifier by that user") // Mimic backend error msg
        }

        posts.remove(post)
        return Response.success(GenericResponse("Post deleted", null))
    }

    // Owner-only: stops new comments/replies on a post (issue #492).
    // Owner-only caption edit (issue #462). The stub classifier rejects
    // "negative", like makePost, and a rejection leaves the original alone.
    override suspend fun editPost(token: String, postId: String, request: EditPostRequest): Response<EditPostResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val post = posts.find { it.postIdentifier == postId && it.authorId == user.id }
            ?: return errorGeneric(400, "No post with that identifier by that user")
        if (post.hidden) return errorGeneric(409, "This post can't be edited right now")
        if (request.caption != post.caption) {
            if (request.caption.contains("negative")) {
                return errorGeneric(400, "Your edit was not saved because your caption did not meet our positivity guidelines. Your original caption is unchanged.")
            }
            post.caption = request.caption
            post.tags = extractTags(request.caption)
            post.editedTime = System.currentTimeMillis()
        }
        return Response.success(EditPostResponse(post.caption, post.editedTime?.toString(), post.tags))
    }

    // What the next replacePostImage leads to (issue #651). Null swaps the photo
    // at once, like the backend without a queue.
    var nextImageReplacement: ImageReplacement? = null

    override suspend fun replacePostImage(token: String, postId: String, request: ReplacePostImageRequest): Response<ReplacePostImageResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val post = posts.find { it.postIdentifier == postId && it.authorId == user.id }
            ?: return errorGeneric(400, "No post with that identifier by that user")
        if (post.imageUrl == null) return errorGeneric(400, "This post has no photo")
        if (post.isUncompressed) return errorGeneric(400, "This post's photo is already uncompressed")
        if (post.imageReplacement?.isPending == true) {
            return errorGeneric(409, "An uncompressed photo for this post is already being checked")
        }
        if (uncompressedUsed(user.id) >= uncompressedImageLimit) {
            return errorGeneric(400, "You are already using all $uncompressedImageLimit of your uncompressed photos. Delete one to free it up.")
        }
        post.imageReplacement = nextImageReplacement
        if (nextImageReplacement == null) {
            post.imageUrl = request.imageUrl
            post.isUncompressed = true
        }
        return Response.success(ReplacePostImageResponse(nextImageReplacement))
    }

    // Owner-only: changes who may see an existing post (issue #650).
    override suspend fun setPostAudience(token: String, postId: String, request: SetAudienceRequest): Response<SetAudienceResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        if (PostAudience.entries.none { it.value == request.audience }) return errorGeneric(400, "Invalid audience")
        val post = posts.find { it.postIdentifier == postId && it.authorId == user.id }
            ?: return errorGeneric(400, "No post with that identifier by that user")
        post.audience = request.audience
        return Response.success(SetAudienceResponse(post.audience))
    }

    // Author-only: changes who may see an existing comment (issue #650).
    override suspend fun setCommentAudience(
        token: String,
        postId: String,
        threadId: String,
        commentId: String,
        request: SetAudienceRequest
    ): Response<SetAudienceResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        if (PostAudience.entries.none { it.value == request.audience }) return errorGeneric(400, "Invalid audience")
        val comment = findComment(postId, threadId, commentId)?.takeIf { it.authorId == user.id }
            ?: return errorGeneric(400, "Comment not found")
        comment.audience = request.audience
        return Response.success(SetAudienceResponse(comment.audience))
    }

    override suspend fun lockComments(token: String, postId: String): Response<SetCommentsDisabledResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val post = posts.find { it.postIdentifier == postId && it.authorId == user.id }
            ?: return errorGeneric(400, "No post with that identifier by that user")
        post.commentsDisabled = true
        return Response.success(SetCommentsDisabledResponse(commentsDisabled = true))
    }

    // Owner-only: re-allows new comments on a post previously locked (issue #492).
    override suspend fun unlockComments(token: String, postId: String): Response<SetCommentsDisabledResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val post = posts.find { it.postIdentifier == postId && it.authorId == user.id }
            ?: return errorGeneric(400, "No post with that identifier by that user")
        post.commentsDisabled = false
        return Response.success(SetCommentsDisabledResponse(commentsDisabled = false))
    }

    override suspend fun reportPost(token: String, postId: String, request: ReportRequest): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        // A private account's post reads as missing to a non-follower (issue #96).
        val post = posts.find { it.postIdentifier == postId }?.takeIf { privacyAdmits(it.authorId, user) }
            ?: return error(404, "No post with that identifier")

        if (post.authorId == user.id) return error(400, "Cannot report own post")
        if (post.reports.contains(user.id)) return error(400, "Cannot report post twice")

        post.reports[user.id] = request.reason
        // Mirrors the backend's report-triggered re-review (issue #467): a report
        // re-examines the CONTENT, and only a rejection hides it — the number of
        // reports never enters into it. "reviewable" is the stub's seam for
        // content the creation-time classifier let through but a re-review does
        // not; anything else stays visible however many people report it.
        if (!post.hidden && post.caption.contains("reviewable")) {
            post.hidden = true
            post.hiddenReason = "classifier"
        }
        return Response.success(GenericResponse("Post reported", null))
    }

    override suspend fun retractReportPost(token: String, postId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        // Undo actions treat a private account's post as missing to a
        // non-follower too (issue #96).
        val post = posts.find { it.postIdentifier == postId }?.takeIf { privacyAdmits(it.authorId, user) }
            ?: return error(404, "No post with that identifier")

        if (!post.reports.contains(user.id)) return error(400, "Post not reported yet")

        // Retracting never un-hides: hiding is a moderation decision, not a
        // reversible group vote (issue #467).
        post.reports.remove(user.id)
        return Response.success(GenericResponse("Post report retracted", null))
    }

    override suspend fun likePost(token: String, postId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        // A private account's post reads as missing to a non-follower (issue #96).
        val post = posts.find { it.postIdentifier == postId }?.takeIf { privacyAdmits(it.authorId, user) }
            ?: return error(404, "No post with that identifier")

        if (post.authorId == user.id) return error(404, "Cannot like own post")
        if (post.likes.contains(user.id)) return error(404, "Already liked post")

        post.likes.add(user.id)
        return Response.success(GenericResponse("Post liked", null))
    }

    override suspend fun unlikePost(token: String, postId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        // Undo actions treat a private account's post as missing to a
        // non-follower too (issue #96).
        val post = posts.find { it.postIdentifier == postId }?.takeIf { privacyAdmits(it.authorId, user) }
            ?: return error(404, "No post")

        if (post.likes.contains(user.id)) {
            post.likes.remove(user.id)
            return Response.success(GenericResponse("Post unliked", null))
        }
        return error(404, "Post not liked yet")
    }

    /**
     * Who liked one of the caller's own posts, newest like first (issue #478).
     * Owner-only: somebody else's post is reported exactly like a missing one,
     * so the stub can't be used to discover whose post an identifier names.
     */
    override suspend fun getPostLikers(token: String, postId: String, batch: Int): Response<List<User>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val post = posts.find { it.postIdentifier == postId }
        if (post == null || post.authorId != user.id) {
            return errorGeneric(400, "No post with that identifier by that user")
        }
        return Response.success(likerBatch(post.likes, user, batch))
    }

    override suspend fun savePost(token: String, postId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        // A private account's post reads as missing to a non-follower (issue #96).
        val post = posts.find { it.postIdentifier == postId }?.takeIf { privacyAdmits(it.authorId, user) }
            ?: return error(404, "No post with that identifier")
        // Mirror the backend (save_post): a repeat save is rejected with 400
        // ("Already saved post"), like a double-like — so the client's optimistic
        // revert path is exercised. Saving your own post is still allowed.
        if (post.savers.contains(user.id)) return error(400, "Already saved post")
        post.savers.add(user.id)
        return Response.success(GenericResponse("Post saved", null))
    }

    override suspend fun unsavePost(token: String, postId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val post = posts.find { it.postIdentifier == postId }
            ?: return error(404, "No post with that identifier")
        // Mirror the backend (unsave_post): unsaving a post that wasn't saved is
        // rejected with 400 ("Post not saved yet").
        if (!post.savers.remove(user.id)) return error(400, "Post not saved yet")
        return Response.success(GenericResponse("Post unsaved", null))
    }

    // ============================================================================================
    // feed / retrieval
    // ============================================================================================

    override suspend fun getPostsInFeed(token: String, batch: Int): Response<List<Post>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")

        val allPosts = posts.filter {
            !it.hidden &&
            !user.blocked.contains(it.authorId) &&
            !user.blockedBy.contains(it.authorId) &&
            privacyAdmits(it.authorId, user) &&
            audienceAdmits(it, user.id)
        }.sortedByDescending { it.creationTime }
        val batched = getBatch(allPosts, batch, POST_BATCH_SIZE)

        val dtos = batched.map { post ->
            val author = users.find { it.id == post.authorId }!!
            listingDto(post, author.username, user.id)
        }
        return Response.success(dtos)
    }

    override suspend fun getFollowedPosts(token: String, batch: Int, category: String?): Response<List<Post>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")

        val followedPosts = posts.filter {
            !it.hidden &&
            user.following.contains(it.authorId) &&
            !user.blocked.contains(it.authorId) &&
            !user.blockedBy.contains(it.authorId) &&
            audienceAdmits(it, user.id) &&
            // Exact-category feed filter (issue #392): null returns everyone.
            (category == null || (user.followCategories[it.authorId] ?: "following") == category)
        }.sortedByDescending { it.creationTime }

        val batched = getBatch(followedPosts, batch, POST_BATCH_SIZE)
        val dtos = batched.map { post ->
            val author = users.find { it.id == post.authorId }!!
            listingDto(post, author.username, user.id)
        }
        return Response.success(dtos)
    }

    /** Mirrors get_top_posts (issue #558): public, live, same-age-band posts by
     * public accounts, created within the period, most likes first, then newest, then post id,
     * capped at the top 100. */
    override suspend fun getTopPosts(token: String, batch: Int, period: String): Response<List<Post>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val days = TOP_POST_PERIOD_DAYS[period] ?: return errorGeneric(400, "Invalid period")
        val since = System.currentTimeMillis() - days * 24L * 60 * 60 * 1000

        val ranked = posts.filter {
            // As get_top_posts: unapproved posts never rank, and other hidden
            // (report-hidden) posts only for their own author.
            it.hiddenReason !in TOP_POST_UNAPPROVED_REASONS &&
            (it.authorId == user.id || !it.hidden) &&
            it.audience == PostAudience.PUBLIC.value &&
            users.find { u -> u.id == it.authorId }?.isPrivate != true &&
            it.creationTime >= since &&
            !user.blocked.contains(it.authorId) &&
            !user.blockedBy.contains(it.authorId) &&
            // Same age band only (issue #329), as visible_posts enforces.
            isVerifiedMinor(users.find { u -> u.id == it.authorId }) == isVerifiedMinor(user)
        }.sortedWith(
            compareByDescending<PostMock> { it.likes.size }
                .thenByDescending { it.creationTime }
                .thenBy { it.postIdentifier }
        ).take(TOP_POSTS_LIMIT)

        val dtos = getBatch(ranked, batch, POST_BATCH_SIZE).map { post ->
            val author = users.find { it.id == post.authorId }!!
            listingDto(post, author.username, user.id)
        }
        return Response.success(dtos)
    }

    /**
     * Mirrors get_top_profiles (issue #588): public, same-age-band accounts not
     * blocked either way, ranked by followers in the viewer's age band, then
     * username, leaving out accounts with none, capped at the top 100. The stub
     * has no shadow bans, so that exclusion has no counterpart here.
     */
    override suspend fun getTopProfiles(token: String, batch: Int): Response<List<TopProfile>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val viewerIsMinor = isVerifiedMinor(user)
        val ranked = users
            .filter {
                !it.isPrivate &&
                !user.blocked.contains(it.id) &&
                !user.blockedBy.contains(it.id) &&
                isVerifiedMinor(it) == viewerIsMinor
            }
            .map { candidate ->
                // A deleted account leaves its id behind in `followers`; only
                // live followers count, as on the backend.
                candidate to candidate.followers.count { id ->
                    val follower = users.find { u -> u.id == id }
                    follower != null && isVerifiedMinor(follower) == viewerIsMinor
                }
            }
            .filter { (_, followerCount) -> followerCount > 0 }
            .sortedWith(
                compareByDescending<Pair<UserMock, Int>> { it.second }.thenBy { it.first.username }
            )
            .take(TOP_PROFILES_LIMIT)

        val dtos = getBatch(ranked, batch, topProfilesPageSize).map { (candidate, followerCount) ->
            TopProfile(
                username = candidate.username,
                identityIsVerified = candidate.isVerified,
                authorProfileImageUrl = approvedAvatarFor(candidate.id),
                authorProfileImageOriginalUrl = approvedAvatarFor(candidate.id),
                followerCount = followerCount
            )
        }
        return Response.success(dtos)
    }

    override suspend fun getPostsForUser(token: String, username: String, batch: Int): Response<List<Post>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val targetUser = users.find { it.username == username }
            ?: return errorGeneric(404, "User not found")

        if (user.blocked.contains(targetUser.id) || targetUser.blocked.contains(user.id)) {
            return Response.success(emptyList()) // Or error? returning empty list matches backend logic
        }

        // Mirrors the backend's visible_posts: authors see their own hidden
        // posts (pending, appealable, report-hidden) in their grid; everyone
        // else only sees live ones. Final-rejection tombstones are visible to
        // nobody (#282).
        val isOwnGrid = user.id == targetUser.id
        val userPosts = posts.filter { it.authorId == targetUser.id }
            .filter { it.hiddenReason != "classifier_final" }
            .filter { isOwnGrid || !it.hidden }
            .filter { isOwnGrid || privacyAdmits(it.authorId, user) }
            .filter { isOwnGrid || audienceAdmits(it, user.id) }
            .sortedByDescending { it.creationTime }

        val batched = getBatch(userPosts, batch, POST_BATCH_SIZE)
        val dtos = batched.map { post ->
            listingDto(post, targetUser.username, user.id, isOwnGrid)
        }
        return Response.success(dtos)
    }

    /**
     * The DTO the three post-listing endpoints return. Like the real backend,
     * they carry the same interaction state the post-details endpoint does —
     * likes, whether the viewer liked/reported it and their reason (issue #267) —
     * plus the comment count and creation time the feed rows show (issue #249).
     */
    private fun listingDto(
        post: PostMock,
        authorUsername: String,
        viewerId: String,
        isOwnGrid: Boolean = false
    ): Post {
        // The author's approved profile photo (issue #7): only an approved photo
        // is exposed, and the stub has no separate compressed bucket, so the
        // compressed and original URLs are the same.
        val avatar = approvedAvatarFor(post.authorId)
        return Post(
            post.postIdentifier,
            post.imageUrl,
            post.caption,
            captionFont = post.captionFont,
            backgroundColor = post.backgroundColor,
            authorUsername = authorUsername,
            likeCount = post.likes.count(),
            isLiked = post.likes.contains(viewerId),
            isSaved = post.savers.contains(viewerId),
            isReported = post.reports.contains(viewerId),
            reportReason = post.reports[viewerId],
            commentCount = visibleCommentCount(post.postIdentifier),
            creationTime = post.creationTime.toString(),
            // Author-only classification fields (#282), mirroring the backend:
            // only your own grid carries them. The feeds never do — others'
            // pending/hidden posts are filtered out before they get here.
            status = if (isOwnGrid) classificationStatus(post) else null,
            hidden = if (isOwnGrid) post.hidden else null,
            hiddenReason = if (isOwnGrid) post.hiddenReason else null,
            appealable = if (isOwnGrid) isAppealable(post) else null,
            authorProfileImageUrl = avatar,
            authorProfileImageOriginalUrl = avatar,
            tags = post.tags,
            audience = post.audience,
            commentsDisabled = post.commentsDisabled,
            originalImageUrl = post.imageUrl,
            isUncompressed = post.isUncompressed,
            // Lists carry the edit time too, so PostListActions can tell a
            // refreshed row from an older one (issue #462).
            editedTime = post.editedTime?.toString(),
            authorMood = authorMoodFor(post.authorId)
        )
    }

    /** The author's approved profile photo URL, or null when they have none (#7). */
    // The author's mood (issue #628) for post/comment payloads; "" when none.
    private fun authorMoodFor(authorId: String): String =
        users.find { it.id == authorId }?.mood ?: ""

    private fun approvedAvatarFor(authorId: String): String? =
        users.find { it.id == authorId }
            ?.takeIf { it.profileImageStatus == "approved" }
            ?.profileImageUrl

    private fun visibleCommentCount(postIdentifier: String): Int =
        commentThreads
            .filter { it.postId == postIdentifier }
            .sumOf { thread -> thread.comments.count { !it.hidden } }

    override suspend fun getPostDetails(token: String, postId: String): Response<Post> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val post = posts.find { it.postIdentifier == postId }
            ?: return errorGeneric(404, "No post with that identifier")
        // Mirror can_view_post: a restricted post the viewer isn't in the
        // audience for reads exactly like a missing one (issue #392).
        // A private account's post reads as missing to a non-follower (issue #96).
        if (post.authorId != user.id &&
            (!audienceAdmits(post, user.id) || !privacyAdmits(post.authorId, user))) {
            return errorGeneric(400, "No post with that identifier")
        }
        val author = users.find { it.id == post.authorId }!!
        val avatar = approvedAvatarFor(post.authorId)

        return Response.success(Post(
            post.postIdentifier,
            post.imageUrl,
            post.caption,
            captionFont = post.captionFont,
            backgroundColor = post.backgroundColor,
            authorUsername = author.username,
            likeCount = post.likes.count(),
            isLiked = post.likes.contains(user.id),
            isSaved = post.savers.contains(user.id),
            creationTime = post.creationTime.toString(),
            isReported = post.reports.contains(user.id),
            reportReason = post.reports[user.id],
            authorProfileImageUrl = avatar,
            authorProfileImageOriginalUrl = avatar,
            tags = post.tags,
            audience = post.audience,
            commentsDisabled = post.commentsDisabled,
            originalImageUrl = post.imageUrl,
            isUncompressed = post.isUncompressed,
            imageReplacement = post.imageReplacement.takeIf { post.authorId == user.id },
            editedTime = post.editedTime?.toString(),
            authorMood = author.mood
        ))
    }

    override suspend fun getPostsByTag(token: String, tag: String, batch: Int): Response<List<Post>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val normalized = tag.lowercase()
        // Same visibility + block rules as the other feeds: a non-hidden post
        // (or the viewer's own), from an author neither party blocked, that
        // carries this tag. Newest first (#379).
        val taggedPosts = posts
            .filter { it.tags.contains(normalized) }
            .filter { it.hiddenReason != "classifier_final" }
            .filter { it.authorId == user.id || !it.hidden }
            .filter { !user.blocked.contains(it.authorId) && !user.blockedBy.contains(it.authorId) }
            .filter { privacyAdmits(it.authorId, user) }
            .sortedByDescending { it.creationTime }

        val batched = getBatch(taggedPosts, batch, POST_BATCH_SIZE)
        val dtos = batched.map { post ->
            val author = users.find { it.id == post.authorId }!!
            listingDto(post, author.username, user.id, isOwnGrid = post.authorId == user.id)
        }
        return Response.success(dtos)
    }

    /**
     * Parses #hashtags from a caption the same way the backend does (issue
     * #379): a '#' followed by unicode word characters, lowercased, de-duped,
     * and returned sorted to match the backend's serialization.
     */
    // '#' + unicode letters/numbers/underscore (\p{L}\p{N}_) — equivalent to the
    // backend's Python `\w` on a str. lowercase() uses the invariant (root)
    // locale, so normalization is locale-independent and matches str.lower().
    private fun extractTags(caption: String): List<String> =
        Regex("#([\\p{L}\\p{N}_]+)")
            .findAll(caption)
            .map { it.groupValues[1].lowercase() }
            .filter { it.length <= 100 }
            .distinct()
            // Cap at the backend's MAX_TAGS_PER_POST, taken in first-seen order
            // before the sort, so the stub stores the same tags the backend would.
            .take(30)
            .sorted()
            .toList()

    // ============================================================================================
    // comments
    // ============================================================================================

    override suspend fun commentOnPost(token: String, postId: String, request: CommentRequest): Response<CommentResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        // A private account's post reads as missing to a non-follower (issue #96).
        val post = posts.find { it.postIdentifier == postId }?.takeIf { privacyAdmits(it.authorId, user) }
            ?: return errorGeneric(404, "Post not found")
        // The author may disable commenting at creation or lock it afterward
        // (issue #492). Existing comments stay visible; only new ones blocked.
        if (post.commentsDisabled) return errorGeneric(403, "Comments are disabled for this post")

        // Create Thread
        val thread = CommentThreadMock(postId = postId)
        commentThreads.add(thread)

        // Create Comment
        val comment = CommentMock(
            authorId = user.id, body = request.commentText, bodyFormatting = request.bodyFormatting,
            audience = request.audience ?: PostAudience.PUBLIC.value)
        thread.comments.add(comment)

        return Response.success(CommentResponse(thread.threadIdentifier, comment.commentIdentifier))
    }

    override suspend fun replyToThread(token: String, postId: String, threadId: String, request: CommentRequest): Response<CommentResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        // A thread on a private account's post reads as missing to a
        // non-follower (issue #96).
        val thread = commentThreads.find { it.threadIdentifier == threadId && it.postId == postId }
            ?.takeIf { postPrivacyAdmits(it.postId, user) }
            ?: return errorGeneric(404, "Thread not found")
        // The author may disable commenting at creation or lock it afterward
        // (issue #492). Existing replies stay visible; only new ones blocked.
        val post = posts.find { it.postIdentifier == thread.postId }
        if (post?.commentsDisabled == true) return errorGeneric(403, "Comments are disabled for this post")

        val comment = CommentMock(
            authorId = user.id, body = request.commentText, bodyFormatting = request.bodyFormatting,
            audience = request.audience ?: PostAudience.PUBLIC.value)
        thread.comments.add(comment)

        return Response.success(CommentResponse(null, comment.commentIdentifier))
    }

    override suspend fun likeComment(token: String, postId: String, threadId: String, commentId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val comment = findComment(postId, threadId, commentId)?.takeIf { postPrivacyAdmits(postId, user) }
            ?: return error(404, "Comment not found")

        if (comment.authorId == user.id) return error(404, "Cannot like own comment")
        if (comment.likes.contains(user.id)) return error(404, "Already liked comment")

        comment.likes.add(user.id)
        return Response.success(GenericResponse("Comment liked", null))
    }

    override suspend fun unlikeComment(token: String, postId: String, threadId: String, commentId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val comment = findComment(postId, threadId, commentId)?.takeIf { postPrivacyAdmits(postId, user) }
            ?: return error(404, "Comment not found")

        if (comment.likes.contains(user.id)) {
            comment.likes.remove(user.id)
            return Response.success(GenericResponse("Comment unliked", null))
        }
        return error(404, "Comment not liked yet")
    }

    /**
     * Who liked one of the caller's own comments (issue #478). Owner-only in
     * the same way [getPostLikers] is — owning the post is not owning the
     * comment.
     */
    override suspend fun getCommentLikers(
        token: String, postId: String, threadId: String, commentId: String, batch: Int
    ): Response<List<User>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val comment = findComment(postId, threadId, commentId)
        if (comment == null || comment.authorId != user.id) {
            return errorGeneric(400, "No comment with that identifier by that user")
        }
        return Response.success(likerBatch(comment.likes, user, batch))
    }

    override suspend fun deleteComment(token: String, postId: String, threadId: String, commentId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        // Resolve all three ids together, as the backend does, so pairing a post
        // you own with a thread from someone else's post grants nothing.
        val thread = commentThreads.find { it.threadIdentifier == threadId && it.postId == postId }
            ?: return error(404, "Thread not found")
        val comment = thread.comments.find { it.commentIdentifier == commentId } ?: return error(404, "Comment not found")

        // The comment's author may delete it, and so may the post's author
        // (issue #603) — but only a comment they are shown, as the backend's
        // visible_comments check makes it.
        val isPostAuthor = posts.find { it.postIdentifier == postId }?.authorId == user.id
        val ownsComment = comment.authorId == user.id
        if (!ownsComment && !(isPostAuthor && comment in visibleComments(thread, user, null))) {
            return error(404, "Not authorized")
        }

        thread.comments.remove(comment)
        return Response.success(GenericResponse("Comment deleted", null))
    }

    // Author-only comment edit (issue #462): someone else's comment reads as
    // missing, a comment on a post with commenting off is frozen, and
    // "negative" text is refused with the original kept.
    override suspend fun editComment(
        token: String,
        postId: String,
        threadId: String,
        commentId: String,
        request: EditCommentRequest
    ): Response<EditCommentResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val comment = findComment(postId, threadId, commentId)
            ?.takeIf { postPrivacyAdmits(postId, user) && it.authorId == user.id }
            ?: return errorGeneric(400, "Comment not found")
        if (posts.find { it.postIdentifier == postId }?.commentsDisabled == true) {
            return errorGeneric(403, "Comments are disabled for this post")
        }
        if (comment.hidden) return errorGeneric(409, "This comment can't be edited right now")
        val formatting = request.bodyFormatting?.ifEmpty { null }
        if (request.commentText != comment.body || formatting != comment.bodyFormatting) {
            if (request.commentText != comment.body && request.commentText.contains("negative")) {
                return errorGeneric(400, "Your edit was not saved because your comment did not meet our positivity guidelines. Your original comment is unchanged.")
            }
            comment.body = request.commentText
            comment.bodyFormatting = formatting
            comment.editedTime = System.currentTimeMillis()
        }
        return Response.success(EditCommentResponse(comment.body, comment.bodyFormatting, comment.editedTime?.toString()))
    }

    override suspend fun reportComment(token: String, postId: String, threadId: String, commentId: String, request: ReportRequest): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val comment = findComment(postId, threadId, commentId)?.takeIf { postPrivacyAdmits(postId, user) }
            ?: return error(404, "Comment not found")

        if (comment.authorId == user.id) return error(400, "Cannot report own comment")
        if (comment.reports.contains(user.id)) return error(400, "Cannot report comment twice")

        comment.reports[user.id] = request.reason
        // As for posts, the report re-reviews the comment's own text and only a
        // rejection hides it (issue #467).
        if (!comment.hidden && comment.body.contains("reviewable")) {
            comment.hidden = true
            comment.hiddenReason = "classifier"
        }

        return Response.success(GenericResponse("Comment reported", null))
    }

    override suspend fun retractReportComment(token: String, postId: String, threadId: String, commentId: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val comment = findComment(postId, threadId, commentId)?.takeIf { postPrivacyAdmits(postId, user) }
            ?: return error(404, "Comment not found")

        if (!comment.reports.contains(user.id)) return error(400, "Comment not reported yet")

        comment.reports.remove(user.id)
        return Response.success(GenericResponse("Comment report retracted", null))
    }

    override suspend fun getCommentsForPost(token: String, postId: String, batch: Int, category: String?): Response<List<CommentThreadDto>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        // A private account's post reads as missing to a non-follower (issue #96),
        // as the backend's can_view_post check makes it.
        if (!postPrivacyAdmits(postId, user)) return errorGeneric(400, "No post with that identifier")
        // Only threads with a comment the viewer may see under the current filter
        // survive (issue #445), mirroring visible_comment_threads.
        val threads = commentThreads.filter {
            it.postId == postId && visibleComments(it, user, category).isNotEmpty()
        }
        val batched = getBatch(threads, batch, COMMENT_BATCH_SIZE)
        return Response.success(batched.map { CommentThreadDto(it.threadIdentifier) })
    }

    override suspend fun getCommentsForThread(token: String, threadId: String, batch: Int, category: String?): Response<List<CommentDto>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        // A thread on a private account's post reads as missing to a
        // non-follower (issue #96).
        val thread = commentThreads.find { it.threadIdentifier == threadId }
            ?.takeIf { postPrivacyAdmits(it.postId, user) }
            ?: return errorGeneric(404, "Thread not found")

        val comments = visibleComments(thread, user, category).sortedBy { it.creationTime }
        // Paged like the backend, so the client's keep-fetching-while-full
        // loop (issue #537) sees full pages exactly when more remain.
        val batched = getBatch(comments, batch, THREAD_COMMENT_BATCH_SIZE)

        val dtos = batched.map { c ->
            val author = users.find { it.id == c.authorId }!!
            val avatar = approvedAvatarFor(c.authorId)
            CommentDto(
                c.commentIdentifier,
                c.body,
                author.username,
                c.creationTime.toString(),
                c.creationTime.toString(),
                c.likes.size,
                isLiked = c.likes.contains(user.id),
                isReported = c.reports.contains(user.id),
                reportReason = c.reports[user.id],
                authorProfileImageUrl = avatar,
                authorProfileImageOriginalUrl = avatar,
                bodyFormatting = c.bodyFormatting,
                audience = c.audience,
                editedTime = c.editedTime?.toString(),
                authorMood = author.mood
            )
        }
        return Response.success(dtos)
    }

    // ============================================================================================
    // USER / PROFILE
    // ============================================================================================

    override suspend fun searchUsers(token: String, fragment: String, batch: Int): Response<List<User>> {
        val currentUser = getAuthorizedUser(token)
        val batchSize = 10
        val startingIndex = batch * batchSize
        val matches = users
            .filter { 
                it.username.startsWith(fragment, ignoreCase = true) &&
                it.id != currentUser?.id &&
                (currentUser == null || !currentUser.blockedBy.contains(it.id))
            }
            .sortedBy { it.username }
            .drop(startingIndex)
            .take(batchSize)
            .map { User(it.username, it.isVerified, approvedAvatarFor(it.id), approvedAvatarFor(it.id)) }
        return Response.success(matches)
    }

    override suspend fun followUser(token: String, username: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val target = users.find { it.username == username } ?: return error(404, "User not found")

        if (user.id == target.id) return error(404, "Cannot follow self")
        if (user.following.contains(target.id)) return error(404, "Already following")

        // A private account (issue #96) gets a request, not a follow.
        if (target.isPrivate) {
            // A block in either direction refuses the request, like the backend.
            // A block in either direction, or the two accounts being in
            // different age bands, reads as a missing account, like the backend.
            if (target.blocked.contains(user.id) || user.blocked.contains(target.id) ||
                !inSameAgeBand(user, target)) {
                return error(400, "User does not exist")
            }
            if (target.followRequests.containsKey(user.id)) return error(400, "Follow already requested")
            target.followRequests[user.id] = FollowCategory.FOLLOWING.value
            followRequestIds["${target.id}|${user.id}"] = nextFollowRequestId++
            return Response.success(
                GenericResponse("Follow requested", null, null, followRequestPending = true))
        }

        user.following.add(target.id)
        user.followCategories[target.id] = FollowCategory.FOLLOWING.value
        target.followers.add(user.id)
        return Response.success(
            GenericResponse("User followed", null, FollowCategory.FOLLOWING.value, followRequestPending = false))
    }

    // ============================================================================================
    // PRIVATE ACCOUNTS & FOLLOW REQUESTS (issue #96)
    // ============================================================================================

    /** Turns [owner]'s pending request from [requester] into the follow it asked for. */
    private fun approveRequest(owner: UserMock, requester: UserMock) {
        val category = owner.followRequests.remove(requester.id) ?: FollowCategory.FOLLOWING.value
        if (!requester.following.contains(owner.id)) {
            requester.following.add(owner.id)
            requester.followCategories[owner.id] = category
            owner.followers.add(requester.id)
        }
    }

    override suspend fun getFollowRequests(token: String, after: Long?): Response<List<User>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        // Newest first and keyset-paginated by request id, like the backend;
        // cross-band requesters are hidden there too.
        val rows = user.followRequests.keys
            .mapNotNull { id ->
                val requester = users.find { it.id == id } ?: return@mapNotNull null
                requester to (followRequestIds["${user.id}|$id"] ?: 0L)
            }
            .filter { (requester, requestId) ->
                inSameAgeBand(user, requester) && (after == null || requestId < after)
            }
            .sortedByDescending { it.second }
            .take(followRequestBatchSize)
        return Response.success(rows.map { (u, requestId) ->
            User(u.username, u.isVerified, approvedAvatarFor(u.id), approvedAvatarFor(u.id), requestId = requestId)
        })
    }

    /** Mirrors visibility.in_same_age_band (issue #329): verified minors form
     * one band, everyone else (adults and unverified accounts) the other. */
    private fun inSameAgeBand(a: UserMock, b: UserMock): Boolean =
        (a.isVerified && !a.isAdult) == (b.isVerified && !b.isAdult)

    override suspend fun approveFollowRequest(token: String, username: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        // A requester who has since moved into the other age band reads as
        // missing, like the backend, so their request can't become a cross-band follow.
        val requester = users.find { it.username == username }?.takeIf { inSameAgeBand(user, it) }
            ?: return error(400, "User does not exist")
        if (!user.followRequests.containsKey(requester.id)) return error(400, "No follow request from user")
        approveRequest(user, requester)
        return Response.success(GenericResponse("Follow request approved", null))
    }

    override suspend fun denyFollowRequest(token: String, username: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        // A cross-band requester reads as missing here too, as in the list and
        // on approval (issue #329).
        val requester = users.find { it.username == username }?.takeIf { inSameAgeBand(user, it) }
            ?: return error(400, "User does not exist")
        if (user.followRequests.remove(requester.id) == null) return error(400, "No follow request from user")
        return Response.success(GenericResponse("Follow request denied", null))
    }

    override suspend fun cancelFollowRequest(token: String, username: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val target = users.find { it.username == username } ?: return error(400, "User does not exist")
        if (target.followRequests.remove(user.id) == null) return error(400, "No follow request to cancel")
        return Response.success(GenericResponse("Follow request cancelled", null))
    }

    override suspend fun setAccountPrivacy(
        token: String, request: SetAccountPrivacyRequest
    ): Response<SetAccountPrivacyResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        user.isPrivate = request.isPrivate
        // Going public approves everyone still waiting, like the backend.
        if (!request.isPrivate) {
            user.followRequests.keys.toList().forEach { id ->
                val requester = users.find { it.id == id }
                // A requester now in the other age band is dropped, not approved.
                if (requester != null && inSameAgeBand(user, requester)) {
                    approveRequest(user, requester)
                } else {
                    user.followRequests.remove(id)
                }
            }
        }
        return Response.success(SetAccountPrivacyResponse(isPrivate = request.isPrivate))
    }

    override suspend fun setFollowCategory(
        token: String, username: String, request: SetCategoryRequest
    ): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val target = users.find { it.username == username } ?: return error(404, "User not found")

        if (user.id == target.id) return error(400, "Cannot categorize self")
        if (FollowCategory.entries.none { it.value == request.category }) {
            return error(400, "Invalid category")
        }
        if (!user.following.contains(target.id)) return error(400, "Not following user")

        user.followCategories[target.id] = request.category
        return Response.success(
            GenericResponse("Category updated", null, request.category))
    }

    override suspend fun unfollowUser(token: String, username: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val target = users.find { it.username == username } ?: return error(404, "User not found")

        if (!user.following.contains(target.id)) return error(404, "Not following")

        user.following.remove(target.id)
        user.followCategories.remove(target.id)
        target.followers.remove(user.id)
        return Response.success(GenericResponse("User unfollowed", null))
    }

    override suspend fun reportAccount(token: String, username: String, request: ReportRequest): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val target = users.find { it.username == username }?.takeIf { inSameAgeBand(user, it) }
            ?: return error(400, "User does not exist")
        if (target.id == user.id) return error(400, "Cannot report own account")
        if (target.accountReports.containsKey(user.id)) return error(400, "Cannot report account twice")
        // Like a post report, this hides nothing (issue #467); the stub has no
        // classifier to re-review the profile with.
        target.accountReports[user.id] = request.reason
        return Response.success(GenericResponse("Account reported", null))
    }

    override suspend fun retractReportAccount(token: String, username: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val target = users.find { it.username == username }?.takeIf { inSameAgeBand(user, it) }
            ?: return error(400, "User does not exist")
        if (target.accountReports.remove(user.id) == null) return error(400, "Account not reported yet")
        return Response.success(GenericResponse("Account report retracted", null))
    }

    override suspend fun toggleBlock(token: String, username: String): Response<GenericResponse> {
        val user = getAuthorizedUser(token) ?: return error(401, "Unauthorized")
        val target = users.find { it.username == username } ?: return error(404, "User not found")

        if (user.id == target.id) return error(404, "Cannot block self")

        if (user.blocked.contains(target.id)) {
            // Unblock
            user.blocked.remove(target.id)
            target.blockedBy.remove(user.id)
            return Response.success(GenericResponse("User unblocked", null))
        } else {
            // Block
            user.blocked.add(target.id)
            target.blockedBy.add(user.id)
            
            // Remove follow relationships
            if (user.following.contains(target.id)) {
                user.following.remove(target.id)
                user.followCategories.remove(target.id)
                target.followers.remove(user.id)
            }
            if (target.following.contains(user.id)) {
                target.following.remove(user.id)
                target.followCategories.remove(user.id)
                user.followers.remove(target.id)
            }
            // ...and drop pending follow requests both ways (issue #96).
            user.followRequests.remove(target.id)
            target.followRequests.remove(user.id)
            
            return Response.success(GenericResponse("User blocked", null))
        }
    }

    override suspend fun getBlockedUsers(token: String): Response<List<User>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val blockedUsers = users
            .filter { user.blocked.contains(it.id) }
            .sortedBy { it.username }
            .map { User(it.username, it.isVerified, approvedAvatarFor(it.id), approvedAvatarFor(it.id)) }
        return Response.success(blockedUsers)
    }

    override suspend fun getFollowers(token: String): Response<List<User>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        // The current user's followers are the users whose ids are in followers.
        val followers = users
            .filter { user.followers.contains(it.id) }
            .sortedBy { it.username }
            .map { User(it.username, it.isVerified, approvedAvatarFor(it.id), approvedAvatarFor(it.id)) }
        return Response.success(followers)
    }

    override suspend fun getFollowing(token: String): Response<List<User>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        // The users the current user follows are the ids in following.
        val following = users
            .filter { user.following.contains(it.id) }
            .sortedBy { it.username }
            .map { User(it.username, it.isVerified, approvedAvatarFor(it.id), approvedAvatarFor(it.id)) }
        return Response.success(following)
    }

    override suspend fun getProfileDetails(token: String, username: String): Response<ProfileDetailsResponse> {
        val user = getAuthorizedUser(token) // Can be null if public profile view? Python code required login.
        val target = users.find { it.username == username } ?: return errorGeneric(404, "User not found")

        val postCount = posts.count { it.authorId == target.id }
        val isFollowing = user?.following?.contains(target.id) ?: false
        val followCategory = if (isFollowing) user?.followCategories?.get(target.id) else null
        val isBlocked = user?.blocked?.contains(target.id) ?: false
        val isBlockedBy = user?.blockedBy?.contains(target.id) ?: false
        // Private accounts (issue #96): a non-follower sees no counts.
        val hideCounts = user == null || !privacyAdmits(target.id, user)

        if (isBlockedBy) {
             return Response.success(ProfileDetailsResponse(
                username = target.username,
                postCount = 0,
                followerCount = 0,
                followingCount = 0,
                isFollowing = false,
                followCategory = null,
                isBlocked = isBlocked,
                membershipNumber = target.membershipNumber,
                // Redacted for a blocked requester, like the stats/avatar above.
                bio = "",
                mood = "",
                isPrivate = target.isPrivate,
                followRequestPending = false,
                isReported = user?.let { target.accountReports.containsKey(it.id) },
                reportReason = user?.let { target.accountReports[it.id] }
            ))
        }

        // Only the approved photo is exposed; the stub has no separate compressed
        // bucket, so the compressed and original URLs are the same (issue #7).
        val liveAvatar = approvedAvatarFor(target.id)
        val isOwnProfile = user != null && user.id == target.id
        return Response.success(ProfileDetailsResponse(
            username = target.username,
            postCount = if (hideCounts) 0 else postCount,
            followerCount = if (hideCounts) 0 else target.followers.size,
            followingCount = if (hideCounts) 0 else target.following.size,
            isFollowing = isFollowing,
            followCategory = followCategory,
            isBlocked = isBlocked,
            membershipNumber = target.membershipNumber,
            profileImageUrl = liveAvatar,
            profileImageOriginalUrl = liveAvatar,
            // Owner-only moderation state, mirroring the backend: present only
            // when viewing your own profile.
            profileImageStatus = if (isOwnProfile) target.profileImageStatus else null,
            profileImageReasonCode = if (isOwnProfile) target.profileImageReasonCode else null,
            pendingProfileImageUrl = if (isOwnProfile) target.pendingProfileImageUrl else null,
            bio = target.bio,
            mood = target.mood,
            isPrivate = target.isPrivate,
            followRequestPending = user != null && target.followRequests.containsKey(user.id),
            // Counted like the list: cross-band requesters are hidden from both.
            followRequestCount = if (isOwnProfile) {
                target.followRequests.keys.count { id ->
                    users.find { it.id == id }?.let { inSameAgeBand(target, it) } == true
                }
            } else null,
            // The viewer's own report only (issue #602), never on your own profile.
            isReported = if (user != null && !isOwnProfile) target.accountReports.containsKey(user.id) else null,
            reportReason = if (user != null && !isOwnProfile) target.accountReports[user.id] else null
        ))
    }

    override suspend fun setProfilePhoto(token: String, request: SetProfilePhotoRequest): Response<SetProfilePhotoResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        // The real backend stores the photo pending and classifies it off the
        // request path; the stub has no classifier, so — like the backend's
        // eager (no-Redis) mode — it approves immediately, while the response
        // still reports the initial "pending" state so clients exercise that path.
        user.profileImageUrl = request.imageUrl
        user.pendingProfileImageUrl = null
        user.profileImageStatus = "approved"
        user.profileImageReasonCode = null
        return Response.success(
            SetProfilePhotoResponse(
                profileImageStatus = "pending",
                message = "Your photo is being reviewed and will be shown once it is approved."
            )
        )
    }

    override suspend fun removeProfilePhoto(token: String): Response<RemoveProfilePhotoResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        user.profileImageUrl = null
        user.pendingProfileImageUrl = null
        user.profileImageStatus = "none"
        user.profileImageReasonCode = null
        return Response.success(
            RemoveProfilePhotoResponse(
                profileImageStatus = "none",
                message = "Your profile photo has been removed."
            )
        )
    }

    override suspend fun setBio(token: String, request: SetBioRequest): Response<SetBioResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val bio = request.bio
        // A blank bio just clears it — nothing to moderate.
        if (bio.isBlank()) {
            user.bio = ""
            return Response.success(SetBioResponse(bio = "", message = "Your bio has been cleared."))
        }
        // Count Unicode code points (like the backend's Python len() and the
        // CharacterCounter), not UTF-16 units, so emoji/non-BMP bios are judged
        // the same way here as in production.
        if (bio.codePointCount(0, bio.length) > Constants.MAX_BIO_LENGTH) {
            return errorGeneric(400, "Bio exceeds maximum length of ${Constants.MAX_BIO_LENGTH} characters")
        }
        // The backend disallows the semicolon in user text; mirror that here.
        if (bio.contains(";")) {
            return errorGeneric(400, "Your bio cannot contain a semicolon (;).")
        }
        // The stub has no classifier; like the backend's TESTING text classifier
        // it rejects anything containing "negative" and accepts the rest, so tests
        // can drive the reject path. A rejected bio is never stored.
        if (bio.lowercase().contains("negative")) {
            return errorGeneric(400, "Text is not positive because your bio did not meet our guidelines.")
        }
        user.bio = bio
        return Response.success(SetBioResponse(bio = bio, message = "Your bio has been updated."))
    }

    // Mirrors the backend set_mood (issue #628): trimmed; blank clears; a preset
    // is stored as is; free text gets the length / single-line / semicolon
    // checks and the TESTING classifier rule ("negative" is rejected).
    override suspend fun setMood(token: String, request: SetMoodRequest): Response<SetMoodResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val mood = request.mood.trim()
        if (mood.isNotEmpty() && mood !in Constants.MOOD_PRESETS) {
            if (mood.codePointCount(0, mood.length) > Constants.MAX_MOOD_LENGTH) {
                return errorGeneric(400, "Mood exceeds maximum length of ${Constants.MAX_MOOD_LENGTH} characters")
            }
            // Control characters and the Unicode line/paragraph separators
            // (U+2028/U+2029), as the backend refuses them; ZWJ stays allowed.
            val lineBreakTypes = setOf(
                Character.CONTROL.toInt(),
                Character.LINE_SEPARATOR.toInt(),
                Character.PARAGRAPH_SEPARATOR.toInt()
            )
            if (mood.any { Character.getType(it) in lineBreakTypes }) {
                return errorGeneric(400, "Your mood must be a single line of text.")
            }
            if (mood.contains(";")) {
                return errorGeneric(400, "Your mood cannot contain a semicolon (;).")
            }
            if (mood.lowercase().contains("negative")) {
                return errorGeneric(400, "Text is not positive because your mood did not meet our guidelines.")
            }
        }
        user.mood = mood
        return Response.success(SetMoodResponse(
            mood = mood,
            message = if (mood.isEmpty()) "Your mood has been cleared." else "Your mood has been updated."
        ))
    }

    // ============================================================================================
    // positive interest tags (issues #446/#35)
    // ============================================================================================

    /** Mirrors the backend apply_user_interests: full-replace of a user's
     * interest state. Known preset slugs are kept; each freeform term is
     * positivity-checked (reject anything containing "negative", like the
     * backend TESTING classifier) and mapped to buckets; the weighting set is
     * the union of picks and mapped buckets. Returns the applied result. */
    private fun applyInterests(user: UserMock, categories: List<String>, freeform: List<String>): SetInterestsResponse {
        // Normalize before matching, mirroring the backend's strip().lower().
        val picked = mutableListOf<String>()
        for (raw in categories) {
            val slug = raw.trim().lowercase()
            if (InterestVocabulary.slugs.contains(slug) && !picked.contains(slug)) picked.add(slug)
        }

        val accepted = mutableListOf<String>()
        val rejected = mutableListOf<RejectedInterest>()
        val union = picked.toMutableSet()
        val seen = mutableSetOf<String>()

        for (raw in freeform) {
            val term = raw.trim()
            if (term.isEmpty()) continue
            // Dedupe before deciding the term's fate and bound the rejected
            // list, mirroring the backend's _normalize_freeform_terms: deduping
            // only accepted terms let a repeated bad term be reported once per
            // occurrence, and an unbounded list diverges from the real API
            // (duplicate list keys, inflated responses).
            val key = term.lowercase()
            if (seen.contains(key)) continue
            seen.add(key)
            if (term.codePointCount(0, term.length) > InterestVocabulary.MAX_FREEFORM_INTEREST_LENGTH) {
                if (rejected.size < InterestVocabulary.MAX_FREEFORM_INTERESTS) {
                    // Echo bounded like the backend bounds it, so a huge term
                    // can't produce a huge response.
                    val echo =
                        if (term.codePointCount(0, term.length) > InterestVocabulary.REJECTED_TEXT_ECHO_LIMIT)
                            term.take(InterestVocabulary.REJECTED_TEXT_ECHO_LIMIT) + "…"
                        else term
                    rejected.add(RejectedInterest(echo, "too_long",
                        "is longer than ${InterestVocabulary.MAX_FREEFORM_INTEREST_LENGTH} characters"))
                }
                continue
            }
            if (key.contains("negative")) {
                if (rejected.size < InterestVocabulary.MAX_FREEFORM_INTERESTS) {
                    rejected.add(RejectedInterest(key, "guidelines", "did not meet our positivity guidelines"))
                }
                continue
            }
            accepted.add(key)
            union.addAll(InterestVocabulary.matchSlugs(key))
            if (accepted.size >= InterestVocabulary.MAX_FREEFORM_INTERESTS) break
        }

        user.freeformInterests.clear()
        user.freeformInterests.addAll(accepted)
        user.interestCategories.clear()
        user.interestCategories.addAll(union.sorted())
        return SetInterestsResponse(
            categories = union.sorted(),
            freeform = InterestFreeformResult(accepted = accepted, rejected = rejected),
            message = "Your interests have been updated."
        )
    }

    override suspend fun getInterestOptions(): Response<InterestOptionsResponse> {
        return Response.success(InterestOptionsResponse(options = InterestVocabulary.options))
    }

    override suspend fun getInterests(token: String): Response<InterestsResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        return Response.success(InterestsResponse(
            categories = user.interestCategories.toList(),
            freeform = user.freeformInterests.toList()
        ))
    }

    override suspend fun setInterests(token: String, request: SetInterestsRequest): Response<SetInterestsResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        return Response.success(applyInterests(user, request.categories, request.freeform))
    }

    // ============================================================================================
    // push notifications (issues #342/#343)
    // ============================================================================================

    override suspend fun registerDevice(
        token: String,
        request: RegisterDeviceRequest
    ): Response<GenericResponse> {
        // The stub keeps no device table; registration just "succeeds" for a
        // valid session so the push bootstrap can be exercised in UI mode.
        getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        return Response.success(GenericResponse(message = "Device registered.", error = null))
    }

    // Per-type push preferences, mirroring the backend's PUSH_TYPE_TREE (#444).
    // Defaults to enabled; toggling stores an override.
    private val notificationOverrides = mutableMapOf<String, Boolean>()

    override suspend fun getNotificationPreferences(
        token: String
    ): Response<NotificationPreferencesResponse> {
        getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        fun sources(kind: String, withOther: Boolean) = listOfNotNull(
            Triple("${kind}_following", "From people I follow", kind),
            Triple("${kind}_friend", "From friends", kind),
            Triple("${kind}_family", "From family", kind),
            if (withOther) Triple("${kind}_other", "From everyone else", kind) else null
        )
        val tree = listOf<Triple<String, String, String?>>(
            Triple("all", "Push notifications", null),
            Triple("post_rejected", "Post moderation", "all"),
            Triple("new_post", "New posts", "all")
        ) + sources("new_post", false) +
            Triple("new_comment", "Comments and replies", "all") + sources("new_comment", true) +
            Triple("new_mention", "Mentions", "all") + sources("new_mention", true) +
            Triple("new_like", "Likes", "all") + sources("new_like", true) +
            Triple("new_follower", "New followers", "all") + sources("new_follower", true) +
            Triple("follow_request", "Follow requests", "all") + sources("follow_request", true) +
            Triple("follow_accepted", "Accepted follow requests", "all") + sources("follow_accepted", false)
        val prefs = tree.map { (type, label, parent) ->
            NotificationPreference(
                type = type, label = label, parent = parent,
                enabled = notificationOverrides[type] ?: true)
        }
        return Response.success(NotificationPreferencesResponse(preferences = prefs))
    }

    override suspend fun setNotificationPreference(
        token: String,
        request: SetNotificationPreferenceRequest
    ): Response<GenericResponse> {
        getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        notificationOverrides[request.type] = request.enabled
        return Response.success(GenericResponse(message = "Preference saved.", error = null))
    }

    // ============================================================================================
    // appeals
    // ============================================================================================

    private fun hasAppeal(targetId: String): Boolean = appeals.any { it.targetId == targetId }

    override suspend fun getHiddenPosts(token: String, batch: Int): Response<List<HiddenPost>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        // Pending posts have nothing to appeal yet and final rejections are
        // terminal, so neither belongs on the appeals screen (#282).
        val hidden = posts.filter { it.authorId == user.id && it.hidden && isAppealable(it) }
            .sortedByDescending { it.creationTime }
        val dtos = getBatch(hidden, batch, POST_BATCH_SIZE).map {
            HiddenPost(
                it.postIdentifier,
                it.imageUrl,
                it.caption,
                captionFont = it.captionFont,
                backgroundColor = it.backgroundColor,
                hiddenReason = it.hiddenReason,
                hasAppeal = hasAppeal(it.postIdentifier)
            )
        }
        return Response.success(dtos)
    }

    override suspend fun getHiddenComments(token: String, batch: Int): Response<List<HiddenComment>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val hidden = commentThreads.flatMap { it.comments }
            .filter { it.authorId == user.id && it.hidden }
            .sortedByDescending { it.creationTime }
        val dtos = getBatch(hidden, batch, COMMENT_BATCH_SIZE).map {
            HiddenComment(
                it.commentIdentifier,
                it.body,
                bodyFormatting = it.bodyFormatting,
                hiddenReason = it.hiddenReason,
                hasAppeal = hasAppeal(it.commentIdentifier)
            )
        }
        return Response.success(dtos)
    }

    override suspend fun getMyAppeals(token: String, batch: Int): Response<List<MyAppeal>> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")
        val mine = appeals.filter { it.appellantId == user.id }
        val dtos = getBatch(mine, batch, POST_BATCH_SIZE).map {
            MyAppeal(it.appealIdentifier, it.targetType, it.status, it.reason, it.contentSnapshot, null)
        }
        return Response.success(dtos)
    }

    override suspend fun submitAppeal(token: String, request: SubmitAppealRequest): Response<SubmitAppealResponse> {
        val user = getAuthorizedUser(token) ?: return errorGeneric(401, "Unauthorized")

        val snapshot: String = when (request.targetType) {
            "post" -> {
                // Pending and final-rejected posts are not appealable (#282).
                val post = posts.find { it.postIdentifier == request.targetIdentifier && it.authorId == user.id && it.hidden && isAppealable(it) }
                    ?: return errorGeneric(400, "No appealable item with that identifier")
                post.caption
            }
            "comment" -> {
                val comment = commentThreads.flatMap { it.comments }
                    .find { it.commentIdentifier == request.targetIdentifier && it.authorId == user.id && it.hidden }
                    ?: return errorGeneric(400, "No appealable item with that identifier")
                comment.body
            }
            // Match the backend, which rejects any target_type other than
            // post/comment rather than treating it as a comment.
            else -> return errorGeneric(400, "Invalid target_type")
        }

        if (hasAppeal(request.targetIdentifier)) {
            return errorGeneric(400, "This item has already been appealed")
        }

        val appeal = AppealMock(
            appellantId = user.id,
            targetType = request.targetType,
            targetId = request.targetIdentifier,
            reason = request.reason,
            contentSnapshot = snapshot
        )
        appeals.add(appeal)
        return Response.success(SubmitAppealResponse(appeal.appealIdentifier))
    }

    // ============================================================================================
    // utils
    // ============================================================================================

    private fun <T> getBatch(list: List<T>, batchIndex: Int, batchSize: Int): List<T> {
        val start = batchIndex * batchSize
        if (start >= list.size) return emptyList()
        val end = (start + batchSize).coerceAtMost(list.size)
        return list.subList(start, end)
    }

    /**
     * One batch of the accounts behind a set of likes, newest like first
     * (issue #478). [likerIds] is the `likes` collection of a post or comment,
     * which `mutableSetOf()` backs with a LinkedHashSet — so it iterates in the
     * order the likes were added and reversing it gives most-recent-first, the
     * ordering the backend gets from the like row's auto-increment id. Blocked
     * accounts drop out in both directions, matching the backend — which
     * additionally hides shadow-banned and cross-age-band likers, states this
     * stub does not model.
     */
    private fun likerBatch(likerIds: Collection<String>, viewer: UserMock, batch: Int): List<User> {
        val likers = likerIds
            .reversed()
            .mapNotNull { id -> users.find { it.id == id } }
            .filter { !viewer.blocked.contains(it.id) && !viewer.blockedBy.contains(it.id) }
            .map { User(it.username, it.isVerified, approvedAvatarFor(it.id), approvedAvatarFor(it.id)) }
        return getBatch(likers, batch, LIKE_BATCH_SIZE)
    }

    private fun findComment(postId: String, threadId: String, commentId: String): CommentMock? {
        val thread = commentThreads.find { it.threadIdentifier == threadId && it.postId == postId } ?: return null
        return thread.comments.find { it.commentIdentifier == commentId }
    }
}