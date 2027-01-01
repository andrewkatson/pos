import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { getStoredSessionToken, logOut } from './session'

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

/** As another tab does when it signs in or refreshes a remembered login. */
function storeFromAnotherTab(token: string) {
  localStorage.setItem('session_token', token)
}

beforeEach(() => {
  vi.stubGlobal('localStorage', memoryStorage())
  vi.stubGlobal('sessionStorage', memoryStorage())
  vi.stubGlobal('location', { reload })
  reload.mockReset()
  mockLogout.mockReset().mockResolvedValue({ message: 'ok' })
  mockGetToken.mockReset().mockReturnValue('token')
  storeFromAnotherTab('token')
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
  storeFromAnotherTab('newer')
  mockLogout.mockRejectedValue(ended)

  expect(await logOut()).toBe(false)
  expect(getStoredSessionToken()).toBe('newer')
  expect(reload).toHaveBeenCalled()
})

test('a sign-in in another tab during the request is kept', async () => {
  mockLogout.mockImplementation(async () => {
    storeFromAnotherTab('newer')
    return { message: 'ok' }
  })

  expect(await logOut()).toBe(false)
  expect(getStoredSessionToken()).toBe('newer')
  expect(reload).toHaveBeenCalled()
})

// Every new tab refreshes a remembered login, replacing the stored token.
test('logging out offline still works after another tab refreshed the login', async () => {
  storeFromAnotherTab('refreshed')
  mockLogout.mockRejectedValue(new Error('offline'))

  expect(await logOut()).toBe(true)
  expect(getStoredSessionToken()).toBeNull()
})
