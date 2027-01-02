import { vi, expect, test, describe } from 'vitest'
import {
  ACCOUNT_BANNED,
  EMAIL_NOT_VERIFIED,
  INVALID_SESSION_TOKEN,
  ApiClient,
  ApiError,
  SessionSupersededError,
  UNCONFIRMED_MESSAGE,
  sanitizeErrorMessage,
} from './client'

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('account_banned handling', () => {
  test('fires onAccountBanned when an authenticated call is rejected with account_banned', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(403, { error: ACCOUNT_BANNED }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })
    const onBanned = vi.fn()
    client.setOnAccountBanned(onBanned)

    await expect(client.getFeed(0)).rejects.toThrow(ACCOUNT_BANNED)

    expect(onBanned).toHaveBeenCalledTimes(1)
  })

  test('does not fire onAccountBanned for unauthenticated calls like login', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(403, { error: ACCOUNT_BANNED }))
    const client = new ApiClient({ fetchFn })
    const onBanned = vi.fn()
    client.setOnAccountBanned(onBanned)

    await expect(
      client.login({ username_or_email: 'ada', password: 'pw', remember_me: false }),
    ).rejects.toThrow(ACCOUNT_BANNED)

    expect(onBanned).not.toHaveBeenCalled()
  })

  test('does not fire onAccountBanned for other authenticated errors', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(401, { error: 'Invalid session token' }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })
    const onBanned = vi.fn()
    client.setOnAccountBanned(onBanned)

    await expect(client.getFeed(0)).rejects.toThrow(ApiError)

    expect(onBanned).not.toHaveBeenCalled()
  })
})

describe('ended session handling (issue #699)', () => {
  const ended = () => jsonResponse(401, { error: INVALID_SESSION_TOKEN })

  test('fires onSessionEnded with the token that was refused', async () => {
    const client = new ApiClient({ token: 'sometoken', fetchFn: vi.fn().mockResolvedValue(ended()) })
    const onEnded = vi.fn()
    client.setOnSessionEnded(onEnded)

    await expect(client.getFeed(0)).rejects.toThrow(ApiError)

    expect(onEnded).toHaveBeenCalledExactlyOnceWith('sometoken')
  })

  test('ignores a late answer for a session that has since been replaced', async () => {
    const client = new ApiClient({
      token: 'old',
      fetchFn: vi.fn().mockImplementation(async () => {
        client.setToken('new')
        return ended()
      }),
    })
    const onEnded = vi.fn()
    client.setOnSessionEnded(onEnded)

    await expect(client.getFeed(0)).rejects.toThrow(ApiError)

    expect(onEnded).not.toHaveBeenCalled()
  })

  test('ignores other 401s', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(401, { error: 'Invalid token format' }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })
    const onEnded = vi.fn()
    client.setOnSessionEnded(onEnded)

    await expect(client.getFeed(0)).rejects.toThrow(ApiError)

    expect(onEnded).not.toHaveBeenCalled()
  })
})

describe('email_not_verified handling', () => {
  test('fires onEmailNotVerified when an authenticated call is rejected with email_not_verified', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(403, { error: EMAIL_NOT_VERIFIED }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })
    const onEmailNotVerified = vi.fn()
    client.setOnEmailNotVerified(onEmailNotVerified)

    await expect(client.getFeed(0)).rejects.toThrow(EMAIL_NOT_VERIFIED)

    expect(onEmailNotVerified).toHaveBeenCalledTimes(1)
  })

  test('does not fire onEmailNotVerified for unauthenticated calls like login', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(403, { error: EMAIL_NOT_VERIFIED }))
    const client = new ApiClient({ fetchFn })
    const onEmailNotVerified = vi.fn()
    client.setOnEmailNotVerified(onEmailNotVerified)

    await expect(
      client.login({ username_or_email: 'ada', password: 'pw', remember_me: false }),
    ).rejects.toThrow(EMAIL_NOT_VERIFIED)

    expect(onEmailNotVerified).not.toHaveBeenCalled()
  })

  test('does not fire onEmailNotVerified for other authenticated errors', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(401, { error: 'Invalid session token' }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })
    const onEmailNotVerified = vi.fn()
    client.setOnEmailNotVerified(onEmailNotVerified)

    await expect(client.getFeed(0)).rejects.toThrow(ApiError)

    expect(onEmailNotVerified).not.toHaveBeenCalled()
  })
})

describe('post classification status (#282)', () => {
  test('getPostStatus hits the author-only status endpoint and returns its payload', async () => {
    const payload = {
      post_identifier: 'p1',
      status: 'pending',
      reason_code: null,
      appealable: false,
      hidden: true,
      hidden_reason: 'pending_classification',
      message: 'Your post is being reviewed and will be visible to others once it is approved.',
    }
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, payload))
    const client = new ApiClient({ token: 'sometoken', fetchFn })

    const result = await client.getPostStatus('p1')

    expect(fetchFn).toHaveBeenCalledWith(
      'https://api.smiling.social/user_index/posts/p1/status/',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(result).toEqual(payload)
  })
})

describe('push device registration (#342/#343)', () => {
  test('registerDevice posts platform + token to the device endpoint with auth', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, { message: 'Device registered.' }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })

    const result = await client.registerDevice({ platform: 'web', token: 'fcm-token-abc' })

    expect(fetchFn).toHaveBeenCalledWith(
      'https://api.smiling.social/user_index/devices/register/',
      expect.objectContaining({
        method: 'POST',
        headers: expect.objectContaining({ Authorization: 'Bearer sometoken' }),
        body: JSON.stringify({ platform: 'web', token: 'fcm-token-abc' }),
      }),
    )
    expect(result).toEqual({ message: 'Device registered.' })
  })

  test('registerDevice refuses to send without a session', async () => {
    const fetchFn = vi.fn()
    const client = new ApiClient({ fetchFn })

    await expect(client.registerDevice({ platform: 'web', token: 't' })).rejects.toThrow(ApiError)
    expect(fetchFn).not.toHaveBeenCalled()
  })

  test('getNotificationPreferences unwraps the preferences list', async () => {
    const prefs = [{ type: 'post_rejected', label: 'Post moderation', enabled: true }]
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, { preferences: prefs }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })

    const result = await client.getNotificationPreferences()

    expect(fetchFn).toHaveBeenCalledWith(
      'https://api.smiling.social/user_index/notifications/preferences/',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(result).toEqual(prefs)
  })

  test('setNotificationPreference posts the type + enabled flag', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, { type: 'post_rejected', enabled: false }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })

    const result = await client.setNotificationPreference('post_rejected', false)

    expect(fetchFn).toHaveBeenCalledWith(
      'https://api.smiling.social/user_index/notifications/preferences/',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ type: 'post_rejected', enabled: false }),
      }),
    )
    expect(result).toEqual({ type: 'post_rejected', enabled: false })
  })
})

describe('friendly error messages', () => {
  test('passes the backend error message through unchanged', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(400, { error: 'Text is not positive' }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })

    await expect(client.createPost({ image_url: 'x', caption: 'y' })).rejects.toThrow(
      'Text is not positive',
    )
  })

  test('maps a 504 with no JSON error body to friendly copy (no status code leak)', async () => {
    const fetchFn = vi.fn().mockResolvedValue(
      new Response('<html>504 Gateway Time-out</html>', { status: 504 }),
    )
    const client = new ApiClient({ token: 'sometoken', fetchFn })

    await expect(client.createPost({ image_url: 'x', caption: 'y' })).rejects.toThrow(
      'The server is taking too long to respond. Please try again in a moment.',
    )
  })

  test('maps a 404 with no JSON error body to friendly copy', async () => {
    const fetchFn = vi.fn().mockResolvedValue(new Response('Not Found', { status: 404 }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })

    let caught: unknown
    await client.getPostDetails('abc').catch((e) => (caught = e))
    expect(caught).toBeInstanceOf(ApiError)
    expect((caught as ApiError).message).not.toContain('404')
  })

  test('maps a network failure (fetch rejection) to offline copy', async () => {
    const fetchFn = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'))
    const client = new ApiClient({ token: 'sometoken', fetchFn })

    await expect(client.getFeed(0)).rejects.toThrow(
      'You appear to be offline. Please check your connection and try again.',
    )
  })
})

describe('audience saves (#650)', () => {
  test('give up after a deadline, even while the body is being read, and say so', async () => {
    const deadline = new AbortController()
    const timeout = vi.spyOn(AbortSignal, 'timeout').mockReturnValue(deadline.signal)
    const untilAborted = (signal: AbortSignal) =>
      new Promise<never>((_, reject) => signal.addEventListener('abort', () => reject(signal.reason)))
    const fetchFn = vi
      .fn()
      .mockImplementationOnce((_url, init: RequestInit) => untilAborted(init.signal!))
      .mockImplementationOnce(async (_url, init: RequestInit) => ({
        ok: true,
        text: () => untilAborted(init.signal!),
      }))
    const client = new ApiClient({ token: 'sometoken', fetchFn })

    const saves = [
      client.setPostAudience('p1', 'family'),
      client.setCommentAudience('p1', 't1', 'c1', 'family'),
    ].map(save => expect(save).rejects.toThrow(UNCONFIRMED_MESSAGE))
    await vi.waitFor(() => expect(fetchFn).toHaveBeenCalledTimes(2))
    deadline.abort()
    await Promise.all(saves)
    timeout.mockRestore()
  })

  test('say so when the connection drops partway through the answer, not when offline', async () => {
    const fetchFn = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, text: () => Promise.reject(new TypeError('terminated')) })
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    const client = new ApiClient({ token: 'sometoken', fetchFn })

    await expect(client.setPostAudience('p1', 'family')).rejects.toThrow(UNCONFIRMED_MESSAGE)
    await expect(client.setPostAudience('p1', 'family')).rejects.not.toThrow(UNCONFIRMED_MESSAGE)
  })
})

describe('sanitizeErrorMessage', () => {
  test('does not modify unrelated error messages', () => {
    expect(sanitizeErrorMessage('Text is not positive')).toBe('Text is not positive')
    expect(sanitizeErrorMessage('User already exists')).toBe('User already exists')
  })

  test('sanitizes single token invalid fields', () => {
    expect(sanitizeErrorMessage("Invalid fields ['USERNAME']")).toBe('Username is incorrect')
    expect(sanitizeErrorMessage("Invalid fields ['PASSWORD']")).toBe('Password is incorrect')
  })

  test('sanitizes multiple token invalid fields with and', () => {
    expect(sanitizeErrorMessage("Invalid fields ['USERNAME', 'PASSWORD']")).toBe('Username and Password are incorrect')
    expect(sanitizeErrorMessage("Invalid fields ['USERNAME', 'PASSWORD', 'EMAIL']")).toBe('Username, Password, and Email are incorrect')
  })

  test('sanitizes single token messages without brackets', () => {
    expect(sanitizeErrorMessage('Invalid post_identifier')).toBe('Post identifier is incorrect')
    expect(sanitizeErrorMessage('Invalid target_type')).toBe('Target type is incorrect')
  })

  test('leaves human-readable invalid messages untouched', () => {
    expect(sanitizeErrorMessage('Invalid comment text')).toBe('Invalid comment text')
    expect(sanitizeErrorMessage('Invalid batch parameter')).toBe('Invalid batch parameter')
  })
})

describe('two-factor authentication endpoints', () => {
  test('login does not store a session token when 2fa is required', async () => {
    const fetchFn = vi
      .fn()
      .mockResolvedValue(
        jsonResponse(200, { two_factor_required: true, challenge_token: 'c'.repeat(64) }),
      )
    const client = new ApiClient({ fetchFn })

    const response = await client.login({ username_or_email: 'ada', password: 'pw' })

    expect('two_factor_required' in response).toBe(true)
    expect(client.isAuthenticated()).toBe(false)
  })

  test('loginWithTwoFactor posts to /login/2fa/ and stores the session token', async () => {
    const fetchFn = vi.fn().mockResolvedValue(
      jsonResponse(200, { session_management_token: 'tok', user_id: 'u1', username: 'ada' }),
    )
    const client = new ApiClient({ baseUrl: 'https://api.test', fetchFn })

    await client.loginWithTwoFactor({ challenge_token: 'c'.repeat(64), totp_code: '123456' })

    const [url, init] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/login/2fa/')
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      challenge_token: 'c'.repeat(64),
      totp_code: '123456',
      remember_me_cookie: true,
    })
    expect(client.getToken()).toBe('tok')
  })

  test('setupTotp and confirmTotp hit the 2fa endpoints with the bearer token', async () => {
    const fetchFn = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse(200, { totp_secret: 'S', otpauth_uri: 'otpauth://totp/x' }),
      )
      .mockResolvedValueOnce(jsonResponse(200, { totp_enabled: true, recovery_codes: ['a'] }))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'sometoken', fetchFn })

    await client.setupTotp()
    await client.confirmTotp({ password: 'MyPassword1-', totp_code: '123456' })

    const [setupUrl, setupInit] = fetchFn.mock.calls[0]
    expect(setupUrl).toBe('https://api.test/2fa/totp/setup/')
    expect((setupInit as RequestInit).headers).toMatchObject({
      Authorization: 'Bearer sometoken',
    })
    const [confirmUrl] = fetchFn.mock.calls[1]
    expect(confirmUrl).toBe('https://api.test/2fa/totp/confirm/')
  })

  test('disableTotp posts the password and code to /2fa/disable/', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, { totp_enabled: false }))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'sometoken', fetchFn })

    await client.disableTotp({ password: 'pw', recovery_code: 'abcdef0123' })

    const [url, init] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/2fa/disable/')
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      password: 'pw',
      recovery_code: 'abcdef0123',
    })
  })
})

describe('saved posts endpoints (#193)', () => {
  test('savePost posts to /posts/<id>/save/ with the bearer token', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, { message: 'Post saved' }))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await client.savePost('p1')

    const [url, init] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/posts/p1/save/')
    expect((init as RequestInit).method).toBe('POST')
    expect((init as RequestInit).headers).toMatchObject({ Authorization: 'Bearer tok' })
  })

  test('unsavePost posts to /posts/<id>/unsave/', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, { message: 'Post unsaved' }))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await client.unsavePost('p1')

    const [url] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/posts/p1/unsave/')
  })

  test('getSavedPosts gets /posts/saved/<batch>/', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, []))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await client.getSavedPosts(2)

    const [url, init] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/posts/saved/2/')
    expect((init as RequestInit).method).toBe('GET')
  })
})

describe('setBio (#380)', () => {
  test('posts the bio to /profile/bio/ with the bearer token and returns the stored bio', async () => {
    const fetchFn = vi
      .fn()
      .mockResolvedValue(jsonResponse(200, { bio: 'Hello world', message: 'Your bio has been updated.' }))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    const result = await client.setBio({ bio: 'Hello world' })

    const [url, init] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/profile/bio/')
    expect((init as RequestInit).method).toBe('POST')
    expect((init as RequestInit).headers).toMatchObject({ Authorization: 'Bearer tok' })
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({ bio: 'Hello world' })
    expect(result.bio).toBe('Hello world')
  })

  test('surfaces a moderation rejection as a 400 ApiError', async () => {
    const fetchFn = vi
      .fn()
      .mockResolvedValue(jsonResponse(400, { error: 'Text is not positive because your bio ...' }))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await expect(client.setBio({ bio: 'a negative bio' })).rejects.toThrow(ApiError)
  })
})

describe('setMood (#628)', () => {
  test('posts the mood to /profile/mood/ with the bearer token and returns the stored mood', async () => {
    const fetchFn = vi
      .fn()
      .mockResolvedValue(jsonResponse(200, { mood: '😊 Happy', message: 'Your mood has been updated.' }))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    const result = await client.setMood({ mood: '😊 Happy' })

    const [url, init] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/profile/mood/')
    expect((init as RequestInit).method).toBe('POST')
    expect((init as RequestInit).headers).toMatchObject({ Authorization: 'Bearer tok' })
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({ mood: '😊 Happy' })
    expect(result.mood).toBe('😊 Happy')
  })

  test('surfaces a moderation rejection as a 400 ApiError', async () => {
    const fetchFn = vi
      .fn()
      .mockResolvedValue(jsonResponse(400, { error: 'Text is not positive because your mood ...' }))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await expect(client.setMood({ mood: 'negative' })).rejects.toThrow(ApiError)
  })
})

describe('google sign-in (issue #10)', () => {
  test('loginWithGoogle posts the ID token to /login/google/ and stores the session', async () => {
    const fetchFn = vi.fn().mockResolvedValue(
      jsonResponse(200, {
        session_management_token: 'tok',
        user_id: 'u1',
        username: 'hopefulperson',
        created_account: true,
        membership_number: 7,
      }),
    )
    const client = new ApiClient({ baseUrl: 'https://api.test', fetchFn })

    const response = await client.loginWithGoogle({ id_token: 'a.b.c', remember_me: true })

    const [url, init] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/login/google/')
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      id_token: 'a.b.c',
      remember_me: true,
      remember_me_cookie: true,
    })
    expect(client.getToken()).toBe('tok')
    expect('created_account' in response && response.created_account).toBe(true)
  })

  test('loginWithGoogle does not store a session token when 2fa is required', async () => {
    // Holding the Google account is a first factor, not a bypass of the second.
    const fetchFn = vi
      .fn()
      .mockResolvedValue(
        jsonResponse(200, { two_factor_required: true, challenge_token: 'c'.repeat(64) }),
      )
    const client = new ApiClient({ fetchFn })

    const response = await client.loginWithGoogle({ id_token: 'a.b.c' })

    expect('two_factor_required' in response).toBe(true)
    expect(client.isAuthenticated()).toBe(false)
  })

  test('an unconfigured backend surfaces its google_sign_in_unavailable code', async () => {
    const fetchFn = vi
      .fn()
      .mockResolvedValue(jsonResponse(503, { error: 'google_sign_in_unavailable' }))
    const client = new ApiClient({ fetchFn })

    await expect(client.loginWithGoogle({ id_token: 'a.b.c' })).rejects.toThrow(
      'google_sign_in_unavailable',
    )
  })
})

describe('passkeys (issue #694)', () => {
  const CREDENTIAL = { id: 'cred', rawId: 'cred', type: 'public-key', response: { clientDataJSON: 'x' } }

  test('loginWithPasskey asks for the cookie and stores the session', async () => {
    const fetchFn = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, { public_key: { challenge: 'c' } }))
      .mockResolvedValueOnce(jsonResponse(200, { session_management_token: 'tok', user_id: 'u1' }))
    const client = new ApiClient({ baseUrl: 'https://api.test', fetchFn })

    await expect(client.getPasskeyLoginOptions()).resolves.toEqual({ challenge: 'c' })
    await client.loginWithPasskey({ credential: CREDENTIAL, remember_me: true })

    expect(fetchFn.mock.calls[0][0]).toBe('https://api.test/login/passkey/options/')
    const [url, init] = fetchFn.mock.calls[1]
    expect(url).toBe('https://api.test/login/passkey/')
    expect((init as RequestInit).credentials).toBe('include')
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      credential: CREDENTIAL,
      remember_me: true,
      remember_me_cookie: true,
    })
    expect(client.getToken()).toBe('tok')
  })

  test('managing passkeys uses the session', async () => {
    const passkey = { passkey_id: 'p1', name: 'Phone', creation_time: 't', last_used_time: null }
    const fetchFn = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, { passkeys: [], has_password: true, totp_enabled: false }))
      .mockResolvedValueOnce(jsonResponse(200, { nonce: 'n' }))
      .mockResolvedValueOnce(jsonResponse(200, { public_key: { challenge: 'c' } }))
      .mockResolvedValueOnce(jsonResponse(201, { passkey }))
      .mockResolvedValueOnce(jsonResponse(200, { message: 'ok' }))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await client.getPasskeys()
    await expect(client.getPasskeyGoogleNonce()).resolves.toBe('n')
    await expect(client.startAddingPasskey({ password: 'pw' })).resolves.toEqual({ challenge: 'c' })
    await expect(client.finishAddingPasskey({ credential: CREDENTIAL, name: 'Phone' })).resolves.toEqual(passkey)
    await client.deletePasskey('p1')

    expect(fetchFn.mock.calls.map(([url]) => url)).toEqual([
      'https://api.test/passkeys/',
      'https://api.test/passkeys/google-nonce/',
      'https://api.test/passkeys/register/options/',
      'https://api.test/passkeys/register/',
      'https://api.test/passkeys/p1/delete/',
    ])
    for (const [, init] of fetchFn.mock.calls) {
      expect((init as RequestInit).headers).toMatchObject({ Authorization: 'Bearer tok' })
    }
  })
})

describe('like listings (#478)', () => {
  test('getPostLikers gets /posts/<id>/likes/<batch>/ with the bearer token', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, []))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await client.getPostLikers('post-1', 3)

    const [url, init] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/posts/post-1/likes/3/')
    expect((init as RequestInit).method).toBe('GET')
    expect((init as RequestInit).headers).toMatchObject({ Authorization: 'Bearer tok' })
  })

  test('getCommentLikers gets the comment likes path', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, []))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await client.getCommentLikers('post-1', 'thread-1', 'comment-1', 0)

    const [url] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/posts/post-1/threads/thread-1/comments/comment-1/likes/0/')
  })

  test("someone else's post is refused, so the dialog never opens for it", async () => {
    const fetchFn = vi
      .fn()
      .mockResolvedValue(jsonResponse(400, { error: 'No post with that identifier by that user' }))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await expect(client.getPostLikers('post-1', 0)).rejects.toThrow(ApiError)
  })
})

describe('searchUsers batching (#512)', () => {
  test('defaults to batch 0 on the users search endpoint with the bearer token', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, []))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await client.searchUsers('bob')

    const [url, init] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/users/search/bob/?batch=0')
    expect((init as RequestInit).method).toBe('GET')
    expect((init as RequestInit).headers).toMatchObject({ Authorization: 'Bearer tok' })
  })

  test('passes a nonzero batch through as the query string and returns the payload', async () => {
    const results = [{ username: 'bob10', identity_is_verified: false }]
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, results))
    const client = new ApiClient({ baseUrl: 'https://api.test', token: 'tok', fetchFn })

    await expect(client.searchUsers('bob', 3)).resolves.toEqual(results)

    const [url] = fetchFn.mock.calls[0]
    expect(url).toBe('https://api.test/users/search/bob/?batch=3')
  })
})

describe('loginWithRememberMe and a session that changes mid-flight (issue #620)', () => {
  const refreshBody = { session_management_token: 'old-token' }
  const refreshed = { session_management_token: 'rotated-token' }

  /** A fetch whose response is held until `release` is called. */
  function heldFetch() {
    let release: () => void = () => {}
    const fetchFn = vi.fn(
      () =>
        new Promise<Response>(resolve => {
          release = () => resolve(jsonResponse(200, refreshed))
        }),
    )
    return { fetchFn, release: () => release() }
  }

  test('applies the refreshed token when nothing changed', async () => {
    const { fetchFn, release } = heldFetch()
    const client = new ApiClient({ token: 'old-token', fetchFn })

    const pending = client.loginWithRememberMe(refreshBody)
    release()

    await expect(pending).resolves.toEqual(refreshed)
    expect(client.getToken()).toBe('rotated-token')
  })

  test('a logout during the refresh is not undone by its late response', async () => {
    const { fetchFn, release } = heldFetch()
    const client = new ApiClient({ token: 'old-token', fetchFn })

    const pending = client.loginWithRememberMe(refreshBody)
    client.setToken(null) // clearSession() on Log Out
    release()

    await expect(pending).rejects.toBeInstanceOf(SessionSupersededError)
    expect(client.getToken()).toBeNull()
  })

  test('a failure after a newer sign-in is reported as superseded, not as a failure', async () => {
    // The caller forgets the remembered login on an ordinary failure; doing
    // that here would drop the one the newer sign-in made.
    let reject: () => void = () => {}
    const fetchFn = vi.fn(
      () =>
        new Promise<Response>((_, rejectFetch) => {
          reject = () => rejectFetch(new TypeError('network down'))
        }),
    )
    const client = new ApiClient({ token: 'old-token', fetchFn })

    const pending = client.loginWithRememberMe(refreshBody)
    client.setToken('fresh-login-token')
    reject()

    await expect(pending).rejects.toBeInstanceOf(SessionSupersededError)
    expect(client.getToken()).toBe('fresh-login-token')
  })

  test('a failure with nothing changed is still an ordinary failure', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(401, { error: 'invalid' }))
    const client = new ApiClient({ token: 'old-token', fetchFn })

    await expect(client.loginWithRememberMe(refreshBody)).rejects.not.toBeInstanceOf(
      SessionSupersededError,
    )
  })

  test('a newer sign-in during the refresh keeps its own token', async () => {
    const { fetchFn, release } = heldFetch()
    const client = new ApiClient({ token: 'old-token', fetchFn })

    const pending = client.loginWithRememberMe(refreshBody)
    client.setToken('fresh-login-token')
    release()

    await expect(pending).rejects.toBeInstanceOf(SessionSupersededError)
    expect(client.getToken()).toBe('fresh-login-token')
  })
})

describe('remember-me cookie (issue #268)', () => {
  const session = { session_management_token: 'tok', user_id: 'u1' }

  test.each([
    ['login', (c: ApiClient) => c.login({ username_or_email: 'ada', password: 'pw' })],
    ['loginWithGoogle', (c: ApiClient) => c.loginWithGoogle({ id_token: 'a.b.c' })],
    [
      'loginWithTwoFactor',
      (c: ApiClient) => c.loginWithTwoFactor({ challenge_token: 'ch', totp_code: '123456' }),
    ],
    [
      'loginWithRememberMe',
      (c: ApiClient) => c.loginWithRememberMe({ session_management_token: 'old' }),
    ],
  ])('%s asks for the cookie and lets the browser store it', async (_name, call) => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, session))
    await call(new ApiClient({ fetchFn }))

    const init = fetchFn.mock.calls[0][1] as RequestInit
    expect(init.credentials).toBe('include')
    expect(JSON.parse(init.body as string)).toMatchObject({ remember_me_cookie: true })
  })

  test('logout sends the cookie so the backend can revoke it', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, { message: 'ok' }))
    await new ApiClient({ token: 'tok', fetchFn }).logout()

    expect((fetchFn.mock.calls[0][1] as RequestInit).credentials).toBe('include')
  })

  test('passes its signal on, so a stalled refresh can be cancelled', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, session))
    const { signal } = new AbortController()
    await new ApiClient({ fetchFn }).loginWithRememberMe({ session_management_token: 'old' }, signal)

    expect((fetchFn.mock.calls[0][1] as RequestInit).signal).toBe(signal)
  })

  test('other requests send no cookies', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(200, {}))
    await new ApiClient({ token: 'tok', fetchFn }).getCurrentUser()

    expect((fetchFn.mock.calls[0][1] as RequestInit).credentials).toBeUndefined()
  })
})
