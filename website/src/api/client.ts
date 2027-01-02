// Real HTTP client for the Positive Only Social backend.
//
// Endpoints and request/response shapes mirror backend/user_system/urls.py and
// the corresponding views. Authenticated endpoints send
// `Authorization: Bearer <session_management_token>`, matching the
// `api_login_required` decorator in backend/user_system/views.py.
//
// The default base URL matches the native clients: iOS RealAPI.swift and
// Android Constants.kt both target https://api.smiling.social/user_index/.

import { dropWaitingSaves } from '../utils/audienceSaves'
import { withRememberMeCookieLock } from './rememberMeCookieLock'
import type { PositiveOnlySocialAPI } from './PositiveOnlySocialAPI'
import type {
  AuthResponse,
  Comment,
  CommentFormatSpan,
  CommentOnPostResponse,
  CommentThreadRef,
  ChangePasswordRequest,
  ConfirmTotpRequest,
  ConfirmTotpResponse,
  CreatePostRequest,
  ChangeUsernameRequest,
  ChangeUsernameResponse,
  CurrentUser,
  AcceptPoliciesRequest,
  AcceptPoliciesResponse,
  CreatePostResponse,
  CreateUploadUrlResponse,
  UncompressedQuota,
  DisableTotpRequest,
  DisableTotpResponse,
  EditCommentResponse,
  EditPostResponse,
  FeedPost,
  FollowCategory,
  FollowRequestRow,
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
  FinishAddingPasskeyRequest,
  Passkey,
  PasskeyList,
  PasskeyLoginRequest,
  StartAddingPasskeyRequest,
  NotificationPreferencesResponse,
  PostAudience,
  PostDetails,
  PostStatusResponse,
  ProfileDetails,
  PublicProfileDetails,
  RegisterDeviceRequest,
  SignedInDevicesResponse,
  RegisterRequest,
  RemoveProfilePhotoResponse,
  SetNotificationPreferenceResponse,
  ReplyResponse,
  RequestResetRequest,
  ResendVerificationEmailRequest,
  RequestEmailChangeRequest,
  RequestEmailChangeResponse,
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
import { isTwoFactorRequired } from './types'

const DEFAULT_BASE_URL = 'https://api.smiling.social/user_index'

/** Only send `body_formatting` when there are spans, so unformatted comments
 * keep sending exactly the old payload (issue #318). */
function formattingBody(formatting?: CommentFormatSpan[]): { body_formatting?: CommentFormatSpan[] } {
  return formatting && formatting.length > 0 ? { body_formatting: formatting } : {}
}

/** Only send `audience` when it is a non-default (non-public) tier, so a plain
 * comment keeps sending exactly the old payload (issue #445). */
function audienceBody(audience?: PostAudience): { audience?: PostAudience } {
  return audience && audience !== 'public' ? { audience } : {}
}

/** Build a `?category=` query string for the comment toggle, empty when the
 * filter is off (issue #445). */
function categoryQuery(category?: FollowCategory): string {
  return category ? `?category=${encodeURIComponent(category)}` : ''
}

/** Error code the backend returns when the account has an active outright ban. */
export const ACCOUNT_BANNED = 'account_banned'

/** User-facing message shown wherever the account_banned error surfaces. */
export const ACCOUNT_SUSPENDED_MESSAGE =
  'Your account has been suspended for violating our community guidelines.'

/** Error code the backend returns when the account's email address is unverified. */
export const EMAIL_NOT_VERIFIED = 'email_not_verified'

/** The 401 error for a session that has ended: signed out from another device
 * (issue #699), or evicted by a password change. */
export const INVALID_SESSION_TOKEN = 'Invalid session token'

/** Shown on the login page after that happens. */
export const SIGNED_OUT_MESSAGE = 'You were signed out of this device. Please log in again.'

/** Error code from login/2fa/ when the challenge is expired, used, or invalid.
 * A stable code rather than prose, so the client can branch on it safely. */
export const INVALID_TWO_FACTOR_CHALLENGE = 'invalid_two_factor_challenge'

/** User-facing message shown wherever the email_not_verified error surfaces. */
export const EMAIL_NOT_VERIFIED_MESSAGE =
  'Please verify your email address first — check your inbox for the verification link.'

/** Error codes login/google/ answers with (issue #10), and the copy each maps
 * to. The backend returns stable codes rather than prose (see constants.py), so
 * the user-facing wording lives here. */
export const GOOGLE_EMAIL_UNVERIFIED = 'google_email_unverified'
export const GOOGLE_EMAIL_UNVERIFIED_MESSAGE =
  "Google hasn't verified the email address on that account, so we can't use it to sign you in."
export const GOOGLE_EMAIL_AMBIGUOUS = 'google_email_ambiguous'
export const GOOGLE_EMAIL_AMBIGUOUS_MESSAGE =
  'More than one account already uses that email address. Please sign in with your password.'
export const INVALID_GOOGLE_TOKEN = 'invalid_google_token'
export const GOOGLE_SIGN_IN_UNAVAILABLE = 'google_sign_in_unavailable'
export const GOOGLE_SIGN_IN_UNAVAILABLE_MESSAGE =
  "Google sign-in isn't available right now. Please sign in with your password."
export const GOOGLE_SIGN_IN_FAILED_MESSAGE = 'Google sign-in failed. Please try again.'
/** login/google/ answers with this when the token belongs to nobody yet, so the
 * sign-in would create an account, and the request did not say the user agreed
 * to the privacy policy and terms. Not an error to show: the client asks for
 * consent and retries with `accepted_policies: true`. */
export const POLICY_ACCEPTANCE_REQUIRED = 'policy_acceptance_required'

/** Maps a Google sign-in error code to its copy. A code that isn't here (a
 * transport failure, say) already carries readable wording of its own. */
export const GOOGLE_SIGN_IN_MESSAGES: Readonly<Record<string, string>> = {
  [ACCOUNT_BANNED]: ACCOUNT_SUSPENDED_MESSAGE,
  [EMAIL_NOT_VERIFIED]: EMAIL_NOT_VERIFIED_MESSAGE,
  [GOOGLE_EMAIL_UNVERIFIED]: GOOGLE_EMAIL_UNVERIFIED_MESSAGE,
  [GOOGLE_EMAIL_AMBIGUOUS]: GOOGLE_EMAIL_AMBIGUOUS_MESSAGE,
  [INVALID_GOOGLE_TOKEN]: GOOGLE_SIGN_IN_FAILED_MESSAGE,
  [GOOGLE_SIGN_IN_UNAVAILABLE]: GOOGLE_SIGN_IN_UNAVAILABLE_MESSAGE,
}

/** Error codes the passkey endpoints answer with (issue #694), and the copy each
 * maps to. Signing in and adding one share the map. */
export const INVALID_PASSKEY = 'invalid_passkey'

export const PASSKEY_MESSAGES: Readonly<Record<string, string>> = {
  [ACCOUNT_BANNED]: ACCOUNT_SUSPENDED_MESSAGE,
  [EMAIL_NOT_VERIFIED]: EMAIL_NOT_VERIFIED_MESSAGE,
  [INVALID_PASSKEY]: "That passkey didn't work. Please try again or use another way to sign in.",
  passkey_limit_reached: 'You have the most passkeys an account can have. Remove one to add another.',
  invalid_two_factor_code: "That two-factor code didn't work. Please try a new one.",
  reauthentication_required: "That didn't confirm it's you. Please check your password or Google account and try again.",
  [GOOGLE_SIGN_IN_UNAVAILABLE]: "Google sign-in isn't available right now. Please try again later.",
}

/** Error codes the username and email change endpoints answer with (issue
 * #594), and the copy each maps to. */
export const USERNAME_TAKEN = 'username_taken'
export const USERNAME_CHANGE_TOO_SOON = 'username_change_too_soon'
export const EMAIL_IN_USE = 'email_in_use'
export const REAUTHENTICATION_REQUIRED = 'reauthentication_required'

export const ACCOUNT_CHANGE_MESSAGES: Readonly<Record<string, string>> = {
  [USERNAME_TAKEN]: 'That username is already taken.',
  [USERNAME_CHANGE_TOO_SOON]: "You've changed your username recently. Please try again later.",
  [EMAIL_IN_USE]: 'Another account already uses that email address.',
  [REAUTHENTICATION_REQUIRED]: "That didn't confirm it's you. Please check your password or Google account and try again.",
  [GOOGLE_SIGN_IN_UNAVAILABLE]: "Google sign-in isn't available right now. Please try again later.",
}

/**
 * Friendly, user-facing copy for an HTTP status code, used when the backend did
 * not return its own `{ error }` message (e.g. a gateway timeout or routing
 * failure that returns HTML or an empty body). Keeps a raw status code from ever
 * reaching the user.
 */
function friendlyStatusMessage(status: number): string {
  switch (status) {
    case 404:
      return "We couldn't find what you were looking for. It may have been removed."
    case 408:
      return 'The request timed out. Please try again.'
    case 429:
      return "You're doing that too often. Please wait a moment and try again."
    case 502:
    case 503:
    case 504:
      return 'The server is taking too long to respond. Please try again in a moment.'
    default:
      if (status >= 500) {
        return 'The server ran into a problem. Please try again in a moment.'
      }
      return 'Something went wrong. Please try again.'
  }
}

/** Maps backend raw field tokens to friendly display names. */
const ERROR_TOKEN_MAP: Record<string, string> = {
  USERNAME: 'Username',
  EMAIL: 'Email',
  PASSWORD: 'Password',
  USERNAME_OR_EMAIL: 'Username or email',
  USER_ID: 'User ID',
  IMAGE_URL: 'Image URL',
  COMMENT: 'Comment',
  RESET_TOKEN: 'Reset token',
  VERIFICATION_TOKEN: 'Verification token',
  IP: 'IP address',
  SESSION_MANAGEMENT_TOKEN: 'Session token',
  SERIES_IDENTIFIER: 'Series identifier',
  LOGIN_COOKIE_TOKEN: 'Cookie token',
  REMEMBER_ME: 'Remember me flag',
  CAPTION: 'Caption',
  POST_IDENTIFIER: 'Post identifier',
  REASON: 'Reason',
  COMMENT_TEXT: 'Comment text',
  COMMENT_THREAD_IDENTIFIER: 'Comment thread identifier',
  COMMENT_IDENTIFIER: 'Comment identifier',
  USERNAME_FRAGMENT: 'Username fragment',
  DATE_OF_BIRTH: 'Date of birth',
  TARGET_TYPE: 'Target type',
  TARGET_IDENTIFIER: 'Target identifier',
}

/**
 * Sanitizes backend raw token error messages into human-legible sentences.
 */
export function sanitizeErrorMessage(message: string): string {
  if (!message || typeof message !== 'string') return message

  const invalidFieldsPrefix = 'Invalid fields'
  const invalidPrefix = 'Invalid '

  let suffix = ''
  let isInvalidFields = false

  if (message.startsWith(invalidFieldsPrefix)) {
    suffix = message.substring(invalidFieldsPrefix.length)
    isInvalidFields = true
  } else if (message.startsWith(invalidPrefix)) {
    suffix = message.substring(invalidPrefix.length)
    isInvalidFields = false
    const cleaned = suffix.replace(/[[\]'"]/g, '').trim()
    if (cleaned.includes(' ')) {
      return message
    }
  } else {
    return message
  }

  const tokens = suffix.match(/[a-zA-Z0-9_]+/g)
  if (!tokens || tokens.length === 0) {
    return isInvalidFields ? 'Some fields are incorrect' : message
  }

  const friendlyNames: string[] = []
  for (const token of tokens) {
    const upperToken = token.toUpperCase()
    if (upperToken in ERROR_TOKEN_MAP) {
      const name = ERROR_TOKEN_MAP[upperToken]
      if (!friendlyNames.includes(name)) {
        friendlyNames.push(name)
      }
    } else {
      const humanized = token.split('_')
        .map((word, index) => index === 0 ? word.charAt(0).toUpperCase() + word.slice(1).toLowerCase() : word.toLowerCase())
        .join(' ')
      if (!friendlyNames.includes(humanized)) {
        friendlyNames.push(humanized)
      }
    }
  }

  if (friendlyNames.length === 0) {
    return isInvalidFields ? 'Some fields are incorrect' : message
  }

  if (friendlyNames.length === 1) {
    return `${friendlyNames[0]} is incorrect`
  }

  if (friendlyNames.length === 2) {
    return `${friendlyNames[0]} and ${friendlyNames[1]} are incorrect`
  }

  const last = friendlyNames[friendlyNames.length - 1]
  const rest = friendlyNames.slice(0, -1)
  return `${rest.join(', ')}, and ${last} are incorrect`
}


/** User-facing copy when the request never reached the server (offline, DNS). */
const NETWORK_ERROR_MESSAGE =
  'You appear to be offline. Please check your connection and try again.'

/** Error thrown for any non-2xx response, carrying the backend's error message. */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export interface ApiClientOptions {
  /** Backend base URL, e.g. "https://api.smiling.social/user_index". */
  baseUrl?: string
  /** Existing session token to start authenticated. */
  token?: string
  /** Injectable fetch, primarily for testing. Defaults to global fetch. */
  fetchFn?: typeof fetch
}

/** How long an audience save may take. Later saves of the same item wait for it
 * (see saveInOrder), so a stalled one can't be left to hang. */
const AUDIENCE_TIMEOUT_MS = 30_000

/** Shown when a save's answer never fully arrived: the server may have applied
 * it regardless. */
export const UNCONFIRMED_MESSAGE =
  "We couldn't confirm that change. It may still go through, so please refresh to check."

/**
 * Thrown by `loginWithRememberMe` when the session changed while its request
 * was in flight — a logout, or a newer sign-in — so the stale refresh is
 * dropped instead of signing the user back in (issue #620).
 */
export class SessionSupersededError extends Error {
  constructor() {
    super('The session changed while the remember-me refresh was in flight.')
    this.name = 'SessionSupersededError'
  }
}

export class ApiClient implements PositiveOnlySocialAPI {
  private readonly baseUrl: string
  private readonly fetchFn: typeof fetch
  private token: string | null
  // Bumped whenever the token changes, so a slow request can tell that the
  // session it started under has since ended or been replaced.
  private sessionGeneration = 0
  private onAccountBanned: (() => void) | null = null
  private onEmailNotVerified: (() => void) | null = null
  private onSessionEnded: ((token: string) => void) | null = null

  constructor(options: ApiClientOptions = {}) {
    const envBaseUrl =
      typeof import.meta !== 'undefined'
        ? (import.meta.env?.VITE_API_BASE_URL as string | undefined)
        : undefined
    this.baseUrl = (options.baseUrl ?? envBaseUrl ?? DEFAULT_BASE_URL).replace(/\/$/, '')
    this.token = options.token ?? null
    this.fetchFn = options.fetchFn ?? fetch.bind(globalThis)
  }

  /** Store the session token used for authenticated requests. */
  setToken(token: string | null): void {
    this.token = token
    this.sessionGeneration += 1
    dropWaitingSaves()
  }

  getToken(): string | null {
    return this.token
  }

  isAuthenticated(): boolean {
    return this.token !== null
  }

  /**
   * Handler invoked when an authenticated request is rejected because the
   * account is banned (the backend kills the session server-side, so the
   * app must drop its local session too).
   */
  setOnAccountBanned(handler: (() => void) | null): void {
    this.onAccountBanned = handler
  }

  /**
   * Handler invoked when an authenticated request is rejected because the
   * account's email address is unverified. The session can't do anything
   * until the emailed link is used, so the app should drop it like a ban.
   */
  setOnEmailNotVerified(handler: (() => void) | null): void {
    this.onEmailNotVerified = handler
  }

  /**
   * Handler invoked with the session token when an authenticated request is
   * rejected because that session has ended server-side (issue #699). Not
   * invoked for a token this client has since replaced.
   */
  setOnSessionEnded(handler: ((token: string) => void) | null): void {
    this.onSessionEnded = handler
  }

  private async request<T>(
    method: 'GET' | 'POST',
    path: string,
    options: { body?: unknown; auth?: boolean; timeoutMs?: number; signal?: AbortSignal; cookies?: boolean } = {},
  ): Promise<T> {
    const headers: Record<string, string> = {}
    const sentToken = this.token
    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json'
    }
    if (options.auth) {
      if (!this.token) {
        throw new ApiError(401, 'Not authenticated')
      }
      headers['Authorization'] = `Bearer ${this.token}`
    }

    // Serialize the body up front so a stringify failure (e.g. a circular
    // structure) surfaces as itself, not mistaken for a network failure by the
    // catch below.
    const serializedBody =
      options.body !== undefined ? JSON.stringify(options.body) : undefined

    // Covers reading the response body too.
    const signal =
      options.timeoutMs === undefined ? options.signal : AbortSignal.timeout(options.timeoutMs)

    let response: Response | undefined
    let text: string
    try {
      response = await this.fetchFn(`${this.baseUrl}${path}`, {
        method,
        headers,
        body: serializedBody,
        // The API is on another origin, so the browser only sends and stores
        // its cookies when asked to.
        ...(options.cookies && { credentials: 'include' as const }),
        ...(signal && { signal }),
      })
      text = await response.text()
    } catch {
      // Timed out, or lost the connection partway through the answer: the
      // server may have made the change.
      if (signal && (signal.aborted || response)) throw new ApiError(0, UNCONFIRMED_MESSAGE)
      // fetch rejects (typically a TypeError) when the request never reached the
      // server — offline, DNS failure, connection refused. Surface plain copy
      // instead of a raw "Failed to fetch".
      throw new ApiError(0, NETWORK_ERROR_MESSAGE)
    }

    let payload: unknown = null
    if (text) {
      try {
        payload = JSON.parse(text)
      } catch {
        payload = text
      }
    }

    if (!response.ok) {
      const rawMessage =
        payload && typeof payload === 'object' && 'error' in payload
          ? String((payload as { error: unknown }).error)
          : friendlyStatusMessage(response.status)
      if (options.auth && rawMessage === ACCOUNT_BANNED) {
        this.onAccountBanned?.()
      }
      if (options.auth && rawMessage === EMAIL_NOT_VERIFIED) {
        this.onEmailNotVerified?.()
      }
      if (
        options.auth &&
        sentToken !== null &&
        sentToken === this.token &&
        response.status === 401 &&
        rawMessage === INVALID_SESSION_TOKEN
      ) {
        this.onSessionEnded?.(sentToken)
      }
      const message = sanitizeErrorMessage(rawMessage)
      throw new ApiError(response.status, message)
    }

    return payload as T
  }

  // ===========================================================================
  // AUTHENTICATION
  // ===========================================================================

  /**
   * A sign-in request. `remember_me_cookie` has the backend keep the
   * remember-me credentials in an HttpOnly cookie that page scripts can't read,
   * rather than return them in the body (issue #268).
   */
  private signIn<T>(path: string, body: object, signal?: AbortSignal): Promise<T> {
    return this.request<T>('POST', path, {
      body: { ...body, remember_me_cookie: true },
      cookies: true,
      signal,
    })
  }

  async register(body: RegisterRequest): Promise<AuthResponse> {
    const result = await this.request<AuthResponse>('POST', '/register/', { body })
    this.setToken(result.session_management_token)
    return result
  }

  async login(body: LoginRequest): Promise<LoginResponse> {
    const result = await withRememberMeCookieLock(signal =>
      this.signIn<LoginResponse>('/login/', body, signal),
    )
    if (isTwoFactorRequired(result)) {
      // A 2FA-enrolled account gets a challenge, not a session — clear any
      // prior token so isAuthenticated() doesn't report true before the
      // second factor is completed via loginWithTwoFactor.
      this.setToken(null)
    } else {
      this.setToken(result.session_management_token)
    }
    return result
  }

  async loginWithGoogle(body: GoogleLoginRequest): Promise<LoginResponse> {
    const result = await withRememberMeCookieLock(signal =>
      this.signIn<LoginResponse>('/login/google/', body, signal),
    )
    if (isTwoFactorRequired(result)) {
      // Holding the Google account is a first factor, not a bypass of the
      // second — no session until loginWithTwoFactor completes.
      this.setToken(null)
    } else {
      this.setToken(result.session_management_token)
    }
    return result
  }

  async loginWithTwoFactor(body: LoginTwoFactorRequest): Promise<AuthResponse> {
    const result = await withRememberMeCookieLock(signal =>
      this.signIn<AuthResponse>('/login/2fa/', body, signal),
    )
    this.setToken(result.session_management_token)
    return result
  }

  async getPasskeyLoginOptions(): Promise<PublicKeyCredentialRequestOptionsJSON> {
    const result = await this.request<{ public_key: PublicKeyCredentialRequestOptionsJSON }>(
      'POST',
      '/login/passkey/options/',
      { body: {} },
    )
    return result.public_key
  }

  /** Never answers with a two-factor challenge: a passkey counts as both factors. */
  async loginWithPasskey(body: PasskeyLoginRequest): Promise<AuthResponse> {
    const result = await withRememberMeCookieLock(signal =>
      this.signIn<AuthResponse>('/login/passkey/', body, signal),
    )
    this.setToken(result.session_management_token)
    return result
  }

  getPasskeys(): Promise<PasskeyList> {
    return this.request<PasskeyList>('GET', '/passkeys/', { auth: true })
  }

  async getPasskeyGoogleNonce(): Promise<string> {
    const result = await this.request<{ nonce: string }>('POST', '/passkeys/google-nonce/', {
      auth: true,
    })
    return result.nonce
  }

  async startAddingPasskey(
    body: StartAddingPasskeyRequest,
  ): Promise<PublicKeyCredentialCreationOptionsJSON> {
    const result = await this.request<{ public_key: PublicKeyCredentialCreationOptionsJSON }>(
      'POST',
      '/passkeys/register/options/',
      { auth: true, body },
    )
    return result.public_key
  }

  async finishAddingPasskey(body: FinishAddingPasskeyRequest): Promise<Passkey> {
    const result = await this.request<{ passkey: Passkey }>('POST', '/passkeys/register/', {
      auth: true,
      body,
    })
    return result.passkey
  }

  deletePasskey(passkeyId: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/passkeys/${passkeyId}/delete/`, { auth: true })
  }

  setupTotp(): Promise<TwoFactorSetupResponse> {
    return this.request<TwoFactorSetupResponse>('POST', '/2fa/totp/setup/', { auth: true })
  }

  confirmTotp(body: ConfirmTotpRequest): Promise<ConfirmTotpResponse> {
    return this.request<ConfirmTotpResponse>('POST', '/2fa/totp/confirm/', { auth: true, body })
  }

  disableTotp(body: DisableTotpRequest): Promise<DisableTotpResponse> {
    return this.request<DisableTotpResponse>('POST', '/2fa/disable/', { auth: true, body })
  }

  /** The caller must hold withRememberMeCookieLock (see rememberMe.ts). */
  async loginWithRememberMe(
    body: LoginWithRememberMeRequest,
    signal?: AbortSignal,
  ): Promise<LoginWithRememberMeResponse> {
    // This runs on page load, so the user can log out — the privacy-policy
    // re-accept prompt (issue #620) offers it straight away — or sign in again
    // before the response lands. Applying it then would undo that.
    // A failure is checked too: the caller forgets the remembered login on
    // error, which would drop the one a newer sign-in just made.
    const generation = this.sessionGeneration
    let result: LoginWithRememberMeResponse
    try {
      result = await this.signIn<LoginWithRememberMeResponse>('/login/remember/', body, signal)
    } catch (err) {
      if (generation !== this.sessionGeneration) throw new SessionSupersededError()
      throw err
    }
    if (generation !== this.sessionGeneration) {
      throw new SessionSupersededError()
    }
    this.setToken(result.session_management_token)
    return result
  }

  async logout(): Promise<MessageResponse> {
    // With cookies, so the backend can revoke and clear the remember-me one.
    const result = await withRememberMeCookieLock(signal =>
      this.request<MessageResponse>('POST', '/logout/', {
        auth: true,
        cookies: true,
        signal,
      }),
    )
    this.setToken(null)
    return result
  }

  verifyIdentity(dateOfBirth: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', '/verify-identity/', {
      auth: true,
      body: { date_of_birth: dateOfBirth },
    })
  }

  async deleteAccount(): Promise<MessageResponse> {
    const result = await this.request<MessageResponse>('POST', '/user/delete/', { auth: true })
    this.setToken(null)
    return result
  }

  // ===========================================================================
  // EMAIL VERIFICATION
  // ===========================================================================

  verifyEmail(body: VerifyEmailRequest): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', '/verify-email/', { body })
  }

  resendVerificationEmail(body: ResendVerificationEmailRequest): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', '/resend-verification-email/', { body })
  }

  // ===========================================================================
  // PASSWORD RESET
  // ===========================================================================

  requestReset(body: RequestResetRequest): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', '/password/request-reset/', { body })
  }

  verifyReset(body: VerifyResetRequest): Promise<VerifyResetResponse> {
    return this.request<VerifyResetResponse>('POST', '/password/verify-reset/', { body })
  }

  resetPassword(body: ResetPasswordRequest): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', '/password/reset/', { body })
  }

  /** Change the signed-in account's password (requires the current one). */
  changePassword(body: ChangePasswordRequest): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', '/password/change/', { body, auth: true })
  }

  /** The signed-in account's own username and registered email (Settings). */
  getCurrentUser(): Promise<CurrentUser> {
    return this.request<CurrentUser>('GET', '/me/', { auth: true })
  }

  getSignedInDevices(): Promise<SignedInDevicesResponse> {
    return this.request<SignedInDevicesResponse>('GET', '/me/devices/', { auth: true })
  }

  signOutDevice(deviceIdentifier: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/me/devices/${deviceIdentifier}/sign-out/`, {
      auth: true,
    })
  }

  signOutOtherDevices(): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', '/me/devices/sign-out-others/', { auth: true })
  }

  /** Rename the signed-in account (issue #594). */
  changeUsername(body: ChangeUsernameRequest): Promise<ChangeUsernameResponse> {
    return this.request<ChangeUsernameResponse>('POST', '/me/username/', { body, auth: true })
  }

  /** Ask to move to a new email; it applies once the emailed link is followed. */
  requestEmailChange(body: RequestEmailChangeRequest): Promise<RequestEmailChangeResponse> {
    return this.request<RequestEmailChangeResponse>('POST', '/me/email/', { body, auth: true })
  }

  /** Withdraw a pending email change. */
  cancelEmailChange(): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', '/me/email/cancel/', { auth: true })
  }

  /** Confirm a new email from the link sent to it. Needs no session. */
  confirmEmailChange(body: VerifyEmailRequest): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', '/verify-email-change/', { body })
  }

  /** Records that the signed-in user accepted the terms and privacy policy (issue #620). */
  acceptPolicies(body: AcceptPoliciesRequest): Promise<AcceptPoliciesResponse> {
    return this.request<AcceptPoliciesResponse>('POST', '/policies/accept/', { body, auth: true })
  }

  // ===========================================================================
  // POSTS
  // ===========================================================================

  createUploadUrl(): Promise<CreateUploadUrlResponse> {
    return this.request<CreateUploadUrlResponse>('POST', '/posts/upload-url/', { auth: true })
  }

  getUncompressedQuota(): Promise<UncompressedQuota> {
    return this.request<UncompressedQuota>('GET', '/posts/uncompressed-quota/', { auth: true })
  }

  createPost(body: CreatePostRequest): Promise<CreatePostResponse> {
    return this.request<CreatePostResponse>('POST', '/posts/create/', { auth: true, body })
  }

  deletePost(postIdentifier: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/posts/${postIdentifier}/delete/`, {
      auth: true,
    })
  }

  editPost(postIdentifier: string, caption: string): Promise<EditPostResponse> {
    return this.request<EditPostResponse>('POST', `/posts/${postIdentifier}/edit/`, {
      auth: true,
      body: { caption },
    })
  }

  replacePostImage(
    postIdentifier: string,
    imageUrl: string,
    imageSha256?: string,
  ): Promise<ReplacePostImageResponse> {
    return this.request<ReplacePostImageResponse>('POST', `/posts/${postIdentifier}/replace-image/`, {
      auth: true,
      body: { image_url: imageUrl, ...(imageSha256 && { image_sha256: imageSha256 }) },
    })
  }

  setPostAudience(postIdentifier: string, audience: PostAudience): Promise<SetAudienceResponse> {
    return this.request<SetAudienceResponse>('POST', `/posts/${postIdentifier}/audience/`, {
      auth: true,
      body: { audience },
      timeoutMs: AUDIENCE_TIMEOUT_MS,
    })
  }

  lockComments(postIdentifier: string): Promise<SetCommentsDisabledResponse> {
    return this.request<SetCommentsDisabledResponse>(
      'POST',
      `/posts/${postIdentifier}/comments/lock/`,
      { auth: true },
    )
  }

  unlockComments(postIdentifier: string): Promise<SetCommentsDisabledResponse> {
    return this.request<SetCommentsDisabledResponse>(
      'POST',
      `/posts/${postIdentifier}/comments/unlock/`,
      { auth: true },
    )
  }

  reportPost(postIdentifier: string, reason: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/posts/${postIdentifier}/report/`, {
      auth: true,
      body: { reason },
    })
  }

  retractReportPost(postIdentifier: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/posts/${postIdentifier}/report/retract/`, {
      auth: true,
    })
  }

  likePost(postIdentifier: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/posts/${postIdentifier}/like/`, { auth: true })
  }

  unlikePost(postIdentifier: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/posts/${postIdentifier}/unlike/`, {
      auth: true,
    })
  }

  getPostLikers(postIdentifier: string, batch: number): Promise<UserSearchResult[]> {
    return this.request<UserSearchResult[]>('GET', `/posts/${postIdentifier}/likes/${batch}/`, {
      auth: true,
    })
  }

  savePost(postIdentifier: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/posts/${postIdentifier}/save/`, { auth: true })
  }

  unsavePost(postIdentifier: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/posts/${postIdentifier}/unsave/`, {
      auth: true,
    })
  }

  // ===========================================================================
  // FEEDS & POST RETRIEVAL
  // ===========================================================================

  getFeed(batch: number): Promise<FeedPost[]> {
    return this.request<FeedPost[]>('GET', `/feed/${batch}/`, { auth: true })
  }

  getFollowedFeed(batch: number, category?: FollowCategory): Promise<FeedPost[]> {
    const query = category ? `?category=${encodeURIComponent(category)}` : ''
    return this.request<FeedPost[]>('GET', `/feed/followed/${batch}/${query}`, { auth: true })
  }

  getTopPosts(batch: number, period: TopPostPeriod): Promise<FeedPost[]> {
    return this.request<FeedPost[]>(
      'GET',
      `/feed/top/${batch}/?period=${encodeURIComponent(period)}`,
      { auth: true },
    )
  }

  getTopProfiles(batch: number): Promise<TopProfile[]> {
    return this.request<TopProfile[]>('GET', `/feed/top/profiles/${batch}/`, { auth: true })
  }

  getPostsForUser(username: string, batch: number): Promise<FeedPost[]> {
    return this.request<FeedPost[]>('GET', `/users/${username}/posts/${batch}/`, { auth: true })
  }

  /** Posts carrying a given #hashtag, newest first, batched (issue #379). */
  getPostsByTag(tag: string, batch: number): Promise<FeedPost[]> {
    return this.request<FeedPost[]>('GET', `/tags/${encodeURIComponent(tag)}/posts/${batch}/`, { auth: true })
  }

  getSavedPosts(batch: number): Promise<FeedPost[]> {
    return this.request<FeedPost[]>('GET', `/posts/saved/${batch}/`, { auth: true })
  }

  getPostDetails(postIdentifier: string): Promise<PostDetails> {
    return this.request<PostDetails>('GET', `/posts/${postIdentifier}/details/`, { auth: true })
  }

  getPostStatus(postIdentifier: string): Promise<PostStatusResponse> {
    return this.request<PostStatusResponse>('GET', `/posts/${postIdentifier}/status/`, {
      auth: true,
    })
  }

  // ===========================================================================
  // PUBLIC SHARE ENDPOINTS (issue #381)
  // ===========================================================================
  // Deliberately sent without `auth: true` even when a session exists: the
  // backend resolves these against a fixed anonymous viewer, so sending a token
  // would change nothing but would leak the session to a read that does not
  // need it.

  getPublicPostDetails(postIdentifier: string): Promise<PostDetails> {
    return this.request<PostDetails>('GET', `/public/posts/${postIdentifier}/details/`)
  }

  getPublicCommentsForPost(postIdentifier: string, batch: number): Promise<CommentThreadRef[]> {
    return this.request<CommentThreadRef[]>(
      'GET',
      `/public/posts/${postIdentifier}/comments/${batch}/`,
    )
  }

  getPublicCommentsForThread(
    commentThreadIdentifier: string,
    batch: number,
  ): Promise<Comment[]> {
    return this.request<Comment[]>(
      'GET',
      `/public/threads/${commentThreadIdentifier}/comments/${batch}/`,
    )
  }

  // A shared profile (issue #510), likewise sent without a token.
  getPublicProfile(username: string): Promise<PublicProfileDetails> {
    return this.request<PublicProfileDetails>(
      'GET',
      `/public/profiles/${encodeURIComponent(username)}/details/`,
    )
  }

  getPublicPostsForUser(username: string, batch: number): Promise<FeedPost[]> {
    return this.request<FeedPost[]>(
      'GET',
      `/public/profiles/${encodeURIComponent(username)}/posts/${batch}/`,
    )
  }

  // ===========================================================================
  // COMMENTS
  // ===========================================================================

  commentOnPost(
    postIdentifier: string,
    commentText: string,
    formatting?: CommentFormatSpan[],
    audience?: PostAudience,
  ): Promise<CommentOnPostResponse> {
    return this.request<CommentOnPostResponse>('POST', `/posts/${postIdentifier}/comment/`, {
      auth: true,
      body: {
        comment_text: commentText,
        ...formattingBody(formatting),
        ...audienceBody(audience),
      },
    })
  }

  replyToCommentThread(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentText: string,
    formatting?: CommentFormatSpan[],
    audience?: PostAudience,
  ): Promise<ReplyResponse> {
    return this.request<ReplyResponse>(
      'POST',
      `/posts/${postIdentifier}/threads/${commentThreadIdentifier}/reply/`,
      {
        auth: true,
        body: {
          comment_text: commentText,
          ...formattingBody(formatting),
          ...audienceBody(audience),
        },
      },
    )
  }

  getCommentsForPost(
    postIdentifier: string,
    batch: number,
    category?: FollowCategory,
  ): Promise<CommentThreadRef[]> {
    return this.request<CommentThreadRef[]>(
      'GET',
      `/posts/${postIdentifier}/comments/${batch}/${categoryQuery(category)}`,
      { auth: true },
    )
  }

  getCommentsForThread(
    commentThreadIdentifier: string,
    batch: number,
    category?: FollowCategory,
  ): Promise<Comment[]> {
    return this.request<Comment[]>(
      'GET',
      `/threads/${commentThreadIdentifier}/comments/${batch}/${categoryQuery(category)}`,
      { auth: true },
    )
  }

  likeComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse> {
    return this.request<MessageResponse>(
      'POST',
      `/posts/${postIdentifier}/threads/${commentThreadIdentifier}/comments/${commentIdentifier}/like/`,
      { auth: true },
    )
  }

  unlikeComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse> {
    return this.request<MessageResponse>(
      'POST',
      `/posts/${postIdentifier}/threads/${commentThreadIdentifier}/comments/${commentIdentifier}/unlike/`,
      { auth: true },
    )
  }

  getCommentLikers(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    batch: number,
  ): Promise<UserSearchResult[]> {
    return this.request<UserSearchResult[]>(
      'GET',
      `/posts/${postIdentifier}/threads/${commentThreadIdentifier}/comments/${commentIdentifier}/likes/${batch}/`,
      { auth: true },
    )
  }

  deleteComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse> {
    return this.request<MessageResponse>(
      'POST',
      `/posts/${postIdentifier}/threads/${commentThreadIdentifier}/comments/${commentIdentifier}/delete/`,
      { auth: true },
    )
  }

  editComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    commentText: string,
    formatting?: CommentFormatSpan[],
  ): Promise<EditCommentResponse> {
    return this.request<EditCommentResponse>(
      'POST',
      `/posts/${postIdentifier}/threads/${commentThreadIdentifier}/comments/${commentIdentifier}/edit/`,
      { auth: true, body: { comment_text: commentText, ...formattingBody(formatting) } },
    )
  }

  setCommentAudience(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    audience: PostAudience,
  ): Promise<SetAudienceResponse> {
    return this.request<SetAudienceResponse>(
      'POST',
      `/posts/${postIdentifier}/threads/${commentThreadIdentifier}/comments/${commentIdentifier}/audience/`,
      { auth: true, body: { audience }, timeoutMs: AUDIENCE_TIMEOUT_MS },
    )
  }

  reportComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
    reason: string,
  ): Promise<MessageResponse> {
    return this.request<MessageResponse>(
      'POST',
      `/posts/${postIdentifier}/threads/${commentThreadIdentifier}/comments/${commentIdentifier}/report/`,
      { auth: true, body: { reason } },
    )
  }

  retractReportComment(
    postIdentifier: string,
    commentThreadIdentifier: string,
    commentIdentifier: string,
  ): Promise<MessageResponse> {
    return this.request<MessageResponse>(
      'POST',
      `/posts/${postIdentifier}/threads/${commentThreadIdentifier}/comments/${commentIdentifier}/report/retract/`,
      { auth: true },
    )
  }

  // ===========================================================================
  // USERS & PROFILES
  // ===========================================================================

  searchUsers(usernameFragment: string, batch = 0): Promise<UserSearchResult[]> {
    return this.request<UserSearchResult[]>(
      'GET',
      `/users/search/${usernameFragment}/?batch=${batch}`,
      {
        auth: true,
      },
    )
  }

  followUser(username: string, category?: FollowCategory): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/users/${username}/follow/`, {
      auth: true,
      ...(category ? { body: { category } } : {}),
    })
  }

  unfollowUser(username: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/users/${username}/unfollow/`, { auth: true })
  }

  setFollowCategory(username: string, category: FollowCategory): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/users/${username}/category/`, {
      auth: true,
      body: { category },
    })
  }

  toggleBlock(username: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/users/${username}/block/`, { auth: true })
  }

  reportAccount(username: string, reason: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/users/${username}/report/`, {
      auth: true,
      body: { reason },
    })
  }

  retractReportAccount(username: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/users/${username}/report/retract/`, { auth: true })
  }

  getBlockedUsers(): Promise<UserSearchResult[]> {
    return this.request<UserSearchResult[]>('GET', '/users/blocked/', { auth: true })
  }

  // Own lists only — the endpoints take no username, so another user's
  // followers/following can't be requested (issue #8).
  getFollowers(): Promise<UserSearchResult[]> {
    return this.request<UserSearchResult[]>('GET', '/users/followers/', { auth: true })
  }

  getFollowing(): Promise<UserSearchResult[]> {
    return this.request<UserSearchResult[]>('GET', '/users/following/', { auth: true })
  }

  getFollowRequests(after?: number): Promise<FollowRequestRow[]> {
    const query = after === undefined ? '' : `?after=${after}`
    return this.request<FollowRequestRow[]>('GET', `/users/follow-requests/${query}`, {
      auth: true,
    })
  }

  approveFollowRequest(username: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/users/${username}/follow-request/approve/`, {
      auth: true,
    })
  }

  denyFollowRequest(username: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/users/${username}/follow-request/deny/`, {
      auth: true,
    })
  }

  cancelFollowRequest(username: string): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', `/users/${username}/follow-request/cancel/`, {
      auth: true,
    })
  }

  setAccountPrivacy(isPrivate: boolean): Promise<{ is_private: boolean }> {
    return this.request<{ is_private: boolean }>('POST', '/profile/private/', {
      auth: true,
      body: { is_private: isPrivate },
    })
  }

  getProfile(username: string): Promise<ProfileDetails> {
    return this.request<ProfileDetails>('GET', `/users/${username}/profile/`, { auth: true })
  }

  setProfilePhoto(body: SetProfilePhotoRequest): Promise<SetProfilePhotoResponse> {
    return this.request<SetProfilePhotoResponse>('POST', '/profile/photo/', { auth: true, body })
  }

  removeProfilePhoto(): Promise<RemoveProfilePhotoResponse> {
    return this.request<RemoveProfilePhotoResponse>('POST', '/profile/photo/remove/', { auth: true })
  }

  setBio(body: SetBioRequest): Promise<SetBioResponse> {
    return this.request<SetBioResponse>('POST', '/profile/bio/', { auth: true, body })
  }

  setMood(body: SetMoodRequest): Promise<SetMoodResponse> {
    return this.request<SetMoodResponse>('POST', '/profile/mood/', { auth: true, body })
  }

  // ===========================================================================
  // POSITIVE INTEREST TAGS (issues #446/#35)
  // ===========================================================================

  getInterestOptions(): Promise<InterestOptionsResponse> {
    // Public endpoint — the registration screen has no session yet.
    return this.request<InterestOptionsResponse>('GET', '/interests/options/')
  }

  getInterests(): Promise<InterestsResponse> {
    return this.request<InterestsResponse>('GET', '/interests/', { auth: true })
  }

  setInterests(body: SetInterestsRequest): Promise<SetInterestsResponse> {
    return this.request<SetInterestsResponse>('POST', '/interests/set/', { auth: true, body })
  }

  // ===========================================================================
  // PUSH NOTIFICATIONS (issues #342/#343)
  // ===========================================================================

  registerDevice(body: RegisterDeviceRequest): Promise<MessageResponse> {
    return this.request<MessageResponse>('POST', '/devices/register/', { auth: true, body })
  }

  async getNotificationPreferences(): Promise<NotificationPreference[]> {
    const response = await this.request<NotificationPreferencesResponse>(
      'GET', '/notifications/preferences/', { auth: true })
    return response.preferences
  }

  setNotificationPreference(type: string, enabled: boolean): Promise<SetNotificationPreferenceResponse> {
    return this.request<SetNotificationPreferenceResponse>(
      'POST', '/notifications/preferences/', { auth: true, body: { type, enabled } })
  }

  // ===========================================================================
  // APPEALS
  // ===========================================================================

  getHiddenPosts(batch: number): Promise<HiddenPost[]> {
    return this.request<HiddenPost[]>('GET', `/appeals/hidden/posts/${batch}/`, { auth: true })
  }

  getHiddenComments(batch: number): Promise<HiddenComment[]> {
    return this.request<HiddenComment[]>('GET', `/appeals/hidden/comments/${batch}/`, { auth: true })
  }

  getMyAppeals(batch: number): Promise<MyAppeal[]> {
    return this.request<MyAppeal[]>('GET', `/appeals/mine/${batch}/`, { auth: true })
  }

  submitAppeal(body: SubmitAppealRequest): Promise<SubmitAppealResponse> {
    return this.request<SubmitAppealResponse>('POST', '/appeals/submit/', { auth: true, body })
  }
}

/** Shared client instance for the app. */
export const apiClient = new ApiClient()
