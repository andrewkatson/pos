import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router'
import { vi, beforeEach, test, expect } from 'vitest'
import NotificationSettingsPage from './NotificationSettingsPage'

vi.mock('../api/client', () => ({
  apiClient: {
    isAuthenticated: vi.fn(() => true),
    getNotificationPreferences: vi.fn(),
    setNotificationPreference: vi.fn(),
  },
}))

import { apiClient } from '../api/client'
const mockIsAuthenticated = vi.mocked(apiClient.isAuthenticated)
const mockGetNotifPrefs = vi.mocked(apiClient.getNotificationPreferences)
const mockSetNotifPref = vi.mocked(apiClient.setNotificationPreference)

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/notifications']}>
      <Routes>
        <Route path="/notifications" element={<NotificationSettingsPage />} />
        <Route path="/login" element={<div>Login page</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  mockIsAuthenticated.mockReset().mockReturnValue(true)
  mockGetNotifPrefs.mockReset().mockResolvedValue([])
  mockSetNotifPref.mockReset().mockResolvedValue({ type: 'post_rejected', enabled: false })
})

test('redirects to login when not authenticated', async () => {
  mockIsAuthenticated.mockReturnValue(false)
  renderPage()
  expect(await screen.findByText('Login page')).toBeInTheDocument()
  expect(mockGetNotifPrefs).not.toHaveBeenCalled()
})

test('shows an empty state when the backend reports no types', async () => {
  renderPage()
  expect(await screen.findByText('No notification settings to show.')).toBeInTheDocument()
})

test('surfaces a load error', async () => {
  mockGetNotifPrefs.mockRejectedValue(new Error('Failed to load.'))
  renderPage()
  expect(await screen.findByRole('alert')).toHaveTextContent('Failed to load.')
})

test('notification toggle flips the preference and persists it (#342/#343)', async () => {
  mockGetNotifPrefs.mockResolvedValue([
    { type: 'post_rejected', label: 'Post moderation', enabled: true },
  ])
  renderPage()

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
  renderPage()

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
  renderPage()

  const toggle = await screen.findByRole('button', { name: /Post moderation/ })
  await userEvent.click(toggle)

  expect(await screen.findByRole('alert')).toHaveTextContent('Could not update notification settings')
  expect(toggle).toHaveTextContent('On')
})

test('a second click while a toggle save is in flight is ignored', async () => {
  mockGetNotifPrefs.mockResolvedValue([
    { type: 'post_rejected', label: 'Post moderation', enabled: true },
  ])
  let finishSave = () => {}
  mockSetNotifPref.mockImplementation(
    () =>
      new Promise(resolve => {
        finishSave = () => resolve({ type: 'post_rejected', enabled: false })
      }),
  )
  renderPage()

  const toggle = await screen.findByRole('button', { name: /Post moderation/ })
  await userEvent.click(toggle)
  expect(mockSetNotifPref).toHaveBeenCalledTimes(1)

  // The row is disabled while saving, so a rapid re-click can't race.
  expect(toggle).toBeDisabled()
  await userEvent.click(toggle)
  expect(mockSetNotifPref).toHaveBeenCalledTimes(1)

  finishSave()
  await waitFor(() => expect(toggle).toBeEnabled())
})

test('reopening the page waits for a save still in flight', async () => {
  let enabled = true
  mockGetNotifPrefs.mockImplementation(async () => [
    { type: 'post_rejected', label: 'Post moderation', enabled },
  ])
  let finishSave = () => {}
  mockSetNotifPref.mockImplementation(
    () =>
      new Promise(resolve => {
        finishSave = () => {
          enabled = false
          resolve({ type: 'post_rejected', enabled })
        }
      }),
  )
  const firstVisit = renderPage()
  await userEvent.click(await screen.findByRole('button', { name: /Post moderation/ }))
  firstVisit.unmount()

  renderPage()
  await Promise.resolve()
  expect(mockGetNotifPrefs).toHaveBeenCalledTimes(1)

  finishSave()
  expect(await screen.findByRole('button', { name: /Post moderation/ })).toHaveTextContent('Off')
})

test('a later successful toggle clears a previous toggle error', async () => {
  mockGetNotifPrefs.mockResolvedValue([
    { type: 'post_rejected', label: 'Post moderation', enabled: true },
  ])
  mockSetNotifPref.mockRejectedValueOnce(new Error('nope')).mockResolvedValue({
    type: 'post_rejected',
    enabled: false,
  })
  renderPage()

  const toggle = await screen.findByRole('button', { name: /Post moderation/ })
  await userEvent.click(toggle) // fails -> error banner
  expect(await screen.findByRole('alert')).toBeInTheDocument()

  await userEvent.click(toggle) // succeeds -> banner cleared
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})
