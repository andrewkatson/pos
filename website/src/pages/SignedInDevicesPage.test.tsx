import { StrictMode } from 'react'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router'
import { vi, beforeEach, test, expect } from 'vitest'
import SignedInDevicesPage from './SignedInDevicesPage'
import type { SignedInDevice } from '../api/types'

vi.mock('../api/client', () => ({
  apiClient: {
    isAuthenticated: vi.fn(() => true),
    getSignedInDevices: vi.fn(),
    signOutDevice: vi.fn(),
    signOutOtherDevices: vi.fn(),
  },
}))

import { apiClient } from '../api/client'
const mockIsAuthenticated = vi.mocked(apiClient.isAuthenticated)
const mockGetDevices = vi.mocked(apiClient.getSignedInDevices)
const mockSignOut = vi.mocked(apiClient.signOutDevice)
const mockSignOutOthers = vi.mocked(apiClient.signOutOtherDevices)

const threeHoursAgo = () => new Date(Date.now() - 3 * 60 * 60 * 1000).toISOString()

function devices(): SignedInDevice[] {
  return [
    {
      device_identifier: 'mac',
      device_name: 'Chrome on macOS',
      ip: '203.0.113.7',
      login_time: '2027-01-15T12:00:00Z',
      last_active_time: threeHoursAgo(),
      is_current: true,
    },
    {
      device_identifier: 'phone',
      device_name: 'Vibes for iOS',
      ip: '198.51.100.1',
      login_time: null,
      last_active_time: threeHoursAgo(),
      is_current: false,
    },
    {
      device_identifier: 'earlier',
      device_name: 'Earlier sign-ins',
      ip: null,
      login_time: null,
      last_active_time: null,
      is_current: false,
    },
  ]
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/devices']}>
      <Routes>
        <Route path="/devices" element={<SignedInDevicesPage />} />
        <Route path="/login" element={<div>Login page</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  mockIsAuthenticated.mockReset().mockReturnValue(true)
  mockGetDevices.mockReset().mockResolvedValue({ devices: devices() })
  mockSignOut.mockReset().mockResolvedValue({ message: 'Signed out' })
  mockSignOutOthers.mockReset().mockResolvedValue({ message: 'Signed out' })
})

test('redirects to login when not authenticated', async () => {
  mockIsAuthenticated.mockReturnValue(false)
  renderPage()
  expect(await screen.findByText('Login page')).toBeInTheDocument()
  expect(mockGetDevices).not.toHaveBeenCalled()
})

test('lists the devices, and offers to sign out all but this one', async () => {
  renderPage()

  const current = (await screen.findByText('Chrome on macOS')).closest('li')!
  expect(within(current).getByText('This device')).toBeInTheDocument()
  expect(within(current).queryByRole('button')).not.toBeInTheDocument()
  expect(within(current).getByText(/^Last active 3 hr ago · Signed in .*2027 · 203\.0\.113\.7$/)).toBeInTheDocument()
  // What isn't known is left out.
  expect(screen.getByText('Last active 3 hr ago · 198.51.100.1')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Sign out Vibes for iOS' })).toBeEnabled()
  expect(screen.getByRole('button', { name: 'Sign out Earlier sign-ins' })).toBeEnabled()
})

test('signs one device out and removes its row', async () => {
  renderPage()
  await userEvent.click(await screen.findByRole('button', { name: 'Sign out Vibes for iOS' }))

  expect(mockSignOut).toHaveBeenCalledWith('phone')
  await waitFor(() => expect(screen.queryByText('Vibes for iOS')).not.toBeInTheDocument())
  expect(screen.getByText('Earlier sign-ins')).toBeInTheDocument()
})

test('a second load started by StrictMode does not bring a signed-out device back', async () => {
  let finishSecondLoad = () => {}
  mockGetDevices.mockResolvedValueOnce({ devices: devices() }).mockReturnValue(
    new Promise(resolve => {
      finishSecondLoad = () => resolve({ devices: devices() })
    }),
  )
  render(
    <StrictMode>
      <MemoryRouter>
        <SignedInDevicesPage />
      </MemoryRouter>
    </StrictMode>,
  )
  await userEvent.click(await screen.findByRole('button', { name: 'Sign out Vibes for iOS' }))
  await waitFor(() => expect(screen.queryByText('Vibes for iOS')).not.toBeInTheDocument())

  await act(async () => finishSecondLoad())
  expect(screen.queryByText('Vibes for iOS')).not.toBeInTheDocument()
})

test('keeps the row and says so when signing out fails', async () => {
  mockSignOut.mockRejectedValue(new Error('Rate limited'))
  renderPage()
  await userEvent.click(await screen.findByRole('button', { name: 'Sign out Vibes for iOS' }))

  expect(await screen.findByText('Rate limited')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Sign out Vibes for iOS' })).toBeEnabled()
})

test('signs all other devices out once confirmed', async () => {
  renderPage()
  await userEvent.click(await screen.findByRole('button', { name: 'Sign Out All Other Devices' }))
  await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }))
  expect(mockSignOutOthers).not.toHaveBeenCalled()

  await userEvent.click(screen.getByRole('button', { name: 'Sign Out All Other Devices' }))
  await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Sign Out' }))

  await waitFor(() => expect(screen.queryByText('Vibes for iOS')).not.toBeInTheDocument())
  expect(screen.getByText('Chrome on macOS')).toBeInTheDocument()
  // Nothing left to sign out.
  expect(screen.queryByRole('button', { name: 'Sign Out All Other Devices' })).not.toBeInTheDocument()
})

test('surfaces a load error', async () => {
  mockGetDevices.mockRejectedValue(new Error('Failed to load.'))
  renderPage()
  expect(await screen.findByText('Failed to load.')).toBeInTheDocument()
})
