import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import GoogleSignInButton from '../components/GoogleSignInButton'
import Logo from '../components/Logo'
import {
  ACCOUNT_BANNED,
  ACCOUNT_SUSPENDED_MESSAGE,
  EMAIL_NOT_VERIFIED,
  EMAIL_NOT_VERIFIED_MESSAGE,
  GOOGLE_SIGN_IN_FAILED_MESSAGE,
  GOOGLE_SIGN_IN_MESSAGES,
  INVALID_TWO_FACTOR_CHALLENGE,
  POLICY_ACCEPTANCE_REQUIRED,
  apiClient,
} from '../api/client'
import type { ApiError } from '../api/client'
import type { AuthResponse } from '../api/types'
import { isTwoFactorRequired } from '../api/types'
import {
  clearRememberMeTokens,
  clearSession,
  persistSession,
  saveRememberMeTokens,
} from '../api/session'
import { POLICY_VERSION, PRIVACY_POLICY_TEXT } from '../privacyPolicy'
import { markPrivacyPolicyAccepted } from '../auth/privacyPolicyConsent'
import { registerForPush } from '../push/webPush'
import { markTutorialPending } from '../utils/tutorial'
import './LoginPage.css'

function LoginPage() {
  const navigate = useNavigate()
  // Set when a session was force-cleared and the user was redirected here
  // (see main.tsx): a banned account, or one whose email is unverified.
  const [searchParams] = useSearchParams()
  const [usernameOrEmail, setUsernameOrEmail] = useState('')
  const [password, setPassword] = useState('')
  const [rememberMe, setRememberMe] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(
    searchParams.has('suspended')
      ? ACCOUNT_SUSPENDED_MESSAGE
      : searchParams.has('verify_email')
        ? EMAIL_NOT_VERIFIED_MESSAGE
        : null,
  )
  const [isLoading, setIsLoading] = useState(false)

  // Two-factor step. Set when login answered with a challenge instead of a
  // session; the login form is replaced by the code-entry step until the
  // challenge is exchanged (or the user goes back).
  const [challengeToken, setChallengeToken] = useState<string | null>(null)
  const [twoFactorCode, setTwoFactorCode] = useState('')
  const [useRecoveryCode, setUseRecoveryCode] = useState(false)

  // A Google credential for which no account exists yet. The backend won't
  // create one until the user has agreed to the privacy policy and terms, so
  // the credential waits here while the consent modal is up, then is retried
  // with the flag. Google's ID tokens stay valid for an hour, which is plenty.
  const [pendingGoogleToken, setPendingGoogleToken] = useState<string | null>(null)
  // Whatever had focus when the Google sign-in began (normally Google's
  // button). It gets focus back when the dialog is declined, so keyboard users
  // aren't dropped at the top of the page. Captured before the request, not
  // when the dialog opens: GoogleSignInButton hides itself while a request is
  // in flight, which takes focus off it before the refusal ever arrives, and
  // the dialog's autoFocus would move it again anyway.
  const focusBeforeConsent = useRef<Element | null>(null)

  useEffect(() => {
    if (!pendingGoogleToken) return
    function onKeyDown(e: KeyboardEvent) {
      // Escape is a decline, and declining discards the credential.
      if (e.key === 'Escape') setPendingGoogleToken(null)
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      const previouslyFocused = focusBeforeConsent.current
      focusBeforeConsent.current = null
      if (
        previouslyFocused instanceof HTMLElement &&
        previouslyFocused !== document.body &&
        previouslyFocused.isConnected
      ) {
        previouslyFocused.focus()
      }
    }
  }, [pendingGoogleToken])

  // If a remembered session was restored on startup (see main.tsx), a returning
  // user who lands here is already signed in — send them into the app instead of
  // asking them to log in (and clear 2FA) again (issue #411). The forced-logout
  // entries (?suspended / ?verify_email) arrive with the session already
  // cleared, so this never fires over their explanatory banner.
  useEffect(() => {
    if (apiClient.isAuthenticated()) {
      navigate('/home', { replace: true })
    }
  }, [navigate])

  const isFormValid = usernameOrEmail.trim().length > 0 && password.length > 0
  // Authenticator codes are 6 digits; recovery codes are 10 hex characters
  // (backend/user_system/constants.py Patterns).
  const isCodeValid = useRecoveryCode
    ? /^[0-9a-fA-F]{10}$/.test(twoFactorCode.trim())
    : /^\d{6}$/.test(twoFactorCode.trim())

  /**
   * Shared tail of both login steps: persist the session and enter the app.
   * `acceptedPolicies` is true when this sign-in follows the Google consent
   * modal, where the user has just agreed to the privacy policy.
   */
  function completeLogin(response: AuthResponse, acceptedPolicies = false) {
    // When "Remember Me" is off the session goes to sessionStorage and is
    // cleared when the browser/tab closes; when on it persists in localStorage.
    persistSession(response, rememberMe)
    // A first Google sign-in from this page creates the account, so it is a
    // registration too: offer the opening tutorial (issue #589).
    if (response.created_account) markTutorialPending(response.user_id)
    // persistSession asks the re-accept question afresh (issue #620); someone
    // who answered it in the consent modal a moment ago isn't asked twice.
    if (acceptedPolicies) markPrivacyPolicyAccepted()
    // Persist the remember-me tokens (only returned when remember_me was
    // requested) so the session can be rotated on the next browser start;
    // otherwise drop any stale tokens from a previous "remember me" login.
    if (rememberMe && response.series_identifier && response.login_cookie_token) {
      saveRememberMeTokens({
        seriesIdentifier: response.series_identifier,
        loginCookieToken: response.login_cookie_token,
      })
    } else {
      clearRememberMeTokens()
    }
    // Now that we have a session, ask for notification permission and register
    // this browser for push (issues #342/#343). Best-effort and non-blocking —
    // it never affects entering the app.
    void registerForPush({ promptIfNeeded: true })
    navigate('/home')
  }

  async function handleLogin(e: FormEvent) {
    e.preventDefault()
    if (!isFormValid) return
    setIsLoading(true)
    try {
      const response = await apiClient.login({
        username_or_email: usernameOrEmail.trim(),
        password,
        remember_me: rememberMe,
      })
      if (isTwoFactorRequired(response)) {
        // Password accepted, but the account needs its second factor. Drop any
        // persisted session and remember-me tokens too: no session has been
        // issued for this attempt, and leaving them would let a reload on the
        // 2FA step restore the old one and appear signed in.
        clearSession()
        setChallengeToken(response.challenge_token)
        setErrorMessage(null)
        return
      }
      completeLogin(response)
    } catch (err) {
      const apiErr = err as ApiError
      if (apiErr.message === ACCOUNT_BANNED) {
        setErrorMessage(ACCOUNT_SUSPENDED_MESSAGE)
      } else if (apiErr.message === EMAIL_NOT_VERIFIED) {
        setErrorMessage(EMAIL_NOT_VERIFIED_MESSAGE)
      } else {
        setErrorMessage(apiErr.message ?? 'Login failed. Please check your credentials.')
      }
    } finally {
      setIsLoading(false)
    }
  }

  /**
   * Google handed us an ID token; trade it for a session (issue #10).
   *
   * The first attempt never claims consent. If the token belongs to an existing
   * member that is all it takes; if it doesn't, the backend refuses to create
   * an account until the user has seen and agreed to the privacy policy and
   * terms, and the same token is retried from the consent modal.
   */
  async function handleGoogleCredential(idToken: string, acceptedPolicies = false) {
    if (isLoading) return
    const focusedBeforeRequest = document.activeElement
    setErrorMessage(null)
    setIsLoading(true)
    try {
      const response = await apiClient.loginWithGoogle({
        id_token: idToken,
        remember_me: rememberMe,
        ...(acceptedPolicies ? { accepted_policies: true, policy_version: POLICY_VERSION } : {}),
      })
      if (isTwoFactorRequired(response)) {
        // Same reasoning as the password path: no session has been issued yet,
        // so nothing stale may be left behind to look like one.
        clearSession()
        setChallengeToken(response.challenge_token)
        return
      }
      completeLogin(response, acceptedPolicies)
    } catch (err) {
      const apiErr = err as ApiError
      if (apiErr.message === POLICY_ACCEPTANCE_REQUIRED) {
        // Not a failure: this sign-in would make a new account. Ask first.
        focusBeforeConsent.current = focusedBeforeRequest
        setPendingGoogleToken(idToken)
        return
      }
      // The backend answers with stable codes, not prose (see constants.py), so
      // the copy lives client-side. An unmapped message is a transport failure
      // that already reads well on its own.
      setErrorMessage(
        GOOGLE_SIGN_IN_MESSAGES[apiErr.message] ?? apiErr.message ?? GOOGLE_SIGN_IN_FAILED_MESSAGE,
      )
    } finally {
      setIsLoading(false)
    }
  }

  async function handleTwoFactorSubmit(e: FormEvent) {
    e.preventDefault()
    // Guard against re-entry while a request is already in flight, and clear
    // any stale error banner as the new attempt starts.
    if (!challengeToken || !isCodeValid || isLoading) return
    setErrorMessage(null)
    setIsLoading(true)
    try {
      const code = twoFactorCode.trim()
      const response = await apiClient.loginWithTwoFactor(
        useRecoveryCode
          ? { challenge_token: challengeToken, recovery_code: code.toLowerCase() }
          : { challenge_token: challengeToken, totp_code: code },
      )
      completeLogin(response)
    } catch (err) {
      const apiErr = err as ApiError
      if (apiErr.message === INVALID_TWO_FACTOR_CHALLENGE) {
        // The challenge timed out (or was invalidated): start over from the
        // default authenticator-code entry, matching backToLogin().
        setChallengeToken(null)
        setTwoFactorCode('')
        setUseRecoveryCode(false)
        setErrorMessage('Your login expired. Please sign in again.')
      } else {
        setErrorMessage(apiErr.message ?? 'Verification failed. Please try again.')
      }
    } finally {
      setIsLoading(false)
    }
  }

  function acceptPoliciesAndSignUp() {
    const idToken = pendingGoogleToken
    if (!idToken) return
    // Agreeing starts the sign-up request, which hides the Google button
    // again; there is nothing useful to hand focus back to.
    focusBeforeConsent.current = null
    setPendingGoogleToken(null)
    void handleGoogleCredential(idToken, true)
  }

  function backToLogin() {
    setChallengeToken(null)
    setTwoFactorCode('')
    setUseRecoveryCode(false)
    setErrorMessage(null)
  }

  return (
    <div className="auth-page">
      {pendingGoogleToken && (
        <div className="modal-overlay">
          <div
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="google-consent-title"
            aria-describedby="google-consent-body"
          >
            <h2 className="modal__title" id="google-consent-title">
              Create your account
            </h2>
            {/* Scrolls on its own so a short or zoomed viewport can still
                read every word and reach both buttons below. */}
            <div id="google-consent-body" className="modal__scroll">
              <p className="modal__body">
                There's no Vibes account for that Google account yet. Signing in will
                create one, so please read our Privacy Policy first:
              </p>
              <p className="modal__body">{PRIVACY_POLICY_TEXT}</p>
              {/* New tab, so reading them doesn't throw away the credential
                  waiting on this modal. */}
              <p className="modal__body">
                By creating an account you agree to our{' '}
                <Link to="/terms-of-service" target="_blank" rel="noopener noreferrer">
                  Terms of Service
                </Link>{' '}
                and{' '}
                <Link to="/privacy-policy" target="_blank" rel="noopener noreferrer">
                  Privacy Policy
                </Link>
                .
              </p>
            </div>
            <div className="modal__actions">
              <button
                type="button"
                className="modal__cancel"
                onClick={() => setPendingGoogleToken(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="modal__confirm"
                onClick={acceptPoliciesAndSignUp}
                autoFocus
              >
                Agree and create account
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Inert while the consent dialog is up, so Tab can't wander into the
          login controls hidden behind it. */}
      <div className="auth-card" inert={pendingGoogleToken !== null}>
        <button
          type="button"
          className="auth-back"
          disabled={isLoading}
          onClick={() => (challengeToken ? backToLogin() : navigate('/'))}
          aria-label={challengeToken ? 'Back to login' : 'Back to home'}
        >
          ← Back
        </button>

        <div className="auth-logo">
          <Logo size={80} />
        </div>

        <h1 className="auth-title">{challengeToken ? 'Two-Factor Authentication' : 'Login'}</h1>

        {errorMessage && (
          <div className="auth-error" role="alert">
            <p>{errorMessage}</p>
            <button
              type="button"
              className="auth-error__dismiss"
              aria-label="Dismiss error"
              onClick={() => setErrorMessage(null)}
            >
              ✕
            </button>
          </div>
        )}

        {challengeToken ? (
          <form className="auth-form" onSubmit={handleTwoFactorSubmit} noValidate>
            <p className="auth-instructions">
              {useRecoveryCode
                ? 'Enter one of your recovery codes. Each code works only once.'
                : 'Enter the 6-digit code from your authenticator app.'}
            </p>

            <div className="auth-field">
              <label className="auth-label" htmlFor="twoFactorCode">
                {useRecoveryCode ? 'Recovery Code' : 'Authenticator Code'}
              </label>
              <input
                id="twoFactorCode"
                className="auth-input"
                type="text"
                inputMode={useRecoveryCode ? 'text' : 'numeric'}
                autoComplete="one-time-code"
                autoCapitalize="none"
                maxLength={useRecoveryCode ? 10 : 6}
                value={twoFactorCode}
                onChange={e => setTwoFactorCode(e.target.value)}
                disabled={isLoading}
              />
            </div>

            {isLoading ? (
              <div className="auth-spinner" aria-label="Verifying…">
                <span className="spinner" />
              </div>
            ) : (
              <button type="submit" className="auth-button" disabled={!isCodeValid}>
                Verify
              </button>
            )}

            <button
              type="button"
              className="auth-link auth-link--right"
              disabled={isLoading}
              onClick={() => {
                setUseRecoveryCode(v => !v)
                setTwoFactorCode('')
              }}
            >
              {useRecoveryCode ? 'Use an authenticator code instead' : 'Use a recovery code instead'}
            </button>
          </form>
        ) : (
          <>
            <form className="auth-form" onSubmit={handleLogin} noValidate>
              <div className="auth-field">
                <label className="auth-label" htmlFor="usernameOrEmail">
                  Username or Email
                </label>
                <input
                  id="usernameOrEmail"
                  className="auth-input"
                  type="text"
                  inputMode="email"
                  autoComplete="username"
                  autoCapitalize="none"
                  value={usernameOrEmail}
                  onChange={e => setUsernameOrEmail(e.target.value)}
                  disabled={isLoading}
                />
              </div>

              <div className="auth-field">
                <label className="auth-label" htmlFor="password">
                  Password
                </label>
                <input
                  id="password"
                  className="auth-input"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={e => setPassword(e.target.value)}
                  disabled={isLoading}
                />
              </div>

              <div className="auth-toggle-row">
                <span className="auth-label">Remember Me</span>
                <label className="toggle" aria-label="Remember me">
                  <input
                    type="checkbox"
                    checked={rememberMe}
                    onChange={e => setRememberMe(e.target.checked)}
                    disabled={isLoading}
                  />
                  <span className="toggle__track" />
                </label>
              </div>

              {isLoading ? (
                <div className="auth-spinner" aria-label="Logging in…">
                  <span className="spinner" />
                </div>
              ) : (
                <button
                  type="submit"
                  className="auth-button"
                  disabled={!isFormValid}
                >
                  Login
                </button>
              )}
            </form>

            <button
              type="button"
              className="auth-link auth-link--right"
              onClick={() => navigate('/request-reset')}
            >
              Forgot Password?
            </button>

            {/* Sits below the password form so the primary path stays first,
                and honours the same "Remember Me" toggle above it. */}
            <GoogleSignInButton
              onCredential={handleGoogleCredential}
              onError={setErrorMessage}
              disabled={isLoading}
            />
          </>
        )}
      </div>
    </div>
  )
}

export default LoginPage
