import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { getStoredSessionToken, logOut, persistSession } from './session'

vi.mock('./client', () => ({
  apiClient: { logout: vi.fn(), getToken: vi.fn(), setToken: vi.fn() },
}))

import { apiClient } from './client'
const mockLogout = vi.mocked(apiClient.logout)
const mockGetToken = vi.mocked(apiClient.getToken)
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
function signIn(token: string) {
  persistSession({ session_management_token: token, user_id: 'user' }, true)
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
  mockGetToken.mockReset().mockReturnValue('token')
  signIn('token')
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

test('a session that had ended does not take a newer sign-in with it', async () => {
  signIn('newer')
  mockLogout.mockRejectedValue(ended)

  expect(await logOut()).toBe(false)
  expect(getStoredSessionToken()).toBe('newer')
  expect(reload).toHaveBeenCalled()
})

// Also while it waits for the cookie lock, which that sign-in holds.
test.each([
  ['succeeds', async () => ({ message: 'ok' })],
  ['fails', () => Promise.reject(new Error('offline'))],
])('a sign-in in another tab during a request that %s is kept', async (_, respond) => {
  mockLogout.mockImplementation(() => {
    signIn('newer')
    return respond()
  })

  expect(await logOut()).toBe(false)
  expect(getStoredSessionToken()).toBe('newer')
  expect(reload).toHaveBeenCalled()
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
