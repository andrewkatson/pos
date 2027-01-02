import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, expect, test, vi } from 'vitest'
import PasskeysModal from './PasskeysModal'

vi.mock('../api/client', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  apiClient: {
    getPasskeys: vi.fn(),
    getPasskeyGoogleNonce: vi.fn(),
    startAddingPasskey: vi.fn(),
    finishAddingPasskey: vi.fn(),
    deletePasskey: vi.fn(),
  },
}))
vi.mock('../auth/passkeys', async importOriginal => ({
  ...(await importOriginal<typeof import('../auth/passkeys')>()),
  createPasskey: vi.fn(),
  isPasskeySupported: vi.fn(),
}))
vi.mock('../auth/googleIdentity', () => ({ isGoogleSignInConfigured: () => true }))
vi.mock('./GoogleSignInButton', () => ({
  default: (props: { onCredential: (t: string) => void; disabled?: boolean; nonce?: string }) => (
    <button
      type="button"
      disabled={props.disabled}
      onClick={() => props.onCredential(`signed.${props.nonce}`)}
    >
      Continue with Google
    </button>
  ),
}))

import { apiClient } from '../api/client'
import { PasskeyCancelledError, PasskeyExistsError, createPasskey, isPasskeySupported } from '../auth/passkeys'
const list = vi.mocked(apiClient.getPasskeys)
const nonce = vi.mocked(apiClient.getPasskeyGoogleNonce)
const start = vi.mocked(apiClient.startAddingPasskey)
const finish = vi.mocked(apiClient.finishAddingPasskey)
const remove = vi.mocked(apiClient.deletePasskey)
const create = vi.mocked(createPasskey)
const supported = vi.mocked(isPasskeySupported)

const PHONE = {
  passkey_id: 'p1',
  name: 'My phone',
  creation_time: '2027-01-02T12:00:00Z',
  last_used_time: null,
}
const OPTIONS = { challenge: 'c' } as PublicKeyCredentialCreationOptionsJSON
const CREDENTIAL = { id: 'cred', rawId: 'cred', type: 'public-key', response: { clientDataJSON: 'x' } }

beforeEach(() => {
  list.mockReset().mockResolvedValue({ passkeys: [], has_password: true, totp_enabled: false })
  nonce.mockReset().mockResolvedValueOnce('n1').mockResolvedValueOnce('n2')
  start.mockReset().mockResolvedValue(OPTIONS)
  finish.mockReset().mockResolvedValue(PHONE)
  remove.mockReset().mockResolvedValue({ message: 'ok' })
  create.mockReset().mockResolvedValue(CREDENTIAL)
  supported.mockReset().mockReturnValue(true)
})

async function openAdd() {
  render(<PasskeysModal onClose={vi.fn()} />)
  await userEvent.click(await screen.findByRole('button', { name: 'Add a Passkey' }))
}

test('adds a passkey after the password is confirmed', async () => {
  await openAdd()
  expect(screen.queryByLabelText('Authenticator code')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled()
  await userEvent.type(screen.getByLabelText('Passkey name'), ' My phone ')
  await userEvent.type(screen.getByLabelText('Current password'), 'MyPassword1-')
  await userEvent.click(screen.getByRole('button', { name: 'Continue' }))

  expect(await screen.findByRole('status')).toHaveTextContent('Added "My phone"')
  expect(screen.getByText('My phone')).toBeInTheDocument()
  expect(start).toHaveBeenCalledWith({ password: 'MyPassword1-' })
  expect(create).toHaveBeenCalledWith(OPTIONS)
  expect(finish).toHaveBeenCalledWith({ credential: CREDENTIAL, name: 'My phone' })
})

test('closing the browser prompt does not ask for everything again', async () => {
  list.mockResolvedValue({ passkeys: [], has_password: true, totp_enabled: true })
  create.mockRejectedValueOnce(new PasskeyCancelledError())
  await openAdd()
  await userEvent.type(screen.getByLabelText('Current password'), 'MyPassword1-')
  expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled()
  await userEvent.type(screen.getByLabelText('Authenticator code'), '123456')
  await userEvent.click(screen.getByRole('button', { name: 'Continue' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('No passkey was saved')
  expect(screen.queryByLabelText('Current password')).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Try Again' }))

  expect(await screen.findByRole('status')).toBeInTheDocument()
  expect(start).toHaveBeenCalledExactlyOnceWith({ password: 'MyPassword1-', totp_code: '123456' })
})

test('a recovery code works too', async () => {
  list.mockResolvedValue({ passkeys: [], has_password: true, totp_enabled: true })
  await openAdd()
  await userEvent.type(screen.getByLabelText('Current password'), 'MyPassword1-')
  await userEvent.click(screen.getByRole('button', { name: 'Use a recovery code instead' }))
  await userEvent.type(screen.getByLabelText('Recovery code'), 'ABCDEF0123')
  await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
  await screen.findByRole('status')
  expect(start).toHaveBeenCalledWith({ password: 'MyPassword1-', recovery_code: 'abcdef0123' })
})

test('a Google-only account confirms with Google', async () => {
  list.mockResolvedValue({ passkeys: [], has_password: false, totp_enabled: false })
  await openAdd()
  expect(screen.queryByLabelText('Current password')).not.toBeInTheDocument()
  await userEvent.click(await screen.findByRole('button', { name: 'Continue with Google' }))
  await screen.findByRole('status')
  expect(start).toHaveBeenCalledWith({ id_token: 'signed.n1' })
  expect(nonce).toHaveBeenCalledTimes(1)
})

test('each Google confirmation uses a new nonce', async () => {
  list.mockResolvedValue({ passkeys: [], has_password: false, totp_enabled: false })
  start.mockRejectedValueOnce(new Error('reauthentication_required'))
  await openAdd()
  await userEvent.click(await screen.findByRole('button', { name: 'Continue with Google' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Google account')
  await userEvent.click(await screen.findByRole('button', { name: 'Continue with Google' }))
  await screen.findByRole('status')
  expect(start.mock.calls).toEqual([[{ id_token: 'signed.n1' }], [{ id_token: 'signed.n2' }]])
})

test('no Google button without a nonce', async () => {
  list.mockResolvedValue({ passkeys: [], has_password: false, totp_enabled: false })
  nonce.mockReset().mockRejectedValue(new Error(''))
  await openAdd()
  expect(await screen.findByRole('alert')).toHaveTextContent('Google sign-in is unavailable')
  expect(screen.queryByRole('button', { name: 'Continue with Google' })).not.toBeInTheDocument()
})

test('an account with a password never asks for a Google nonce', async () => {
  await openAdd()
  expect(nonce).not.toHaveBeenCalled()
})

test('refusals are explained and a spent go-ahead is dropped', async () => {
  start.mockRejectedValueOnce(new Error('reauthentication_required'))
  await openAdd()
  await userEvent.type(screen.getByLabelText('Current password'), 'WrongPassword1-')
  await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('check your password')
  expect(create).not.toHaveBeenCalled()

  create.mockRejectedValueOnce(new PasskeyExistsError())
  await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
  expect(await screen.findByText(/already has a passkey/)).toBeInTheDocument()

  finish.mockRejectedValueOnce(new Error('invalid_passkey'))
  await userEvent.click(screen.getByRole('button', { name: 'Try Again' }))
  expect(await screen.findByText(/That passkey didn't work/)).toBeInTheDocument()
  expect(screen.getByLabelText('Current password')).toBeInTheDocument()
})

test('a failed load can be tried again without losing the focus', async () => {
  list.mockRejectedValueOnce(new Error('Network down'))
  render(<PasskeysModal onClose={vi.fn()} />)
  expect(await screen.findByRole('alert')).toHaveTextContent('Network down')
  await userEvent.click(screen.getByRole('button', { name: 'Try Again' }))
  expect(await screen.findByRole('button', { name: 'Add a Passkey' })).toHaveFocus()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('removes a passkey after asking', async () => {
  list.mockResolvedValue({ passkeys: [PHONE], has_password: true, totp_enabled: false })
  render(<PasskeysModal onClose={vi.fn()} />)
  await userEvent.click(await screen.findByRole('button', { name: 'Remove My phone' }))
  expect(remove).not.toHaveBeenCalled()
  await userEvent.click(screen.getByRole('button', { name: 'Remove' }))
  expect(await screen.findByRole('status')).toHaveTextContent('Removed "My phone"')
  expect(remove).toHaveBeenCalledWith('p1')
  expect(screen.getByText(/don't have any passkeys/)).toBeInTheDocument()
})

test('an unsupported browser can still list and remove', async () => {
  supported.mockReturnValue(false)
  list.mockResolvedValue({ passkeys: [PHONE], has_password: true, totp_enabled: false })
  render(<PasskeysModal onClose={vi.fn()} />)
  expect(await screen.findByRole('button', { name: 'Remove My phone' })).toBeInTheDocument()
  expect(screen.getByText(/can't create passkeys/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Add a Passkey' })).not.toBeInTheDocument()
})

test('a failed load says so', async () => {
  list.mockRejectedValue(new Error('Something broke'))
  render(<PasskeysModal onClose={vi.fn()} />)
  expect(await screen.findByRole('alert')).toHaveTextContent('Something broke')
})

test('gives the focus back to what opened it, whatever happened in between', async () => {
  function Page() {
    const [isOpen, setIsOpen] = useState(false)
    return (
      <>
        <button onClick={() => setIsOpen(true)}>Passkeys</button>
        {isOpen && <PasskeysModal onClose={() => setIsOpen(false)} />}
      </>
    )
  }
  list.mockResolvedValue({ passkeys: [PHONE], has_password: true, totp_enabled: false })
  render(<Page />)
  await userEvent.click(screen.getByRole('button', { name: 'Passkeys' }))

  await userEvent.click(await screen.findByRole('button', { name: 'Add a Passkey' }))
  expect(screen.getByRole('dialog', { name: 'Add a Passkey' })).toHaveFocus()
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(screen.getByRole('dialog', { name: 'Passkeys' })).toHaveFocus()

  await userEvent.click(screen.getByRole('button', { name: 'Remove My phone' }))
  await userEvent.click(screen.getByRole('button', { name: 'Remove' }))
  await screen.findByRole('status')
  await userEvent.click(screen.getByRole('button', { name: 'Close' }))
  expect(screen.getByRole('button', { name: 'Passkeys' })).toHaveFocus()
})
