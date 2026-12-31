import { render, screen,fireEvent} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router'
import { vi, beforeEach, afterEach } from 'vitest'
import RegisterPage from './RegisterPage'
import {
  hasAcceptedPrivacyPolicy,
  resetPrivacyPolicyAcceptance,
} from '../auth/privacyPolicyConsent'
import { POLICY_VERSION } from '../privacyPolicy'
import { readBothPolicies } from '../test/readBothPolicies'

vi.mock('../api/client', () => ({
  apiClient: {
    register: vi.fn(),
    loginWithGoogle: vi.fn(),
    setToken: vi.fn(),
    getInterestOptions: vi.fn(),
  },
}))

// The Google button is Google's own iframe, drawn by a script we never load in
// tests. Stub it down to a plain button handing back a canned credential.
vi.mock('../components/GoogleSignInButton', () => ({
  default: ({ onCredential }: { onCredential: (idToken: string) => void }) => (
    <button type="button" onClick={() => onCredential('a.google.token')}>
      Sign up with Google
    </button>
  ),
}))

import { apiClient } from '../api/client'
const mockRegister = vi.mocked(apiClient.register)
const mockLoginWithGoogle = vi.mocked(apiClient.loginWithGoogle)
const mockGetInterestOptions = vi.mocked(apiClient.getInterestOptions)

// Credentials that satisfy the backend patterns mirrored on the client:
// username = ^\w{10,150}$, password requires upper/lower/digit/special/no-space.
const VALID_USERNAME = 'adalovelace'
const VALID_PASSWORD = 'StrongPass1-'

function renderRegisterPage() {
  return render(
    <MemoryRouter initialEntries={['/register']}>
      <Routes>
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/" element={<div> Landing</div>}/>
        <Route path="/home" element={<div>Home</div>} />
        <Route path="/check-email" element={<div>Check Email</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

async function fillValidForm() {
  await userEvent.type(screen.getByLabelText('Username'), VALID_USERNAME)
  await userEvent.type(screen.getByLabelText('Email'), 'ada@example.com')
  await userEvent.type(screen.getByLabelText('Date of Birth'), '1990-01-01')
  await userEvent.type(screen.getByLabelText('Password'), VALID_PASSWORD)
  await userEvent.type(screen.getByLabelText('Confirm Password'), VALID_PASSWORD)
}

let localStorageMock: { setItem: ReturnType<typeof vi.fn>; getItem: ReturnType<typeof vi.fn>; removeItem: ReturnType<typeof vi.fn>; clear: ReturnType<typeof vi.fn> }
let sessionStorageMock: typeof localStorageMock

beforeEach(() => {
  mockRegister.mockReset()
  mockLoginWithGoogle.mockReset()
  mockGetInterestOptions.mockReset().mockResolvedValue({
    options: [
      { slug: 'nature', name: 'Nature' },
      { slug: 'music', name: 'Music' },
    ],
  })
  vi.mocked(apiClient.setToken).mockReset()
  localStorageMock = { setItem: vi.fn(), getItem: vi.fn(), removeItem: vi.fn(), clear: vi.fn() }
  sessionStorageMock = { setItem: vi.fn(), getItem: vi.fn(), removeItem: vi.fn(), clear: vi.fn() }
  vi.stubGlobal('localStorage', localStorageMock)
  vi.stubGlobal('sessionStorage', sessionStorageMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

test('renders all registration fields', () => {
  renderRegisterPage()
  expect(screen.getByRole('heading', { name: 'Create Account' })).toBeInTheDocument()
  expect(screen.getByLabelText('Username')).toBeInTheDocument()
  expect(screen.getByLabelText('Email')).toBeInTheDocument()
  expect(screen.getByLabelText('Date of Birth')).toBeInTheDocument()
  expect(screen.getByLabelText('Password')).toBeInTheDocument()
  expect(screen.getByLabelText('Confirm Password')).toBeInTheDocument()
})

test('shows the terms and privacy links, opened in a new tab', () => {
  renderRegisterPage()
  const terms = screen.getByRole('link', { name: 'Terms of Service' })
  expect(terms).toHaveAttribute('href', '/terms-of-service')
  // A new tab so reading the terms doesn't discard a half-filled form or a
  // Google credential waiting on the consent modal (issue #493).
  expect(terms).toHaveAttribute('target', '_blank')
  // ...which means the opened tab must not get a handle on this one.
  expect(terms).toHaveAttribute('rel', 'noopener noreferrer')
  const privacy = screen.getByRole('link', { name: 'Privacy Policy' })
  expect(privacy).toHaveAttribute('href', '/privacy-policy')
  expect(privacy).toHaveAttribute('target', '_blank')
  expect(privacy).toHaveAttribute('rel', 'noopener noreferrer')
})

test('register button is disabled when form is incomplete', () => {
  renderRegisterPage()
  expect(screen.getByRole('button', { name: 'Register' })).toBeDisabled()
})

test('username hints appear when username is typed', async () => {
  renderRegisterPage()
  await userEvent.type(screen.getByLabelText('Username'), 'ab')
  expect(screen.getByText('Between 10 and 150 characters')).toBeInTheDocument()
  expect(screen.getByText('Letters, numbers, and underscores only')).toBeInTheDocument()
})

test('username hint marks length as met when username is long enough', async () => {
  renderRegisterPage()
  await userEvent.type(screen.getByLabelText('Username'), VALID_USERNAME)
  const hints = screen.getAllByRole('listitem')
  const lengthHint = hints.find(h => h.textContent?.includes('Between 10 and 150 characters'))
  expect(lengthHint).toHaveClass('auth-hint--met')
})

test('password hints appear when password is typed', async () => {
  renderRegisterPage()
  await userEvent.type(screen.getByLabelText('Password'), 'p')
  expect(screen.getByText('At least 8 characters')).toBeInTheDocument()
  expect(screen.getByText('At least one number')).toBeInTheDocument()
  expect(screen.getByText('At least one lowercase letter')).toBeInTheDocument()
  expect(screen.getByText('At least one uppercase letter')).toBeInTheDocument()
  expect(screen.getByText('Adding special characters (like ! @ # $ % ^ & * - _) is suggested')).toBeInTheDocument()
  expect(screen.getByText('No spaces')).toBeInTheDocument()
})

test('special-character suggestion is neutral (optional) until a special char is present', async () => {
  renderRegisterPage()
  const suggestionText = 'Adding special characters (like ! @ # $ % ^ & * - _) is suggested'

  // No special character yet: advisory, not a failed requirement.
  await userEvent.type(screen.getByLabelText('Password'), 'StrongPass1')
  let suggestion = screen.getAllByRole('listitem').find(h => h.textContent === suggestionText)
  expect(suggestion).toHaveClass('auth-hint--optional')
  expect(suggestion).toHaveAttribute('aria-label', `${suggestionText}: optional`)

  // Add a special character: now shown as met.
  await userEvent.type(screen.getByLabelText('Password'), '!')
  suggestion = screen.getAllByRole('listitem').find(h => h.textContent === suggestionText)
  expect(suggestion).toHaveClass('auth-hint--met')
  expect(suggestion).toHaveAttribute('aria-label', `${suggestionText}: met`)
})

test('shows password mismatch warning in real time', async () => {
  renderRegisterPage()
  await userEvent.type(screen.getByLabelText('Password'), 'pass1')
  await userEvent.type(screen.getByLabelText('Confirm Password'), 'pass2')
  expect(screen.getByText('Passwords do not match.')).toBeInTheDocument()
})

test('no mismatch warning when confirm password is empty', () => {
  renderRegisterPage()
  expect(screen.queryByText('Passwords do not match.')).not.toBeInTheDocument()
})

test('register button stays disabled when password fails requirements', async () => {
  renderRegisterPage()
  await userEvent.type(screen.getByLabelText('Username'), VALID_USERNAME)
  await userEvent.type(screen.getByLabelText('Email'), 'ada@example.com')
  await userEvent.type(screen.getByLabelText('Date of Birth'), '1990-01-01')
  // weak password: no uppercase/number/special
  await userEvent.type(screen.getByLabelText('Password'), 'lowercase')
  await userEvent.type(screen.getByLabelText('Confirm Password'), 'lowercase')
  expect(screen.getByRole('button', { name: 'Register' })).toBeDisabled()
})

test('register button stays disabled when username is too short', async () => {
  renderRegisterPage()
  await userEvent.type(screen.getByLabelText('Username'), 'short')
  await userEvent.type(screen.getByLabelText('Email'), 'ada@example.com')
  await userEvent.type(screen.getByLabelText('Date of Birth'), '1990-01-01')
  await userEvent.type(screen.getByLabelText('Password'), VALID_PASSWORD)
  await userEvent.type(screen.getByLabelText('Confirm Password'), VALID_PASSWORD)
  expect(screen.getByRole('button', { name: 'Register' })).toBeDisabled()
})

test('register button stays disabled when username exceeds 150 characters', async () => {
  renderRegisterPage()
  // 151 is past the username column's max_length; the old 500 bound let
  // 151-500 through to a database failure.
  fireEvent.change(screen.getByLabelText('Username'), {
  target: { value: 'a'.repeat(151) },
})
  await userEvent.type(screen.getByLabelText('Email'), 'ada@example.com')
  await userEvent.type(screen.getByLabelText('Date of Birth'), '1990-01-01')
  await userEvent.type(screen.getByLabelText('Password'), VALID_PASSWORD)
  await userEvent.type(screen.getByLabelText('Confirm Password'), VALID_PASSWORD)
  const hints = screen.getAllByRole('listitem')
  const lengthHint = hints.find(h => h.textContent?.includes('Between 10 and 150 characters'))
  expect(lengthHint).toHaveClass('auth-hint--unmet')
  expect(screen.getByRole('button', { name: 'Register' })).toBeDisabled()
})

test('register button enabled when form is fully valid', async () => {
  renderRegisterPage()
  await fillValidForm()
  expect(screen.getByRole('button', { name: 'Register' })).toBeEnabled()
})

test('clicking Register opens the terms and privacy policy modal', async () => {
  renderRegisterPage()
  await fillValidForm()
  await userEvent.click(screen.getByRole('button', { name: 'Register' }))
  expect(screen.getByRole('dialog', { name: 'Terms and Privacy Policy' })).toBeInTheDocument()
  // Agreeing waits until both have been read (issue #632).
  expect(screen.getByRole('button', { name: 'Agree' })).toBeDisabled()
  await readBothPolicies()
  expect(screen.getByRole('button', { name: 'Agree' })).toBeEnabled()
})

test('Cancel button closes the terms and privacy policy modal', async () => {
  renderRegisterPage()
  await fillValidForm()
  await userEvent.click(screen.getByRole('button', { name: 'Register' }))
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

test('Escape key closes the terms and privacy policy modal', async () => {
  renderRegisterPage()
  await fillValidForm()
  await userEvent.click(screen.getByRole('button', { name: 'Register' }))
  await userEvent.keyboard('{Escape}')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

test('shows error banner on failed registration', async () => {
  mockRegister.mockRejectedValueOnce({ message: 'Username already taken' })
  renderRegisterPage()
  await fillValidForm()
  await userEvent.click(screen.getByRole('button', { name: 'Register' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Username already taken')
})

test('greets the new member with their join number, then navigates to check-email', async () => {
  mockRegister.mockResolvedValueOnce({
    session_management_token: 'tok',
    user_id: 'uuid-abc',
    username: VALID_USERNAME,
    membership_number: 42,
  })
  renderRegisterPage()
  await fillValidForm()
  await userEvent.click(screen.getByRole('button', { name: 'Register' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree' }))

  // The "You're member #n!" welcome greets them before they leave the page (#198).
  const welcome = await screen.findByRole('dialog', { name: /Welcome to Vibes/ })
  expect(welcome).toHaveTextContent("You're member #42!")
  // Nothing is navigated until they acknowledge the greeting.
  expect(screen.queryByText('Check Email')).not.toBeInTheDocument()
  // The session is dropped immediately — not deferred to Continue — so a reload
  // while the modal is open can't restore a stale session (main.tsx).
  expect(vi.mocked(apiClient.setToken)).toHaveBeenCalledWith(null)
  expect(localStorageMock.removeItem).toHaveBeenCalledWith('session_token')
  expect(sessionStorageMock.removeItem).toHaveBeenCalledWith('session_token')
  expect(localStorageMock.removeItem).toHaveBeenCalledWith('remembered')
  expect(localStorageMock.removeItem).toHaveBeenCalledWith('series_identifier')
  expect(localStorageMock.removeItem).toHaveBeenCalledWith('login_cookie_token')
  // Remembered for their first visit to /home, after verifying (issue #589).
  expect(localStorageMock.setItem).toHaveBeenCalledWith('tutorial_pending:uuid-abc', '1')

  await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
  expect(await screen.findByText('Check Email')).toBeInTheDocument()
})

test('includes picked interests in the register call', async () => {
  mockRegister.mockResolvedValueOnce({
    session_management_token: 'tok',
    user_id: 'uuid-abc',
    username: VALID_USERNAME,
    membership_number: 1,
  })
  renderRegisterPage()
  await fillValidForm()
  // The preset chips load asynchronously from getInterestOptions.
  await userEvent.click(await screen.findByRole('button', { name: 'Nature' }))
  await userEvent.type(screen.getByRole('textbox', { name: 'Add your own' }), 'jazz')
  await userEvent.click(screen.getByRole('button', { name: 'Add' }))
  await userEvent.click(screen.getByRole('button', { name: 'Register' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree' }))

  expect(mockRegister).toHaveBeenCalledWith(
    expect.objectContaining({
      interest_categories: ['nature'],
      interest_freeform: ['jazz'],
      accepted_policies: true,
      policy_version: POLICY_VERSION,
    }),
  )
})

test('Escape dismisses the welcome modal and continues to check-email', async () => {
  mockRegister.mockResolvedValueOnce({
    session_management_token: 'tok',
    user_id: 'uuid-abc',
    username: VALID_USERNAME,
    membership_number: 42,
  })
  renderRegisterPage()
  await fillValidForm()
  await userEvent.click(screen.getByRole('button', { name: 'Register' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree' }))

  await screen.findByRole('dialog', { name: /Welcome to Vibes/ })
  await userEvent.keyboard('{Escape}')
  expect(await screen.findByText('Check Email')).toBeInTheDocument()
})

test('welcome greeting still appears (without a number) when none was assigned', async () => {
  mockRegister.mockResolvedValueOnce({
    session_management_token: 'tok',
    user_id: 'uuid-abc',
    username: VALID_USERNAME,
    membership_number: null,
  })
  renderRegisterPage()
  await fillValidForm()
  await userEvent.click(screen.getByRole('button', { name: 'Register' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree' }))

  const welcome = await screen.findByRole('dialog', { name: /Welcome to Vibes/ })
  expect(welcome).toHaveTextContent("You're all set!")
  expect(welcome).not.toHaveTextContent('member #')

  await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
  expect(await screen.findByText('Check Email')).toBeInTheDocument()
})

// ---------------------------------------------------------------------------
// Google sign-up (issue #10)
// ---------------------------------------------------------------------------

test('a Google credential still has to pass the privacy policy gate', async () => {
  renderRegisterPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign up with Google' }))

  // Accepting the policy is a condition of creating an account, and Google's
  // button can't be made to ask for it first — so it is asked afterwards.
  expect(screen.getByRole('dialog', { name: 'Terms and Privacy Policy' })).toBeInTheDocument()
  expect(mockLoginWithGoogle).not.toHaveBeenCalled()
})

test('declining the privacy policy discards the Google credential', async () => {
  renderRegisterPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign up with Google' }))
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))

  expect(mockLoginWithGoogle).not.toHaveBeenCalled()
})

test('accepting the policy creates the account and greets the new member', async () => {
  mockLoginWithGoogle.mockResolvedValueOnce({
    session_management_token: 'google-token',
    user_id: 'u1',
    username: 'hopefulperson',
    created_account: true,
    membership_number: 7,
  })
  renderRegisterPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign up with Google' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree' }))

  // The modal's Agree is the consent the backend requires before creating it.
  expect(mockLoginWithGoogle).toHaveBeenCalledWith({
    id_token: 'a.google.token',
    accepted_policies: true,
    policy_version: POLICY_VERSION,
  })
  expect(await screen.findByText(/You're member #7!/)).toBeInTheDocument()
  // Google has already verified the address, so there is no inbox to visit.
  expect(screen.queryByText(/Check your email/)).not.toBeInTheDocument()
})

test('a Google sign-up goes straight into the app, not to the check-email page', async () => {
  mockLoginWithGoogle.mockResolvedValueOnce({
    session_management_token: 'google-token',
    user_id: 'u1',
    username: 'hopefulperson',
    created_account: true,
  })
  renderRegisterPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign up with Google' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Continue' }))

  expect(screen.getByText('Home')).toBeInTheDocument()
  // The session is kept, unlike the password path which clears it pending
  // email verification.
  expect(sessionStorageMock.setItem).toHaveBeenCalledWith('session_token', 'google-token')
  // A brand-new member is offered the opening tutorial (issue #589).
  expect(localStorageMock.setItem).toHaveBeenCalledWith('tutorial_pending:u1', '1')
})

test('an existing member who uses the Google sign-up button is not offered the tutorial', async () => {
  mockLoginWithGoogle.mockResolvedValueOnce({
    session_management_token: 'google-token',
    user_id: 'u1',
    username: 'hopefulperson',
    created_account: false,
  })
  renderRegisterPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign up with Google' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree' }))
  await screen.findByRole('button', { name: 'Continue' })

  expect(localStorageMock.setItem).not.toHaveBeenCalledWith('tutorial_pending:u1', '1')
})

test('the policy accepted during a Google sign-up satisfies the re-accept gate', async () => {
  resetPrivacyPolicyAcceptance()
  mockLoginWithGoogle.mockResolvedValueOnce({
    session_management_token: 'google-token',
    user_id: 'u1',
    username: 'hopefulperson',
    created_account: true,
  })
  renderRegisterPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign up with Google' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree' }))
  await screen.findByRole('button', { name: 'Continue' })

  // Otherwise the brand-new member would be asked again on landing at /home
  // (issue #620).
  expect(hasAcceptedPrivacyPolicy()).toBe(true)
  resetPrivacyPolicyAcceptance()
})

test('declining the policy during sign-up does not count as accepting it', async () => {
  resetPrivacyPolicyAcceptance()
  renderRegisterPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign up with Google' }))
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))

  expect(hasAcceptedPrivacyPolicy()).toBe(false)
})

test('an existing 2FA account is pointed at the login page rather than stranded', async () => {
  mockLoginWithGoogle.mockResolvedValueOnce({
    two_factor_required: true,
    challenge_token: 'c'.repeat(64),
  })
  renderRegisterPage()

  await userEvent.click(screen.getByRole('button', { name: 'Sign up with Google' }))
  await readBothPolicies()
  await userEvent.click(screen.getByRole('button', { name: 'Agree' }))

  // Only an existing account can owe a second factor, and the code step lives
  // on the login page.
  expect(await screen.findByRole('alert')).toHaveTextContent('Login page')
})
