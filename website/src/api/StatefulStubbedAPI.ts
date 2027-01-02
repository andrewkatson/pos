// A stateful stub that mimics the Django backend logic entirely in memory.
// Mirrors ios/.../api/StatefulStubbedAPI.swift and
// android/.../api/StatefulStubbedAPI.kt. Useful for tests and offline/demo
// modes. Errors are surfaced by throwing ApiError, matching the real ApiClient.

import {
  ApiError,
  EMAIL_IN_USE,
  INVALID_TWO_FACTOR_CHALLENGE,
  REAUTHENTICATION_REQUIRED,
  USERNAME_CHANGE_TOO_SOON,
  USERNAME_TAKEN,
} from './client'
import {
  allMet,
  characterCount,
  getUsernameRequirements,
  MAX_BIO_LENGTH,
  MAX_MOOD_LENGTH,
  MOOD_PRESETS,
} from '../auth/requirements'
import { extractTags } from '../utils/tags'
import {
  INTEREST_OPTIONS,
  INTEREST_SLUGS,
  MAX_FREEFORM_INTERESTS,
  MAX_FREEFORM_INTEREST_LENGTH,
  REJECTED_TEXT_ECHO_LIMIT,
  matchInterestSlugs,
} from './interestVocabulary'
import type { PositiveOnlySocialAPI } from './PositiveOnlySocialAPI'
import type {
  AcceptPoliciesRequest,
  AcceptPoliciesResponse,
  AuthResponse,
  BackgroundColor,
  CaptionFont,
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
  PostAudience,
  PostDetails,
  NotificationPreference,
  PostStatusResponse,
  ProfileDetails,
  PublicProfileDetails,
  ProfileImageStatus,
  RegisterDeviceRequest,
  SignedInDevicesResponse,
  RegisterRequest,
  RemoveProfilePhotoResponse,
  SetNotificationPreferenceResponse,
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
  AuthorAvatarFields,
  UserSearchResult,
  VerifyEmailRequest,
  VerifyResetRequest,
  VerifyResetResponse,
} from './types'

// Stub-specific tuning values, matching the iOS/Android StatefulStubbedAPI
// stubs. These intentionally differ from backend/user_system/constants.py
// (which uses larger batches — 30 for comments and likes); the stub favors
// small, test-friendly numbers and is not the source of truth for the real
// backend.
const POST_BATCH_SIZE = 10
const COMMENT_BATCH_SIZE = 10
const LIKE_BATCH_SIZE = 10
const FOLLOW_REQUEST_BATCH_SIZE = 30

// The Top posts windows and depth, matching backend/user_system/constants.py.
const TOP_POST_PERIOD_DAYS: Record<TopPostPeriod, number> = { day: 1, week: 7, month: 30, year: 365 }
const TOP_POSTS_LIMIT = 100
const TOP_PROFILES_BATCH_SIZE = 20
const TOP_PROFILES_LIMIT = 100
// Hidden reasons meaning the classifier hasn't approved a post (pending or
// rejected); such posts never rank, even for their author.
const TOP_POST_UNAPPROVED_REASONS = ['pending_classification', 'classifier', 'classifier_final']

// The stub has no clock-based TOTP; this fixed code is the one the stub
// accepts, mirroring the fixed codes in the iOS/Android stubs.
export const STUB_TOTP_CODE = '123456'
const STUB_RECOVERY_CODE_COUNT = 10

// The registration strength policy the real backend enforces (Patterns.password
// in backend/user_system/constants.py): at least eight non-whitespace characters
// with a lower- and upper-case letter and a digit. The stub applies it to
// changePassword too, so a weak new password fails here exactly as it would in
// production rather than silently succeeding against the stub.
const STRONG_PASSWORD = /^(?=.*[0-9])(?=.*[a-z])(?=.*[A-Z])(?=\S+$).{8,}$/

/** Cryptographically secure random bytes. These feed credential-shaped values
 * (TOTP secret, recovery codes), so Math.random() is not appropriate even in a
 * stub — it would model the real flow with an insecure generator. */
function randomBytes(length: number): Uint8Array {
  const bytes = new Uint8Array(length)
  crypto.getRandomValues(bytes)
  return bytes
}

// Recovery codes must match the 10-hex-character format the UI and backend
// enforce (Patterns.recovery_code), so the stub is usable in demo mode.
// 5 bytes render as exactly 10 hex characters.
function stubRecoveryCode(): string {
  return Array.from(randomBytes(5), byte => byte.toString(16).padStart(2, '0')).join('')
}

// Authenticator apps require the otpauth:// `secret=` to be Base32 (RFC 4648:
// A-Z and 2-7). Deriving it from newId() would embed a hyphen, so QR/manual
// enrollment would fail in demo mode; generate a real Base32 secret instead.
// The alphabet is exactly 32 chars, so indexing a byte by % 32 is unbiased.
const BASE32_ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
function stubTotpSecret(): string {
  return Array.from(randomBytes(32), byte => BASE32_ALPHABET[byte % 32]).join('')
}

interface UserMock {
  id: string
  username: string
  email: string
  passwordHash: string
  verificationToken: string | null
  resetToken: string | null
  emailVerified: boolean
  emailVerificationToken: string | null
  following: Set<string>
  /** Relationship category (issue #392) the user assigned to each person they
   * follow, keyed by that person's id. Absent entries default to 'following'. */
  followCategories: Map<string, FollowCategory>
  followers: Set<string>
  /** Private account (issue #96): only approved followers see its posts. */
  isPrivate: boolean
  /** The policy version the user last accepted (issue #620), or null. */
  policiesAcceptedVersion: string | null
  /** Incoming follow requests awaiting a decision, keyed by the requester's id
   * to the category they asked for, in arrival order. */
  followRequests: Map<string, FollowCategory>
  isVerified: boolean
  isAdult: boolean
  blocked: Set<string>
  blockedBy: Set<string>
  /** Standing reports of this account (issue #602), reporter id → reason. */
  accountReports: Map<string, string>
  totpSecret: string | null
  totpEnabled: boolean
  /** Unused recovery codes; consumed codes are removed. */
  recoveryCodes: Set<string>
  /** Post ids the user has saved, oldest first, so the saved listing can
   * return them newest-first (issue #193). */
  savedPostIds: string[]
  /** Approved profile photo shown to everyone (issue #7), or null. */
  profileImageUrl: string | null
  /** A photo still under async review, shown to nobody until approved. */
  pendingProfileImageUrl: string | null
  profileImageStatus: ProfileImageStatus
  profileImageReasonCode: string | null
  /** Sequential join number (#198), assigned in registration order. */
  membershipNumber: number
  /** Free-text bio shown on the profile (issue #380); '' when unset. */
  bio: string
  /** Mood shown next to the name (issue #628); '' when unset. */
  mood: string
  /** Positive interest weighting buckets (issues #446/#35): picks ∪ mapped
   * freeform. */
  interestCategories: Set<string>
  /** Freeform interest terms the user typed, lowercased, in entry order. */
  freeformInterests: string[]
  /** Google's `sub` claim once this account has been linked to a Google
   * identity (issue #10); null for password-only accounts. */
  googleSub: string | null
  /** When the username last changed (issue #594), as epoch ms; absent if never. */
  usernameChangedAt?: number
  /** A new address waiting on its confirmation link (issue #594). */
  pendingEmail?: string | null
  pendingEmailToken?: string | null
  /** The name given up at the last rename, held for as long as the cooldown. */
  formerUsername?: string
  /** Passkeys (issue #694), by the browser's credential id. */
  passkeys?: Map<string, Passkey>
}

/** Mirrors USERNAME_CHANGE_COOLDOWN_DAYS in backend/user_system/constants.py. */
const USERNAME_CHANGE_COOLDOWN_MS = 30 * 24 * 60 * 60 * 1000

interface TwoFactorChallengeMock {
  challengeToken: string
  userId: string
  rememberMe: boolean
}

interface SessionMock {
  managementToken: string
  userId: string
  /** Shared by every session one sign-in was refreshed into (issue #699). */
  loginIdentifier: string
  loginTime: string
}

interface LoginCookieMock {
  seriesIdentifier: string
  token: string
  userId: string
  /** The same as on the login's sessions. */
  loginIdentifier: string
}

interface PostMock {
  postIdentifier: string
  authorId: string
  /** Null for a text-only post (#307). */
  imageUrl: string | null
  caption: string
  /** Hashtags parsed from the caption (issue #379), normalized and sorted. */
  tags: string[]
  /** Whole-caption font + whole-tile background color keys (issue #318). */
  captionFont: CaptionFont
  backgroundColor: BackgroundColor
  creationTime: number
  /** When the author last edited the caption (issue #462); absent if never. */
  editedTime?: number
  hidden: boolean
  hiddenReason: string
  /** Who may see the post (issue #392). */
  audience: PostAudience
  /** Whether the author has turned off commenting on this post (issue #492),
   * either at creation or afterward via lockComments/unlockComments. */
  commentsDisabled: boolean
  /** Whether the photo was kept uncompressed (issue #651). */
  isUncompressed: boolean
  /** Public reason code recorded by the (stubbed) async classifier (#282). */
  reasonCode: string | null
  likes: Set<string>
  /** Reporting user id -> their reason, so retract flows can show the reason. */
  reports: Map<string, string>
}

interface CommentMock {
  commentIdentifier: string
  authorId: string
  body: string
  /** Inline formatting spans over `body` (issue #318); null = plain. */
  bodyFormatting: CommentFormatSpan[] | null
  /** Who may see this comment (issue #445). */
  audience: PostAudience
  creationTime: number
  /** When the author last edited the comment (issue #462); absent if never. */
  editedTime?: number
  hidden: boolean
  hiddenReason: string
  likes: Set<string>
  /** Reporting user id -> their reason, so retract flows can show the reason. */
  reports: Map<string, string>
}

interface AppealMock {
  appealIdentifier: string
  appellantId: string
  targetType: 'post' | 'comment'
  targetId: string
  reason: string
  contentSnapshot: string
  status: 'pending' | 'approved' | 'denied'
  creationTime: number
}

interface CommentThreadMock {
  threadIdentifier: string
  postId: string
  comments: CommentMock[]
}

let uuidCounter = 0
function newId(): string {
  // Deterministic ids keep tests readable; crypto.randomUUID would also work.
  uuidCounter += 1
  return `stub-${uuidCounter}`
}

/** The claims we care about from a Google ID token's payload segment.
 *
 * Reading a JWT without checking its signature is only ever acceptable because
 * this is the offline stub — the real backend verifies against Google's public
 * keys before trusting a single claim (see backend/user_system/google_auth.py).
 */
function decodeIdTokenClaims(
  idToken: string,
): { sub?: string; email?: string; email_verified?: boolean; nonce?: string } | null {
  const payload = idToken.split('.')[1]
  if (!payload) return null
  try {
    // base64url → base64 before atob, which only understands the latter, and
    // restore the '=' padding a JWT segment omits. atob rejects a length of
    // 4n+1 outright, so without this an otherwise valid token can throw
    // depending on how long its claim set happens to be. The iOS and Android
    // stubs pad the same way.
    const base64 = payload.replace(/-/g, '+').replace(/_/g, '/')
    const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, '=')
    return JSON.parse(atob(padded))
  } catch {
    return null
  }
}

/** Whole years from a YYYY-MM-DD date of birth to today, or null if malformed. */
function ageFromDateOfBirth(dateOfBirth: string): number | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateOfBirth)) {
    return null
  }
  const birth = new Date(dateOfBirth)
  const now = new Date()
  let age = now.getFullYear() - birth.getFullYear()
  const monthDelta = now.getMonth() - birth.getMonth()
  if (monthDelta < 0 || (monthDelta === 0 && now.getDate() < birth.getDate())) {
    age -= 1
  }
  return age
}

export class StatefulStubbedAPI implements PositiveOnlySocialAPI {
  private users: UserMock[] = []
  /** Each pending request's id, keyed `${ownerId}|${requesterId}` — the keyset
   * cursor the backend pages the request list by (issue #96). */
  private followRequestIds = new Map<string, number>()
  private nextFollowRequestId = 1
  private sessions: SessionMock[] = []
  private loginCookies: LoginCookieMock[] = []
  /** Stands in for the browser's HttpOnly remember-me cookie (issue #268). */
  private rememberMeCookie: LoginCookieMock | null = null
  private twoFactorChallenges: TwoFactorChallengeMock[] = []
  private posts: PostMock[] = []
  private commentThreads: CommentThreadMock[] = []
  private appeals: AppealMock[] = []

  // Mirrors the "Authorization: Bearer <token>" header.
  private token: string | null = null

  // ---------------------------------------------------------------------------
  // Token management
  // ---------------------------------------------------------------------------

  setToken(token: string | null): void {
    this.token = token
  }

  getToken(): string | null {
    return this.token
  }

  isAuthenticated(): boolean {
    return this.token !== null
  }

  // ---------------------------------------------------------------------------
  // Helpers
  // ---------------------------------------------------------------------------

  /** A session for a new login, or for the one `refreshed` belongs to. */
  private addSession(managementToken: string, userId: string, refreshed?: SessionMock): SessionMock {
    const session = {
      managementToken,
      userId,
      loginIdentifier: refreshed?.loginIdentifier ?? newId(),
      loginTime: refreshed?.loginTime ?? new Date().toISOString(),
    }
    this.sessions.push(session)
    return session
  }

  private currentLogin(): string | undefined {
    return this.sessions.find((s) => s.managementToken === this.token)?.loginIdentifier
  }

  private endLogins(userId: string, matches: (loginIdentifier: string) => boolean): void {
    this.sessions = this.sessions.filter((s) => s.userId !== userId || !matches(s.loginIdentifier))
  }

  private requireUser(): UserMock {
    if (!this.token) {
      throw new ApiError(401, 'Unauthorized')
    }
    const session = this.sessions.find((s) => s.managementToken === this.token)
    const user = session && this.users.find((u) => u.id === session.userId)
    if (!user) {
      throw new ApiError(401, 'Invalid session')
    }
    return user
  }

  private findUserByName(username: string): UserMock | undefined {
    return this.users.find((u) => u.username === username)
  }

  private findPost(postId: string): PostMock {
    const post = this.posts.find((p) => p.postIdentifier === postId)
    if (!post) {
      throw new ApiError(404, 'No post with that identifier')
    }
    return post
  }

  /** findPost for an interaction (like, report, comment): a private account's
   * post reads as missing to a non-follower, like the backend (issue #96). */
  private findReachablePost(postId: string, viewer: UserMock): PostMock {
    const post = this.findPost(postId)
    if (!this.privacyAdmits(post.authorId, viewer)) {
      throw new ApiError(404, 'No post with that identifier')
    }
    return post
  }

  /** findComment for an interaction: a comment on a private account's post is
   * out of reach for a non-follower (issue #96). */
  private findReachableComment(
    postId: string,
    threadId: string,
    commentId: string,
    viewer: UserMock,
  ): CommentMock {
    const comment = this.findComment(postId, threadId, commentId)
    const post = this.posts.find((p) => p.postIdentifier === postId)
    if (!post || !this.privacyAdmits(post.authorId, viewer)) {
      throw new ApiError(404, 'Comment not found')
    }
    return comment
  }

  /** privacyAdmits for the post a comment thread sits on (issue #96). */
  private threadPostPrivacyAdmits(thread: CommentThreadMock, viewer: UserMock): boolean {
    const post = this.posts.find((p) => p.postIdentifier === thread.postId)
    return !post || this.privacyAdmits(post.authorId, viewer)
  }

  private findComment(postId: string, threadId: string, commentId: string): CommentMock {
    const thread = this.commentThreads.find(
      (t) => t.threadIdentifier === threadId && t.postId === postId,
    )
    const comment = thread?.comments.find((c) => c.commentIdentifier === commentId)
    if (!comment) {
      throw new ApiError(404, 'Comment not found')
    }
    return comment
  }

  private batch<T>(list: T[], batchIndex: number, batchSize: number): T[] {
    const start = batchIndex * batchSize
    if (start >= list.length) {
      return []
    }
    return list.slice(start, start + batchSize)
  }

  // ---------------------------------------------------------------------------
  // Authentication
  // ---------------------------------------------------------------------------

  async register(body: RegisterRequest): Promise<AuthResponse> {
    if (this.users.some((u) => u.username === body.username || u.email === body.email)) {
      throw new ApiError(400, 'User already exists')
    }

    // When a DOB is supplied, the backend marks the account identity-verified
    // and derives is_adult from the age (backend/user_system/views.py).
    const age = body.date_of_birth ? ageFromDateOfBirth(body.date_of_birth) : null
    const user: UserMock = {
      id: newId(),
      username: body.username,
      email: body.email,
      passwordHash: body.password,
      verificationToken: null,
      resetToken: null,
      // The real backend starts accounts unverified and gates everything on
      // the emailed link; the stub has no inbox, so accounts start verified to
      // keep offline/demo mode usable.
      emailVerified: true,
      emailVerificationToken: null,
      following: new Set(),
      followCategories: new Map(),
      followers: new Set(),
      isPrivate: false,
      // Recorded only alongside accepted_policies, as on the backend.
      policiesAcceptedVersion: body.accepted_policies ? (body.policy_version ?? null) : null,
      followRequests: new Map(),
      isVerified: Boolean(body.date_of_birth),
      isAdult: age !== null && age >= 18,
      blocked: new Set(),
      blockedBy: new Set(),
      accountReports: new Map(),
      totpSecret: null,
      totpEnabled: false,
      recoveryCodes: new Set(),
      savedPostIds: [],
      profileImageUrl: null,
      pendingProfileImageUrl: null,
      profileImageStatus: 'none',
      profileImageReasonCode: null,
      // Next join number, one past the current highest (#198).
      membershipNumber: this.users.reduce((max, u) => Math.max(max, u.membershipNumber), 0) + 1,
      bio: '',
      mood: '',
      interestCategories: new Set(),
      freeformInterests: [],
      googleSub: null,
    }
    this.users.push(user)

    // Interests picked during sign-up ride along in the register payload
    // (issues #446/#35). Best-effort, exactly like the backend.
    if (body.interest_categories?.length || body.interest_freeform?.length) {
      this.applyInterests(user, body.interest_categories ?? [], body.interest_freeform ?? [])
    }

    const sessionToken = newId()
    const session = this.addSession(sessionToken, user.id)

    this.setRememberMeCookie(body.remember_me ? session : null)

    this.setToken(sessionToken)
    return {
      session_management_token: sessionToken,
      user_id: user.id,
      username: user.username,
      membership_number: user.membershipNumber,
    }
  }

  async login(body: LoginRequest): Promise<LoginResponse> {
    const user = this.users.find(
      (u) => u.username === body.username_or_email || u.email === body.username_or_email,
    )
    if (!user || user.passwordHash !== body.password) {
      throw new ApiError(400, 'Invalid username or password')
    }

    // 2FA-enrolled accounts get a challenge instead of a session, mirroring
    // login_user in backend/user_system/views.py.
    if (user.totpEnabled) {
      // No session is issued until the second factor is verified; clear any
      // prior token so the stub doesn't look authenticated in the meantime.
      this.setToken(null)
      const challengeToken = newId()
      this.twoFactorChallenges.push({
        challengeToken,
        userId: user.id,
        rememberMe: Boolean(body.remember_me),
      })
      return { two_factor_required: true, challenge_token: challengeToken }
    }

    const sessionToken = newId()
    const session = this.addSession(sessionToken, user.id)

    this.setRememberMeCookie(body.remember_me ? session : null)

    this.setToken(sessionToken)
    return {
      session_management_token: sessionToken,
      user_id: user.id,
      username: user.username,
      membership_number: user.membershipNumber,
    }
  }

  async loginWithGoogle(body: GoogleLoginRequest): Promise<LoginResponse> {
    // The real backend verifies the token's signature against Google's public
    // keys; the stub has no network and no keys, so it just reads the claims
    // out of the payload segment. Enough to exercise every branch the UI cares
    // about (new account, linking, 2FA) offline.
    const claims = decodeIdTokenClaims(body.id_token)
    if (!claims || !claims.sub || !claims.email) {
      throw new ApiError(401, 'invalid_google_token')
    }
    // Verified has to be asserted, not merely not-denied: the backend requires
    // `email_verified is True`, so a missing or non-boolean claim counts as
    // unverified there and must here too, or the offline stub is more
    // permissive than production.
    if (claims.email_verified !== true) {
      throw new ApiError(403, 'google_email_unverified')
    }

    const email = claims.email.toLowerCase()
    let createdAccount = false
    let user = this.users.find((u) => u.googleSub === claims.sub)

    if (!user) {
      // Google has verified the address, so an account already holding it is
      // the same person: link rather than making them a second account.
      user = this.users.find((u) => u.email.toLowerCase() === email)
      if (user) {
        user.googleSub = claims.sub
        user.emailVerified = true
        user.emailVerificationToken = null
      }
    }

    if (!user && body.accepted_policies !== true) {
      // Mirrors login_user_google: nobody becomes a member without agreeing
      // to the privacy policy and terms, and nothing is written before then.
      throw new ApiError(403, 'policy_acceptance_required')
    }

    if (!user) {
      // Usernames must be at least 10 word characters, so a short local part is
      // padded — matching _google_username_base in backend/user_system/views.py.
      const base = email.split('@')[0].replace(/\W/g, '') || 'friend'
      // Suffix length follows _google_username_candidate: enough digits to
      // reach the ten-character minimum, and never fewer than four, so the
      // offline names look like the ones production would hand out. (The
      // backend draws its digits at random; the stub counts, so its output
      // stays predictable for tests.)
      const suffixLength = Math.max(10 - base.length, 4)
      let username = base.length >= 10 ? base : base.padEnd(10, '0')
      let suffix = 1
      while (this.users.some((u) => u.username === username)) {
        username = `${base}${String(suffix).padStart(suffixLength, '0')}`
        suffix += 1
      }

      user = {
        id: newId(),
        username,
        email,
        // No password exists behind a Google account. The stub compares
        // passwords as plain strings, so this is a value nobody could type
        // rather than a readable placeholder somebody might — login() must
        // never let anyone in with a guess.
        passwordHash: `no-password-${newId()}`,
        verificationToken: null,
        resetToken: null,
        emailVerified: true,
        emailVerificationToken: null,
        following: new Set(),
        followCategories: new Map(),
        followers: new Set(),
        isPrivate: false,
        // Creating an account here required accepted_policies, as on the backend.
        policiesAcceptedVersion: body.policy_version ?? null,
        followRequests: new Map(),
        isVerified: false,
        isAdult: false,
        blocked: new Set(),
        blockedBy: new Set(),
        accountReports: new Map(),
        totpSecret: null,
        totpEnabled: false,
        recoveryCodes: new Set(),
        savedPostIds: [],
        profileImageUrl: null,
        pendingProfileImageUrl: null,
        profileImageStatus: 'none',
        profileImageReasonCode: null,
        membershipNumber:
          this.users.reduce((max, u) => Math.max(max, u.membershipNumber), 0) + 1,
        bio: '',
        mood: '',
        interestCategories: new Set(),
        freeformInterests: [],
        googleSub: claims.sub,
      }
      this.users.push(user)
      createdAccount = true
    }

    // Holding the Google account is a first factor, not a bypass of the second.
    if (user.totpEnabled) {
      this.setToken(null)
      const challengeToken = newId()
      this.twoFactorChallenges.push({
        challengeToken,
        userId: user.id,
        rememberMe: Boolean(body.remember_me),
      })
      return { two_factor_required: true, challenge_token: challengeToken }
    }

    const sessionToken = newId()
    const session = this.addSession(sessionToken, user.id)

    this.setRememberMeCookie(body.remember_me ? session : null)

    this.setToken(sessionToken)
    return {
      session_management_token: sessionToken,
      user_id: user.id,
      username: user.username,
      created_account: createdAccount,
      ...(createdAccount ? { membership_number: user.membershipNumber } : {}),
    }
  }

  /** Drops the login this browser remembers and, if given one, remembers that. */
  private setRememberMeCookie(login: SessionMock | null): void {
    const previous = this.rememberMeCookie?.seriesIdentifier
    this.loginCookies = this.loginCookies.filter((c) => c.seriesIdentifier !== previous)
    this.rememberMeCookie = null
    if (login) {
      const { userId, loginIdentifier } = login
      const cookie = { seriesIdentifier: newId(), token: newId(), userId, loginIdentifier }
      this.loginCookies.push(cookie)
      this.rememberMeCookie = { ...cookie }
    }
  }

  async loginWithRememberMe(
    body: LoginWithRememberMeRequest,
  ): Promise<LoginWithRememberMeResponse> {
    const sent = body.series_identifier
      ? { seriesIdentifier: body.series_identifier, token: body.login_cookie_token }
      : this.rememberMeCookie
    const cookie = this.loginCookies.find((c) => c.seriesIdentifier === sent?.seriesIdentifier)
    if (!cookie) {
      throw new ApiError(400, 'Series identifier does not exist')
    }
    if (cookie.token !== sent?.token) {
      throw new ApiError(400, 'Login cookie token does not match')
    }

    // Only a live session of the cookie's own login can be refreshed: not one
    // that was signed out, or another login's.
    const oldSession = this.sessions.find(
      (s) =>
        s.managementToken === body.session_management_token &&
        s.loginIdentifier === cookie.loginIdentifier,
    )
    if (!oldSession) {
      throw new ApiError(400, 'Original session token is invalid')
    }

    // Rotate the cookie token.
    cookie.token = newId()
    this.rememberMeCookie = { ...cookie }

    const newSessionToken = newId()
    this.addSession(newSessionToken, oldSession.userId, oldSession)

    this.setToken(newSessionToken)
    return { session_management_token: newSessionToken }
  }

  async loginWithTwoFactor(body: LoginTwoFactorRequest): Promise<AuthResponse> {
    const challenge = this.twoFactorChallenges.find(
      (c) => c.challengeToken === body.challenge_token,
    )
    if (!challenge) {
      throw new ApiError(400, INVALID_TWO_FACTOR_CHALLENGE)
    }
    const user = this.users.find((u) => u.id === challenge.userId)
    if (!user) {
      throw new ApiError(400, INVALID_TWO_FACTOR_CHALLENGE)
    }

    let codeOk = false
    if (body.totp_code && !body.recovery_code) {
      codeOk = body.totp_code === STUB_TOTP_CODE
    } else if (body.recovery_code && !body.totp_code) {
      // Recovery codes are single-use: consume on success.
      codeOk = user.recoveryCodes.delete(body.recovery_code)
    } else {
      throw new ApiError(400, "Invalid fields ['TOTP_CODE', 'RECOVERY_CODE']")
    }
    if (!codeOk) {
      throw new ApiError(400, 'Invalid two-factor code')
    }

    this.twoFactorChallenges = this.twoFactorChallenges.filter(
      (c) => c.challengeToken !== body.challenge_token,
    )

    const sessionToken = newId()
    const session = this.addSession(sessionToken, user.id)

    this.setRememberMeCookie(challenge.rememberMe ? session : null)

    this.setToken(sessionToken)
    return {
      session_management_token: sessionToken,
      user_id: user.id,
      username: user.username,
      membership_number: user.membershipNumber,
    }
  }

  // Passkeys (issue #694). The stub can't check signatures; it only tracks which
  // credential ids belong to whom and that each challenge is used once.
  private passkeyChallenges = new Map<string, string | null>()
  private passkeyGoogleNonces = new Map<string, string>()

  private issuePasskeyChallenge(userId: string | null): string {
    // base64url, as the browser needs: it decodes this and encodes it again.
    const challenge = btoa(newId()).replace(/=+$/, '')
    this.passkeyChallenges.set(challenge, userId)
    return challenge
  }

  /** A new password, or turning on two-factor, cancels any passkey still being
   * added, as on the backend. */
  private cancelPasskeyChallenges(userId: string): void {
    for (const pending of [this.passkeyChallenges, this.passkeyGoogleNonces]) {
      for (const [challenge, owner] of pending) {
        if (owner === userId) pending.delete(challenge)
      }
    }
  }

  private spendPasskeyChallenge(clientDataJSON: string, userId: string | null): void {
    let challenge = ''
    try {
      challenge = JSON.parse(atob(clientDataJSON.replace(/-/g, '+').replace(/_/g, '/'))).challenge
    } catch {
      // Falls through to the refusal below.
    }
    if (this.passkeyChallenges.get(challenge) !== userId) {
      throw new ApiError(400, 'invalid_passkey')
    }
    this.passkeyChallenges.delete(challenge)
  }

  async getPasskeyLoginOptions(): Promise<PublicKeyCredentialRequestOptionsJSON> {
    return {
      challenge: this.issuePasskeyChallenge(null),
      rpId: 'localhost',
      userVerification: 'required',
    }
  }

  async loginWithPasskey(body: PasskeyLoginRequest): Promise<AuthResponse> {
    this.spendPasskeyChallenge(body.credential.response.clientDataJSON, null)
    const user = this.users.find((u) => u.passkeys?.has(body.credential.id))
    const passkey = user?.passkeys?.get(body.credential.id)
    if (!user || !passkey) throw new ApiError(400, 'invalid_passkey')
    if (!user.emailVerified) throw new ApiError(403, 'email_not_verified')
    passkey.last_used_time = new Date().toISOString()

    const sessionToken = newId()
    const session = this.addSession(sessionToken, user.id)
    this.setRememberMeCookie(body.remember_me ? session : null)
    this.setToken(sessionToken)
    return { session_management_token: sessionToken, user_id: user.id, username: user.username }
  }

  async getPasskeys(): Promise<PasskeyList> {
    const user = this.requireUser()
    return {
      passkeys: [...(user.passkeys?.values() ?? [])].map((p) => ({ ...p })),
      has_password: !user.passwordHash.startsWith('no-password-'),
      totp_enabled: user.totpEnabled,
    }
  }

  async getPasskeyGoogleNonce(): Promise<string> {
    const nonce = newId()
    this.passkeyGoogleNonces.set(nonce, this.requireUser().id)
    return nonce
  }

  async startAddingPasskey(
    body: StartAddingPasskeyRequest,
  ): Promise<PublicKeyCredentialCreationOptionsJSON> {
    const user = this.requireUser()
    let isOwner = body.password === user.passwordHash
    if (user.passwordHash.startsWith('no-password-')) {
      const claims = decodeIdTokenClaims(body.id_token ?? '')
      const nonce = claims?.nonce ?? ''
      isOwner =
        claims !== null &&
        claims.sub === user.googleSub &&
        this.passkeyGoogleNonces.get(nonce) === user.id
      if (isOwner) this.passkeyGoogleNonces.delete(nonce)
    }
    if (!isOwner) throw new ApiError(400, 'reauthentication_required')
    if (
      user.totpEnabled &&
      body.totp_code !== STUB_TOTP_CODE &&
      !user.recoveryCodes.delete(body.recovery_code ?? '')
    ) {
      throw new ApiError(400, 'invalid_two_factor_code')
    }
    return {
      challenge: this.issuePasskeyChallenge(user.id),
      rp: { id: 'localhost', name: 'Vibes' },
      user: { id: btoa(user.id), name: user.username, displayName: user.username },
      pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
    }
  }

  async finishAddingPasskey(body: FinishAddingPasskeyRequest): Promise<Passkey> {
    const user = this.requireUser()
    this.spendPasskeyChallenge(body.credential.response.clientDataJSON, user.id)
    if (this.users.some((u) => u.passkeys?.has(body.credential.id))) {
      throw new ApiError(400, 'invalid_passkey')
    }
    const passkey: Passkey = {
      passkey_id: newId(),
      name: body.name?.trim() || 'Passkey',
      creation_time: new Date().toISOString(),
      last_used_time: null,
    }
    user.passkeys ??= new Map()
    user.passkeys.set(body.credential.id, passkey)
    return { ...passkey }
  }

  async deletePasskey(passkeyId: string): Promise<MessageResponse> {
    const user = this.requireUser()
    for (const [credentialId, passkey] of user.passkeys ?? []) {
      if (passkey.passkey_id === passkeyId) {
        user.passkeys?.delete(credentialId)
        return { message: 'Passkey removed' }
      }
    }
    throw new ApiError(404, 'No passkey with that identifier')
  }

  async setupTotp(): Promise<TwoFactorSetupResponse> {
    const user = this.requireUser()
    if (user.totpEnabled) {
      throw new ApiError(400, 'Two-factor authentication is already enabled')
    }
    user.totpSecret = stubTotpSecret()
    return {
      totp_secret: user.totpSecret,
      otpauth_uri: `otpauth://totp/Positive%20Only%20Social:${encodeURIComponent(user.email)}?secret=${user.totpSecret}&issuer=Positive%20Only%20Social`,
    }
  }

  async confirmTotp(body: ConfirmTotpRequest): Promise<ConfirmTotpResponse> {
    const user = this.requireUser()
    if (user.totpEnabled) {
      throw new ApiError(400, 'Two-factor authentication is already enabled')
    }
    if (!user.totpSecret) {
      throw new ApiError(400, 'Two-factor setup has not been started')
    }
    if (user.passwordHash !== body.password) {
      throw new ApiError(400, 'Invalid password')
    }
    if (body.totp_code !== STUB_TOTP_CODE) {
      throw new ApiError(400, 'Invalid two-factor code')
    }
    user.totpEnabled = true
    this.cancelPasskeyChallenges(user.id)
    user.recoveryCodes = new Set(
      Array.from({ length: STUB_RECOVERY_CODE_COUNT }, stubRecoveryCode),
    )
    return { totp_enabled: true, recovery_codes: [...user.recoveryCodes] }
  }

  async disableTotp(body: DisableTotpRequest): Promise<DisableTotpResponse> {
    const user = this.requireUser()
    if (!user.totpEnabled) {
      throw new ApiError(400, 'Two-factor authentication is not enabled')
    }
    if (user.passwordHash !== body.password) {
      throw new ApiError(400, 'Invalid password')
    }
    // Exactly one of totp_code / recovery_code must be supplied, matching the
    // backend's field validation (both-or-neither is a bad request, not a
    // wrong code).
    if (Boolean(body.totp_code) === Boolean(body.recovery_code)) {
      throw new ApiError(400, "Invalid fields ['TOTP_CODE', 'RECOVERY_CODE']")
    }
    const codeOk = body.totp_code
      ? body.totp_code === STUB_TOTP_CODE
      : user.recoveryCodes.delete(body.recovery_code as string)
    if (!codeOk) {
      throw new ApiError(400, 'Invalid two-factor code')
    }
    user.totpSecret = null
    user.totpEnabled = false
    user.recoveryCodes = new Set()
    this.twoFactorChallenges = this.twoFactorChallenges.filter((c) => c.userId !== user.id)
    return { totp_enabled: false }
  }

  async logout(): Promise<MessageResponse> {
    const user = this.requireUser()
    if (this.rememberMeCookie?.loginIdentifier === this.currentLogin()) this.setRememberMeCookie(null)
    this.endLogins(user.id, (identifier) => identifier === this.currentLogin())
    this.setToken(null)
    return { message: 'Logout successful' }
  }

  async getSignedInDevices(): Promise<SignedInDevicesResponse> {
    const user = this.requireUser()
    const current = this.currentLogin()
    const logins = new Map(
      this.sessions.filter((s) => s.userId === user.id).map((s) => [s.loginIdentifier, s]),
    )
    const devices = [...logins.values()].reverse().map((session) => ({
      device_identifier: session.loginIdentifier,
      device_name: 'Chrome on macOS',
      ip: '127.0.0.1',
      login_time: session.loginTime,
      last_active_time: session.loginTime,
      is_current: session.loginIdentifier === current,
    }))
    return { devices: devices.sort((a, b) => Number(b.is_current) - Number(a.is_current)) }
  }

  async signOutDevice(deviceIdentifier: string): Promise<MessageResponse> {
    const user = this.requireUser()
    if (deviceIdentifier === this.currentLogin()) {
      throw new ApiError(400, 'Use log out to sign out of this device')
    }
    this.endLogins(user.id, (identifier) => identifier === deviceIdentifier)
    return { message: 'Signed out' }
  }

  async signOutOtherDevices(): Promise<MessageResponse> {
    const user = this.requireUser()
    const current = this.currentLogin()
    this.endLogins(user.id, (identifier) => identifier !== current)
    return { message: 'Signed out' }
  }

  async verifyIdentity(dateOfBirth: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const age = ageFromDateOfBirth(dateOfBirth)
    if (age === null) {
      throw new ApiError(400, 'Invalid date format, expected YYYY-MM-DD')
    }
    user.isVerified = true
    user.isAdult = age >= 18
    return { message: 'Identity verified' }
  }

  async deleteAccount(): Promise<MessageResponse> {
    const user = this.requireUser()
    this.posts = this.posts.filter((p) => p.authorId !== user.id)
    this.sessions = this.sessions.filter((s) => s.userId !== user.id)
    this.loginCookies = this.loginCookies.filter((c) => c.userId !== user.id)
    // Pending follow requests both ways (issue #96), like the backend's CASCADE
    // foreign keys — otherwise an owner's request count keeps counting a
    // requester who no longer exists.
    this.users.forEach((u) => u.followRequests.delete(user.id))
    this.users = this.users.filter((u) => u.id !== user.id)
    this.setToken(null)
    return { message: 'User deleted successfully' }
  }

  private nextUsernameChangeTime(user: UserMock): string | null {
    if (user.usernameChangedAt === undefined) return null
    const allowedAt = user.usernameChangedAt + USERNAME_CHANGE_COOLDOWN_MS
    return allowedAt > Date.now() ? new Date(allowedAt).toISOString() : null
  }

  async getCurrentUser(): Promise<CurrentUser> {
    const user = this.requireUser()
    return {
      username: user.username,
      email: user.email,
      is_private: user.isPrivate,
      pending_email: user.pendingEmail ?? null,
      has_password: !user.passwordHash.startsWith('no-password-'),
      next_username_change_time: this.nextUsernameChangeTime(user),
      // The hold on the given-up name is as long as the cooldown (both 30 days).
      former_username: this.nextUsernameChangeTime(user) ? (user.formerUsername ?? null) : null,
      former_username_held_until: this.nextUsernameChangeTime(user),
      policies_accepted_version: user.policiesAcceptedVersion,
    }
  }

  // The stub keeps no username holds (the backend reserves a given-up name
  // for its former owner and still resolves it); it only renames.
  async changeUsername(body: ChangeUsernameRequest): Promise<ChangeUsernameResponse> {
    const user = this.requireUser()
    if (!allMet(getUsernameRequirements(body.username))) {
      throw new ApiError(400, "Invalid fields ['USERNAME']")
    }
    if (body.username === user.username) {
      throw new ApiError(400, 'New username must be different from the current one')
    }
    if (this.nextUsernameChangeTime(user) !== null) {
      throw new ApiError(400, USERNAME_CHANGE_TOO_SOON)
    }
    if (this.users.some((u) => u.username === body.username)) {
      throw new ApiError(400, USERNAME_TAKEN)
    }
    if (body.username.toLowerCase().includes('negative')) {
      throw new ApiError(400, 'Username is not positive because it is negative.')
    }
    user.formerUsername = user.username
    user.username = body.username
    user.usernameChangedAt = Date.now()
    return {
      username: user.username,
      next_username_change_time: this.nextUsernameChangeTime(user),
      former_username: user.formerUsername ?? null,
      former_username_held_until: this.nextUsernameChangeTime(user),
      message: 'Your username has been changed.',
    }
  }

  async requestEmailChange(body: RequestEmailChangeRequest): Promise<RequestEmailChangeResponse> {
    const user = this.requireUser()
    if (!/^[^@]+@[^@]+\.[^@]+$/.test(body.email)) {
      throw new ApiError(400, "Invalid fields ['EMAIL']")
    }
    const hasPassword = !user.passwordHash.startsWith('no-password-')
    const reauthenticated = hasPassword ? body.password === user.passwordHash : Boolean(body.id_token)
    if (!reauthenticated) {
      throw new ApiError(400, REAUTHENTICATION_REQUIRED)
    }
    if (body.email.toLowerCase() === user.email.toLowerCase()) {
      throw new ApiError(400, 'New email must be different from the current one')
    }
    if (this.users.some((u) => u.id !== user.id && u.email.toLowerCase() === body.email.toLowerCase())) {
      throw new ApiError(400, EMAIL_IN_USE)
    }
    user.pendingEmail = body.email
    user.pendingEmailToken = `stub_email_change_token_${user.username}`
    return { pending_email: body.email, message: 'Check your new inbox for a link to confirm the change.' }
  }

  async cancelEmailChange(): Promise<MessageResponse> {
    const user = this.requireUser()
    user.pendingEmail = null
    user.pendingEmailToken = null
    return { message: 'Email change cancelled' }
  }

  async confirmEmailChange(body: VerifyEmailRequest): Promise<MessageResponse> {
    const user = this.users.find(
      (u) => u.pendingEmailToken != null && u.pendingEmailToken === body.verification_token,
    )
    if (!user || !user.pendingEmail) {
      throw new ApiError(400, 'Invalid or expired verification token')
    }
    user.email = user.pendingEmail
    user.pendingEmail = null
    user.pendingEmailToken = null
    return { message: 'Email changed' }
  }

  async acceptPolicies(body: AcceptPoliciesRequest): Promise<AcceptPoliciesResponse> {
    const user = this.requireUser()
    // Same validation as the backend: a real YYYY-MM-DD date.
    const valid =
      typeof body.policy_version === 'string' &&
      /^\d{4}-\d{2}-\d{2}$/.test(body.policy_version) &&
      !Number.isNaN(Date.parse(`${body.policy_version}T00:00:00Z`)) &&
      new Date(`${body.policy_version}T00:00:00Z`).toISOString().startsWith(body.policy_version)
    if (!valid) {
      throw new ApiError(400, 'Invalid fields [POLICY_VERSION]')
    }
    user.policiesAcceptedVersion = body.policy_version
    return { policies_accepted_version: body.policy_version }
  }

  // ---------------------------------------------------------------------------
  // Password reset
  // ---------------------------------------------------------------------------

  async verifyEmail(body: VerifyEmailRequest): Promise<MessageResponse> {
    const user = this.users.find(
      (u) => u.emailVerificationToken !== null && u.emailVerificationToken === body.verification_token,
    )
    if (!user) {
      throw new ApiError(400, 'Invalid or expired verification token')
    }
    user.emailVerified = true
    user.emailVerificationToken = null
    return { message: 'Email verified' }
  }

  async resendVerificationEmail(body: ResendVerificationEmailRequest): Promise<MessageResponse> {
    const user = this.users.find(
      (u) => u.username === body.username_or_email || u.email === body.username_or_email,
    )
    if (!user) {
      throw new ApiError(400, 'No user with that username or email')
    }
    if (user.emailVerified) {
      throw new ApiError(400, 'Email already verified')
    }
    user.emailVerificationToken = `stub_email_verification_token_${user.username}`
    return { message: 'Verification email sent' }
  }

  async requestReset(body: RequestResetRequest): Promise<MessageResponse> {
    const user = this.users.find(
      (u) => u.email === body.username_or_email || u.username === body.username_or_email,
    )
    if (!user) {
      throw new ApiError(400, 'No user with that username or email')
    }
    user.verificationToken = `stub_verification_token_${user.username}`
    return { message: 'Reset email sent' }
  }

  async verifyReset(body: VerifyResetRequest): Promise<VerifyResetResponse> {
    const user = this.users.find(
      (u) => u.username === body.username_or_email || u.email === body.username_or_email,
    )
    if (user && user.verificationToken && user.verificationToken === body.verification_token) {
      const resetToken = `stub_reset_token_${user.username}`
      user.verificationToken = null
      user.resetToken = resetToken
      return { message: 'Verification successful', reset_token: resetToken }
    }
    throw new ApiError(400, 'Invalid or expired verification token')
  }

  async resetPassword(body: ResetPasswordRequest): Promise<MessageResponse> {
    const user = this.users.find(
      (u) => u.username === body.username && u.email === body.email,
    )
    if (user && user.resetToken && user.resetToken === body.reset_token) {
      user.passwordHash = body.password
      user.resetToken = null
      user.passkeys = undefined
      this.cancelPasskeyChallenges(user.id)
      this.sessions = this.sessions.filter((s) => s.userId !== user.id)
      this.loginCookies = this.loginCookies.filter((c) => c.userId !== user.id)
      return { message: 'Password reset successfully' }
    }
    throw new ApiError(400, 'Invalid reset token')
  }

  async changePassword(body: ChangePasswordRequest): Promise<MessageResponse> {
    const user = this.requireUser()
    // Field validation first, mirroring the backend: the new password must meet
    // the registration strength policy before the current password is checked.
    if (!STRONG_PASSWORD.test(body.new_password)) {
      throw new ApiError(400, "Invalid fields ['NEW_PASSWORD']")
    }
    if (user.passwordHash !== body.password) {
      throw new ApiError(400, 'Invalid password')
    }
    if (user.passwordHash === body.new_password) {
      throw new ApiError(400, 'New password must be different from the current password')
    }
    user.passwordHash = body.new_password
    this.cancelPasskeyChallenges(user.id)
    // Evict other devices but keep the current session (mirrors the backend).
    this.sessions = this.sessions.filter(
      (s) => s.userId !== user.id || s.managementToken === this.token,
    )
    this.loginCookies = this.loginCookies.filter((c) => c.userId !== user.id)
    return { message: 'Password changed successfully' }
  }

  // ---------------------------------------------------------------------------
  // Posts
  // ---------------------------------------------------------------------------

  async createUploadUrl(): Promise<CreateUploadUrlResponse> {
    const user = this.requireUser()
    // Mirror the backend: a fresh key under the user's prefix, returned as
    // both a "presigned" upload URL and the canonical image URL.
    const imageUrl = `https://stub-bucket.s3.us-east-2.amazonaws.com/${user.id}/stub-${newId()}.jpeg`
    return { upload_url: `${imageUrl}?X-Amz-Signature=stub`, image_url: imageUrl }
  }

  async getUncompressedQuota(): Promise<UncompressedQuota> {
    const user = this.requireUser()
    return {
      uncompressed_images_used: this.posts.filter(p => p.authorId === user.id && p.isUncompressed).length,
      uncompressed_image_limit: 25,
      max_uncompressed_image_bytes: 25 * 1024 * 1024,
    }
  }

  async createPost(body: CreatePostRequest): Promise<CreatePostResponse> {
    const user = this.requireUser()
    if (body.uncompressed) {
      const quota = await this.getUncompressedQuota()
      if (quota.uncompressed_images_used >= quota.uncompressed_image_limit) {
        throw new ApiError(400, 'You are already using all 25 of your uncompressed photos. Delete one to free it up, or share this photo compressed.')
      }
    }
    // Stub pre-filter, mirroring the backend's cheap inline check (#282): a
    // blatant hit is rejected immediately and the post is never created.
    if (body.caption.includes('negative')) {
      throw new ApiError(400, 'Text is not positive because your caption did not meet our positivity guidelines. This decision is final and cannot be appealed.')
    }
    const post: PostMock = {
      postIdentifier: newId(),
      authorId: user.id,
      imageUrl: body.image_url ?? null,
      caption: body.caption,
      tags: extractTags(body.caption).sort(),
      captionFont: body.caption_font ?? 'default',
      backgroundColor: body.background_color ?? 'default',
      creationTime: Date.now(),
      hidden: true,
      hiddenReason: 'pending_classification',
      audience: body.audience ?? 'public',
      commentsDisabled: body.comments_disabled ?? false,
      isUncompressed: body.uncompressed ?? false,
      reasonCode: null,
      likes: new Set(),
      reports: new Map(),
    }
    this.posts.push(post)
    // The real backend classifies asynchronously in a worker; the stub
    // resolves instantly (like the backend's eager dev mode) but still
    // returns the pending response, so clients exercise the reconcile path.
    this.classifyPost(post)
    return {
      post_identifier: post.postIdentifier,
      status: 'pending',
      hidden: true,
      hidden_reason: 'pending_classification',
      appealable: false,
      comments_disabled: post.commentsDisabled,
      message: 'Your post is being reviewed and will be visible to others once it is approved.',
    }
  }

  /** Stubbed async classifier (#282): a caption containing 'borderline'
   * becomes an appealable rejection; everything else is approved.
   *
   * A caption containing 'moderated' stands in for content a human moderator
   * hid after reviewing user reports (issue #467). Since report counts hide
   * nothing, that decision — which no client-side action can reproduce — is the
   * only way content reaches hidden_reason 'reports', so the stub needs a seam
   * for it. */
  private classifyPost(post: PostMock): void {
    if (post.caption.includes('moderated')) {
      post.hidden = true
      post.hiddenReason = 'reports'
    } else if (post.caption.includes('borderline')) {
      post.hidden = true
      post.hiddenReason = 'classifier'
      post.reasonCode = 'guidelines'
    } else {
      post.hidden = false
      post.hiddenReason = ''
    }
  }

  /** The report-triggered re-review (issue #467), stubbed.
   *
   * A report is not a vote: it re-examines the CONTENT, and only a rejection
   * hides anything — the number of reports never enters into it. The stub's
   * seam for content the creation-time classifier let through but a re-review
   * rejects is the word 'reviewable'; anything else stays visible however many
   * people report it. */
  private reviewReportedContent(
    content: { hidden: boolean; hiddenReason: string },
    text: string,
  ): void {
    if (content.hidden || !text.includes('reviewable')) return
    content.hidden = true
    content.hiddenReason = 'classifier'
  }

  /** Author-facing classification status, mirroring Post.classification_status. */
  private classificationStatus(post: PostMock): 'pending' | 'approved' | 'rejected' | 'rejected_final' {
    if (post.hiddenReason === 'pending_classification') return 'pending'
    if (post.hiddenReason === 'classifier') return 'rejected'
    if (post.hiddenReason === 'classifier_final') return 'rejected_final'
    return 'approved'
  }

  private isAppealable(post: PostMock): boolean {
    return (
      post.hidden &&
      post.hiddenReason !== 'pending_classification' &&
      post.hiddenReason !== 'classifier_final'
    )
  }

  /** An author's approved profile photo, merged next to author_username in
   * every list/detail payload (issue #7). Mirrors the backend: only the
   * approved photo is exposed, compressed variant plus original fallback (the
   * stub has no separate compressed bucket, so both are the same URL). */
  private authorAvatarFields(authorId: string): AuthorAvatarFields {
    const author = this.users.find((u) => u.id === authorId)
    const url = author ? author.profileImageUrl : null
    return {
      author_profile_image_url: url,
      author_profile_image_original_url: url,
      author_mood: author ? author.mood : '',
    }
  }

  /** The accounts behind a set of likes, newest like first (issue #478).
   * `likes` is a Set of user ids in the order the likes were added, so
   * reversing it gives most-recent-first. Blocked accounts drop out in both
   * directions, matching the backend — which additionally hides shadow-banned
   * and cross-age-band likers, states this stub does not model. */
  private likersOf(likes: Set<string>, viewer: UserMock): UserSearchResult[] {
    return [...likes]
      .reverse()
      .map((id) => this.users.find((u) => u.id === id))
      .filter((u): u is UserMock => !!u)
      .filter((u) => !viewer.blocked.has(u.id) && !viewer.blockedBy.has(u.id))
      .map((u) => ({
        username: u.username,
        identity_is_verified: u.isVerified,
        ...this.authorAvatarFields(u.id),
      }))
  }

  /** The author-only classification fields merged into post payloads. */
  private authorStatusFields(post: PostMock, viewerId: string): Partial<FeedPost> {
    if (post.authorId !== viewerId) return {}
    return {
      status: this.classificationStatus(post),
      hidden: post.hidden,
      hidden_reason: post.hiddenReason,
      reason_code: post.reasonCode,
      appealable: this.isAppealable(post),
    }
  }

  async deletePost(postIdentifier: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const post = this.findPost(postIdentifier)
    if (post.authorId !== user.id) {
      throw new ApiError(400, 'No post with that identifier by that user')
    }
    this.posts = this.posts.filter((p) => p.postIdentifier !== postIdentifier)
    return { message: 'Post deleted' }
  }

  async editPost(postIdentifier: string, caption: string): Promise<EditPostResponse> {
    const user = this.requireUser()
    const post = this.findPost(postIdentifier)
    if (post.authorId !== user.id) {
      throw new ApiError(400, 'No post with that identifier by that user')
    }
    // Only a live post is the author's to rewrite (issue #462).
    if (post.hidden) {
      throw new ApiError(409, "This post can't be edited right now")
    }
    if (caption !== post.caption) {
      // The stub classifier: the same 'negative' trigger createPost uses. A
      // rejected edit leaves the original caption alone.
      if (caption.includes('negative')) {
        throw new ApiError(400, 'Your edit was not saved because your caption did not meet our positivity guidelines. Your original caption is unchanged.')
      }
      post.caption = caption
      post.tags = extractTags(caption).sort()
      post.editedTime = Date.now()
    }
    return {
      caption: post.caption,
      edited_time: post.editedTime ? new Date(post.editedTime).toISOString() : null,
      tags: post.tags,
    }
  }

  async replacePostImage(postIdentifier: string, imageUrl: string): Promise<ReplacePostImageResponse> {
    const user = this.requireUser()
    const post = this.findPost(postIdentifier)
    if (post.authorId !== user.id) {
      throw new ApiError(400, 'No post with that identifier by that user')
    }
    if (!post.imageUrl) throw new ApiError(400, 'This post has no photo')
    if (post.isUncompressed) throw new ApiError(400, "This post's photo is already uncompressed")
    const quota = await this.getUncompressedQuota()
    if (quota.uncompressed_images_used >= quota.uncompressed_image_limit) {
      throw new ApiError(400, 'You are already using all 25 of your uncompressed photos. Delete one to free it up.')
    }
    // Checked instantly, like the backend without a queue.
    post.imageUrl = imageUrl
    post.isUncompressed = true
    return { image_replacement: null }
  }

  async setPostAudience(
    postIdentifier: string,
    audience: PostAudience,
  ): Promise<SetAudienceResponse> {
    const user = this.requireUser()
    const post = this.findPost(postIdentifier)
    if (post.authorId !== user.id) {
      throw new ApiError(400, 'No post with that identifier by that user')
    }
    post.audience = audience
    return { audience }
  }

  async lockComments(postIdentifier: string): Promise<SetCommentsDisabledResponse> {
    const user = this.requireUser()
    const post = this.findPost(postIdentifier)
    if (post.authorId !== user.id) {
      throw new ApiError(400, 'No post with that identifier by that user')
    }
    post.commentsDisabled = true
    return { comments_disabled: true }
  }

  async unlockComments(postIdentifier: string): Promise<SetCommentsDisabledResponse> {
    const user = this.requireUser()
    const post = this.findPost(postIdentifier)
    if (post.authorId !== user.id) {
      throw new ApiError(400, 'No post with that identifier by that user')
    }
    post.commentsDisabled = false
    return { comments_disabled: false }
  }

  async reportPost(postIdentifier: string, reason: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const post = this.findReachablePost(postIdentifier, user)
    if (post.authorId === user.id) {
      throw new ApiError(400, 'Cannot report own post')
    }
    if (post.reports.has(user.id)) {
      throw new ApiError(400, 'Cannot report post twice')
    }
    post.reports.set(user.id, reason)
    this.reviewReportedContent(post, post.caption)
    return { message: 'Post reported' }
  }

  async retractReportPost(postIdentifier: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const post = this.findReachablePost(postIdentifier, user)
    if (!post.reports.has(user.id)) {
      throw new ApiError(400, 'Post not reported yet')
    }
    // Retracting never un-hides either: hiding is a moderation decision, not a
    // reversible group vote (issue #467).
    post.reports.delete(user.id)
    return { message: 'Post report retracted' }
  }

  async likePost(postIdentifier: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const post = this.findReachablePost(postIdentifier, user)
    if (post.authorId === user.id) {
      throw new ApiError(400, 'Cannot like own post')
    }
    if (post.likes.has(user.id)) {
      throw new ApiError(400, 'Already liked post')
    }
    post.likes.add(user.id)
    return { message: 'Post liked' }
  }

  async unlikePost(postIdentifier: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const post = this.findReachablePost(postIdentifier, user)
    if (!post.likes.has(user.id)) {
      throw new ApiError(400, 'Post not liked yet')
    }
    post.likes.delete(user.id)
    return { message: 'Post unliked' }
  }

  async getPostLikers(postIdentifier: string, batch: number): Promise<UserSearchResult[]> {
    const user = this.requireUser()
    const post = this.posts.find((p) => p.postIdentifier === postIdentifier)
    // Owner-only: somebody else's post is reported exactly like a missing one,
    // so the stub can't be used to discover whose post an identifier names.
    if (!post || post.authorId !== user.id) {
      throw new ApiError(400, 'No post with that identifier by that user')
    }
    return this.batch(this.likersOf(post.likes, user), batch, LIKE_BATCH_SIZE)
  }

  async savePost(postIdentifier: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const post = this.findPost(postIdentifier)
    // Only posts the user can see are worth saving, mirroring the backend.
    if (!this.canViewPost(post, user)) {
      throw new ApiError(400, 'No post with that identifier')
    }
    if (user.savedPostIds.includes(postIdentifier)) {
      throw new ApiError(400, 'Already saved post')
    }
    user.savedPostIds.push(postIdentifier)
    return { message: 'Post saved' }
  }

  async unsavePost(postIdentifier: string): Promise<MessageResponse> {
    const user = this.requireUser()
    this.findPost(postIdentifier)
    if (!user.savedPostIds.includes(postIdentifier)) {
      throw new ApiError(400, 'Post not saved yet')
    }
    user.savedPostIds = user.savedPostIds.filter((id) => id !== postIdentifier)
    return { message: 'Post unsaved' }
  }

  // ---------------------------------------------------------------------------
  // Feeds & retrieval
  // ---------------------------------------------------------------------------

  private toFeedPost(post: PostMock, viewer: UserMock): FeedPost {
    const author = this.users.find((u) => u.id === post.authorId)
    return {
      post_identifier: post.postIdentifier,
      image_url: post.imageUrl,
      // Mirrors the backend: the full-resolution original, used as a client-side
      // fallback when the compressed image isn't available yet (issues #252/#254).
      original_image_url: post.imageUrl,
      is_uncompressed: post.isUncompressed,
      author_username: author ? author.username : '',
      caption: post.caption,
      edited_time: post.editedTime ? new Date(post.editedTime).toISOString() : null,
      audience: post.audience,
      comments_disabled: post.commentsDisabled,
      tags: post.tags,
      is_saved: viewer.savedPostIds.includes(post.postIdentifier),
      ...this.authorAvatarFields(post.authorId),
      caption_font: post.captionFont,
      background_color: post.backgroundColor,
      ...this.authorStatusFields(post, viewer.id),
    }
  }

  /**
   * Mirrors visibility._audience_allows (issue #392/#445): whether a post's or
   * comment's audience admits `viewerId`. Public admits everyone and the author
   * always sees their own content; otherwise the author must have labeled the
   * viewer with a category close enough for the audience's nested tier — a
   * "friends" tier reaches friends and family, "family" only family.
   */
  private audienceAdmits(
    content: { audience: PostAudience; authorId: string },
    viewerId: string,
  ): boolean {
    if (content.audience === 'public' || content.authorId === viewerId) {
      return true
    }
    const author = this.users.find((u) => u.id === content.authorId)
    const category = author?.followCategories.get(viewerId)
    if (!category) {
      return false
    }
    const rank: Record<FollowCategory, number> = { following: 1, friend: 2, family: 3 }
    const required: Record<Exclude<PostAudience, 'public'>, number> = {
      following: 1,
      friends: 2,
      family: 3,
    }
    return rank[category] >= required[content.audience]
  }

  /** The followed-feed toggle applied to a comment author (issue #445): whether
   * the viewer follows `authorId` and labeled them with exactly `category`. A
   * plain follow counts as 'following'. Mirrors visibility._labeled_author_ids. */
  private labeledAs(viewer: UserMock, authorId: string, category: FollowCategory): boolean {
    if (!viewer.following.has(authorId)) {
      return false
    }
    return (viewer.followCategories.get(authorId) ?? 'following') === category
  }

  /** Whether a post is visible to a viewer, mirroring backend can_view_post:
   * the author always sees their own posts; everyone else only sees live ones.
   * Final-rejection tombstones are visible to nobody (#282). */
  private canViewPost(post: PostMock, viewer: UserMock): boolean {
    if (post.hiddenReason === 'classifier_final') return false
    if (post.authorId === viewer.id) return true
    if (post.hidden) return false
    if (!this.privacyAdmits(post.authorId, viewer)) return false
    return !viewer.blocked.has(post.authorId) && !viewer.blockedBy.has(post.authorId)
  }

  /** Mirrors backend privacy_admits (issue #96): a private account's posts reach
   * only the account itself and the people who follow it. A null viewer is a
   * signed-out visitor, who follows nobody. */
  private privacyAdmits(authorId: string, viewer: UserMock | null): boolean {
    const author = this.users.find((u) => u.id === authorId)
    if (!author?.isPrivate || viewer?.id === authorId) return true
    return viewer !== null && viewer.following.has(authorId)
  }

  async getFeed(batch: number): Promise<FeedPost[]> {
    const user = this.requireUser()
    const visible = this.posts
      .filter(
        (p) =>
          !p.hidden &&
          !user.blocked.has(p.authorId) &&
          !user.blockedBy.has(p.authorId) &&
          this.privacyAdmits(p.authorId, user) &&
          this.audienceAdmits(p, user.id),
      )
      .sort((a, b) => b.creationTime - a.creationTime)
    return this.batch(visible, batch, POST_BATCH_SIZE).map((p) => this.toFeedPost(p, user))
  }

  async getFollowedFeed(batch: number, category?: FollowCategory): Promise<FeedPost[]> {
    const user = this.requireUser()
    const visible = this.posts
      .filter(
        (p) =>
          !p.hidden &&
          user.following.has(p.authorId) &&
          !user.blocked.has(p.authorId) &&
          !user.blockedBy.has(p.authorId) &&
          this.audienceAdmits(p, user.id) &&
          // Exact-category feed filter (issue #392): no argument returns the
          // whole following feed, as before.
          (!category || (user.followCategories.get(p.authorId) ?? 'following') === category),
      )
      .sort((a, b) => b.creationTime - a.creationTime)
    return this.batch(visible, batch, POST_BATCH_SIZE).map((p) => this.toFeedPost(p, user))
  }

  /** Mirrors get_top_posts (issue #558): public, live, same-age-band posts by
   * public accounts, created within the period, most likes first, then newest, then post id,
   * capped at TOP_POSTS_LIMIT. */
  async getTopPosts(batch: number, period: TopPostPeriod): Promise<FeedPost[]> {
    const user = this.requireUser()
    const since = Date.now() - TOP_POST_PERIOD_DAYS[period] * 24 * 60 * 60 * 1000
    const ranked = this.posts
      .filter(
        (p) =>
          // As get_top_posts: posts the classifier hasn't approved never rank,
          // and other hidden (report-hidden) posts only for their own author,
          // the visible_posts rule.
          !TOP_POST_UNAPPROVED_REASONS.includes(p.hiddenReason) &&
          (p.authorId === user.id || !p.hidden) &&
          p.audience === 'public' &&
          !this.users.find((u) => u.id === p.authorId)?.isPrivate &&
          p.creationTime >= since &&
          !user.blocked.has(p.authorId) &&
          !user.blockedBy.has(p.authorId) &&
          // Same age band only (issue #329), as visible_posts enforces.
          this.isVerifiedMinor(p.authorId) === (user.isVerified && !user.isAdult),
      )
      .sort(
        (a, b) =>
          b.likes.size - a.likes.size ||
          b.creationTime - a.creationTime ||
          (a.postIdentifier < b.postIdentifier ? -1 : a.postIdentifier > b.postIdentifier ? 1 : 0),
      )
      .slice(0, TOP_POSTS_LIMIT)
    return this.batch(ranked, batch, POST_BATCH_SIZE).map((p) => this.toFeedPost(p, user))
  }

  /** Mirrors get_top_profiles (issue #588): public, same-age-band accounts not
   * blocked either way, ranked by followers in the viewer's age band, then
   * username, leaving out accounts with none, capped at TOP_PROFILES_LIMIT.
   * The stub has no ban model, so the backend's shadow-ban exclusion has no
   * counterpart here. */
  async getTopProfiles(batch: number): Promise<TopProfile[]> {
    const user = this.requireUser()
    const viewerIsMinor = user.isVerified && !user.isAdult
    const ranked = this.users
      .filter(
        (u) =>
          !u.isPrivate &&
          !user.blocked.has(u.id) &&
          !user.blockedBy.has(u.id) &&
          this.isVerifiedMinor(u.id) === viewerIsMinor,
      )
      .map((u) => ({
        user: u,
        // A deleted account leaves its id behind in `followers`; only live
        // accounts count, as the backend's join to the user table enforces.
        followerCount: [...u.followers].filter(
          (id) => this.users.some((f) => f.id === id) && this.isVerifiedMinor(id) === viewerIsMinor,
        ).length,
      }))
      .filter(({ followerCount }) => followerCount > 0)
      .sort((a, b) => b.followerCount - a.followerCount || a.user.username.localeCompare(b.user.username))
      .slice(0, TOP_PROFILES_LIMIT)
    return this.batch(ranked, batch, TOP_PROFILES_BATCH_SIZE).map(({ user: u, followerCount }) => ({
      username: u.username,
      identity_is_verified: u.isVerified,
      ...this.authorAvatarFields(u.id),
      follower_count: followerCount,
    }))
  }

  async getPostsForUser(username: string, batch: number): Promise<FeedPost[]> {
    const user = this.requireUser()
    const target = this.findUserByName(username)
    if (!target) {
      throw new ApiError(400, 'User not found')
    }
    if (user.blocked.has(target.id) || target.blocked.has(user.id)) {
      return []
    }
    // Mirrors visible_posts: authors see their own hidden posts (pending,
    // appealable, report-hidden) in their grid; everyone else only sees live
    // ones. Final-rejection tombstones are visible to nobody (#282).
    const visible = this.posts
      .filter((p) => p.authorId === target.id)
      .filter((p) => p.hiddenReason !== 'classifier_final')
      .filter((p) => (user.id === target.id ? true : !p.hidden))
      .filter((p) => this.privacyAdmits(p.authorId, user))
      .filter((p) => this.audienceAdmits(p, user.id))
      .sort((a, b) => b.creationTime - a.creationTime)
    return this.batch(visible, batch, POST_BATCH_SIZE).map((p) => this.toFeedPost(p, user))
  }

  async getSavedPosts(batch: number): Promise<FeedPost[]> {
    const user = this.requireUser()
    // Newest save first (savedPostIds is oldest-first), and only posts that are
    // still visible — a since-hidden post silently drops off (issue #193).
    const saved = [...user.savedPostIds]
      .reverse()
      .map((id) => this.posts.find((p) => p.postIdentifier === id))
      .filter((p): p is PostMock => p !== undefined && this.canViewPost(p, user))
    return this.batch(saved, batch, POST_BATCH_SIZE).map((p) => this.toFeedPost(p, user))
  }

  async getPostsByTag(tag: string, batch: number): Promise<FeedPost[]> {
    const user = this.requireUser()
    const normalized = tag.toLowerCase()
    // Same visibility + block rules as the other feeds: not hidden (unless the
    // viewer is the author), author not blocked either way, carrying the tag.
    const visible = this.posts
      .filter((p) => p.tags.includes(normalized))
      .filter((p) => p.hiddenReason !== 'classifier_final')
      .filter((p) => (p.authorId === user.id ? true : !p.hidden))
      .filter((p) => !user.blocked.has(p.authorId) && !user.blockedBy.has(p.authorId))
      .filter((p) => this.privacyAdmits(p.authorId, user))
      .sort((a, b) => b.creationTime - a.creationTime)
    return this.batch(visible, batch, POST_BATCH_SIZE).map((p) => this.toFeedPost(p, user))
  }

  async getPostDetails(postIdentifier: string): Promise<PostDetails> {
    const user = this.requireUser()
    const post = this.findPost(postIdentifier)
    // Mirror can_view_post: a restricted post the viewer isn't in the audience
    // for (issue #392), or a private account's post for a non-follower (issue
    // #96), reads exactly like a missing one.
    if (
      post.authorId !== user.id &&
      (!this.audienceAdmits(post, user.id) || !this.privacyAdmits(post.authorId, user))
    ) {
      throw new ApiError(400, 'No post with that identifier')
    }
    const author = this.users.find((u) => u.id === post.authorId)
    return {
      post_identifier: post.postIdentifier,
      image_url: post.imageUrl,
      original_image_url: post.imageUrl,
      is_uncompressed: post.isUncompressed,
      ...(post.authorId === user.id && { image_replacement: null }),
      caption: post.caption,
      caption_font: post.captionFont,
      background_color: post.backgroundColor,
      creation_time: new Date(post.creationTime).toISOString(),
      edited_time: post.editedTime ? new Date(post.editedTime).toISOString() : null,
      post_likes: post.likes.size,
      is_liked: post.likes.has(user.id),
      is_saved: user.savedPostIds.includes(post.postIdentifier),
      is_reported: post.reports.has(user.id),
      report_reason: post.reports.get(user.id) ?? null,
      author_username: author ? author.username : '',
      audience: post.audience,
      comments_disabled: post.commentsDisabled,
      tags: post.tags,
      ...this.authorAvatarFields(post.authorId),
      ...this.authorStatusFields(post, user.id),
    }
  }

  // ---------------------------------------------------------------------------
  // Public share endpoints (issue #381)
  // ---------------------------------------------------------------------------

  /** Whether an author is a verified minor, whose content an anonymous visitor
   * never sees: that visitor's age is unknown, so it sits in the adult band and
   * the two bands are mutually invisible (issue #329). Mirrors
   * visibility.is_minor. */
  private isVerifiedMinor(authorId: string): boolean {
    const author = this.users.find((u) => u.id === authorId)
    return !!author?.isVerified && !author.isAdult
  }

  /** Whether a post is visible to a signed-out visitor: live, public-audience,
   * and not by a verified minor.
   *
   * That is the backend's PUBLIC_VIEWER rule *minus the shadow-ban clause* —
   * this stub has no ban model at all (no path here knows about UserBan,
   * including the authenticated `canViewPost`), so a shadow-banned author's
   * post stays visible in the stub where the real backend would hide it. Do
   * not read this as production visibility: `visibility.py` is the authority,
   * and the moderation rules are covered by the backend tests
   * (`test_public_share_views.py`), not from here. */
  private isPubliclyVisible(post: PostMock): boolean {
    if (post.hiddenReason === 'classifier_final') return false
    if (post.hidden) return false
    if (post.audience !== 'public') return false
    if (!this.privacyAdmits(post.authorId, null)) return false
    return !this.isVerifiedMinor(post.authorId)
  }

  /** Comments in a thread a signed-out visitor may see. The same rule as posts,
   * because the backend runs `visible_comments` against the same anonymous
   * viewer: not hidden, public audience, and not by a verified minor — a
   * minor's comment is no more public than a minor's post, even on someone
   * else's public post. There is no viewer, so no author-owns-it or category
   * rule applies, and the same shadow-ban caveat as `isPubliclyVisible` holds:
   * the stub has no ban model, so a shadow-banned author's comment survives
   * here where the backend drops it. */
  private publiclyVisibleComments(thread: CommentThreadMock): CommentMock[] {
    return thread.comments.filter(
      (c) => !c.hidden && c.audience === 'public' && !this.isVerifiedMinor(c.authorId),
    )
  }

  private requirePublicPost(postIdentifier: string): PostMock {
    const post = this.posts.find((p) => p.postIdentifier === postIdentifier)
    // A post that exists but isn't public reads exactly like a missing one, so
    // the endpoint can't be used to probe moderation state.
    if (!post || !this.isPubliclyVisible(post)) {
      throw new ApiError(404, 'No post with that identifier')
    }
    return post
  }

  async getPublicPostDetails(postIdentifier: string): Promise<PostDetails> {
    const post = this.requirePublicPost(postIdentifier)
    const author = this.users.find((u) => u.id === post.authorId)
    // No is_liked/is_saved/is_reported/report_reason and no author-only status:
    // there is no viewer to have them.
    return {
      post_identifier: post.postIdentifier,
      image_url: post.imageUrl,
      original_image_url: post.imageUrl,
      is_uncompressed: post.isUncompressed,
      caption: post.caption,
      caption_font: post.captionFont,
      background_color: post.backgroundColor,
      creation_time: new Date(post.creationTime).toISOString(),
      edited_time: post.editedTime ? new Date(post.editedTime).toISOString() : null,
      post_likes: post.likes.size,
      author_username: author ? author.username : '',
      audience: post.audience,
      comments_disabled: post.commentsDisabled,
      tags: post.tags,
      ...this.authorAvatarFields(post.authorId),
    }
  }

  async getPublicCommentsForPost(
    postIdentifier: string,
    batch: number,
  ): Promise<CommentThreadRef[]> {
    const post = this.requirePublicPost(postIdentifier)
    const threads = this.commentThreads
      .filter((t) => t.postId === post.postIdentifier)
      .filter((t) => this.publiclyVisibleComments(t).length > 0)
    return this.batch(threads, batch, COMMENT_BATCH_SIZE).map((t) => ({
      comment_thread_identifier: t.threadIdentifier,
    }))
  }

  /** The account behind a shared profile link, or a 404 when it is missing or
   * not public (issue #510). Mirrors the backend's `searchable_users` for the
   * anonymous viewer: a verified minor's account is not public. The stub has no
   * ban model, so a shadow-banned account survives here where the backend hides
   * it — the same caveat as `isPubliclyVisible`. */
  private requirePublicUser(username: string): UserMock {
    const target = this.findUserByName(username)
    if (!target || this.isVerifiedMinor(target.id)) {
      throw new ApiError(404, 'User not found')
    }
    return target
  }

  async getPublicProfile(username: string): Promise<PublicProfileDetails> {
    const target = this.requirePublicUser(username)
    // Only the posts a signed-out visitor could open count, so the stat can
    // never disagree with the grid below it.
    const postCount = this.posts.filter(
      (p) => p.authorId === target.id && this.isPubliclyVisible(p),
    ).length
    // No is_following / follow_category / is_blocked (no viewer to have them)
    // and none of the owner-only photo-review fields.
    // A private account shows its header but no counts (issue #96).
    return {
      username: target.username,
      post_count: postCount,
      follower_count: target.isPrivate ? 0 : target.followers.size,
      following_count: target.isPrivate ? 0 : target.following.size,
      is_private: target.isPrivate,
      identity_is_verified: target.isVerified,
      profile_image_url: target.profileImageUrl,
      profile_image_original_url: target.profileImageUrl,
      membership_number: target.membershipNumber,
      bio: target.bio,
      mood: target.mood,
    }
  }

  async getPublicPostsForUser(username: string, batch: number): Promise<FeedPost[]> {
    const target = this.requirePublicUser(username)
    const visible = this.posts
      .filter((p) => p.authorId === target.id && this.isPubliclyVisible(p))
      .sort((a, b) => b.creationTime - a.creationTime)
    // Serialized like getPublicPostDetails: nothing per-viewer and no author-only
    // status, since there is no viewer.
    return this.batch(visible, batch, POST_BATCH_SIZE).map((post) => {
      const author = this.users.find((u) => u.id === post.authorId)
      return {
        post_identifier: post.postIdentifier,
        image_url: post.imageUrl,
        original_image_url: post.imageUrl,
      is_uncompressed: post.isUncompressed,
        author_username: author ? author.username : '',
        caption: post.caption,
        audience: post.audience,
        tags: post.tags,
        caption_font: post.captionFont,
        background_color: post.backgroundColor,
        post_likes: post.likes.size,
        creation_time: new Date(post.creationTime).toISOString(),
        ...this.authorAvatarFields(post.authorId),
      }
    })
  }

  async getPublicCommentsForThread(
    commentThreadIdentifier: string,
    batch: number,
  ): Promise<Comment[]> {
    const thread = this.commentThreads.find(
      (t) => t.threadIdentifier === commentThreadIdentifier,
    )
    // A leaked thread id is not a back door into a non-public post's
    // conversation: the post must be public too.
    if (!thread) {
      throw new ApiError(404, 'No comment thread with that identifier')
    }
    this.requirePublicPost(thread.postId)
    const visible = this.publiclyVisibleComments(thread).sort(
      (a, b) => a.creationTime - b.creationTime,
    )
    return this.batch(visible, batch, COMMENT_BATCH_SIZE).map((c) => {
      const author = this.users.find((u) => u.id === c.authorId)
      const time = new Date(c.creationTime).toISOString()
      return {
        comment_identifier: c.commentIdentifier,
        body: c.body,
        body_formatting: c.bodyFormatting,
        audience: c.audience,
        author_username: author ? author.username : '',
        ...this.authorAvatarFields(c.authorId),
        creation_time: time,
        updated_time: time,
        edited_time: c.editedTime ? new Date(c.editedTime).toISOString() : null,
        comment_likes: c.likes.size,
      }
    })
  }

  async getPostStatus(postIdentifier: string): Promise<PostStatusResponse> {
    const user = this.requireUser()
    const post = this.posts.find(
      (p) => p.postIdentifier === postIdentifier && p.authorId === user.id,
    )
    if (!post) {
      throw new ApiError(400, 'No post with that identifier by that user')
    }
    const status = this.classificationStatus(post)
    const response: PostStatusResponse = {
      post_identifier: post.postIdentifier,
      status,
      reason_code: post.reasonCode,
      appealable: this.isAppealable(post),
      hidden: post.hidden,
      hidden_reason: post.hiddenReason,
    }
    if (status === 'pending') {
      response.message = 'Your post is being reviewed and will be visible to others once it is approved.'
    } else if (status === 'rejected') {
      response.message =
        'Your post did not pass automated review. It is hidden for now but you can appeal the decision.'
    } else if (status === 'rejected_final') {
      response.message =
        'Your post did not pass automated review. This decision is final and cannot be appealed.'
    }
    return response
  }

  // ---------------------------------------------------------------------------
  // Comments
  // ---------------------------------------------------------------------------

  async commentOnPost(
    postIdentifier: string,
    commentText: string,
    formatting?: CommentFormatSpan[],
    audience?: PostAudience,
  ): Promise<CommentOnPostResponse> {
    const user = this.requireUser()
    const post = this.findReachablePost(postIdentifier, user)
    if (post.commentsDisabled) {
      throw new ApiError(403, 'Comments are disabled for this post')
    }
    const thread: CommentThreadMock = {
      threadIdentifier: newId(),
      postId: postIdentifier,
      comments: [],
    }
    this.commentThreads.push(thread)
    const comment: CommentMock = {
      commentIdentifier: newId(),
      authorId: user.id,
      body: commentText,
      bodyFormatting: formatting && formatting.length > 0 ? formatting : null,
      audience: audience ?? 'public',
      creationTime: Date.now(),
      hidden: false,
      hiddenReason: '',
      likes: new Set(),
      reports: new Map(),
    }
    thread.comments.push(comment)
    return {
      comment_thread_identifier: thread.threadIdentifier,
      comment_identifier: comment.commentIdentifier,
    }
  }

  async replyToCommentThread(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentText: string,
    formatting?: CommentFormatSpan[],
    audience?: PostAudience,
  ): Promise<ReplyResponse> {
    const user = this.requireUser()
    const thread = this.commentThreads.find(
      (t) => t.threadIdentifier === commentThreadIdentifier && t.postId === postIdentifier,
    )
    // A thread on a private account's post reads as missing to a non-follower
    // (issue #96).
    if (!thread || !this.threadPostPrivacyAdmits(thread, user)) {
      throw new ApiError(400, 'Comment thread not found for the given post')
    }
    const post = this.findPost(thread.postId)
    if (post.commentsDisabled) {
      throw new ApiError(403, 'Comments are disabled for this post')
    }
    const comment: CommentMock = {
      commentIdentifier: newId(),
      authorId: user.id,
      body: commentText,
      bodyFormatting: formatting && formatting.length > 0 ? formatting : null,
      audience: audience ?? 'public',
      creationTime: Date.now(),
      hidden: false,
      hiddenReason: '',
      likes: new Set(),
      reports: new Map(),
    }
    thread.comments.push(comment)
    return { comment_identifier: comment.commentIdentifier }
  }

  /** Comments in a thread the viewer may see: not hidden (unless their own),
   * audience-admitted, and — when a `category` filter is on — by an author the
   * viewer labeled with exactly that category (issue #445). */
  private visibleComments(
    thread: CommentThreadMock,
    viewer: UserMock,
    category?: FollowCategory,
  ): CommentMock[] {
    return thread.comments.filter((c) => {
      if (c.authorId === viewer.id) {
        // The exact-category toggle drops your own comments, since you do not
        // follow yourself — matching the followed-feed filter.
        return category ? false : true
      }
      if (c.hidden) return false
      if (!this.audienceAdmits(c, viewer.id)) return false
      return !category || this.labeledAs(viewer, c.authorId, category)
    })
  }

  async getCommentsForPost(
    postIdentifier: string,
    batch: number,
    category?: FollowCategory,
  ): Promise<CommentThreadRef[]> {
    const user = this.requireUser()
    // A private account's post reads as missing to a non-follower (issue #96),
    // as the backend's can_view_post check makes it.
    this.findReachablePost(postIdentifier, user)
    const threads = this.commentThreads
      .filter((t) => t.postId === postIdentifier)
      .filter((t) => this.visibleComments(t, user, category).length > 0)
    return this.batch(threads, batch, COMMENT_BATCH_SIZE).map((t) => ({
      comment_thread_identifier: t.threadIdentifier,
    }))
  }

  async getCommentsForThread(
    commentThreadIdentifier: string,
    batch: number,
    category?: FollowCategory,
  ): Promise<Comment[]> {
    const user = this.requireUser()
    const thread = this.commentThreads.find(
      (t) => t.threadIdentifier === commentThreadIdentifier,
    )
    // A thread on a private account's post reads as missing to a non-follower
    // (issue #96).
    if (!thread || !this.threadPostPrivacyAdmits(thread, user)) {
      throw new ApiError(400, 'No comment thread with that identifier')
    }
    const visible = this.visibleComments(thread, user, category).sort(
      (a, b) => a.creationTime - b.creationTime,
    )
    return this.batch(visible, batch, COMMENT_BATCH_SIZE).map((c) => {
      const author = this.users.find((u) => u.id === c.authorId)
      const time = new Date(c.creationTime).toISOString()
      return {
        comment_identifier: c.commentIdentifier,
        body: c.body,
        body_formatting: c.bodyFormatting,
        audience: c.audience,
        author_username: author ? author.username : '',
        ...this.authorAvatarFields(c.authorId),
        creation_time: time,
        updated_time: time,
        edited_time: c.editedTime ? new Date(c.editedTime).toISOString() : null,
        comment_likes: c.likes.size,
        is_liked: c.likes.has(user.id),
        is_reported: c.reports.has(user.id),
        report_reason: c.reports.get(user.id) ?? null,
      }
    })
  }

  async likeComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse> {
    const user = this.requireUser()
    const comment = this.findReachableComment(
      postIdentifier,
      commentThreadIdentifier,
      commentIdentifier,
      user,
    )
    if (comment.authorId === user.id) {
      throw new ApiError(400, 'Cannot like own comment')
    }
    if (comment.likes.has(user.id)) {
      throw new ApiError(400, 'Already liked comment')
    }
    comment.likes.add(user.id)
    return { message: 'Comment liked' }
  }

  async unlikeComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse> {
    const user = this.requireUser()
    const comment = this.findReachableComment(
      postIdentifier,
      commentThreadIdentifier,
      commentIdentifier,
      user,
    )
    if (!comment.likes.has(user.id)) {
      throw new ApiError(400, 'Comment not liked yet')
    }
    comment.likes.delete(user.id)
    return { message: 'Comment unliked' }
  }

  async getCommentLikers(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    batch: number,
  ): Promise<UserSearchResult[]> {
    const user = this.requireUser()
    const thread = this.commentThreads.find(
      (t) => t.threadIdentifier === commentThreadIdentifier && t.postId === postIdentifier,
    )
    const comment = thread?.comments.find((c) => c.commentIdentifier === commentIdentifier)
    // Owner-only in the same way getPostLikers is — owning the post is not
    // owning the comment.
    if (!comment || comment.authorId !== user.id) {
      throw new ApiError(400, 'No comment with that identifier by that user')
    }
    return this.batch(this.likersOf(comment.likes, user), batch, LIKE_BATCH_SIZE)
  }

  async deleteComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse> {
    const user = this.requireUser()
    const thread = this.commentThreads.find(
      (t) => t.threadIdentifier === commentThreadIdentifier && t.postId === postIdentifier,
    )
    const comment = thread?.comments.find((c) => c.commentIdentifier === commentIdentifier)
    if (!thread || !comment) {
      throw new ApiError(400, 'Comment not found')
    }
    // The comment's author may delete it, and so may the post's author (issue
    // #603) — but only a comment they are shown, as the backend's
    // visible_comments check makes it.
    const isPostAuthor = this.posts.find((p) => p.postIdentifier === postIdentifier)?.authorId === user.id
    const ownsComment = comment.authorId === user.id
    if (!ownsComment && !(isPostAuthor && this.visibleComments(thread, user).includes(comment))) {
      throw new ApiError(400, 'Not authorized to delete comment')
    }
    thread.comments = thread.comments.filter((c) => c.commentIdentifier !== commentIdentifier)
    return { message: 'Comment deleted' }
  }

  async setCommentAudience(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    audience: PostAudience,
  ): Promise<SetAudienceResponse> {
    const user = this.requireUser()
    const comment = this.commentThreads
      .find((t) => t.threadIdentifier === commentThreadIdentifier && t.postId === postIdentifier)
      ?.comments.find((c) => c.commentIdentifier === commentIdentifier)
    // Someone else's comment answers like a missing one (issue #650).
    if (!comment || comment.authorId !== user.id) {
      throw new ApiError(400, 'Comment not found')
    }
    comment.audience = audience
    return { audience }
  }

  async editComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    commentText: string,
    formatting?: CommentFormatSpan[],
  ): Promise<EditCommentResponse> {
    const user = this.requireUser()
    const comment = this.findReachableComment(
      postIdentifier,
      commentThreadIdentifier,
      commentIdentifier,
      user,
    )
    // Someone else's comment answers like a missing one (issue #462).
    if (comment.authorId !== user.id) {
      throw new ApiError(400, 'Comment not found')
    }
    const post = this.findPost(postIdentifier)
    if (post.commentsDisabled) {
      throw new ApiError(403, 'Comments are disabled for this post')
    }
    if (comment.hidden) {
      throw new ApiError(409, "This comment can't be edited right now")
    }
    const bodyFormatting = formatting && formatting.length > 0 ? formatting : null
    const changed =
      commentText !== comment.body ||
      JSON.stringify(bodyFormatting) !== JSON.stringify(comment.bodyFormatting)
    if (changed) {
      if (commentText !== comment.body && commentText.includes('negative')) {
        throw new ApiError(400, 'Your edit was not saved because your comment did not meet our positivity guidelines. Your original comment is unchanged.')
      }
      comment.body = commentText
      comment.bodyFormatting = bodyFormatting
      comment.editedTime = Date.now()
    }
    return {
      body: comment.body,
      body_formatting: comment.bodyFormatting,
      edited_time: comment.editedTime ? new Date(comment.editedTime).toISOString() : null,
    }
  }

  async reportComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    reason: string,
  ): Promise<MessageResponse> {
    const user = this.requireUser()
    const comment = this.findReachableComment(
      postIdentifier,
      commentThreadIdentifier,
      commentIdentifier,
      user,
    )
    if (comment.authorId === user.id) {
      throw new ApiError(400, 'Cannot report own comment')
    }
    if (comment.reports.has(user.id)) {
      throw new ApiError(400, 'Cannot report comment twice')
    }
    comment.reports.set(user.id, reason)
    this.reviewReportedContent(comment, comment.body)
    return { message: 'Comment reported' }
  }

  async retractReportComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse> {
    const user = this.requireUser()
    const comment = this.findReachableComment(
      postIdentifier,
      commentThreadIdentifier,
      commentIdentifier,
      user,
    )
    if (!comment.reports.has(user.id)) {
      throw new ApiError(400, 'Comment not reported yet')
    }
    comment.reports.delete(user.id)
    return { message: 'Comment report retracted' }
  }

  // ---------------------------------------------------------------------------
  // Users & profiles
  // ---------------------------------------------------------------------------

  async searchUsers(usernameFragment: string, batch = 0): Promise<UserSearchResult[]> {
    const current = this.requireUser()
    const batchSize = 10
    const startingIndex = batch * batchSize

    return this.users
      .filter(
        (u) =>
          u.username.toLowerCase().startsWith(usernameFragment.toLowerCase()) &&
          u.id !== current.id &&
          !current.blockedBy.has(u.id),
      )
      .sort((a, b) => a.username.localeCompare(b.username))
      .slice(startingIndex, startingIndex + batchSize)
      .map((u) => ({
        username: u.username,
        identity_is_verified: u.isVerified,
        ...this.authorAvatarFields(u.id),
      }))
  }

  async followUser(username: string, category?: FollowCategory): Promise<MessageResponse> {
    const user = this.requireUser()
    const target = this.findUserByName(username)
    if (!target) {
      throw new ApiError(400, 'User does not exist')
    }
    if (user.id === target.id) {
      throw new ApiError(400, 'Cannot follow self')
    }
    if (user.following.has(target.id)) {
      throw new ApiError(400, 'Already following user')
    }
    const followCategory = category ?? 'following'
    // A private account (issue #96) gets a request, not a follow.
    if (target.isPrivate) {
      // A block in either direction refuses the request, like the backend.
      // ...or the two accounts being in different age bands, like the backend.
      if (
        target.blocked.has(user.id) ||
        user.blocked.has(target.id) ||
        !this.inSameAgeBand(user, target)
      ) {
        throw new ApiError(400, 'User does not exist')
      }
      if (target.followRequests.has(user.id)) {
        throw new ApiError(400, 'Follow already requested')
      }
      target.followRequests.set(user.id, followCategory)
      this.followRequestIds.set(`${target.id}|${user.id}`, this.nextFollowRequestId++)
      return { message: 'Follow requested', follow_category: null, follow_request_pending: true }
    }
    user.following.add(target.id)
    user.followCategories.set(target.id, followCategory)
    target.followers.add(user.id)
    return { message: 'User followed', follow_category: followCategory, follow_request_pending: false }
  }

  /** Approve one pending request: the requester becomes a follower with the
   * category they asked for. */
  /** Whether two accounts share an age band (issue #329), mirroring
   * visibility.in_same_age_band: verified minors on one side, everyone else on
   * the other. */
  private inSameAgeBand(a: UserMock, b: UserMock): boolean {
    return this.isVerifiedMinor(a.id) === this.isVerifiedMinor(b.id)
  }

  private approveRequest(owner: UserMock, requester: UserMock): void {
    const category = owner.followRequests.get(requester.id) ?? 'following'
    owner.followRequests.delete(requester.id)
    requester.following.add(owner.id)
    requester.followCategories.set(owner.id, category)
    owner.followers.add(requester.id)
  }

  /** The requester behind an incoming request, or the backend's 400s. */
  private requireIncomingRequest(owner: UserMock, username: string): UserMock {
    const requester = this.findUserByName(username)
    // A requester who has since moved into the other age band reads as missing,
    // like the backend, so their request can't become a cross-band follow.
    if (!requester || !this.inSameAgeBand(owner, requester)) {
      throw new ApiError(400, 'User does not exist')
    }
    if (!owner.followRequests.has(requester.id)) {
      throw new ApiError(400, 'No follow request from user')
    }
    return requester
  }

  async getFollowRequests(after?: number): Promise<FollowRequestRow[]> {
    const user = this.requireUser()
    // Newest first and keyset-paginated by request id, like the backend;
    // cross-band requesters are hidden there too.
    return [...user.followRequests.keys()]
      .map((id) => ({
        requester: this.users.find((u) => u.id === id),
        requestId: this.followRequestIds.get(`${user.id}|${id}`) ?? 0,
      }))
      .filter(
        (row): row is { requester: UserMock; requestId: number } =>
          row.requester !== undefined && this.inSameAgeBand(user, row.requester),
      )
      .filter((row) => after === undefined || row.requestId < after)
      .sort((a, b) => b.requestId - a.requestId)
      .slice(0, FOLLOW_REQUEST_BATCH_SIZE)
      .map(({ requester, requestId }) => ({
        username: requester.username,
        identity_is_verified: requester.isVerified,
        request_id: requestId,
        ...this.authorAvatarFields(requester.id),
      }))
  }

  async approveFollowRequest(username: string): Promise<MessageResponse> {
    const user = this.requireUser()
    this.approveRequest(user, this.requireIncomingRequest(user, username))
    return { message: 'Follow request approved' }
  }

  async denyFollowRequest(username: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const requester = this.requireIncomingRequest(user, username)
    user.followRequests.delete(requester.id)
    return { message: 'Follow request denied' }
  }

  async cancelFollowRequest(username: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const target = this.findUserByName(username)
    if (!target) {
      throw new ApiError(400, 'User does not exist')
    }
    if (!target.followRequests.delete(user.id)) {
      throw new ApiError(400, 'No follow request to cancel')
    }
    return { message: 'Follow request cancelled' }
  }

  async setAccountPrivacy(isPrivate: boolean): Promise<{ is_private: boolean }> {
    const user = this.requireUser()
    user.isPrivate = isPrivate
    // Going public approves everyone still waiting, like the backend.
    if (!isPrivate) {
      for (const requesterId of [...user.followRequests.keys()]) {
        const requester = this.users.find((u) => u.id === requesterId)
        // A requester now in the other age band is dropped, not approved.
        if (requester && this.inSameAgeBand(user, requester)) this.approveRequest(user, requester)
        else user.followRequests.delete(requesterId)
      }
    }
    return { is_private: isPrivate }
  }

  async unfollowUser(username: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const target = this.findUserByName(username)
    if (!target) {
      throw new ApiError(400, 'User does not exist')
    }
    if (!user.following.has(target.id)) {
      throw new ApiError(400, 'Not following user')
    }
    user.following.delete(target.id)
    user.followCategories.delete(target.id)
    target.followers.delete(user.id)
    return { message: 'User unfollowed' }
  }

  async setFollowCategory(username: string, category: FollowCategory): Promise<MessageResponse> {
    const user = this.requireUser()
    const target = this.findUserByName(username)
    if (!target) {
      throw new ApiError(400, 'User does not exist')
    }
    if (user.id === target.id) {
      throw new ApiError(400, 'Cannot categorize self')
    }
    if (!user.following.has(target.id)) {
      throw new ApiError(400, 'Not following user')
    }
    user.followCategories.set(target.id, category)
    return { message: 'Category updated', follow_category: category }
  }

  async toggleBlock(username: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const target = this.findUserByName(username)
    if (!target) {
      throw new ApiError(400, 'User does not exist')
    }
    if (user.id === target.id) {
      throw new ApiError(400, 'Cannot block self')
    }
    if (user.blocked.has(target.id)) {
      user.blocked.delete(target.id)
      target.blockedBy.delete(user.id)
      return { message: 'User unblocked' }
    }
    user.blocked.add(target.id)
    target.blockedBy.add(user.id)
    // Blocking severs follow relationships in both directions.
    user.following.delete(target.id)
    user.followCategories.delete(target.id)
    target.followers.delete(user.id)
    target.following.delete(user.id)
    target.followCategories.delete(user.id)
    user.followers.delete(target.id)
    // ...and drops pending follow requests both ways (issue #96).
    user.followRequests.delete(target.id)
    target.followRequests.delete(user.id)
    return { message: 'User blocked' }
  }

  async reportAccount(username: string, reason: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const target = this.findUserByName(username)
    if (!target || !this.inSameAgeBand(user, target)) {
      throw new ApiError(400, 'User does not exist')
    }
    if (user.id === target.id) {
      throw new ApiError(400, 'Cannot report own account')
    }
    if (target.accountReports.has(user.id)) {
      throw new ApiError(400, 'Cannot report account twice')
    }
    // Like a post report, this hides nothing (issue #467); the stub has no
    // classifier to re-review the profile with.
    target.accountReports.set(user.id, reason)
    return { message: 'Account reported' }
  }

  async retractReportAccount(username: string): Promise<MessageResponse> {
    const user = this.requireUser()
    const target = this.findUserByName(username)
    if (!target || !this.inSameAgeBand(user, target)) {
      throw new ApiError(400, 'User does not exist')
    }
    if (!target.accountReports.has(user.id)) {
      throw new ApiError(400, 'Account not reported yet')
    }
    target.accountReports.delete(user.id)
    return { message: 'Account report retracted' }
  }

  async getBlockedUsers(): Promise<UserSearchResult[]> {
    const user = this.requireUser()
    return this.users
      .filter((u) => user.blocked.has(u.id))
      .sort((a, b) => a.username.localeCompare(b.username))
      .map((u) => ({
        username: u.username,
        identity_is_verified: u.isVerified,
        ...this.authorAvatarFields(u.id),
        // An account that blocked the viewer back stays listed (to unblock)
        // but its mood is hidden, as getProfile hides it (issue #628).
        ...(user.blockedBy.has(u.id) ? { author_mood: '' } : {}),
      }))
  }

  async getFollowers(): Promise<UserSearchResult[]> {
    const user = this.requireUser()
    return this.users
      .filter((u) => user.followers.has(u.id))
      .sort((a, b) => a.username.localeCompare(b.username))
      .map((u) => ({
        username: u.username,
        identity_is_verified: u.isVerified,
        ...this.authorAvatarFields(u.id),
      }))
  }

  async getFollowing(): Promise<UserSearchResult[]> {
    const user = this.requireUser()
    return this.users
      .filter((u) => user.following.has(u.id))
      .sort((a, b) => a.username.localeCompare(b.username))
      .map((u) => ({
        username: u.username,
        identity_is_verified: u.isVerified,
        ...this.authorAvatarFields(u.id),
      }))
  }

  async getProfile(username: string): Promise<ProfileDetails> {
    const user = this.requireUser()
    const target = this.findUserByName(username)
    if (!target) {
      throw new ApiError(400, 'User not found')
    }
    const isBlockedBy = user.blockedBy.has(target.id)
    // A private account shows a non-follower no counts (issue #96); zeroed
    // exactly like a blocker's.
    const hideCounts = isBlockedBy || !this.privacyAdmits(target.id, user)
    const postCount = hideCounts ? 0 : this.posts.filter((p) => p.authorId === target.id).length
    const isFollowing = isBlockedBy ? false : user.following.has(target.id)
    const liveAvatar = isBlockedBy ? null : target.profileImageUrl
    const details: ProfileDetails = {
      username: target.username,
      post_count: postCount,
      follower_count: hideCounts ? 0 : target.followers.size,
      following_count: hideCounts ? 0 : target.following.size,
      is_following: isFollowing,
      follow_category: isFollowing ? (user.followCategories.get(target.id) ?? 'following') : null,
      is_private: target.isPrivate,
      follow_request_pending: !isBlockedBy && target.followRequests.has(user.id),
      is_blocked: user.blocked.has(target.id),
      identity_is_verified: target.isVerified,
      is_adult: target.isAdult,
      profile_image_url: liveAvatar,
      profile_image_original_url: liveAvatar,
      membership_number: target.membershipNumber,
      // Redacted for a blocked requester, like the stats/avatar above.
      bio: isBlockedBy ? '' : target.bio,
      mood: isBlockedBy ? '' : target.mood,
    }
    // Owner-only moderation state, mirroring the backend.
    if (target.id === user.id) {
      details.profile_image_status = target.profileImageStatus
      details.profile_image_reason_code = target.profileImageReasonCode
      details.pending_profile_image_url = target.pendingProfileImageUrl
      // Counted like the list: cross-band requesters are hidden from both.
      details.follow_request_count = [...target.followRequests.keys()].filter((id) => {
        const requester = this.users.find((u) => u.id === id)
        return requester !== undefined && this.inSameAgeBand(target, requester)
      }).length
    } else {
      // The viewer's own report only (issue #602), never anyone else's.
      details.is_reported = target.accountReports.has(user.id)
      details.report_reason = target.accountReports.get(user.id) ?? null
    }
    return details
  }

  async setProfilePhoto(body: SetProfilePhotoRequest): Promise<SetProfilePhotoResponse> {
    const user = this.requireUser()
    // The real backend stores the photo pending and classifies it off the
    // request path; the stub has no classifier, so — like the backend's eager
    // (no-Redis) mode — it approves immediately, while the response still
    // reports the initial 'pending' state.
    user.profileImageUrl = body.image_url
    user.pendingProfileImageUrl = null
    user.profileImageStatus = 'approved'
    user.profileImageReasonCode = null
    return {
      profile_image_status: 'pending',
      message: 'Your photo is being reviewed and will be shown once it is approved.',
    }
  }

  async removeProfilePhoto(): Promise<RemoveProfilePhotoResponse> {
    const user = this.requireUser()
    user.profileImageUrl = null
    user.pendingProfileImageUrl = null
    user.profileImageStatus = 'none'
    user.profileImageReasonCode = null
    return { profile_image_status: 'none', message: 'Your profile photo has been removed.' }
  }

  async setBio(body: SetBioRequest): Promise<SetBioResponse> {
    const user = this.requireUser()
    // A blank bio just clears it — nothing to moderate.
    if (!body.bio.trim()) {
      user.bio = ''
      return { bio: '', message: 'Your bio has been cleared.' }
    }
    if (characterCount(body.bio) > MAX_BIO_LENGTH) {
      throw new ApiError(400, `Bio exceeds maximum length of ${MAX_BIO_LENGTH} characters`)
    }
    // The backend disallows the semicolon in user text; mirror that here.
    if (body.bio.includes(';')) {
      throw new ApiError(400, 'Your bio cannot contain a semicolon (;).')
    }
    // The stub has no classifier; like the backend's TESTING text classifier it
    // rejects anything containing "negative" and accepts the rest, so tests can
    // drive the reject path. A rejected bio is never stored.
    if (body.bio.toLowerCase().includes('negative')) {
      throw new ApiError(400, 'Text is not positive because your bio did not meet our positivity guidelines.')
    }
    user.bio = body.bio
    return { bio: user.bio, message: 'Your bio has been updated.' }
  }

  async setMood(body: SetMoodRequest): Promise<SetMoodResponse> {
    const user = this.requireUser()
    const mood = body.mood.trim()
    // Mirrors the backend: blank clears, a preset is stored as is, and free
    // text gets the length / single-line / semicolon / "negative" checks.
    if (mood && !MOOD_PRESETS.includes(mood)) {
      if (characterCount(mood) > MAX_MOOD_LENGTH) {
        throw new ApiError(400, `Mood exceeds maximum length of ${MAX_MOOD_LENGTH} characters`)
      }
      // Line breaks, as the backend refuses them: control characters (Python's
      // category Cc: C0, DEL and C1) and the Unicode line and paragraph
      // separators U+2028/U+2029 (Zl/Zp). A zero-width joiner stays allowed.
      const isControl = (ch: string) => {
        const code = ch.codePointAt(0) ?? 0
        return code < 0x20 || (code >= 0x7f && code <= 0x9f) || code === 0x2028 || code === 0x2029
      }
      if ([...mood].some(isControl)) {
        throw new ApiError(400, 'Your mood must be a single line of text.')
      }
      if (mood.includes(';')) {
        throw new ApiError(400, 'Your mood cannot contain a semicolon (;).')
      }
      if (mood.toLowerCase().includes('negative')) {
        throw new ApiError(400, 'Text is not positive because your mood did not meet our positivity guidelines.')
      }
    }
    user.mood = mood
    return {
      mood,
      message: mood ? 'Your mood has been updated.' : 'Your mood has been cleared.',
    }
  }

  // ===========================================================================
  // POSITIVE INTEREST TAGS (issues #446/#35)
  // ===========================================================================

  /** Mirrors the backend apply_user_interests: full-replace of a user's
   * interest state. Preset slugs are kept if known; each freeform term is
   * positivity-checked (reject anything containing "negative", like the backend
   * TESTING classifier) and mapped to buckets; the weighting set is the union
   * of picks and mapped buckets. */
  private applyInterests(
    user: UserMock,
    categories: string[],
    freeform: string[],
  ): SetInterestsResponse {
    // Normalize before matching, mirroring the backend's strip().lower() — a
    // slug arriving as " Nature" must resolve the same way here as in production.
    const picked = Array.isArray(categories)
      ? [
          ...new Set(
            categories
              .filter((s) => typeof s === 'string')
              .map((s) => s.trim().toLowerCase())
              .filter((s) => INTEREST_SLUGS.has(s)),
          ),
        ]
      : []

    const accepted: string[] = []
    const rejected: SetInterestsResponse['freeform']['rejected'] = []
    const union = new Set<string>(picked)
    const seen = new Set<string>()

    if (Array.isArray(freeform)) {
      for (const raw of freeform) {
        if (typeof raw !== 'string') continue
        const term = raw.trim()
        if (!term) continue
        // Dedupe before deciding the term's fate and bound the rejected list,
        // mirroring the backend's _normalize_freeform_terms: deduping only the
        // accepted terms let a repeated bad term be reported once per
        // occurrence, and an unbounded list diverges from what the real API
        // returns (duplicate React keys, inflated responses).
        const key = term.toLowerCase()
        if (seen.has(key)) continue
        seen.add(key)
        if (characterCount(term) > MAX_FREEFORM_INTEREST_LENGTH) {
          if (rejected.length < MAX_FREEFORM_INTERESTS) {
            // Echo bounded the same way the backend bounds it, so a huge term
            // doesn't produce a huge response. Still well over the limit, so an
            // elided term reads as too long.
            const echo =
              characterCount(term) > REJECTED_TEXT_ECHO_LIMIT
                ? [...term].slice(0, REJECTED_TEXT_ECHO_LIMIT).join('') + '…'
                : term
            rejected.push({
              text: echo,
              reason_code: 'too_long',
              reason: `is longer than ${MAX_FREEFORM_INTEREST_LENGTH} characters`,
            })
          }
          continue
        }
        if (key.includes('negative')) {
          if (rejected.length < MAX_FREEFORM_INTERESTS) {
            rejected.push({
              text: key,
              reason_code: 'guidelines',
              reason: 'did not meet our positivity guidelines',
            })
          }
          continue
        }
        accepted.push(key)
        for (const slug of matchInterestSlugs(key)) union.add(slug)
        if (accepted.length >= MAX_FREEFORM_INTERESTS) break
      }
    }

    user.freeformInterests = accepted
    user.interestCategories = union
    return {
      categories: [...union].sort(),
      freeform: { accepted, rejected },
    }
  }

  async getInterestOptions(): Promise<InterestOptionsResponse> {
    return { options: INTEREST_OPTIONS.map((o) => ({ ...o })) }
  }

  async getInterests(): Promise<InterestsResponse> {
    const user = this.requireUser()
    return {
      categories: [...user.interestCategories].sort(),
      freeform: [...user.freeformInterests],
    }
  }

  async setInterests(body: SetInterestsRequest): Promise<SetInterestsResponse> {
    const user = this.requireUser()
    const result = this.applyInterests(user, body.categories ?? [], body.freeform ?? [])
    return { ...result, message: 'Your interests have been updated.' }
  }

  // ---------------------------------------------------------------------------
  // Push notifications (issues #342/#343)
  // ---------------------------------------------------------------------------

  async registerDevice(_body: RegisterDeviceRequest): Promise<MessageResponse> {
    // The stub keeps no device table; registration always "succeeds" so the
    // push bootstrap flow can be exercised in UI mode without a real backend.
    this.requireUser()
    return { message: 'Device registered.' }
  }

  // The push types the stub knows about, mirroring the backend's
  // PUSH_TYPE_TREE (issue #444). Preferences default to enabled; toggling
  // stores an override in this map.
  private notificationOverrides: Record<string, boolean> = {}

  async getNotificationPreferences(): Promise<NotificationPreference[]> {
    this.requireUser()
    const sources = (kind: string, withOther: boolean) => [
      { type: `${kind}_following`, label: 'From people I follow', parent: kind },
      { type: `${kind}_friend`, label: 'From friends', parent: kind },
      { type: `${kind}_family`, label: 'From family', parent: kind },
      ...(withOther ? [{ type: `${kind}_other`, label: 'From everyone else', parent: kind }] : []),
    ]
    const tree = [
      { type: 'all', label: 'Push notifications', parent: null },
      { type: 'post_rejected', label: 'Post moderation', parent: 'all' },
      { type: 'new_post', label: 'New posts', parent: 'all' },
      ...sources('new_post', false),
      { type: 'new_comment', label: 'Comments and replies', parent: 'all' },
      ...sources('new_comment', true),
      { type: 'new_mention', label: 'Mentions', parent: 'all' },
      ...sources('new_mention', true),
      { type: 'new_like', label: 'Likes', parent: 'all' },
      ...sources('new_like', true),
      { type: 'new_follower', label: 'New followers', parent: 'all' },
      ...sources('new_follower', true),
      { type: 'follow_request', label: 'Follow requests', parent: 'all' },
      ...sources('follow_request', true),
      { type: 'follow_accepted', label: 'Accepted follow requests', parent: 'all' },
      ...sources('follow_accepted', false),
    ]
    return tree.map(p => ({ ...p, enabled: this.notificationOverrides[p.type] ?? true }))
  }

  async setNotificationPreference(
    type: string,
    enabled: boolean,
  ): Promise<SetNotificationPreferenceResponse> {
    this.requireUser()
    this.notificationOverrides[type] = enabled
    return { type, enabled }
  }

  // ---------------------------------------------------------------------------
  // Appeals
  // ---------------------------------------------------------------------------

  private hasAppeal(targetId: string): boolean {
    return this.appeals.some((a) => a.targetId === targetId)
  }

  async getHiddenPosts(batch: number): Promise<HiddenPost[]> {
    const user = this.requireUser()
    // Pending posts have nothing to appeal yet and final rejections are
    // terminal, so neither belongs on the appeals screen (#282).
    const hidden = this.posts
      .filter((p) => p.authorId === user.id && p.hidden && this.isAppealable(p))
      .sort((a, b) => b.creationTime - a.creationTime)
    return this.batch(hidden, batch, POST_BATCH_SIZE).map((p) => ({
      post_identifier: p.postIdentifier,
      image_url: p.imageUrl,
      caption: p.caption,
      caption_font: p.captionFont,
      background_color: p.backgroundColor,
      hidden_reason: p.hiddenReason,
      creation_time: new Date(p.creationTime).toISOString(),
      has_appeal: this.hasAppeal(p.postIdentifier),
    }))
  }

  async getHiddenComments(batch: number): Promise<HiddenComment[]> {
    const user = this.requireUser()
    const hidden = this.commentThreads
      .flatMap((t) => t.comments)
      .filter((c) => c.authorId === user.id && c.hidden)
      .sort((a, b) => b.creationTime - a.creationTime)
    return this.batch(hidden, batch, COMMENT_BATCH_SIZE).map((c) => ({
      comment_identifier: c.commentIdentifier,
      body: c.body,
      body_formatting: c.bodyFormatting,
      hidden_reason: c.hiddenReason,
      creation_time: new Date(c.creationTime).toISOString(),
      has_appeal: this.hasAppeal(c.commentIdentifier),
    }))
  }

  async getMyAppeals(batch: number): Promise<MyAppeal[]> {
    const user = this.requireUser()
    const mine = this.appeals
      .filter((a) => a.appellantId === user.id)
      .sort((a, b) => b.creationTime - a.creationTime)
    return this.batch(mine, batch, POST_BATCH_SIZE).map((a) => ({
      appeal_identifier: a.appealIdentifier,
      target_type: a.targetType,
      target_identifier: a.targetId,
      status: a.status,
      reason: a.reason,
      content_snapshot: a.contentSnapshot,
      resolution_note: null,
      creation_time: new Date(a.creationTime).toISOString(),
      resolved_time: null,
    }))
  }

  async submitAppeal(body: SubmitAppealRequest): Promise<SubmitAppealResponse> {
    const user = this.requireUser()
    let snapshot: string
    if (body.target_type === 'post') {
      const post = this.posts.find(
        (p) =>
          p.postIdentifier === body.target_identifier &&
          p.authorId === user.id &&
          p.hidden &&
          this.isAppealable(p),
      )
      if (!post) {
        throw new ApiError(400, 'No appealable item with that identifier')
      }
      snapshot = post.caption
    } else if (body.target_type === 'comment') {
      const comment = this.commentThreads
        .flatMap((t) => t.comments)
        .find((c) => c.commentIdentifier === body.target_identifier && c.authorId === user.id && c.hidden)
      if (!comment) {
        throw new ApiError(400, 'No appealable item with that identifier')
      }
      snapshot = comment.body
    } else {
      // Match the backend, which rejects any target_type other than
      // post/comment rather than treating it as a comment.
      throw new ApiError(400, 'Invalid target_type')
    }
    if (this.hasAppeal(body.target_identifier)) {
      throw new ApiError(400, 'This item has already been appealed')
    }
    const appeal: AppealMock = {
      appealIdentifier: newId(),
      appellantId: user.id,
      targetType: body.target_type,
      targetId: body.target_identifier,
      reason: body.reason,
      contentSnapshot: snapshot,
      status: 'pending',
      creationTime: Date.now(),
    }
    this.appeals.push(appeal)
    return { appeal_identifier: appeal.appealIdentifier }
  }
}
