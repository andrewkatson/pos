import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router'
import { vi, beforeEach, afterEach, test, expect } from 'vitest'
import SettingsTab from './SettingsTab'
import { TERMS_OF_SERVICE_LAST_UPDATED } from '../termsOfService'

vi.mock('../api/client', () => ({
  apiClient: {
    logout: vi.fn(),
    deleteAccount: vi.fn(),
    verifyIdentity: vi.fn(),
    setToken: vi.fn(),
    getToken: vi.fn(),
    setupTotp: vi.fn(),
    confirmTotp: vi.fn(),
    disableTotp: vi.fn(),
    getCurrentUser: vi.fn(),
    changePassword: vi.fn(),
    getNotificationPreferences: vi.fn(),
    setNotificationPreference: vi.fn(),
    setAccountPrivacy: vi.fn(),
    changeUsername: vi.fn(),
    requestEmailChange: vi.fn(),
    cancelEmailChange: vi.fn(),
  },
  ACCOUNT_CHANGE_MESSAGES: {
    username_taken: 'That username is already taken.',
    reauthentication_required: "That didn't confirm it's you. Please check your password and try again.",
  },
}))

import { apiClient } from '../api/client'
const mockLogout = vi.mocked(apiClient.logout)
const mockDelete = vi.mocked(apiClient.deleteAccount)
const mockVerify = vi.mocked(apiClient.verifyIdentity)
const mockSetupTotp = vi.mocked(apiClient.setupTotp)
const mockConfirmTotp = vi.mocked(apiClient.confirmTotp)
const mockDisableTotp = vi.mocked(apiClient.disableTotp)
const mockGetCurrentUser = vi.mocked(apiClient.getCurrentUser)
const mockChangePassword = vi.mocked(apiClient.changePassword)
const mockGetNotifPrefs = vi.mocked(apiClient.getNotificationPreferences)
const mockSetNotifPref = vi.mocked(apiClient.setNotificationPreference)
const mockSetPrivacy = vi.mocked(apiClient.setAccountPrivacy)
const mockChangeUsername = vi.mocked(apiClient.changeUsername)
const mockRequestEmailChange = vi.mocked(apiClient.requestEmailChange)
const mockCancelEmailChange = vi.mocked(apiClient.cancelEmailChange)
const mockGetToken = vi.mocked(apiClient.getToken)

/** /me/ from a backend that supports changing the username and email (#594). */
const ACCOUNT_FIELDS = { pending_email: null, has_password: true, next_username_change_time: null }

function renderTab() {
  return render(
    <MemoryRouter initialEntries={['/home']}>
      <Routes>
        <Route path="/home" element={<SettingsTab />} />
        <Route path="/" element={<div>Landing page</div>} />
        <Route path="/appeals" element={<div>Appeals page</div>} />
        <Route path="/blocked" element={<div>Blocked users page</div>} />
        <Route path="/saved" element={<div>Saved posts page</div>} />
        <Route path="/follow-requests" element={<div>Follow requests page</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  mockLogout.mockReset().mockResolvedValue({ message: 'ok' })
  mockDelete.mockReset().mockResolvedValue({ message: 'ok' })
  mockVerify.mockReset().mockResolvedValue({ message: 'ok' })
  mockSetupTotp.mockReset().mockResolvedValue({
    totp_secret: 'STUBSECRETBASE32',
    otpauth_uri: 'otpauth://totp/Positive%20Only%20Social:ada?secret=STUBSECRETBASE32',
  })
  mockConfirmTotp.mockReset().mockResolvedValue({
    totp_enabled: true,
    recovery_codes: ['aaaaaaaaaa', 'bbbbbbbbbb'],
  })
  mockDisableTotp.mockReset().mockResolvedValue({ totp_enabled: false })
  mockGetCurrentUser
    .mockReset()
    .mockResolvedValue({ username: 'ada', email: 'ada@example.com', is_private: false })
  mockChangePassword.mockReset().mockResolvedValue({ message: 'ok' })
  mockSetPrivacy.mockReset().mockResolvedValue({ is_private: true })
  mockChangeUsername.mockReset()
  mockRequestEmailChange.mockReset()
  mockCancelEmailChange.mockReset().mockResolvedValue({ message: 'ok' })
  // Default: no notification types, so the Notifications section stays hidden
  // for the existing tests; the toggle test overrides this.
  mockGetNotifPrefs.mockReset().mockResolvedValue([])
  mockSetNotifPref.mockReset().mockResolvedValue({ type: 'post_rejected', enabled: false })
  mockGetToken.mockReset().mockReturnValue('tok')
  vi.stubGlobal('localStorage', {
    getItem: vi.fn(),
    setItem: vi.fn(),
    removeItem: vi.fn(),
    clear: vi.fn(),
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

test('logout requires confirmation then signs out', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Logout' }))
  // Confirm dialog appears.
  await userEvent.click(
    screen.getByRole('dialog', { name: /log out/i }).querySelector('.modal__confirm')!,
  )
  expect(mockLogout).toHaveBeenCalled()
  expect(await screen.findByText('Landing page')).toBeInTheDocument()
})

test('delete account requires confirmation then deletes', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Delete Account' }))
  await userEvent.click(
    screen.getByRole('dialog', { name: /delete your account/i }).querySelector('.modal__confirm')!,
  )
  expect(mockDelete).toHaveBeenCalled()
  expect(await screen.findByText('Landing page')).toBeInTheDocument()
})

test('verify identity submits the date of birth', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Verify Identity' }))
  await userEvent.type(screen.getByLabelText('Date of birth'), '1990-01-01')
  await userEvent.click(screen.getByRole('button', { name: 'Verify' }))
  expect(mockVerify).toHaveBeenCalledWith('1990-01-01')
  expect(await screen.findByText('Identity verified successfully!')).toBeInTheDocument()
})

test('privacy policy can be shown', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Privacy Policy' }))
  expect(screen.getByRole('dialog', { name: 'Privacy Policy' })).toBeInTheDocument()
})

test('terms of service can be shown', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Terms of Service' }))
  const dialog = screen.getByRole('dialog', { name: 'Terms of Service' })
  expect(within(dialog).getByRole('heading', { name: 'What you may post' })).toBeInTheDocument()
  // Which version this is, same as the public page shows.
  expect(
    within(dialog).getByText(`Last updated ${TERMS_OF_SERVICE_LAST_UPDATED}`),
  ).toBeInTheDocument()
})

test('opens the hidden content & appeals page', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Hidden Content & Appeals' }))
  expect(await screen.findByText('Appeals page')).toBeInTheDocument()
})

test('enabling 2fa walks through scan, confirm, and recovery codes', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Enable Two-Factor Authentication' }))

  // Scan step: the secret from setup is shown.
  expect(await screen.findByText('STUBSECRETBASE32')).toBeInTheDocument()
  expect(mockSetupTotp).toHaveBeenCalled()
  await userEvent.click(screen.getByRole('button', { name: 'Next' }))

  // Confirm step: six-digit code gates the Verify button.
  const codeInput = screen.getByLabelText('Authenticator code')
  expect(screen.getByRole('button', { name: 'Verify' })).toBeDisabled()
  await userEvent.type(codeInput, '123456')
  // The code alone is not enough: confirming also takes the account password,
  // so a stolen session cannot enrol an authenticator and lock the owner out.
  expect(screen.getByRole('button', { name: 'Verify' })).toBeDisabled()
  await userEvent.type(screen.getByLabelText('Account password'), 'MyPassword1-')
  await userEvent.click(screen.getByRole('button', { name: 'Verify' }))

  expect(mockConfirmTotp).toHaveBeenCalledWith({
    password: 'MyPassword1-',
    totp_code: '123456',
  })

  // Recovery codes are displayed once.
  expect(await screen.findByText('aaaaaaaaaa')).toBeInTheDocument()
  expect(screen.getByText('bbbbbbbbbb')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Done' }))

  expect(screen.getByText('Two-factor authentication is now enabled.')).toBeInTheDocument()
})

test('a wrong confirmation code surfaces the error and stays open', async () => {
  // The module mock above doesn't re-export ApiError; a plain object with a
  // message is what the component reads either way.
  mockConfirmTotp.mockRejectedValueOnce({ message: 'Invalid two-factor code' })
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Enable Two-Factor Authentication' }))
  await screen.findByText('STUBSECRETBASE32')
  await userEvent.click(screen.getByRole('button', { name: 'Next' }))
  await userEvent.type(screen.getByLabelText('Authenticator code'), '000000')
  await userEvent.type(screen.getByLabelText('Account password'), 'MyPassword1-')
  await userEvent.click(screen.getByRole('button', { name: 'Verify' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Invalid two-factor code')
  // Still on the confirm step, so the user can retry.
  expect(screen.getByLabelText('Authenticator code')).toBeInTheDocument()
})

test('disabling 2fa sends the password and code', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Disable Two-Factor Authentication' }))

  await userEvent.type(screen.getByLabelText('Password'), 'MyPassword1-')
  await userEvent.type(screen.getByLabelText('Authenticator code'), '654321')
  await userEvent.click(screen.getByRole('button', { name: 'Disable' }))

  expect(mockDisableTotp).toHaveBeenCalledWith({ password: 'MyPassword1-', totp_code: '654321' })
  expect(
    await screen.findByText('Two-factor authentication has been disabled.'),
  ).toBeInTheDocument()
})

test('disabling 2fa can use a recovery code instead', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Disable Two-Factor Authentication' }))

  await userEvent.click(screen.getByRole('button', { name: 'Use a recovery code instead' }))
  await userEvent.type(screen.getByLabelText('Password'), 'MyPassword1-')
  await userEvent.type(screen.getByLabelText('Recovery code'), 'ABCDEF0123')
  await userEvent.click(screen.getByRole('button', { name: 'Disable' }))

  // Recovery codes are sent lowercased to match the backend pattern.
  expect(mockDisableTotp).toHaveBeenCalledWith({
    password: 'MyPassword1-',
    recovery_code: 'abcdef0123',
  })
})

test('opens the blocked users page', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Blocked Users' }))
  expect(await screen.findByText('Blocked users page')).toBeInTheDocument()
})

test('shows the signed-in user’s username and email, plus the support address', async () => {
  renderTab()
  // Contact Information is the current account's own username + email.
  expect(await screen.findByText('ada')).toBeInTheDocument()
  expect(screen.getByText('ada@example.com')).toBeInTheDocument()
  expect(mockGetCurrentUser).toHaveBeenCalled()
  // Contact Us links to the support address.
  const support = screen.getByRole('link', { name: 'katsonsoftware@gmail.com' })
  expect(support).toHaveAttribute('href', 'mailto:katsonsoftware@gmail.com')
})

test('change password requires the current password and a matching strong new one', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Change Password' }))
  const dialog = within(screen.getByRole('dialog', { name: 'Change Password' }))
  const submit = () => dialog.getByRole('button', { name: 'Change Password' })

  await userEvent.type(dialog.getByLabelText('Current password'), 'OldPassword1-')
  // A weak new password keeps the button disabled.
  await userEvent.type(dialog.getByLabelText('New password'), 'weak')
  expect(submit()).toBeDisabled()

  await userEvent.clear(dialog.getByLabelText('New password'))
  await userEvent.type(dialog.getByLabelText('New password'), 'NewPassword1-')
  // Mismatched confirmation still blocks submission.
  await userEvent.type(dialog.getByLabelText('Confirm new password'), 'NewPassword2-')
  expect(submit()).toBeDisabled()

  await userEvent.clear(dialog.getByLabelText('Confirm new password'))
  await userEvent.type(dialog.getByLabelText('Confirm new password'), 'NewPassword1-')
  await userEvent.click(submit())

  expect(mockChangePassword).toHaveBeenCalledWith({
    password: 'OldPassword1-',
    new_password: 'NewPassword1-',
  })
  expect(await screen.findByText('Your password has been changed.')).toBeInTheDocument()
})

test('a rejected password change surfaces the error and stays open', async () => {
  mockChangePassword.mockRejectedValueOnce({ message: 'Invalid password' })
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Change Password' }))
  const dialog = within(screen.getByRole('dialog', { name: 'Change Password' }))

  await userEvent.type(dialog.getByLabelText('Current password'), 'WrongPassword1-')
  await userEvent.type(dialog.getByLabelText('New password'), 'NewPassword1-')
  await userEvent.type(dialog.getByLabelText('Confirm new password'), 'NewPassword1-')
  await userEvent.click(dialog.getByRole('button', { name: 'Change Password' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Invalid password')
  // Still on the form so the user can retry.
  expect(dialog.getByLabelText('Current password')).toBeInTheDocument()
})

test('opens the saved posts page', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Saved Posts' }))
  expect(await screen.findByText('Saved posts page')).toBeInTheDocument()
})

test('notification toggle flips the preference and persists it (#342/#343)', async () => {
  mockGetNotifPrefs.mockResolvedValue([
    { type: 'post_rejected', label: 'Post moderation', enabled: true },
  ])
  renderTab()

  const toggle = await screen.findByRole('button', { name: /Post moderation/ })
  expect(toggle).toHaveTextContent('On')

  await userEvent.click(toggle)

  expect(mockSetNotifPref).toHaveBeenCalledWith('post_rejected', false)
  expect(toggle).toHaveTextContent('Off')
})

test('turning a parent notification off hides its children (#444)', async () => {
  mockGetNotifPrefs.mockResolvedValue([
    { type: 'all', label: 'Push notifications', parent: null, enabled: true },
    { type: 'new_like', label: 'Likes', parent: 'all', enabled: true },
    { type: 'new_like_friend', label: 'From friends', parent: 'new_like', enabled: true },
  ])
  renderTab()

  const likes = await screen.findByRole('button', { name: /Likes/ })
  expect(screen.getByRole('button', { name: /From friends/ })).toHaveAttribute('data-depth', '2')

  await userEvent.click(likes)

  expect(mockSetNotifPref).toHaveBeenCalledWith('new_like', false)
  expect(screen.queryByRole('button', { name: /From friends/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Push notifications/ })).toBeInTheDocument()
})

test('a failed notification toggle reverts and surfaces an error', async () => {
  mockGetNotifPrefs.mockResolvedValue([
    { type: 'post_rejected', label: 'Post moderation', enabled: true },
  ])
  mockSetNotifPref.mockRejectedValue(new Error('nope'))
  renderTab()

  const toggle = await screen.findByRole('button', { name: /Post moderation/ })
  await userEvent.click(toggle)

  expect(await screen.findByRole('alert')).toHaveTextContent('Could not update notification settings')
  expect(toggle).toHaveTextContent('On')
})

test('a second click while a toggle save is in flight is ignored', async () => {
  mockGetNotifPrefs.mockResolvedValue([
    { type: 'post_rejected', label: 'Post moderation', enabled: true },
  ])
  // Never resolves: the first save stays in flight for the whole test.
  mockSetNotifPref.mockImplementation(() => new Promise(() => {}))
  renderTab()

  const toggle = await screen.findByRole('button', { name: /Post moderation/ })
  await userEvent.click(toggle)
  expect(mockSetNotifPref).toHaveBeenCalledTimes(1)

  // The row is disabled while saving, so a rapid re-click can't race.
  expect(toggle).toBeDisabled()
  await userEvent.click(toggle)
  expect(mockSetNotifPref).toHaveBeenCalledTimes(1)
})

test('a later successful toggle clears a previous toggle error', async () => {
  mockGetNotifPrefs.mockResolvedValue([
    { type: 'post_rejected', label: 'Post moderation', enabled: true },
  ])
  mockSetNotifPref.mockRejectedValueOnce(new Error('nope')).mockResolvedValue({
    type: 'post_rejected',
    enabled: false,
  })
  renderTab()

  const toggle = await screen.findByRole('button', { name: /Post moderation/ })
  await userEvent.click(toggle) // fails -> error banner
  expect(await screen.findByRole('alert')).toBeInTheDocument()

  await userEvent.click(toggle) // succeeds -> banner cleared
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('the private account toggle saves the new setting (#96)', async () => {
  renderTab()
  const toggle = await screen.findByRole('button', { name: /Private account/ })
  await waitFor(() => expect(toggle).toBeEnabled())
  expect(toggle).toHaveAttribute('aria-pressed', 'false')

  await userEvent.click(toggle)

  await waitFor(() => expect(mockSetPrivacy).toHaveBeenCalledWith(true))
  expect(toggle).toHaveAttribute('aria-pressed', 'true')
  expect(within(toggle).getByText('On')).toBeInTheDocument()
})

test('a failed private account save reverts the toggle (#96)', async () => {
  mockGetCurrentUser.mockResolvedValue({ username: 'ada', email: 'ada@example.com', is_private: true })
  mockSetPrivacy.mockRejectedValue(new Error('boom'))
  renderTab()
  const toggle = await screen.findByRole('button', { name: /Private account/ })
  await waitFor(() => expect(toggle).toHaveAttribute('aria-pressed', 'true'))

  await userEvent.click(toggle)

  await waitFor(() => expect(mockSetPrivacy).toHaveBeenCalledWith(false))
  await waitFor(() => expect(toggle).toHaveAttribute('aria-pressed', 'true'))
  expect(screen.getByRole('alert')).toHaveTextContent('Could not update your privacy setting.')
})

test('opens the follow requests page (#96)', async () => {
  renderTab()
  await userEvent.click(screen.getByRole('button', { name: 'Follow Requests' }))
  expect(screen.getByText('Follow requests page')).toBeInTheDocument()
})

test('the private account toggle stays disabled when the backend omits the setting', async () => {
  mockGetCurrentUser.mockResolvedValue({ username: 'ada', email: 'ada@example.com' })
  renderTab()
  await screen.findByText('ada@example.com')

  expect(screen.getByRole('button', { name: /Private account/ })).toBeDisabled()
})

// ---- Changing the username and email (issue #594) ----

test('an older backend without the account fields shows contact info read-only', async () => {
  renderTab()
  expect(await screen.findByText('ada')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Change username/ })).not.toBeInTheDocument()
})

test('renaming sends the new username and updates the row', async () => {
  mockGetCurrentUser.mockResolvedValue({ username: 'ada', email: 'ada@example.com', ...ACCOUNT_FIELDS })
  mockChangeUsername.mockResolvedValue({
    username: 'ada_lovelace_new',
    next_username_change_time: '2099-01-01T00:00:00Z',
    message: 'ok',
  })
  // A signed-in session, so the rename's write lands on the same token it was
  // requested with.
  vi.mocked(localStorage.getItem).mockImplementation(key => (key === 'session_token' ? 'tok' : null))
  renderTab()
  await userEvent.click(await screen.findByRole('button', { name: /Change username/ }))
  const dialog = screen.getByRole('dialog')
  const submit = within(dialog).getByRole('button', { name: 'Change Username' })
  // Too short to be a username: the button stays disabled.
  await userEvent.type(within(dialog).getByLabelText('New username'), 'short')
  expect(submit).toBeDisabled()
  await userEvent.type(within(dialog).getByLabelText('New username'), '_and_long')
  await userEvent.clear(within(dialog).getByLabelText('New username'))
  await userEvent.type(within(dialog).getByLabelText('New username'), 'ada_lovelace_new')
  await userEvent.click(submit)

  expect(mockChangeUsername).toHaveBeenCalledWith({ username: 'ada_lovelace_new' })
  expect(await screen.findByText('Your username is now ada_lovelace_new.')).toBeInTheDocument()
  // The cooldown now locks the row and says when it ends.
  expect(screen.getByRole('button', { name: /Change username/ })).toBeDisabled()
  expect(screen.getByText(/You can change your username again on/)).toBeInTheDocument()
  // The cached name used by "is this me?" checks follows the rename.
  expect(localStorage.setItem).toHaveBeenCalledWith('username', 'ada_lovelace_new')
})

test('a /me/ reply sent as another account does not rename the one now stored', async () => {
  // Another tab signed in as someone else before Settings opened: storage holds
  // their token while this tab's client still sends the previous one.
  vi.mocked(localStorage.getItem).mockImplementation(key => (key === 'session_token' ? 'other_tok' : null))
  mockGetCurrentUser.mockResolvedValue({ username: 'ada_renamed', email: 'ada@example.com', ...ACCOUNT_FIELDS })
  renderTab()
  expect(await screen.findByText('ada_renamed')).toBeInTheDocument()
  expect(localStorage.setItem).not.toHaveBeenCalledWith('username', expect.anything())
})

test('a rename sent as another account does not rename the one now stored', async () => {
  vi.mocked(localStorage.getItem).mockImplementation(key => (key === 'session_token' ? 'other_tok' : null))
  mockGetCurrentUser.mockResolvedValue({ username: 'ada', email: 'ada@example.com', ...ACCOUNT_FIELDS })
  mockChangeUsername.mockResolvedValue({
    username: 'ada_lovelace_new',
    next_username_change_time: '2099-01-01T00:00:00Z',
    message: 'ok',
  })
  renderTab()
  await userEvent.click(await screen.findByRole('button', { name: /Change username/ }))
  const dialog = screen.getByRole('dialog')
  await userEvent.type(within(dialog).getByLabelText('New username'), 'ada_lovelace_new')
  await userEvent.click(within(dialog).getByRole('button', { name: 'Change Username' }))

  expect(await screen.findByText('Your username is now ada_lovelace_new.')).toBeInTheDocument()
  expect(localStorage.setItem).not.toHaveBeenCalledWith('username', expect.anything())
})

test('a taken username shows our own copy and keeps the dialog open', async () => {
  mockGetCurrentUser.mockResolvedValue({ username: 'ada', email: 'ada@example.com', ...ACCOUNT_FIELDS })
  mockChangeUsername.mockRejectedValue(new Error('username_taken'))
  renderTab()
  await userEvent.click(await screen.findByRole('button', { name: /Change username/ }))
  const dialog = screen.getByRole('dialog')
  await userEvent.type(within(dialog).getByLabelText('New username'), 'somebody_else_1')
  await userEvent.click(within(dialog).getByRole('button', { name: 'Change Username' }))
  expect(await within(dialog).findByRole('alert')).toHaveTextContent('That username is already taken.')
})

test('the username row is locked during the rename cooldown', async () => {
  mockGetCurrentUser.mockResolvedValue({
    username: 'ada',
    email: 'ada@example.com',
    ...ACCOUNT_FIELDS,
    next_username_change_time: '2099-01-01T00:00:00Z',
  })
  renderTab()
  expect(await screen.findByRole('button', { name: /Change username/ })).toBeDisabled()
})

test('changing email asks for the password and shows the pending address', async () => {
  mockGetCurrentUser.mockResolvedValue({ username: 'ada', email: 'ada@example.com', ...ACCOUNT_FIELDS })
  mockRequestEmailChange.mockResolvedValue({ pending_email: 'new@example.com', message: 'ok' })
  renderTab()
  await userEvent.click(await screen.findByRole('button', { name: /Change email/ }))
  const dialog = screen.getByRole('dialog')
  const submit = within(dialog).getByRole('button', { name: 'Send Link' })
  await userEvent.type(within(dialog).getByLabelText('New email'), 'new@example.com')
  expect(submit).toBeDisabled()
  await userEvent.type(within(dialog).getByLabelText('Current password'), 'password123')
  await userEvent.click(submit)

  expect(mockRequestEmailChange).toHaveBeenCalledWith({ email: 'new@example.com', password: 'password123' })
  expect(await screen.findByText(/Waiting for you to confirm new@example.com/)).toBeInTheDocument()
  // The confirmed address is still the old one.
  expect(screen.getByText('ada@example.com')).toBeInTheDocument()
})

test('the current email cannot be requested again', async () => {
  mockGetCurrentUser.mockResolvedValue({ username: 'ada', email: 'ada@example.com', ...ACCOUNT_FIELDS })
  renderTab()
  await userEvent.click(await screen.findByRole('button', { name: /Change email/ }))
  const dialog = screen.getByRole('dialog')
  await userEvent.type(within(dialog).getByLabelText('New email'), 'ADA@example.com')
  await userEvent.type(within(dialog).getByLabelText('Current password'), 'password123')
  expect(within(dialog).getByRole('button', { name: 'Send Link' })).toBeDisabled()
  expect(within(dialog).getByText("That's already your email.")).toBeInTheDocument()
})

test('a Google-only account is not asked for a password', async () => {
  mockGetCurrentUser.mockResolvedValue({
    username: 'ada',
    email: 'ada@example.com',
    ...ACCOUNT_FIELDS,
    has_password: false,
  })
  renderTab()
  await userEvent.click(await screen.findByRole('button', { name: /Change email/ }))
  const dialog = screen.getByRole('dialog')
  expect(within(dialog).queryByLabelText('Current password')).not.toBeInTheDocument()
  expect(within(dialog).queryByRole('button', { name: 'Send Link' })).not.toBeInTheDocument()
  expect(within(dialog).getByText(/Sign in with Google again/)).toBeInTheDocument()
})

test('a pending email change can be cancelled', async () => {
  mockGetCurrentUser.mockResolvedValue({
    username: 'ada',
    email: 'ada@example.com',
    ...ACCOUNT_FIELDS,
    pending_email: 'new@example.com',
  })
  renderTab()
  await userEvent.click(await screen.findByRole('button', { name: 'Cancel email change' }))
  expect(mockCancelEmailChange).toHaveBeenCalled()
  await waitFor(() =>
    expect(screen.queryByText(/Waiting for you to confirm/)).not.toBeInTheDocument(),
  )
  expect(screen.getByText('Your email change was cancelled.')).toBeInTheDocument()
})

test('the username row unlocks when the rename cooldown runs out while Settings is open', async () => {
  // Real timers with a short cooldown: the component's own timer has to fire,
  // with no remount, for the row to unlock.
  mockGetCurrentUser.mockResolvedValue({
    username: 'ada',
    email: 'ada@example.com',
    ...ACCOUNT_FIELDS,
    next_username_change_time: new Date(Date.now() + 1500).toISOString(),
  })
  renderTab()
  expect(await screen.findByRole('button', { name: /Change username/ })).toBeDisabled()
  await waitFor(
    () => expect(screen.getByRole('button', { name: /Change username/ })).toBeEnabled(),
    { timeout: 5000 },
  )
  expect(screen.queryByText(/You can change your username again on/)).not.toBeInTheDocument()
})
