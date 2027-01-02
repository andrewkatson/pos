import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router'
import { vi, beforeEach, afterEach } from 'vitest'
import LoginPage from './LoginPage'
import { POLICY_VERSION } from '../privacyPolicy'
import { readBothPolicies } from '../test/readBothPolicies'
import {
  hasAcceptedPrivacyPolicy,
  resetPrivacyPolicyAcceptance,
} from '../auth/privacyPolicyConsent'

vi.mock('../api/client', async importOriginal => {
  const actual = await importOriginal<typeof import('../api/client')>()
  // setToken is used by clearSession(), which runs when entering the 2FA step.
  // isAuthenticated is checked on mount to bounce an already-remembered session
  // into the app; default it to false so the login form renders.
  return {
    ...actual,
    apiClient: {
      login: vi.fn(),
      loginWithGoogle: vi.fn(),
      loginWithTwoFactor: vi.fn(),
      getPasskeyLoginOptions: vi.fn(),
      loginWithPasskey: vi.fn(),
      setToken: vi.fn(),
      isAuthenticated: vi.fn(() => false),
    },
  }
})

// jsdom has no passkeys, so the browser's side is stubbed.
vi.mock('../auth/passkeys', async importOriginal => ({
  ...(await importOriginal<typeof import('../auth/passkeys')>()),
  isPasskeySupported: vi.fn(() => true),
  getPasskey: vi.fn(),
  waitForAutofillPasskey: vi.fn(),
}))

// The Google button is Google's own iframe, drawn by a script we never load in
// tests. Stub the component down to a plain button that hands back a canned
// credential, so the page's behaviour around it is what gets tested.
// Like the real component it is hidden, not disabled (Google's button can't
// be), while a request is in flight. A browser takes focus off an element that
// becomes hidden; jsdom doesn't, so the stub blurs itself to match.
vi.mock('../components/GoogleSignInButton', async () => {
  const { useEffect, useRef } = await vi.importActual<typeof import('react')>('react')
  return {
    default: function GoogleSignInButtonStub({
      onCredential,
      disabled,
    }: {
      onCredential: (idToken: string) => void
      disabled?: boolean
    }) {
      const ref = useRef<HTMLButtonElement>(null)
      useEffect(() => {
        if (disabled) ref.current?.blur()
      }, [disabled])
      return (
        <button
          ref={ref}
          type="button"
          hidden={disabled}
          onClick={() => onCredential('a.google.token')}
        >
          Sign in with Google
        </button>
      )
    },
  }
})

import { apiClient } from '../api/client'
import {
  PasskeyCancelledError,
  getPasskey,
  isPasskeySupported,
  waitForAutofillPasskey,
} from '../auth/passkeys'
const mockLogin = vi.mocked(apiClient.login)
const mockPasskeyOptions = vi.mocked(apiClient.getPasskeyLoginOptions)
const mockLoginWithPasskey = vi.mocked(apiClient.loginWithPasskey)
const mockGetPasskey = vi.mocked(getPasskey)
const mockAutofill = vi.mocked(waitForAutofillPasskey)
const mockPasskeySupported = vi.mocked(isPasskeySupported)
const mockLoginWithGoogle = vi.mocked(apiClient.loginWithGoogle)
const mockLoginWithTwoFactor = vi.mocked(apiClient.loginWithTwoFactor)
const mockIsAuthenticated = vi.mocked(apiClient.isAuthenticated)

function makeStorageMock() {
  return { setItem: vi.fn(), getItem: vi.fn(), removeItem: vi.fn(), clear: vi.fn() }
}

let localStorageMock: ReturnType<typeof makeStorageMock>
let sessionStorageMock: ReturnType<typeof makeStorageMock>

function renderLoginPage() {
  return render(
    <MemoryRouter initialEntries={['/login']}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/home" element={<div>Home</div>} />
        <Route path="/request-reset" element={<div>Reset page</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  mockLogin.mockReset()
  mockLoginWithGoogle.mockReset()
  mockLoginWithTwoFactor.mockReset()
  mockPasskeyOptions.mockReset().mockResolvedValue({ challenge: 'c' })
  mockLoginWithPasskey.mockReset()
  mockGetPasskey.mockReset()
  mockAutofill.mockReset().mockResolvedValue(null)
  mockPasskeySupported.mockReset().mockReturnValue(true)
  mockIsAuthenticated.mockReset()
  mockIsAuthenticated.mockReturnValue(false)
  localStorageMock = makeStorageMock()
  sessionStorageMock = makeStorageMock()
  vi.stubGlobal('localStorage', localStorageMock)
  vi.stubGlobal('sessionStorage', sessionStorageMock)
})

/** Logs in as a user whose account answers with a two-factor challenge. */
async function loginIntoTwoFactorStep() {
  mockLogin.mockResolvedValueOnce({
    two_factor_required: true,
    challenge_token: 'c'.repeat(64),
  })
  renderLoginPage()
  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  await userEvent.type(screen.getByLabelText('Password'), 'pass')
  await userEvent.click(screen.getByRole('button', { name: 'Login' }))
  await screen.findByRole('heading', { name: 'Two-Factor Authentication' })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

test('redirects into the app when a remembered session is already restored', async () => {
  // main.tsx restores a "Remember Me" session into the ApiClient before render,
  // so a returning user must not be shown the login form (issue #411).
  mockIsAuthenticated.mockReturnValue(true)
  renderLoginPage()
  expect(await screen.findByText('Home')).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'Login' })).not.toBeInTheDocument()
})

test('renders login form with all fields', () => {
  renderLoginPage()
  expect(screen.getByRole('heading', { name: 'Login' })).toBeInTheDocument()
  expect(screen.getByLabelText('Username or Email')).toBeInTheDocument()
  expect(screen.getByLabelText('Password')).toBeInTheDocument()
  expect(screen.getByLabelText('Remember me')).toBeInTheDocument()
})

test('login button is disabled when fields are empty', () => {
  renderLoginPage()
  expect(screen.getByRole('button', { name: 'Login' })).toBeDisabled()
})

test('login button is disabled when only username is filled', async () => {
  renderLoginPage()
  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  expect(screen.getByRole('button', { name: 'Login' })).toBeDisabled()
})

test('login button is enabled when both fields are filled', async () => {
  renderLoginPage()
  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  await userEvent.type(screen.getByLabelText('Password'), 'pass')
  expect(screen.getByRole('button', { name: 'Login' })).toBeEnabled()
})

test('shows error banner on failed login', async () => {
  mockLogin.mockRejectedValueOnce({ message: 'Invalid username or password' })
  renderLoginPage()
  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  await userEvent.type(screen.getByLabelText('Password'), 'wrong')
  await userEvent.click(screen.getByRole('button', { name: 'Login' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Invalid username or password')
})

test('error banner can be dismissed', async () => {
  mockLogin.mockRejectedValueOnce({ message: 'Bad credentials' })
  renderLoginPage()
  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  await userEvent.type(screen.getByLabelText('Password'), 'wrong')
  await userEvent.click(screen.getByRole('button', { name: 'Login' }))
  await screen.findByRole('alert')
  await userEvent.click(screen.getByRole('button', { name: 'Dismiss error' }))
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('navigates to home on successful login', async () => {
  mockLogin.mockResolvedValueOnce({
    session_management_token: 'tok',
    user_id: 'uuid-abc',
    username: 'ada',
  })
  renderLoginPage()
  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  await userEvent.type(screen.getByLabelText('Password'), 'pass')
  await userEvent.click(screen.getByRole('button', { name: 'Login' }))
  expect(await screen.findByText('Home')).toBeInTheDocument()
})

test('stores the session in sessionStorage (ephemeral) when remember me is off', async () => {
  mockLogin.mockResolvedValueOnce({
    session_management_token: 'my-token',
    user_id: 'uuid-xyz',
    username: 'ada',
  })
  renderLoginPage()
  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  await userEvent.type(screen.getByLabelText('Password'), 'pass')
  await userEvent.click(screen.getByRole('button', { name: 'Login' }))
  await screen.findByText('Home')
  // Without remember me the session must not persist across browser restarts.
  expect(sessionStorageMock.setItem).toHaveBeenCalledWith('session_token', 'my-token')
  expect(sessionStorageMock.setItem).toHaveBeenCalledWith('user_id', 'uuid-xyz')
  expect(localStorageMock.setItem).not.toHaveBeenCalledWith('session_token', 'my-token')
})

test('persists the session in localStorage and notes the remembered login when remember me is checked', async () => {
  mockLogin.mockResolvedValueOnce({
    session_management_token: 'tok',
    user_id: 'uuid-xyz',
    username: 'ada',
  })
  renderLoginPage()
  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  await userEvent.type(screen.getByLabelText('Password'), 'pass')
  await userEvent.click(screen.getByLabelText('Remember me'))
  await userEvent.click(screen.getByRole('button', { name: 'Login' }))
  await screen.findByText('Home')
  // Remembered sessions survive browser restarts, so they live in localStorage.
  expect(localStorageMock.setItem).toHaveBeenCalledWith('session_token', 'tok')
  expect(localStorageMock.setItem).toHaveBeenCalledWith('user_id', 'uuid-xyz')
  expect(sessionStorageMock.setItem).not.toHaveBeenCalledWith('session_token', expect.anything())
  expect(localStorageMock.setItem).toHaveBeenCalledWith('remembered', '1')
})

test('does not note a remembered login when remember me is unchecked', async () => {
  mockLogin.mockResolvedValueOnce({
    session_management_token: 'tok',
    user_id: 'uuid-xyz',
    username: 'ada',
  })
  renderLoginPage()
  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  await userEvent.type(screen.getByLabelText('Password'), 'pass')
  await userEvent.click(screen.getByRole('button', { name: 'Login' }))
  await screen.findByText('Home')
  expect(localStorageMock.setItem).not.toHaveBeenCalledWith('remembered', expect.anything())
  expect(localStorageMock.removeItem).toHaveBeenCalledWith('remembered')
})

test('Forgot Password link navigates to /request-reset', async () => {
  renderLoginPage()
  await userEvent.click(screen.getByRole('button', { name: 'Forgot Password?' }))
  expect(screen.getByText('Reset page')).toBeInTheDocument()
})

test('shows suspension message when login fails with account_banned', async () => {
  const { ACCOUNT_BANNED, ACCOUNT_SUSPENDED_MESSAGE, ApiError } = await import('../api/client')
  mockLogin.mockRejectedValue(new ApiError(403, ACCOUNT_BANNED))
  renderLoginPage()

  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  await userEvent.type(screen.getByLabelText('Password'), 'pass')
  await userEvent.click(screen.getByRole('button', { name: 'Login' }))

  expect(await screen.findByText(ACCOUNT_SUSPENDED_MESSAGE)).toBeInTheDocument()
})

test('shows verify-your-email message when login fails with email_not_verified', async () => {
  const { EMAIL_NOT_VERIFIED, EMAIL_NOT_VERIFIED_MESSAGE, ApiError } = await import('../api/client')
  mockLogin.mockRejectedValue(new ApiError(403, EMAIL_NOT_VERIFIED))
  renderLoginPage()

  await userEvent.type(screen.getByLabelText('Username or Email'), 'ada')
  await userEvent.type(screen.getByLabelText('Password'), 'pass')
  await userEvent.click(screen.getByRole('button', { name: 'Login' }))

  expect(await screen.findByText(EMAIL_NOT_VERIFIED_MESSAGE)).toBeInTheDocument()
})

test('shows suspension message when redirected with the suspended flag', async () => {
  const { ACCOUNT_SUSPENDED_MESSAGE } = await import('../api/client')
  render(
    <MemoryRouter initialEntries={['/login?suspended=1']}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
      </Routes>
    </MemoryRouter>,
  )

  expect(screen.getByText(ACCOUNT_SUSPENDED_MESSAGE)).toBeInTheDocument()
})

test('shows verify-your-email message when redirected with the verify_email flag', async () => {
  const { EMAIL_NOT_VERIFIED_MESSAGE } = await import('../api/client')
  render(
    <MemoryRouter initialEntries={['/login?verify_email=1']}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
      </Routes>
    </MemoryRouter>,
  )

  expect(screen.getByText(EMAIL_NOT_VERIFIED_MESSAGE)).toBeInTheDocument()
})

test('says the session ended when redirected with the signed_out flag', async () => {
  const { SIGNED_OUT_MESSAGE } = await import('../api/client')
  render(
    <MemoryRouter initialEntries={['/login?signed_out=1']}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
      </Routes>
    </MemoryRouter>,
  )

  expect(screen.getByText(SIGNED_OUT_MESSAGE)).toBeInTheDocument()
})

test('a two-factor challenge swaps the form for the code step', async () => {
  await loginIntoTwoFactorStep()

  expect(screen.getByLabelText('Authenticator Code')).toBeInTheDocument()
  expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
  // No session was persisted from the challenge response.
  expect(sessionStorageMock.setItem).not.toHaveBeenCalled()
  expect(localStorageMock.setItem).not.toHaveBeenCalled()
})

test('verify is disabled until the code is six digits', async () => {
  await loginIntoTwoFactorStep()

  await userEvent.type(screen.getByLabelText('Authenticator Code'), '123')
  expect(screen.getByRole('button', { name: 'Verify' })).toBeDisabled()
  await userEvent.type(screen.getByLabelText('Authenticator Code'), '456')
  expect(screen.getByRole('button', { name: 'Verify' })).toBeEnabled()
})

test('a valid authenticator code completes the login', async () => {
  await loginIntoTwoFactorStep()
  mockLoginWithTwoFactor.mockResolvedValueOnce({
    session_management_token: 'tok',
    user_id: 'uuid-abc',
    username: 'ada',
  })

  await userEvent.type(screen.getByLabelText('Authenticator Code'), '123456')
  await userEvent.click(screen.getByRole('button', { name: 'Verify' }))

  expect(await screen.findByText('Home')).toBeInTheDocument()
  expect(mockLoginWithTwoFactor).toHaveBeenCalledWith({
    challenge_token: 'c'.repeat(64),
    totp_code: '123456',
  })
  expect(sessionStorageMock.setItem).toHaveBeenCalledWith('session_token', 'tok')
})

test('the recovery-code toggle switches the input and sends recovery_code', async () => {
  await loginIntoTwoFactorStep()
  mockLoginWithTwoFactor.mockResolvedValueOnce({
    session_management_token: 'tok',
    user_id: 'uuid-abc',
    username: 'ada',
  })

  await userEvent.click(screen.getByRole('button', { name: 'Use a recovery code instead' }))
  await userEvent.type(screen.getByLabelText('Recovery Code'), 'ABCDEF0123')
  await userEvent.click(screen.getByRole('button', { name: 'Verify' }))

  await screen.findByText('Home')
  // Recovery codes are sent lowercased to match the backend pattern.
  expect(mockLoginWithTwoFactor).toHaveBeenCalledWith({
    challenge_token: 'c'.repeat(64),
    recovery_code: 'abcdef0123',
  })
})

test('a wrong code shows the backend error and stays on the code step', async () => {
  await loginIntoTwoFactorStep()
  const { ApiError } = await import('../api/client')
  mockLoginWithTwoFactor.mockRejectedValueOnce(new ApiError(400, 'Invalid two-factor code'))

  await userEvent.type(screen.getByLabelText('Authenticator Code'), '000000')
  await userEvent.click(screen.getByRole('button', { name: 'Verify' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Invalid two-factor code')
  expect(screen.getByLabelText('Authenticator Code')).toBeInTheDocument()
})

test('an expired challenge returns to the login form with an explanation', async () => {
  await loginIntoTwoFactorStep()
  const { ApiError, INVALID_TWO_FACTOR_CHALLENGE } = await import('../api/client')
  mockLoginWithTwoFactor.mockRejectedValueOnce(new ApiError(400, INVALID_TWO_FACTOR_CHALLENGE))

  await userEvent.type(screen.getByLabelText('Authenticator Code'), '123456')
  await userEvent.click(screen.getByRole('button', { name: 'Verify' }))

  expect(await screen.findByRole('heading', { name: 'Login' })).toBeInTheDocument()
  expect(screen.getByRole('alert')).toHaveTextContent('Your login expired. Please sign in again.')
})

test('back from the code step returns to the login form', async () => {
  await loginIntoTwoFactorStep()

  await userEvent.click(screen.getByRole('button', { name: 'Back to login' }))

  expect(screen.getByRole('heading', { name: 'Login' })).toBeInTheDocument()
  expect(screen.getByLabelText('Password')).toBeInTheDocument()
})

// ---------------------------------------------------------------------------
// Google sign-in (issue #10)
// ---------------------------------------------------------------------------

test('a Google credential is exchanged for a session and enters the app', async () => {
  mockLoginWithGoogle.mockResolvedValueOnce({
    session_management_token: 'google-token',
    user_id: 'u1',
    username: 'hopefulperson',
    created_account: true,
    membership_number: 7,
  })
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))

  await screen.findByText('Home')
  expect(mockLoginWithGoogle).toHaveBeenCalledWith({
    id_token: 'a.google.token',
    remember_me: false,
  })
  expect(sessionStorageMock.setItem).toHaveBeenCalledWith('session_token', 'google-token')
  // This sign-in created the account, so the opening tutorial is due (#589).
  expect(localStorageMock.setItem).toHaveBeenCalledWith('tutorial_pending:u1', '1')
})

test('Google sign-in honours the Remember Me toggle', async () => {
  mockLoginWithGoogle.mockResolvedValueOnce({
    session_management_token: 'google-token',
    user_id: 'u1',
    username: 'hopefulperson',
  })
  renderLoginPage()

  await userEvent.click(screen.getByLabelText('Remember me'))
  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))

  await screen.findByText('Home')
  expect(mockLoginWithGoogle).toHaveBeenCalledWith({
    id_token: 'a.google.token',
    remember_me: true,
  })
  expect(localStorageMock.setItem).toHaveBeenCalledWith('session_token', 'google-token')
  // An existing member is not offered it.
  expect(localStorageMock.setItem).not.toHaveBeenCalledWith('tutorial_pending:u1', '1')
})

test('a 2FA-enrolled account signing in with Google still has to enter a code', async () => {
  mockLoginWithGoogle.mockResolvedValueOnce({
    two_factor_required: true,
    challenge_token: 'c'.repeat(64),
  })
  mockLoginWithTwoFactor.mockResolvedValueOnce({
    session_management_token: 'after-2fa',
    user_id: 'u1',
    username: 'ada',
  })
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))
  await screen.findByRole('heading', { name: 'Two-Factor Authentication' })

  await userEvent.type(screen.getByLabelText('Authenticator Code'), '123456')
  await userEvent.click(screen.getByRole('button', { name: 'Verify' }))

  await screen.findByText('Home')
  expect(mockLoginWithTwoFactor).toHaveBeenCalledWith({
    challenge_token: 'c'.repeat(64),
    totp_code: '123456',
  })
})

test('a banned account gets the suspension message, not a raw error code', async () => {
  const { ApiError, ACCOUNT_BANNED, ACCOUNT_SUSPENDED_MESSAGE } = await import('../api/client')
  mockLoginWithGoogle.mockRejectedValueOnce(new ApiError(403, ACCOUNT_BANNED))
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))

  expect(await screen.findByRole('alert')).toHaveTextContent(ACCOUNT_SUSPENDED_MESSAGE)
})

test('a failed Google sign-in shows copy, not the raw error code', async () => {
  const { ApiError, INVALID_GOOGLE_TOKEN, GOOGLE_SIGN_IN_FAILED_MESSAGE } = await import(
    '../api/client'
  )
  mockLoginWithGoogle.mockRejectedValueOnce(new ApiError(401, INVALID_GOOGLE_TOKEN))
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))

  expect(await screen.findByRole('alert')).toHaveTextContent(GOOGLE_SIGN_IN_FAILED_MESSAGE)
  expect(screen.getByLabelText('Password')).not.toBeDisabled()
})

test('an ambiguous email points the user at their password instead', async () => {
  const { ApiError, GOOGLE_EMAIL_AMBIGUOUS, GOOGLE_EMAIL_AMBIGUOUS_MESSAGE } = await import(
    '../api/client'
  )
  mockLoginWithGoogle.mockRejectedValueOnce(new ApiError(409, GOOGLE_EMAIL_AMBIGUOUS))
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))

  expect(await screen.findByRole('alert')).toHaveTextContent(GOOGLE_EMAIL_AMBIGUOUS_MESSAGE)
})

test('an unmapped failure keeps its own readable message', async () => {
  // A transport failure already carries friendly wording; the code map must not
  // flatten it into the generic Google copy.
  const { ApiError } = await import('../api/client')
  mockLoginWithGoogle.mockRejectedValueOnce(new ApiError(0, 'Network error. Please try again.'))
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Network error. Please try again.')
})

// ---------------------------------------------------------------------------
// Consent before a Google sign-in creates an account
// ---------------------------------------------------------------------------

async function rejectWithPolicyAcceptanceRequired() {
  const { ApiError, POLICY_ACCEPTANCE_REQUIRED } = await import('../api/client')
  // Answers on a later tick, like a real request: by then the page has
  // re-rendered with the request in flight and hidden the Google button.
  mockLoginWithGoogle.mockImplementationOnce(
    () =>
      new Promise((_, reject) =>
        setTimeout(() => reject(new ApiError(403, POLICY_ACCEPTANCE_REQUIRED)), 0),
      ),
  )
}

test('an existing member signing in with Google is never asked to consent', async () => {
  mockLoginWithGoogle.mockResolvedValueOnce({
    session_management_token: 'google-token',
    user_id: 'u1',
    username: 'hopefulperson',
    created_account: false,
  })
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))

  await screen.findByText('Home')
  expect(mockLoginWithGoogle).toHaveBeenCalledTimes(1)
  expect(mockLoginWithGoogle.mock.calls[0][0]).not.toHaveProperty('accepted_policies')
})

test('a Google sign-in that would create an account asks for consent first', async () => {
  await rejectWithPolicyAcceptanceRequired()
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))

  const dialog = await screen.findByRole('dialog', { name: 'Create your account' })
  expect(dialog).toHaveTextContent('Privacy Policy')
  expect(screen.getByRole('button', { name: 'Read Terms of Service' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Read Privacy Policy' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Agree and create account' })).toBeDisabled()
  // The refusal is a question for the user, not an error to show.
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  expect(sessionStorageMock.setItem).not.toHaveBeenCalledWith('session_token', expect.anything())
})

test('agreeing retries the same Google credential with consent and enters the app', async () => {
  await rejectWithPolicyAcceptanceRequired()
  mockLoginWithGoogle.mockResolvedValueOnce({
    session_management_token: 'google-token',
    user_id: 'u1',
    username: 'hopefulperson',
    created_account: true,
    membership_number: 7,
  })
  renderLoginPage()

  await userEvent.click(screen.getByLabelText('Remember me'))
  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree and create account' }))

  await screen.findByText('Home')
  expect(mockLoginWithGoogle).toHaveBeenNthCalledWith(1, {
    id_token: 'a.google.token',
    remember_me: true,
  })
  expect(mockLoginWithGoogle).toHaveBeenNthCalledWith(2, {
    id_token: 'a.google.token',
    remember_me: true,
    accepted_policies: true,
    policy_version: POLICY_VERSION,
  })
  expect(localStorageMock.setItem).toHaveBeenCalledWith('session_token', 'google-token')
})

test('agreeing in the consent modal also answers the re-accept prompt', async () => {
  // The user has just agreed to the policy, so landing in the app mustn't ask
  // again straight away (issue #620).
  resetPrivacyPolicyAcceptance()
  await rejectWithPolicyAcceptanceRequired()
  mockLoginWithGoogle.mockResolvedValueOnce({
    session_management_token: 'google-token',
    user_id: 'u1',
    username: 'hopefulperson',
    created_account: true,
  })
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree and create account' }))

  await screen.findByText('Home')
  expect(hasAcceptedPrivacyPolicy()).toBe(true)
  resetPrivacyPolicyAcceptance()
})

test('an existing member signing in with Google is still asked to re-accept', async () => {
  resetPrivacyPolicyAcceptance()
  mockLoginWithGoogle.mockResolvedValueOnce({
    session_management_token: 'google-token',
    user_id: 'u1',
    username: 'hopefulperson',
    created_account: false,
  })
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))

  await screen.findByText('Home')
  expect(hasAcceptedPrivacyPolicy()).toBe(false)
})

test('cancelling the consent modal creates nothing and stays on the login page', async () => {
  await rejectWithPolicyAcceptanceRequired()
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Cancel' }))

  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(mockLoginWithGoogle).toHaveBeenCalledTimes(1)
  expect(screen.getByRole('heading', { name: 'Login' })).toBeInTheDocument()
  expect(screen.getByLabelText('Password')).not.toBeDisabled()
})

test('Escape declines the consent modal', async () => {
  await rejectWithPolicyAcceptanceRequired()
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))
  await screen.findByRole('dialog', { name: 'Create your account' })
  await userEvent.keyboard('{Escape}')

  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(mockLoginWithGoogle).toHaveBeenCalledTimes(1)
})

test('a refusal after consenting is shown like any other Google failure', async () => {
  const { ApiError, ACCOUNT_BANNED, ACCOUNT_SUSPENDED_MESSAGE } = await import('../api/client')
  await rejectWithPolicyAcceptanceRequired()
  mockLoginWithGoogle.mockRejectedValueOnce(new ApiError(403, ACCOUNT_BANNED))
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree and create account' }))

  expect(await screen.findByRole('alert')).toHaveTextContent(ACCOUNT_SUSPENDED_MESSAGE)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

test('the login form behind the consent modal is inert until it closes', async () => {
  await rejectWithPolicyAcceptanceRequired()
  renderLoginPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign in with Google' }))
  await screen.findByRole('dialog', { name: 'Create your account' })

  // Keyboard focus can't escape to the hidden Back button or login fields.
  expect(screen.getByLabelText('Password').closest('.auth-card')).toHaveAttribute('inert')

  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(screen.getByLabelText('Password').closest('.auth-card')).not.toHaveAttribute('inert')
})

test('Escape hands focus back to the Google button too', async () => {
  await rejectWithPolicyAcceptanceRequired()
  renderLoginPage()

  const googleButton = screen.getByRole('button', { name: 'Sign in with Google' })
  await userEvent.click(googleButton)
  await screen.findByRole('dialog', { name: 'Create your account' })
  await userEvent.keyboard('{Escape}')

  expect(googleButton).toHaveFocus()
})

test('closing the consent modal hands focus back to the Google button', async () => {
  await rejectWithPolicyAcceptanceRequired()
  renderLoginPage()

  const googleButton = screen.getByRole('button', { name: 'Sign in with Google' })
  await userEvent.click(googleButton)
  // The dialog takes focus while it is up...
  expect(await screen.findByRole('button', { name: 'Read Terms of Service' })).toHaveFocus()

  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  // ...and returns it to where the user was.
  expect(googleButton).toHaveFocus()
})

const PASSKEY = { id: 'cred', rawId: 'cred', type: 'public-key', response: { clientDataJSON: 'x' } }
const PASSKEY_SESSION = { session_management_token: 'tok', user_id: 'u1', username: 'ada' }

test('signs in with a passkey, honouring Remember Me (issue #694)', async () => {
  mockGetPasskey.mockResolvedValue(PASSKEY)
  mockLoginWithPasskey.mockResolvedValue(PASSKEY_SESSION)
  renderLoginPage()
  await userEvent.click(screen.getByLabelText('Remember me'))
  await userEvent.click(screen.getByRole('button', { name: 'Sign in with a passkey' }))
  expect(await screen.findByText('Home')).toBeInTheDocument()
  expect(mockGetPasskey).toHaveBeenCalledWith({ challenge: 'c' })
  expect(mockLoginWithPasskey).toHaveBeenCalledWith({ credential: PASSKEY, remember_me: true })
})

test.each([
  ['cancelled', new PasskeyCancelledError()],
  ['refused', new Error('invalid_passkey')],
])('the passkey button keeps the focus when sign-in is %s', async (_, error) => {
  let fail: (error: Error) => void = () => {}
  mockGetPasskey.mockReturnValue(new Promise((_, reject) => { fail = reject }))
  renderLoginPage()
  const button = screen.getByRole('button', { name: 'Sign in with a passkey' })
  await userEvent.click(button)
  await waitFor(() => expect(mockGetPasskey).toHaveBeenCalledOnce())
  expect(button).toHaveAttribute('aria-disabled', 'true')
  await userEvent.click(button)
  expect(mockPasskeyOptions).toHaveBeenCalledOnce()

  fail(error)
  await waitFor(() => expect(button).toHaveAttribute('aria-disabled', 'false'))
  expect(button).toBeInTheDocument()
  expect(button).toHaveFocus()
})

test('closing the passkey prompt is not an error', async () => {
  mockGetPasskey.mockRejectedValue(new PasskeyCancelledError())
  renderLoginPage()
  await userEvent.click(screen.getByRole('button', { name: 'Sign in with a passkey' }))
  expect(await screen.findByRole('button', { name: 'Sign in with a passkey' })).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  expect(mockLoginWithPasskey).not.toHaveBeenCalled()
})

test.each([
  ['invalid_passkey', /That passkey didn't work/],
  ['account_banned', /suspended/],
  ['email_not_verified', /verify your email/],
])('a refused passkey explains itself: %s', async (code, copy) => {
  mockGetPasskey.mockResolvedValue(PASSKEY)
  mockLoginWithPasskey.mockRejectedValue(new Error(code))
  renderLoginPage()
  await userEvent.click(screen.getByRole('button', { name: 'Sign in with a passkey' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(copy)
})

test('a passkey picked from autofill signs in with the current Remember Me', async () => {
  let pick: (credential: typeof PASSKEY) => void = () => {}
  mockAutofill.mockImplementation(() => new Promise(resolve => (pick = resolve)))
  mockLoginWithPasskey.mockResolvedValue(PASSKEY_SESSION)
  renderLoginPage()
  expect(screen.getByLabelText('Username or Email')).toHaveAttribute('autocomplete', 'username webauthn')
  await userEvent.click(screen.getByLabelText('Remember me'))
  pick(PASSKEY)
  expect(await screen.findByText('Home')).toBeInTheDocument()
  expect(mockLoginWithPasskey).toHaveBeenCalledWith({ credential: PASSKEY, remember_me: true })
})

test('autofill makes way for the button and comes back afterwards', async () => {
  mockAutofill.mockImplementation(() => new Promise(() => {}))
  mockGetPasskey.mockImplementation(async () => {
    expect(mockAutofill.mock.calls[0][1].aborted).toBe(true)
    throw new PasskeyCancelledError()
  })
  renderLoginPage()
  await userEvent.click(screen.getByRole('button', { name: 'Sign in with a passkey' }))
  await vi.waitFor(() => expect(mockAutofill).toHaveBeenCalledTimes(2))
  expect(mockGetPasskey).toHaveBeenCalled()
  expect(mockAutofill.mock.calls[1][1].aborted).toBe(false)
})

test('no passkey button where the browser has no passkeys', () => {
  mockPasskeySupported.mockReturnValue(false)
  renderLoginPage()
  expect(screen.queryByRole('button', { name: 'Sign in with a passkey' })).not.toBeInTheDocument()
})
