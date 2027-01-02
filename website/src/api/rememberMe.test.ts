import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { ApiClient, ApiError, SessionSupersededError, apiClient } from './client'
import { refreshRememberMeSession } from './rememberMe'
import {
  clearSession,
  getStoredSessionToken,
  logOut,
  markRemembered,
  persistSession,
} from './session'
import { withRememberMeCookieLock } from './rememberMeCookieLock'

const refresh = vi.spyOn(apiClient, 'loginWithRememberMe')

beforeEach(() => {
  clearSession()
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
  expect(refresh).toHaveBeenCalledWith({ session_management_token: 'old' }, expect.any(AbortSignal))
  expect(localStorage.getItem('session_token')).toBe('new')
  expect(localStorage.getItem('remembered')).toBe('1')
})

test('a refresh that finishes while logging out offline is logged out too', async () => {
  persistSession({ session_management_token: 'old', user_id: 'user' }, true)
  markRemembered()
  const logout = vi.spyOn(apiClient, 'logout').mockImplementation(async () => {
    await refreshRememberMeSession()
    expect(getStoredSessionToken()).toBe('new')
    throw new ApiError(0, 'offline')
  })

  expect(await logOut()).toBe(true)
  expect(getStoredSessionToken()).toBeNull()
  logout.mockRestore()
})

/** As another tab does when it signs in. */
function signInFromAnotherTab() {
  localStorage.setItem('session_token', 'second')
  localStorage.setItem('sign_in_id', 'second-sign-in')
}

describe("another tab's newer sign-in", () => {
  const reload = vi.fn()

  beforeEach(() => {
    reload.mockReset()
    vi.stubGlobal('location', { reload })
    persistSession({ session_management_token: 'first', user_id: 'user' }, true)
    markRemembered()
  })

  test('is not refreshed here, but restarts this tab', async () => {
    signInFromAnotherTab()

    expect(await refreshRememberMeSession()).toBe(false)

    expect(refresh).not.toHaveBeenCalled()
    expect(reload).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem('session_token')).toBe('second')
    expect(localStorage.getItem('remembered')).toBe('1')
  })

  test.each([
    ['succeeds', () => Promise.resolve({ session_management_token: 'new' })],
    ['fails', () => Promise.reject(new ApiError(400, 'no'))],
  ])('during a refresh that %s is kept, and restarts this tab', async (_, respond) => {
    refresh.mockImplementation(() => {
      signInFromAnotherTab()
      return respond()
    })

    expect(await refreshRememberMeSession()).toBe(false)

    expect(reload).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem('session_token')).toBe('second')
  })

  test('is told apart from another tab refreshing the same login', async () => {
    refresh.mockImplementation(async () => {
      localStorage.setItem('session_token', 'refreshed-elsewhere')
      return { session_management_token: 'new' }
    })

    expect(await refreshRememberMeSession()).toBe(true)
    expect(reload).not.toHaveBeenCalled()
  })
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
  }, expect.any(AbortSignal))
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
   * lock, waiters that give up when their signal aborts, and stealing. */
  function stubLocks() {
    type Entry = { run: () => Promise<unknown>; settle: (result: unknown) => void; fail: (err: unknown) => void }
    let held: Entry | null = null
    const queue: Entry[] = []
    const grant = (entry: Entry) => {
      held = entry
      void entry.run().then(entry.settle, entry.fail).finally(() => {
        if (held !== entry) return
        held = null
        const next = queue.shift()
        if (next) grant(next)
      })
    }
    const request = (
      _name: string,
      { signal, steal }: { signal?: AbortSignal; steal?: boolean },
      run: () => Promise<unknown>,
    ) =>
      new Promise((settle, fail) => {
        const entry: Entry = { run, settle, fail }
        const abort = () => new DOMException('', 'AbortError')
        if (steal) {
          held?.fail(abort())
          grant(entry)
        } else if (held) {
          queue.push(entry)
          signal?.addEventListener('abort', () => {
            const index = queue.indexOf(entry)
            if (index === -1) return
            queue.splice(index, 1)
            fail(abort())
          })
        } else {
          grant(entry)
        }
      })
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

  // The refresh and the logout both wait for another tab's sign-in to finish.
  test("logging out never ends another tab's sign-in, with a refresh pending", async () => {
    const reload = vi.fn()
    vi.stubGlobal('location', { reload })
    const fetchFn = vi
      .spyOn(apiClient as unknown as { fetchFn: typeof fetch }, 'fetchFn')
      .mockResolvedValue(new Response('{"message":"ok"}', { status: 200 }))
    persistSession({ session_management_token: 'first', user_id: 'user' }, true)
    apiClient.setToken('first')
    markRemembered()
    refresh.mockImplementation(async body => {
      apiClient.setToken(`${body.session_management_token}-refreshed`)
      return { session_management_token: `${body.session_management_token}-refreshed` }
    })
    let finishSignIn: () => void = () => {}
    const signIn = withRememberMeCookieLock(() => new Promise<void>(resolve => { finishSignIn = resolve }))

    const refreshing = refreshRememberMeSession()
    const loggingOut = logOut()
    signInFromAnotherTab()
    finishSignIn()
    await Promise.all([signIn, refreshing])

    expect(await loggingOut).toBe(false)
    expect(fetchFn).toHaveBeenCalledTimes(1)
    expect(JSON.stringify(fetchFn.mock.calls[0][1]?.headers)).toContain('first')
    expect(getStoredSessionToken()).toBe('second')
    expect(reload).toHaveBeenCalled()
    fetchFn.mockRestore()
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
    expect(refresh).toHaveBeenLastCalledWith({ session_management_token: 'rotated' }, expect.any(AbortSignal))
  })

  test('a refresh waiting for a sign-in uses the session its caller stored', async () => {
    const { client } = signInClient()
    const signingIn = client
      .login({ username_or_email: 'ada', password: 'pw' })
      .then(() => localStorage.setItem('session_token', 'tok'))
    await Promise.all([signingIn, refreshRememberMeSession()])
    expect(refresh).toHaveBeenCalledWith({ session_management_token: 'tok' }, expect.any(AbortSignal))
  })

  test('a failed sign-in is reported and lets the next request through', async () => {
    const fetchFn = vi.fn(async () => new Response('{"error":"nope"}', { status: 400 }))
    const signingIn = new ApiClient({ fetchFn }).login({ username_or_email: 'ada', password: 'pw' })
    const refreshing = refreshRememberMeSession()
    await expect(signingIn).rejects.toThrow('nope')
    await refreshing
    expect(refresh).toHaveBeenCalledTimes(1)
  })

  test('a sign-in that waited too long cancels the stalled refresh and goes ahead', async () => {
    vi.useFakeTimers()
    let refreshSignal: AbortSignal | undefined
    refresh.mockImplementationOnce(
      (_body, signal) =>
        new Promise((_, reject) => {
          refreshSignal = signal
          signal?.addEventListener('abort', () => reject(new ApiError(0, 'aborted')))
        }),
    )
    const { fetchFn, client } = signInClient()
    const refreshing = refreshRememberMeSession()
    await vi.advanceTimersByTimeAsync(0)
    const signingIn = client.login({ username_or_email: 'ada', password: 'pw' })

    await vi.advanceTimersByTimeAsync(9_000)
    expect(fetchFn).not.toHaveBeenCalled()
    expect(refreshSignal?.aborted).toBe(false)

    await vi.advanceTimersByTimeAsync(1_000)
    await Promise.all([signingIn, refreshing])
    expect(refreshSignal?.aborted).toBe(true)
    expect(fetchFn).toHaveBeenCalledTimes(1)
    // Being cancelled is no reason to forget the remembered login.
    expect(localStorage.getItem('remembered')).toBe('1')
  })

  test('a refresh that waited too long gives up without sending anything', async () => {
    vi.useFakeTimers()
    const finish = holdRefresh()
    const first = refreshRememberMeSession()
    const second = refreshRememberMeSession()
    await vi.advanceTimersByTimeAsync(10_000)
    await second
    expect(refresh).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem('remembered')).toBe('1')

    finish()
    await vi.advanceTimersByTimeAsync(0)
    await first
    expect(localStorage.getItem('session_token')).toBe('rotated')
  })

  test('a browser whose locks always fail can still sign in', async () => {
    vi.stubGlobal('navigator', { locks: { request: async () => Promise.reject(new Error('denied')) } })
    const { fetchFn, client } = signInClient()
    await client.login({ username_or_email: 'ada', password: 'pw' })
    expect(fetchFn).toHaveBeenCalledTimes(1)
  })
})
