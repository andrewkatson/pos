import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ApiError, SessionSupersededError, apiClient } from './client'
import { refreshRememberMeSession } from './rememberMe'

const refresh = vi.spyOn(apiClient, 'loginWithRememberMe')

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  refresh.mockReset()
  refresh.mockResolvedValue({ session_management_token: 'new' })
})

afterEach(() => {
  localStorage.clear()
})

test('does nothing for a login that was not remembered', async () => {
  localStorage.setItem('session_token', 'old')
  await refreshRememberMeSession()
  expect(refresh).not.toHaveBeenCalled()
})

test('rotates a remembered session without handling any credentials', async () => {
  localStorage.setItem('session_token', 'old')
  localStorage.setItem('remembered', '1')
  await refreshRememberMeSession()
  expect(refresh).toHaveBeenCalledWith({ session_management_token: 'old' })
  expect(localStorage.getItem('session_token')).toBe('new')
  expect(localStorage.getItem('remembered')).toBe('1')
})

test('moves tokens left by an older version of the site out of localStorage', async () => {
  localStorage.setItem('session_token', 'old')
  localStorage.setItem('series_identifier', 'series')
  localStorage.setItem('login_cookie_token', 'cookie')
  await refreshRememberMeSession()
  expect(refresh).toHaveBeenCalledWith({
    session_management_token: 'old',
    series_identifier: 'series',
    login_cookie_token: 'cookie',
  })
  expect(localStorage.getItem('series_identifier')).toBeNull()
  expect(localStorage.getItem('login_cookie_token')).toBeNull()
  expect(localStorage.getItem('remembered')).toBe('1')
})

test('a failure forgets the remembered login but keeps the session', async () => {
  localStorage.setItem('session_token', 'old')
  localStorage.setItem('remembered', '1')
  refresh.mockRejectedValue(new ApiError(400, 'no'))
  await refreshRememberMeSession()
  expect(localStorage.getItem('remembered')).toBeNull()
  expect(localStorage.getItem('session_token')).toBe('old')
})

test('leaves storage alone when the session changed meanwhile', async () => {
  localStorage.setItem('session_token', 'old')
  localStorage.setItem('remembered', '1')
  refresh.mockRejectedValue(new SessionSupersededError())
  await refreshRememberMeSession()
  expect(localStorage.getItem('remembered')).toBe('1')
})

test('a remembered login with no persistent session is dropped', async () => {
  sessionStorage.setItem('session_token', 'tab-only')
  localStorage.setItem('remembered', '1')
  await refreshRememberMeSession()
  expect(refresh).not.toHaveBeenCalled()
  expect(localStorage.getItem('remembered')).toBeNull()
})
