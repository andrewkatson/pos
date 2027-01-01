import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { getStoredSessionToken, logOut, persistSession, restoreSession } from './session'

vi.mock('./client', () => ({
  apiClient: { logout: vi.fn(), setToken: vi.fn() },
}))

import { apiClient } from './client'
const mockLogout = vi.mocked(apiClient.logout)
const reload = vi.fn()

/** This environment has no Storage of its own. */
function memoryStorage() {
  const values = new Map<string, string>()
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => void values.set(key, value),
    removeItem: (key: string) => void values.delete(key),
  }
}

/** As another tab does when it signs in. */
function signInFromAnotherTab() {
  localStorage.setItem('session_token', 'newer')
  localStorage.setItem('sign_in_id', 'newer-sign-in')
}

/** As another tab does when it loads: same login, new token (rememberMe.ts). */
function refresh(token: string) {
  localStorage.setItem('session_token', token)
}

beforeEach(() => {
  vi.stubGlobal('localStorage', memoryStorage())
  vi.stubGlobal('sessionStorage', memoryStorage())
  vi.stubGlobal('location', { reload })
  reload.mockReset()
  mockLogout.mockReset().mockResolvedValue({ message: 'ok' })
  persistSession({ session_management_token: 'token', user_id: 'user' }, true)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

// What the server says about a session that has ended (issue #699).
const ended = { status: 401, message: 'Invalid session token' }

test.each([
  ['succeeds', () => mockLogout.mockResolvedValue({ message: 'ok' })],
  ['fails', () => mockLogout.mockRejectedValue(new Error('offline'))],
  ['finds the session ended', () => mockLogout.mockRejectedValue(ended)],
])('logging out clears the session when the request %s', async (_, respond) => {
  respond()

  expect(await logOut()).toBe(true)
  expect(getStoredSessionToken()).toBeNull()
  expect(reload).not.toHaveBeenCalled()
})

// "during" covers waiting for the cookie lock, which that sign-in holds.
describe.each(['before', 'during'])('a sign-in in another tab %s the request', when => {
  test.each([
    ['succeeds', () => Promise.resolve({ message: 'ok' })],
    ['fails', () => Promise.reject(new Error('offline'))],
    ['finds the session ended', () => Promise.reject(ended)],
  ])('is kept when it %s', async (_, respond) => {
    if (when === 'before') signInFromAnotherTab()
    mockLogout.mockImplementation(() => {
      if (when === 'during') signInFromAnotherTab()
      return respond()
    })

    expect(await logOut()).toBe(false)
    expect(getStoredSessionToken()).toBe('newer')
    expect(reload).toHaveBeenCalled()
  })
})

test('a tab that loaded with a stored session can log out of it', async () => {
  signInFromAnotherTab()
  restoreSession()

  expect(await logOut()).toBe(true)
  expect(getStoredSessionToken()).toBeNull()
})

// Every new tab refreshes a remembered login, replacing the stored token.
test.each(['before', 'during'])(
  'logging out offline still works when another tab refreshed the login %s it',
  async when => {
    if (when === 'before') refresh('refreshed')
    mockLogout.mockImplementation(() => {
      if (when === 'during') refresh('refreshed')
      return Promise.reject(new Error('offline'))
    })

    expect(await logOut()).toBe(true)
    expect(getStoredSessionToken()).toBeNull()
    expect(reload).not.toHaveBeenCalled()
  },
)
