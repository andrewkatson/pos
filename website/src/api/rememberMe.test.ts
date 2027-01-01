import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { ApiClient, ApiError, SessionSupersededError, apiClient } from './client'
import { refreshRememberMeSession } from './rememberMe'

const refresh = vi.spyOn(apiClient, 'loginWithRememberMe')

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  refresh.mockReset()
  refresh.mockResolvedValue({ session_management_token: 'new' })
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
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

test("leaves storage alone when another tab's sign-in replaced the session meanwhile", async () => {
  localStorage.setItem('session_token', 'old')
  localStorage.setItem('remembered', '1')
  refresh.mockImplementation(async () => {
    localStorage.setItem('session_token', 'other-tab')
    throw new ApiError(400, 'no')
  })
  await refreshRememberMeSession()
  expect(localStorage.getItem('remembered')).toBe('1')
  expect(localStorage.getItem('session_token')).toBe('other-tab')
})

describe('one cookie-changing request at a time', () => {
  /** Stands in for the browser's Web Locks, which jsdom lacks: one exclusive
   * lock, and a waiter that gives up when its signal aborts. */
  function stubLocks() {
    let tail: Promise<unknown> = Promise.resolve()
    const request = (
      _name: string,
      { signal }: { signal: AbortSignal },
      task: () => Promise<unknown>,
    ) => {
      const aborted = new Promise<never>((_, reject) => {
        signal.addEventListener('abort', () => reject(new DOMException('', 'AbortError')))
      })
      const run = tail.then(() => {
        if (!signal.aborted) return task()
      })
      tail = run.catch(() => {})
      return Promise.race([run, aborted])
    }
    vi.stubGlobal('navigator', { locks: { request } })
  }

  /** A refresh that stays in flight until `finish` is called. */
  function holdRefresh() {
    let finish: () => void = () => {}
    refresh.mockImplementationOnce(
      () =>
        new Promise(resolve => {
          finish = () => resolve({ session_management_token: 'rotated' })
        }),
    )
    return () => finish()
  }

  function signInClient() {
    const fetchFn = vi.fn(
      async () =>
        new Response(JSON.stringify({ session_management_token: 'tok', user_id: 'u1' }), {
          status: 200,
        }),
    )
    return { fetchFn, client: new ApiClient({ token: 'tok', fetchFn }) }
  }

  beforeEach(() => {
    stubLocks()
    localStorage.setItem('session_token', 'old')
    localStorage.setItem('remembered', '1')
  })

  test.each([
    ['login', (c: ApiClient) => c.login({ username_or_email: 'ada', password: 'pw' })],
    ['loginWithGoogle', (c: ApiClient) => c.loginWithGoogle({ id_token: 'a.b.c' })],
    [
      'loginWithTwoFactor',
      (c: ApiClient) => c.loginWithTwoFactor({ challenge_token: 'ch', totp_code: '123456' }),
    ],
    ['logout', (c: ApiClient) => c.logout()],
  ])('%s waits for a refresh in flight', async (_name, call) => {
    const finish = holdRefresh()
    const { fetchFn, client } = signInClient()
    const refreshing = refreshRememberMeSession()
    await vi.waitFor(() => expect(refresh).toHaveBeenCalled())

    const calling = call(client)
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(fetchFn).not.toHaveBeenCalled()

    finish()
    await Promise.all([refreshing, calling])
    expect(fetchFn).toHaveBeenCalledTimes(1)
  })

  test('a second tab refreshes with the token the first one got', async () => {
    const finish = holdRefresh()
    const first = refreshRememberMeSession()
    const second = refreshRememberMeSession()
    await vi.waitFor(() => expect(refresh).toHaveBeenCalledTimes(1))
    finish()
    await Promise.all([first, second])
    expect(refresh).toHaveBeenLastCalledWith({ session_management_token: 'rotated' })
  })

  test('a refresh waiting for a sign-in uses the session its caller stored', async () => {
    const { client } = signInClient()
    const signingIn = client
      .login({ username_or_email: 'ada', password: 'pw' })
      .then(() => localStorage.setItem('session_token', 'tok'))
    await Promise.all([signingIn, refreshRememberMeSession()])
    expect(refresh).toHaveBeenCalledWith({ session_management_token: 'tok' })
  })

  test('a failed sign-in is reported and lets the next request through', async () => {
    const fetchFn = vi.fn(async () => new Response('{"error":"nope"}', { status: 400 }))
    const signingIn = new ApiClient({ fetchFn }).login({ username_or_email: 'ada', password: 'pw' })
    const refreshing = refreshRememberMeSession()
    await expect(signingIn).rejects.toThrow('nope')
    await refreshing
    expect(refresh).toHaveBeenCalledTimes(1)
  })

  test('a stalled refresh does not block signing in for good', async () => {
    vi.useFakeTimers()
    holdRefresh()
    const { fetchFn, client } = signInClient()
    void refreshRememberMeSession()
    await vi.advanceTimersByTimeAsync(0)
    const signingIn = client.login({ username_or_email: 'ada', password: 'pw' })
    await vi.advanceTimersByTimeAsync(9_000)
    expect(fetchFn).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1_000)
    await signingIn
    expect(fetchFn).toHaveBeenCalledTimes(1)
  })
})
