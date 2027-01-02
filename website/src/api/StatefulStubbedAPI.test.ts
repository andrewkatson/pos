import { vi } from 'vitest'
import {
  ApiError,
  EMAIL_IN_USE,
  INVALID_TWO_FACTOR_CHALLENGE,
  REAUTHENTICATION_REQUIRED,
  USERNAME_CHANGE_TOO_SOON,
  USERNAME_TAKEN,
} from './client'
import { STUB_TOTP_CODE, StatefulStubbedAPI } from './StatefulStubbedAPI'
import { isTwoFactorRequired } from './types'
import type { AuthResponse, RegisterRequest } from './types'
import { MAX_MOOD_LENGTH, MOOD_PRESETS } from '../auth/requirements'

function register(api: StatefulStubbedAPI, username: string) {
  const body: RegisterRequest = {
    username,
    email: `${username}@example.com`,
    password: 'password123',
  }
  return api.register(body)
}

test('register authenticates the new user', async () => {
  const api = new StatefulStubbedAPI()

  const result = await register(api, 'ada')

  expect(result.username).toBe('ada')
  expect(api.isAuthenticated()).toBe(true)
  expect(api.getToken()).toBe(result.session_management_token)
})

test('registering with an adult date of birth marks the profile verified and adult', async () => {
  const api = new StatefulStubbedAPI()

  await api.register({
    username: 'grace',
    email: 'grace@example.com',
    password: 'password123',
    date_of_birth: '1990-01-01',
  })

  const profile = await api.getProfile('grace')
  expect(profile.identity_is_verified).toBe(true)
  expect(profile.is_adult).toBe(true)
})

test('registering with a minor date of birth verifies identity but is not adult', async () => {
  const api = new StatefulStubbedAPI()
  const thisYear = new Date().getFullYear()

  await api.register({
    username: 'kid',
    email: 'kid@example.com',
    password: 'password123',
    date_of_birth: `${thisYear - 10}-01-01`,
  })

  const profile = await api.getProfile('kid')
  expect(profile.identity_is_verified).toBe(true)
  expect(profile.is_adult).toBe(false)
})

test('register assigns sequential membership numbers in join order (#198)', async () => {
  const api = new StatefulStubbedAPI()

  const first = await register(api, 'ada')
  const second = await register(api, 'grace')
  const third = await register(api, 'katherine')

  expect(first.membership_number).toBe(1)
  expect(second.membership_number).toBe(2)
  expect(third.membership_number).toBe(3)
})

test('getProfile exposes the member join number to anyone (#198)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  await register(api, 'grace')

  // A different signed-in user can still see grace's number.
  const graceProfile = await api.getProfile('grace')
  expect(graceProfile.membership_number).toBe(2)
})

test('register rejects duplicate usernames', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  await expect(register(api, 'ada')).rejects.toThrow('User already exists')
})

test('login fails with the wrong password', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  await expect(
    api.login({ username_or_email: 'ada', password: 'wrong' }),
  ).rejects.toThrow('Invalid username or password')
})

test('authenticated calls require a session', async () => {
  const api = new StatefulStubbedAPI()

  await expect(api.getFeed(0)).rejects.toBeInstanceOf(ApiError)
})

test('a created post shows up in another user feed and can be liked', async () => {
  const api = new StatefulStubbedAPI()

  await register(api, 'author')
  const created = await api.createPost({
    image_url: 'https://example.com/a.jpg',
    caption: 'a sunny day',
  })

  await register(api, 'viewer')
  const feed = await api.getFeed(0)
  expect(feed.map((p) => p.post_identifier)).toContain(created.post_identifier)
  expect(feed[0].author_username).toBe('author')

  await api.likePost(created.post_identifier)
  const details = await api.getPostDetails(created.post_identifier)
  expect(details.post_likes).toBe(1)
})

test('a text-only post round-trips with a null image_url (#307)', async () => {
  const api = new StatefulStubbedAPI()

  await register(api, 'author')
  const created = await api.createPost({ caption: 'words only' })

  await register(api, 'viewer')
  const feed = await api.getFeed(0)
  const post = feed.find((p) => p.post_identifier === created.post_identifier)
  expect(post).toBeDefined()
  expect(post?.image_url).toBeNull()

  const details = await api.getPostDetails(created.post_identifier)
  expect(details.image_url).toBeNull()
  expect(details.caption).toBe('words only')
})

test('you cannot like your own post', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const created = await api.createPost({
    image_url: 'https://example.com/a.jpg',
    caption: 'hello',
  })

  await expect(api.likePost(created.post_identifier)).rejects.toThrow('Cannot like own post')
})

test('the positivity stub rejects negative captions', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')

  await expect(
    api.createPost({ image_url: 'https://example.com/a.jpg', caption: 'a negative thought' }),
  ).rejects.toThrow('Text is not positive')
})

test('comment then reply builds a thread', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({
    image_url: 'https://example.com/a.jpg',
    caption: 'nice',
  })

  const comment = await api.commentOnPost(post.post_identifier, 'love this')
  await api.replyToCommentThread(
    post.post_identifier,
    comment.comment_thread_identifier,
    'agreed',
  )

  const threads = await api.getCommentsForPost(post.post_identifier, 0)
  expect(threads).toHaveLength(1)

  const comments = await api.getCommentsForThread(comment.comment_thread_identifier, 0)
  expect(comments.map((c) => c.body)).toEqual(['love this', 'agreed'])
})

test("a post's author may delete someone else's comment on it, a stranger may not (issue #603)", async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({ image_url: 'https://example.com/a.jpg', caption: 'nice' })

  await register(api, 'commenter')
  const comment = await api.commentOnPost(post.post_identifier, 'love this')
  const ids = [post.post_identifier, comment.comment_thread_identifier, comment.comment_identifier] as const

  await register(api, 'stranger')
  await expect(api.deleteComment(...ids)).rejects.toThrow('Not authorized to delete comment')

  await api.login({ username_or_email: 'author', password: 'password123' })
  await expect(api.deleteComment(...ids)).resolves.toEqual({ message: 'Comment deleted' })
  expect(await api.getCommentsForThread(comment.comment_thread_identifier, 0)).toEqual([])
})

test('follow then followed-feed surfaces the followed user posts', async () => {
  const api = new StatefulStubbedAPI()

  await register(api, 'author')
  const post = await api.createPost({
    image_url: 'https://example.com/a.jpg',
    caption: 'good vibes',
  })

  await register(api, 'follower')
  expect(await api.getFollowedFeed(0)).toEqual([])

  await api.followUser('author')
  const followed = await api.getFollowedFeed(0)
  expect(followed.map((p) => p.post_identifier)).toEqual([post.post_identifier])
})

test('blocking a user hides their profile stats and severs following', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  await api.createPost({ image_url: 'https://example.com/a.jpg', caption: 'hi' })

  await register(api, 'viewer')
  await api.followUser('author')
  await api.toggleBlock('author')

  const profile = await api.getProfile('author')
  expect(profile.is_blocked).toBe(true)
  expect(profile.is_following).toBe(false)
})

test('signed-in devices can be listed and signed out (issue #699)', async () => {
  const api = new StatefulStubbedAPI()
  const body = { username_or_email: 'viewer', password: 'password123', remember_me: true }
  await register(api, 'viewer')
  const phone = (await api.login(body)) as AuthResponse
  // A refresh stays the same device.
  const tablet = (await api.login(body)) as AuthResponse
  await api.loginWithRememberMe({ session_management_token: tablet.session_management_token })

  const { devices } = await api.getSignedInDevices()
  expect(devices.map((d) => d.is_current)).toEqual([true, false, false])
  await expect(api.signOutDevice(devices[0].device_identifier)).rejects.toThrow()

  await api.signOutDevice(devices[1].device_identifier)
  expect((await api.getSignedInDevices()).devices).toHaveLength(2)

  await api.signOutOtherDevices()
  expect((await api.getSignedInDevices()).devices).toEqual([devices[0]])

  api.setToken(phone.session_management_token)
  await expect(api.getCurrentUser()).rejects.toThrow('Invalid session')
})

test("one login's remember-me cookie cannot be refreshed with another login's session (issue #699)", async () => {
  const api = new StatefulStubbedAPI()
  const body = { username_or_email: 'viewer', password: 'password123' }
  await register(api, 'viewer')
  const laptop = (await api.login({ ...body, remember_me: false })) as AuthResponse
  const phone = (await api.login({ ...body, remember_me: true })) as AuthResponse

  await expect(
    api.loginWithRememberMe({ session_management_token: laptop.session_management_token }),
  ).rejects.toThrow('Original session token is invalid')
  // The cookie still works with its own login's session.
  await api.loginWithRememberMe({ session_management_token: phone.session_management_token })
})

test('a remembered device that was signed out cannot refresh its way back in (issue #699)', async () => {
  const api = new StatefulStubbedAPI()
  const body = { username_or_email: 'viewer', password: 'password123' }
  await register(api, 'viewer')
  const laptop = (await api.login({ ...body, remember_me: false })) as AuthResponse
  const phone = (await api.login({ ...body, remember_me: true })) as AuthResponse

  api.setToken(laptop.session_management_token)
  await api.signOutOtherDevices()

  await expect(
    api.loginWithRememberMe({ session_management_token: phone.session_management_token }),
  ).rejects.toThrow('Original session token is invalid')
  expect((await api.getSignedInDevices()).devices).toHaveLength(1)
})

test('getBlockedUsers lists blocks sorted by username and empties after unblock', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'zed')
  await register(api, 'amy')

  await register(api, 'viewer')
  expect(await api.getBlockedUsers()).toEqual([])

  await api.toggleBlock('zed')
  await api.toggleBlock('amy')
  expect((await api.getBlockedUsers()).map((u) => u.username)).toEqual(['amy', 'zed'])

  // Toggling again unblocks.
  await api.toggleBlock('amy')
  expect((await api.getBlockedUsers()).map((u) => u.username)).toEqual(['zed'])
})

test('getFollowing lists the viewer\'s own follows sorted by username', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'zed')
  await register(api, 'amy')

  await register(api, 'viewer')
  expect(await api.getFollowing()).toEqual([])

  await api.followUser('zed')
  await api.followUser('amy')
  expect((await api.getFollowing()).map((u) => u.username)).toEqual(['amy', 'zed'])

  await api.unfollowUser('amy')
  expect((await api.getFollowing()).map((u) => u.username)).toEqual(['zed'])
})

test('getFollowers lists only the viewer\'s own followers, not their follows', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'viewer')

  // amy and zed each follow the viewer.
  await register(api, 'amy')
  await api.followUser('viewer')
  await register(api, 'zed')
  await api.followUser('viewer')

  const login = await api.login({ username_or_email: 'viewer', password: 'password123' })
  if (isTwoFactorRequired(login)) throw new Error('expected a session, not a challenge')

  expect((await api.getFollowers()).map((u) => u.username)).toEqual(['amy', 'zed'])
  // The viewer follows nobody — followers and following are distinct directions.
  expect(await api.getFollowing()).toEqual([])
})

test('logout clears the session token', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  await api.logout()

  expect(api.isAuthenticated()).toBe(false)
  await expect(api.getFeed(0)).rejects.toThrow()
})

test('password reset flow updates the password', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  await api.requestReset({ username_or_email: 'ada' })
  const verify = await api.verifyReset({
    username_or_email: 'ada',
    verification_token: 'stub_verification_token_ada',
  })
  await api.resetPassword({
    username: 'ada',
    email: 'ada@example.com',
    password: 'newpassword1',
    reset_token: verify.reset_token,
  })

  const login = await api.login({
    username_or_email: 'ada',
    password: 'newpassword1',
  })
  if (isTwoFactorRequired(login)) throw new Error('expected a session, not a challenge')
  expect(login.username).toBe('ada')
})

test('getCurrentUser returns the signed-in account’s own username and email', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  expect(await api.getCurrentUser()).toEqual({
    username: 'ada',
    email: 'ada@example.com',
    is_private: false,
    pending_email: null,
    has_password: true,
    next_username_change_time: null,
    former_username: null,
    former_username_held_until: null,
    policies_accepted_version: null,
  })
})

test('changeUsername renames once, then enforces the cooldown (#594)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'grace')
  await register(api, 'ada')

  await expect(api.changeUsername({ username: 'short' })).rejects.toThrow("Invalid fields ['USERNAME']")
  await expect(api.changeUsername({ username: 'negative_name' })).rejects.toThrow(/not positive/)

  const result = await api.changeUsername({ username: 'ada_lovelace' })
  expect(result.username).toBe('ada_lovelace')
  expect(result.next_username_change_time).not.toBeNull()
  expect((await api.getCurrentUser()).username).toBe('ada_lovelace')

  await expect(api.changeUsername({ username: 'ada_lovelace_2' })).rejects.toThrow(USERNAME_CHANGE_TOO_SOON)
})

test('changeUsername refuses a name in use (#594)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'grace_hopper')
  await register(api, 'ada')
  await expect(api.changeUsername({ username: 'grace_hopper' })).rejects.toThrow(USERNAME_TAKEN)
})

test('an email change waits for its link, then swaps the address (#594)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'grace')
  await register(api, 'ada')

  await expect(
    api.requestEmailChange({ email: 'new@example.com', password: 'wrong' }),
  ).rejects.toThrow(REAUTHENTICATION_REQUIRED)
  await expect(
    api.requestEmailChange({ email: 'GRACE@example.com', password: 'password123' }),
  ).rejects.toThrow(EMAIL_IN_USE)

  await api.requestEmailChange({ email: 'new@example.com', password: 'password123' })
  let me = await api.getCurrentUser()
  expect(me.email).toBe('ada@example.com')
  expect(me.pending_email).toBe('new@example.com')

  await api.confirmEmailChange({ verification_token: 'stub_email_change_token_ada' })
  me = await api.getCurrentUser()
  expect(me.email).toBe('new@example.com')
  expect(me.pending_email).toBeNull()
})

test('a cancelled email change can no longer be confirmed (#594)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  await api.requestEmailChange({ email: 'new@example.com', password: 'password123' })
  await api.cancelEmailChange()
  await expect(
    api.confirmEmailChange({ verification_token: 'stub_email_change_token_ada' }),
  ).rejects.toThrow('Invalid or expired verification token')
  expect((await api.getCurrentUser()).email).toBe('ada@example.com')
})

test('acceptPolicies records the version getCurrentUser then reports (issue #620)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  expect(await api.acceptPolicies({ policy_version: '2026-11-22' })).toEqual({
    policies_accepted_version: '2026-11-22',
  })
  expect((await api.getCurrentUser()).policies_accepted_version).toBe('2026-11-22')
})

test('acceptPolicies rejects a malformed version, like the backend', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  for (const bad of ['2026-11-2', '20261122', '2026-02-30', '']) {
    await expect(api.acceptPolicies({ policy_version: bad })).rejects.toThrow('POLICY_VERSION')
  }
  expect((await api.getCurrentUser()).policies_accepted_version).toBeNull()
})

test('registering with accepted_policies records the version shown', async () => {
  const api = new StatefulStubbedAPI()
  await api.register({
    username: 'ada',
    email: 'ada@example.com',
    password: 'password123',
    accepted_policies: true,
    policy_version: '2026-11-22',
  })

  expect((await api.getCurrentUser()).policies_accepted_version).toBe('2026-11-22')
})

test('changePassword enforces the current password and strength, then updates it', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  // Wrong current password is rejected.
  await expect(
    api.changePassword({ password: 'wrongpass1', new_password: 'NewPassword1' }),
  ).rejects.toThrow()

  // A weak new password is rejected, mirroring the backend strength policy, so
  // the stub can't mask a client that forgot to validate.
  await expect(
    api.changePassword({ password: 'password123', new_password: 'weak' }),
  ).rejects.toThrow()

  await api.changePassword({ password: 'password123', new_password: 'NewPassword1' })

  // Reusing the (now current) password is rejected.
  await expect(
    api.changePassword({ password: 'NewPassword1', new_password: 'NewPassword1' }),
  ).rejects.toThrow()

  // The old password no longer logs in; the new one does.
  await expect(api.login({ username_or_email: 'ada', password: 'password123' })).rejects.toThrow()
  const login = await api.login({ username_or_email: 'ada', password: 'NewPassword1' })
  if (isTwoFactorRequired(login)) throw new Error('expected a session, not a challenge')
  expect(login.username).toBe('ada')
})

// --- Appeals -----------------------------------------------------------------

async function makeReportHiddenPost(api: StatefulStubbedAPI) {
  await register(api, 'author')
  // 'moderated' is the stub's seam for content a moderator hid after reviewing
  // reports (issue #467) — reporting it repeatedly would hide nothing.
  return api.createPost({
    image_url: 'https://example.com/a.jpg',
    caption: 'moderated caption',
  })
}

test('getHiddenPosts is empty when nothing is hidden', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  await api.createPost({ image_url: 'https://example.com/a.jpg', caption: 'fine' })

  expect(await api.getHiddenPosts(0)).toEqual([])
})

test('a report-hidden post appears in getHiddenPosts with its reason', async () => {
  const api = new StatefulStubbedAPI()
  const post = await makeReportHiddenPost(api)

  const hidden = await api.getHiddenPosts(0)
  expect(hidden).toHaveLength(1)
  expect(hidden[0].post_identifier).toBe(post.post_identifier)
  expect(hidden[0].hidden_reason).toBe('reports')
  expect(hidden[0].has_appeal).toBe(false)
})

test('appealing a hidden post records a pending appeal and flips has_appeal', async () => {
  const api = new StatefulStubbedAPI()
  const post = await makeReportHiddenPost(api)

  const result = await api.submitAppeal({
    target_type: 'post',
    target_identifier: post.post_identifier,
    reason: 'please reconsider',
  })
  expect(result.appeal_identifier).toBeTruthy()

  const appeals = await api.getMyAppeals(0)
  expect(appeals).toHaveLength(1)
  expect(appeals[0].status).toBe('pending')
  expect(appeals[0].reason).toBe('please reconsider')

  const hidden = await api.getHiddenPosts(0)
  expect(hidden[0].has_appeal).toBe(true)
})

test('cannot appeal a post that is not hidden', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({ image_url: 'https://example.com/a.jpg', caption: 'fine' })

  await expect(
    api.submitAppeal({ target_type: 'post', target_identifier: post.post_identifier, reason: 'x' }),
  ).rejects.toThrow('No appealable item with that identifier')
})

test('cannot appeal the same item twice', async () => {
  const api = new StatefulStubbedAPI()
  const post = await makeReportHiddenPost(api)
  await api.submitAppeal({ target_type: 'post', target_identifier: post.post_identifier, reason: 'a' })

  await expect(
    api.submitAppeal({ target_type: 'post', target_identifier: post.post_identifier, reason: 'b' }),
  ).rejects.toThrow('already been appealed')
})

test('rejects an invalid appeal target type', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')

  await expect(
    // 'ban' is not appealable in-app; cast past the type to exercise the guard.
    api.submitAppeal({ target_type: 'ban' as never, target_identifier: '1', reason: 'x' }),
  ).rejects.toThrow('Invalid target_type')
})

// ---------------------------------------------------------------------------
// Two-factor authentication
// ---------------------------------------------------------------------------

async function enableTwoFactor(api: StatefulStubbedAPI) {
  await api.setupTotp()
  return api.confirmTotp({ password: 'password123', totp_code: STUB_TOTP_CODE })
}

test('totp setup returns a secret and provisioning uri', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  const setup = await api.setupTotp()

  expect(setup.totp_secret.length).toBeGreaterThan(0)
  expect(setup.otpauth_uri.startsWith('otpauth://totp/')).toBe(true)
})

test('confirming with the stub code enables 2fa and returns recovery codes', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  const confirm = await enableTwoFactor(api)

  expect(confirm.totp_enabled).toBe(true)
  expect(confirm.recovery_codes).toHaveLength(10)
})

test('confirming with a wrong code fails and 2fa stays off', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  await api.setupTotp()

  await expect(
    api.confirmTotp({ password: 'password123', totp_code: '000000' }),
  ).rejects.toThrow('Invalid two-factor code')

  // Login still single-step.
  const login = await api.login({ username_or_email: 'ada', password: 'password123' })
  expect('session_management_token' in login).toBe(true)
})

test('login for an enrolled account returns a challenge, and the code exchanges it', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  await enableTwoFactor(api)
  await api.logout()

  const login = await api.login({ username_or_email: 'ada', password: 'password123' })
  if (!('two_factor_required' in login)) {
    throw new Error('expected a two-factor challenge')
  }
  expect(api.isAuthenticated()).toBe(false)

  const session = await api.loginWithTwoFactor({
    challenge_token: login.challenge_token,
    totp_code: STUB_TOTP_CODE,
  })
  expect(session.username).toBe('ada')
  expect(api.isAuthenticated()).toBe(true)

  // The challenge is single-use.
  await expect(
    api.loginWithTwoFactor({ challenge_token: login.challenge_token, totp_code: STUB_TOTP_CODE }),
  ).rejects.toThrow(INVALID_TWO_FACTOR_CHALLENGE)
})

test('recovery codes work once each', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  const confirm = await enableTwoFactor(api)
  const recoveryCode = confirm.recovery_codes[0]
  await api.logout()

  const first = await api.login({ username_or_email: 'ada', password: 'password123' })
  if (!('two_factor_required' in first)) throw new Error('expected challenge')
  await api.loginWithTwoFactor({ challenge_token: first.challenge_token, recovery_code: recoveryCode })
  await api.logout()

  const second = await api.login({ username_or_email: 'ada', password: 'password123' })
  if (!('two_factor_required' in second)) throw new Error('expected challenge')
  await expect(
    api.loginWithTwoFactor({ challenge_token: second.challenge_token, recovery_code: recoveryCode }),
  ).rejects.toThrow('Invalid two-factor code')
})

test('remember_me is carried through the two-factor step', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  await enableTwoFactor(api)
  await api.logout()

  const login = await api.login({
    username_or_email: 'ada',
    password: 'password123',
    remember_me: true,
  })
  if (!('two_factor_required' in login)) throw new Error('expected challenge')

  const session = await api.loginWithTwoFactor({
    challenge_token: login.challenge_token,
    totp_code: STUB_TOTP_CODE,
  })
  const refreshed = await api.loginWithRememberMe({
    session_management_token: session.session_management_token,
  })
  expect(refreshed.session_management_token).not.toBe(session.session_management_token)

  // Logging out forgets the remembered login.
  await api.logout()
  await expect(
    api.loginWithRememberMe({ session_management_token: refreshed.session_management_token }),
  ).rejects.toThrow('Series identifier does not exist')
})

test('disabling requires the password and a valid code, then login is single-step', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  await enableTwoFactor(api)

  await expect(
    api.disableTotp({ password: 'wrong', totp_code: STUB_TOTP_CODE }),
  ).rejects.toThrow('Invalid password')

  const result = await api.disableTotp({ password: 'password123', totp_code: STUB_TOTP_CODE })
  expect(result.totp_enabled).toBe(false)

  await api.logout()
  const login = await api.login({ username_or_email: 'ada', password: 'password123' })
  expect('session_management_token' in login).toBe(true)
})

// --- Async classification (#282) --------------------------------------------

test('createPost reports pending and getPostStatus resolves to approved (#282)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')

  const created = await api.createPost({ caption: 'a lovely day' })
  expect(created.status).toBe('pending')
  expect(created.hidden).toBe(true)
  expect(created.hidden_reason).toBe('pending_classification')

  // The stub classifies instantly (like the backend's eager dev mode), so the
  // status endpoint already reports the outcome.
  const status = await api.getPostStatus(created.post_identifier)
  expect(status.status).toBe('approved')
  expect(status.hidden).toBe(false)
  expect(status.appealable).toBe(false)
})

test('a borderline caption resolves to an appealable rejection (#282)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')

  const created = await api.createPost({ caption: 'a borderline take' })
  const status = await api.getPostStatus(created.post_identifier)
  expect(status.status).toBe('rejected')
  expect(status.hidden).toBe(true)
  expect(status.hidden_reason).toBe('classifier')
  expect(status.appealable).toBe(true)

  // It shows on the appeals screen and can be appealed.
  const hidden = await api.getHiddenPosts(0)
  expect(hidden.map((p) => p.post_identifier)).toContain(created.post_identifier)

  // It is invisible to other users but present (with status) in the author's grid.
  await register(api, 'viewer')
  const feed = await api.getFeed(0)
  expect(feed.map((p) => p.post_identifier)).not.toContain(created.post_identifier)
  expect(await api.getPostsForUser('author', 0)).toEqual([])

  await api.login({ username_or_email: 'author', password: 'password123' })
  const own = await api.getPostsForUser('author', 0)
  const ownPost = own.find((p) => p.post_identifier === created.post_identifier)
  expect(ownPost?.status).toBe('rejected')
  expect(ownPost?.appealable).toBe(true)
})

test('getPostStatus only answers for your own posts (#282)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const created = await api.createPost({ caption: 'mine' })

  await register(api, 'other')
  await expect(api.getPostStatus(created.post_identifier)).rejects.toThrow(
    'No post with that identifier',
  )
})

// --- Relationship categories & post audience (issue #392) --------------------

async function loginAs(api: StatefulStubbedAPI, username: string) {
  const result = await api.login({ username_or_email: username, password: 'password123' })
  if (isTwoFactorRequired(result)) throw new Error('expected a session, not a challenge')
  return result
}

test('follow defaults to the following category and can be set explicitly', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'target')

  await register(api, 'plain')
  await api.followUser('target')
  expect((await api.getProfile('target')).follow_category).toBe('following')

  await register(api, 'familyfollower')
  const res = await api.followUser('target', 'family')
  expect(res.follow_category).toBe('family')
  expect((await api.getProfile('target')).follow_category).toBe('family')
})

test('setFollowCategory re-categorizes an existing follow and requires one', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'target')
  await register(api, 'viewer')

  await expect(api.setFollowCategory('target', 'friend')).rejects.toThrow('Not following user')

  await api.followUser('target')
  await api.setFollowCategory('target', 'friend')
  expect((await api.getProfile('target')).follow_category).toBe('friend')
})

test('profile reports a null category when not following', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'target')
  await register(api, 'viewer')

  const profile = await api.getProfile('target')
  expect(profile.is_following).toBe(false)
  expect(profile.follow_category).toBeNull()
})

test('a family-only post reaches only family-labeled viewers', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'viewer')
  await register(api, 'author')
  // The author labels the viewer, then posts to family only.
  await api.followUser('viewer', 'friend')
  const post = await api.createPost({ caption: 'family only', audience: 'family' })

  // A friend is too far out for a family-only post.
  await loginAs(api, 'viewer')
  await expect(api.getPostDetails(post.post_identifier)).rejects.toThrow(
    'No post with that identifier',
  )

  // Promote the viewer to family and it becomes visible.
  await loginAs(api, 'author')
  await api.setFollowCategory('viewer', 'family')
  await loginAs(api, 'viewer')
  const details = await api.getPostDetails(post.post_identifier)
  expect(details.audience).toBe('family')
})

test('a friends post reaches friends and family but not plain followers', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'plain')
  await register(api, 'author')
  await api.followUser('plain', 'following')
  const post = await api.createPost({ caption: 'for friends', audience: 'friends' })

  await loginAs(api, 'plain')
  await expect(api.getPostDetails(post.post_identifier)).rejects.toThrow(
    'No post with that identifier',
  )
})

test('the author always sees their own restricted post', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({ caption: 'private', audience: 'family' })
  const details = await api.getPostDetails(post.post_identifier)
  expect(details.audience).toBe('family')
})

test('the followed feed can be filtered to an exact group', async () => {
  const api = new StatefulStubbedAPI()
  // Two authors, each with a public post.
  await register(api, 'fam')
  const famPost = await api.createPost({ image_url: 'https://example.com/f.jpg', caption: 'fam post' })
  await register(api, 'fri')
  const friPost = await api.createPost({ image_url: 'https://example.com/r.jpg', caption: 'fri post' })

  await register(api, 'viewer')
  await api.followUser('fam', 'family')
  await api.followUser('fri', 'friend')

  const all = (await api.getFollowedFeed(0)).map((p) => p.post_identifier)
  expect(all).toContain(famPost.post_identifier)
  expect(all).toContain(friPost.post_identifier)

  const familyOnly = (await api.getFollowedFeed(0, 'family')).map((p) => p.post_identifier)
  expect(familyOnly).toEqual([famPost.post_identifier])

  const friendOnly = (await api.getFollowedFeed(0, 'friend')).map((p) => p.post_identifier)
  expect(friendOnly).toEqual([friPost.post_identifier])
})

// --- Saved posts (#193) ------------------------------------------------------

test('saving a post lists it as saved, newest save first', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const first = await api.createPost({ caption: 'one' })
  const second = await api.createPost({ caption: 'two' })

  await register(api, 'saver')
  expect(await api.getSavedPosts(0)).toEqual([])

  await api.savePost(first.post_identifier)
  await api.savePost(second.post_identifier)

  const saved = await api.getSavedPosts(0)
  expect(saved.map((p) => p.post_identifier)).toEqual([
    second.post_identifier,
    first.post_identifier,
  ])
  expect(saved.every((p) => p.is_saved)).toBe(true)
})

test('a post cannot be saved twice', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({ caption: 'one' })

  await register(api, 'saver')
  await api.savePost(post.post_identifier)
  await expect(api.savePost(post.post_identifier)).rejects.toThrow('Already saved post')
})

test('unsaving removes the post from the saved list', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({ caption: 'one' })

  await register(api, 'saver')
  await api.savePost(post.post_identifier)
  await api.unsavePost(post.post_identifier)

  expect(await api.getSavedPosts(0)).toEqual([])
  await expect(api.unsavePost(post.post_identifier)).rejects.toThrow('Post not saved yet')
})

test('a since-hidden post drops off the saved list', async () => {
  const api = new StatefulStubbedAPI()
  // 'reviewable' is the stub's seam for content the report-triggered re-review
  // rejects (issue #467) — it passes at creation and is hidden once reported.
  await register(api, 'author')
  const post = await api.createPost({ caption: 'reviewable one' })

  // The saver bookmarks it while it is still visible.
  await register(api, 'saver')
  await api.savePost(post.post_identifier)
  expect((await api.getSavedPosts(0)).length).toBe(1)

  // One report is enough — but only because the content itself fails review.
  await register(api, 'reporter')
  await api.reportPost(post.post_identifier, 'bad')

  // Back as the saver: the now-hidden post no longer renders on the list.
  await api.login({ username_or_email: 'saver', password: 'password123' })
  expect(await api.getSavedPosts(0)).toEqual([])
})

test('no number of reports hides a post whose content passes review (#467)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({ caption: 'a perfectly fine caption' })

  for (let i = 0; i < 6; i += 1) {
    await register(api, `reporter${i}`)
    await api.reportPost(post.post_identifier, 'bad')
  }

  // Still visible to a fresh viewer: reports open a moderation review in the
  // real backend, they are not a takedown vote.
  await register(api, 'viewer')
  const feed = await api.getFeed(0)
  expect(feed.some((p) => p.post_identifier === post.post_identifier)).toBe(true)
})

test('setProfilePhoto reports pending then serializes the approved photo (#7)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  const res = await api.setProfilePhoto({ image_url: 'https://b.s3.amazonaws.com/ada/a.jpeg' })
  // The response mirrors the async backend contract: it reports 'pending'...
  expect(res.profile_image_status).toBe('pending')
  // ...but the stub has no classifier, so the photo is already approved and live.
  const profile = await api.getProfile('ada')
  expect(profile.profile_image_url).toBe('https://b.s3.amazonaws.com/ada/a.jpeg')
})

test('an author photo appears next to their name in feed and comments (#7)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  await api.setProfilePhoto({ image_url: 'https://b.s3.amazonaws.com/ada/a.jpeg' })
  const post = await api.createPost({ caption: 'hello world caption' })

  const own = await api.getPostsForUser('ada', 0)
  const row = own.find((p) => p.post_identifier === post.post_identifier)
  expect(row?.author_profile_image_url).toBe('https://b.s3.amazonaws.com/ada/a.jpeg')

  const comment = await api.commentOnPost(post.post_identifier, 'nice one here friend')
  const comments = await api.getCommentsForThread(comment.comment_thread_identifier, 0)
  expect(comments[0]?.author_profile_image_url).toBe('https://b.s3.amazonaws.com/ada/a.jpeg')
})

test('removeProfilePhoto clears the photo (#7)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  await api.setProfilePhoto({ image_url: 'https://b.s3.amazonaws.com/ada/a.jpeg' })

  const res = await api.removeProfilePhoto()
  expect(res.profile_image_status).toBe('none')
  const profile = await api.getProfile('ada')
  expect(profile.profile_image_url).toBeNull()
})

test('other users never see your pending photo status (#7)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  await api.setProfilePhoto({ image_url: 'https://b.s3.amazonaws.com/ada/a.jpeg' })

  await register(api, 'bob')
  const adaFromBob = await api.getProfile('ada')
  // The owner-only moderation fields are not exposed to other viewers.
  expect(adaFromBob.profile_image_status).toBeUndefined()
  expect(adaFromBob.pending_profile_image_url).toBeUndefined()
  // But the approved photo is visible to everyone.
  expect(adaFromBob.profile_image_url).toBe('https://b.s3.amazonaws.com/ada/a.jpeg')
})

test('a post round-trips its caption font and background color (#318)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const created = await api.createPost({
    caption: 'styled words',
    caption_font: 'serif',
    background_color: 'mint',
  })

  const details = await api.getPostDetails(created.post_identifier)
  expect(details.caption_font).toBe('serif')
  expect(details.background_color).toBe('mint')

  await register(api, 'viewer')
  const feed = await api.getFeed(0)
  const post = feed.find((p) => p.post_identifier === created.post_identifier)
  expect(post?.caption_font).toBe('serif')
  expect(post?.background_color).toBe('mint')
})

test('a post defaults caption font and background color when unset (#318)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const created = await api.createPost({ caption: 'plain' })

  const details = await api.getPostDetails(created.post_identifier)
  expect(details.caption_font).toBe('default')
  expect(details.background_color).toBe('default')
})

test('a comment round-trips its inline formatting spans (#318)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({ caption: 'nice' })

  const spans = [
    { start: 0, end: 4, bold: true, italic: false, size: 'normal' as const },
    { start: 5, end: 9, bold: false, italic: true, size: 'large' as const },
  ]
  const comment = await api.commentOnPost(post.post_identifier, 'love this', spans)

  const comments = await api.getCommentsForThread(comment.comment_thread_identifier, 0)
  expect(comments[0].body).toBe('love this')
  expect(comments[0].body_formatting).toEqual(spans)
})

test('a comment with no formatting reports null spans (#318)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({ caption: 'nice' })
  const comment = await api.commentOnPost(post.post_identifier, 'plain comment')

  const comments = await api.getCommentsForThread(comment.comment_thread_identifier, 0)
  expect(comments[0].body_formatting).toBeNull()
})

test('interest options expose the preset vocabulary', async () => {
  const api = new StatefulStubbedAPI()
  const { options } = await api.getInterestOptions()
  expect(options.length).toBeGreaterThan(0)
  expect(options.map((o) => o.slug)).toContain('nature')
})

test('setInterests stores presets and maps positive freeform to buckets (#446)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  const result = await api.setInterests({ categories: ['nature'], freeform: ['music', 'hiking'] })
  // "music" maps to the music bucket; "hiking" maps to none but is still kept.
  expect(result.categories).toEqual(['music', 'nature'])
  expect(result.freeform.accepted).toEqual(['music', 'hiking'])
  expect(result.freeform.rejected).toEqual([])

  const current = await api.getInterests()
  expect(current.categories).toEqual(['music', 'nature'])
  expect(current.freeform).toEqual(['music', 'hiking'])
})

test('setInterests rejects non-positive freeform terms (#446)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  const result = await api.setInterests({ categories: [], freeform: ['negative energy'] })
  expect(result.freeform.accepted).toEqual([])
  expect(result.freeform.rejected).toHaveLength(1)
  const current = await api.getInterests()
  expect(current.freeform).toEqual([])
})

test('setInterests full-replace removes omitted selections (#446)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  await api.setInterests({ categories: ['nature', 'music'], freeform: ['sports'] })

  // Resubmit with less: dropped preset and freeform are gone.
  const result = await api.setInterests({ categories: ['music'], freeform: [] })
  expect(result.categories).toEqual(['music'])
  const current = await api.getInterests()
  expect(current.categories).toEqual(['music'])
  expect(current.freeform).toEqual([])
})

test('interests picked at registration are applied (#446)', async () => {
  const api = new StatefulStubbedAPI()
  await api.register({
    username: 'grace',
    email: 'grace@example.com',
    password: 'password123',
    interest_categories: ['nature'],
    interest_freeform: ['music'],
  })
  const current = await api.getInterests()
  expect(current.categories).toEqual(['music', 'nature'])
})

test('setInterests reports a repeated rejected term once and bounds the list (#446)', async () => {
  // The stub must mirror the backend's _normalize_freeform_terms: dedupe before
  // deciding a term's fate, and bound the rejected list. Otherwise stub-backed
  // tests and offline mode see behavior production doesn't have.
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')

  const bad = 'negative energy'
  const tooLong = 'z'.repeat(101)
  const result = await api.setInterests({
    categories: [],
    freeform: [bad, bad.toUpperCase(), tooLong, tooLong],
  })

  // Four entries, two distinct problems.
  expect(result.freeform.rejected).toHaveLength(2)
  // Keys the UI builds from these must be distinct.
  expect(new Set(result.freeform.rejected.map((r) => r.text)).size).toBe(2)
})

test('setInterests bounds a flood of rejected terms (#446)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'grace')

  const flood = Array.from({ length: 200 }, (_, i) => 'z'.repeat(101) + i)
  const result = await api.setInterests({ categories: [], freeform: flood })
  expect(result.freeform.rejected.length).toBeLessThanOrEqual(20)
})

test('setInterests bounds the echoed text of a huge rejected term (#446)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'hopper')

  const huge = 'y'.repeat(500)
  const result = await api.setInterests({ categories: [], freeform: [huge] })
  const echoed = result.freeform.rejected[0].text
  expect(echoed.length).toBeLessThanOrEqual(201) // 200 + the ellipsis
  expect(echoed.endsWith('…')).toBe(true)
  // Still clearly over the per-term limit.
  expect(echoed.length).toBeGreaterThan(100)
})

// --- Who liked this (#478) ---------------------------------------------------

test('the author sees who liked their post, newest like first', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({
    image_url: 'https://example.com/a.jpg',
    caption: 'a sunny day',
  })

  await register(api, 'early')
  await api.likePost(post.post_identifier)
  await register(api, 'later')
  await api.likePost(post.post_identifier)

  await api.login({ username_or_email: 'author', password: 'password123' })
  const likers = await api.getPostLikers(post.post_identifier, 0)

  expect(likers.map((u) => u.username)).toEqual(['later', 'early'])
})

test("you cannot see who liked someone else's post", async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({
    image_url: 'https://example.com/a.jpg',
    caption: 'a sunny day',
  })

  await register(api, 'viewer')
  await api.likePost(post.post_identifier)

  await expect(api.getPostLikers(post.post_identifier, 0)).rejects.toThrow(ApiError)
})

test('a post nobody liked lists nobody', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({
    image_url: 'https://example.com/a.jpg',
    caption: 'a sunny day',
  })

  expect(await api.getPostLikers(post.post_identifier, 0)).toEqual([])
})

test('the comment author sees who liked their comment; the post author does not', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({
    image_url: 'https://example.com/a.jpg',
    caption: 'a sunny day',
  })

  await register(api, 'commenter')
  const comment = await api.commentOnPost(post.post_identifier, 'lovely')

  await register(api, 'fan')
  await api.likeComment(
    post.post_identifier,
    comment.comment_thread_identifier,
    comment.comment_identifier,
  )

  await api.login({ username_or_email: 'commenter', password: 'password123' })
  const likers = await api.getCommentLikers(
    post.post_identifier,
    comment.comment_thread_identifier,
    comment.comment_identifier,
    0,
  )
  expect(likers.map((u) => u.username)).toEqual(['fan'])

  // Owning the post is not owning the comment.
  await api.login({ username_or_email: 'author', password: 'password123' })
  await expect(
    api.getCommentLikers(
      post.post_identifier,
      comment.comment_thread_identifier,
      comment.comment_identifier,
      0,
    ),
  ).rejects.toThrow(ApiError)
})

test('searchUsers matches by case-insensitive prefix, sorted, excluding yourself', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'Bobby')
  await register(api, 'bobcat')
  await register(api, 'abob')

  await register(api, 'bob')
  const results = await api.searchUsers('BOB')

  // Prefix match only ("abob" is out), ordered by username, and the searcher
  // ("bob") never appears in their own results.
  expect(results.map((u) => u.username)).toEqual(['Bobby', 'bobcat'])
})

test('searchUsers pages deterministic batches of ten, short batch marking the end', async () => {
  const api = new StatefulStubbedAPI()
  // 12 matches: bob00..bob11.
  for (let i = 0; i < 12; i += 1) {
    await register(api, `bob${String(i).padStart(2, '0')}`)
  }

  await register(api, 'viewer')

  const first = await api.searchUsers('bob')
  expect(first.map((u) => u.username)).toEqual(
    Array.from({ length: 10 }, (_, i) => `bob${String(i).padStart(2, '0')}`),
  )

  // The default batch is 0.
  expect(await api.searchUsers('bob', 0)).toEqual(first)

  const second = await api.searchUsers('bob', 1)
  expect(second.map((u) => u.username)).toEqual(['bob10', 'bob11'])

  expect(await api.searchUsers('bob', 2)).toEqual([])
})

test('searchUsers returns an empty second batch when exactly ten users match', async () => {
  const api = new StatefulStubbedAPI()
  for (let i = 0; i < 10; i += 1) {
    await register(api, `bob${i}`)
  }

  await register(api, 'viewer')

  expect(await api.searchUsers('bob')).toHaveLength(10)
  // A full first batch does not imply more: the boundary check must come back
  // empty rather than repeating or overflowing the first page.
  expect(await api.searchUsers('bob', 1)).toEqual([])
})

test('searchUsers hides anyone who blocked the searcher, but not those they blocked', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'bobblocker')
  await register(api, 'bobvictim')
  await register(api, 'viewer')
  await api.toggleBlock('bobvictim')

  await api.login({ username_or_email: 'bobblocker', password: 'password123' })
  await api.toggleBlock('viewer')

  await api.login({ username_or_email: 'viewer', password: 'password123' })
  const results = await api.searchUsers('bob')

  // Blocking someone doesn't hide them from you; being blocked does.
  expect(results.map((u) => u.username)).toEqual(['bobvictim'])
})

// --- Top posts scoreboard (#558) ---------------------------------------------

test('top posts rank public posts by likes and skip restricted ones', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const quiet = await api.createPost({ caption: 'quiet' })
  const loved = await api.createPost({ caption: 'loved' })
  await api.createPost({ caption: 'family only', audience: 'family' })

  await register(api, 'fan')
  await api.likePost(loved.post_identifier)

  const top = (await api.getTopPosts(0, 'week')).map((p) => p.post_identifier)
  expect(top).toEqual([loved.post_identifier, quiet.post_identifier])
})

test('top posts leave out private accounts, even for their followers', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'secret')
  await api.setAccountPrivacy(true)
  await api.createPost({ caption: 'private account post' })
  await register(api, 'open')
  const openPost = await api.createPost({ caption: 'public account post' })

  await register(api, 'viewer')
  expect((await api.getTopPosts(0, 'week')).map((p) => p.post_identifier)).toEqual([
    openPost.post_identifier,
  ])
})

test('a report-hidden post ranks for its author only, unapproved ones for nobody', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  // 'moderated' is the stub's stand-in for a post a moderator hid after
  // reports; 'borderline' is a classifier rejection.
  const reportHidden = await api.createPost({ caption: 'moderated post' })
  await api.createPost({ caption: 'borderline post' })

  expect((await api.getTopPosts(0, 'week')).map((p) => p.post_identifier)).toEqual([
    reportHidden.post_identifier,
  ])

  await register(api, 'viewer')
  expect(await api.getTopPosts(0, 'week')).toEqual([])
})

test('top posts only include posts created within the period', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({ caption: 'now' })

  vi.useFakeTimers({ now: Date.now() + 2 * 24 * 60 * 60 * 1000, toFake: ['Date'] })
  try {
    expect(await api.getTopPosts(0, 'day')).toEqual([])
    const week = (await api.getTopPosts(0, 'week')).map((p) => p.post_identifier)
    expect(week).toEqual([post.post_identifier])
  } finally {
    vi.useRealTimers()
  }
})

test('top posts stay within the viewer\'s age band', async () => {
  const api = new StatefulStubbedAPI()
  const thisYear = new Date().getFullYear()
  await api.register({
    username: 'teen',
    email: 'teen@example.com',
    password: 'password123',
    date_of_birth: `${thisYear - 16}-01-01`,
  })
  const teenPost = await api.createPost({ caption: 'teen post' })

  await register(api, 'adult')
  const adultPost = await api.createPost({ caption: 'adult post' })
  expect((await api.getTopPosts(0, 'week')).map((p) => p.post_identifier)).toEqual([
    adultPost.post_identifier,
  ])

  await api.login({ username_or_email: 'teen', password: 'password123' })
  expect((await api.getTopPosts(0, 'week')).map((p) => p.post_identifier)).toEqual([
    teenPost.post_identifier,
  ])
})

// --- Top profiles scoreboard (#588) ------------------------------------------

test('top profiles rank public accounts by followers and skip those with none', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'popular')
  await register(api, 'modest')
  await register(api, 'lonely')
  await register(api, 'fanone')
  await api.followUser('popular')
  await api.followUser('modest')
  await register(api, 'fantwo')
  await api.followUser('popular')

  expect((await api.getTopProfiles(0)).map((p) => [p.username, p.follower_count])).toEqual([
    ['popular', 2],
    ['modest', 1],
  ])
})

test('top profiles leave out private and blocked accounts', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'secret')
  await api.setAccountPrivacy(true)
  await register(api, 'rude')
  await register(api, 'viewer')
  await api.followUser('rude')
  await api.followUser('secret')
  expect((await api.getTopProfiles(0)).map((p) => p.username)).toEqual(['rude'])

  await api.toggleBlock('rude')
  expect(await api.getTopProfiles(0)).toEqual([])
})

test('a deleted follower no longer counts toward top profiles', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'popular')
  await register(api, 'fan')
  await api.followUser('popular')
  await api.deleteAccount()

  await register(api, 'viewer')
  expect(await api.getTopProfiles(0)).toEqual([])
})

// --- Private accounts (issue #96) -------------------------------------------

async function privateAuthorWithPost(api: StatefulStubbedAPI) {
  await register(api, 'author')
  await api.setAccountPrivacy(true)
  const post = await api.createPost({ image_url: 'https://example.com/a.jpg', caption: 'hi' })
  await register(api, 'viewer')
  return post
}

test('following a private account files a request and hides its posts until approved', async () => {
  const api = new StatefulStubbedAPI()
  const post = await privateAuthorWithPost(api)

  const response = await api.followUser('author', 'friend')
  expect(response.follow_request_pending).toBe(true)
  expect(await api.getPostsForUser('author', 0)).toEqual([])
  const locked = await api.getProfile('author')
  expect(locked.is_private).toBe(true)
  expect(locked.follow_request_pending).toBe(true)
  expect(locked.post_count).toBe(0)
  await expect(api.followUser('author')).rejects.toThrow('Follow already requested')

  await api.login({ username_or_email: 'author', password: 'password123' })
  expect((await api.getFollowRequests()).map((u) => u.username)).toEqual(['viewer'])
  expect((await api.getProfile('author')).follow_request_count).toBe(1)
  await api.approveFollowRequest('viewer')
  expect(await api.getFollowRequests()).toEqual([])

  await api.login({ username_or_email: 'viewer', password: 'password123' })
  const unlocked = await api.getProfile('author')
  expect(unlocked.is_following).toBe(true)
  expect(unlocked.follow_category).toBe('friend')
  expect((await api.getPostsForUser('author', 0)).map((p) => p.post_identifier)).toEqual([
    post.post_identifier,
  ])
})

test('a denied or cancelled request leaves the account locked', async () => {
  const api = new StatefulStubbedAPI()
  await privateAuthorWithPost(api)

  await api.followUser('author')
  await api.cancelFollowRequest('author')
  expect((await api.getProfile('author')).follow_request_pending).toBe(false)
  await expect(api.cancelFollowRequest('author')).rejects.toThrow('No follow request to cancel')

  await api.followUser('author')
  await api.login({ username_or_email: 'author', password: 'password123' })
  await api.denyFollowRequest('viewer')
  await api.login({ username_or_email: 'viewer', password: 'password123' })
  const profile = await api.getProfile('author')
  expect(profile.is_following).toBe(false)
  expect(profile.follow_request_pending).toBe(false)
})

test('going public approves pending requests', async () => {
  const api = new StatefulStubbedAPI()
  await privateAuthorWithPost(api)
  await api.followUser('author')

  await api.login({ username_or_email: 'author', password: 'password123' })
  await api.setAccountPrivacy(false)
  expect((await api.getCurrentUser()).is_private).toBe(false)

  await api.login({ username_or_email: 'viewer', password: 'password123' })
  expect((await api.getProfile('author')).is_following).toBe(true)
})

test('a private account shares its header but no counts or posts', async () => {
  const api = new StatefulStubbedAPI()
  await privateAuthorWithPost(api)

  const profile = await api.getPublicProfile('author')
  expect(profile.is_private).toBe(true)
  expect(profile.post_count).toBe(0)
  expect(await api.getPublicPostsForUser('author', 0)).toEqual([])
})

test('a non-follower cannot find or interact with a private post', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  await api.setAccountPrivacy(true)
  const post = await api.createPost({ image_url: 'https://example.com/a.jpg', caption: 'sunny #beach' })
  const comment = await api.commentOnPost(post.post_identifier, 'lovely')
  await register(api, 'viewer')

  expect(await api.getPostsByTag('beach', 0)).toEqual([])
  await expect(api.getPostDetails(post.post_identifier)).rejects.toThrow('No post with that identifier')
  await expect(api.likePost(post.post_identifier)).rejects.toThrow('No post with that identifier')
  await expect(api.reportPost(post.post_identifier, 'x')).rejects.toThrow('No post with that identifier')
  await expect(api.commentOnPost(post.post_identifier, 'hi')).rejects.toThrow('No post with that identifier')
  await expect(
    api.likeComment(post.post_identifier, comment.comment_thread_identifier, comment.comment_identifier),
  ).rejects.toThrow('Comment not found')
  await expect(
    api.reportComment(post.post_identifier, comment.comment_thread_identifier, comment.comment_identifier, 'x'),
  ).rejects.toThrow('Comment not found')
  await expect(api.getCommentsForPost(post.post_identifier, 0)).rejects.toThrow()
  await expect(api.getCommentsForThread(comment.comment_thread_identifier, 0)).rejects.toThrow()
  await expect(
    api.replyToCommentThread(post.post_identifier, comment.comment_thread_identifier, 'hi'),
  ).rejects.toThrow()

  await api.followUser('author')
  await api.login({ username_or_email: 'author', password: 'password123' })
  await api.approveFollowRequest('viewer')
  await api.login({ username_or_email: 'viewer', password: 'password123' })
  expect(await api.getPostsByTag('beach', 0)).toHaveLength(1)
  await api.likePost(post.post_identifier)
})

test('a private follow request is refused when either side blocked the other', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  await api.setAccountPrivacy(true)
  await register(api, 'viewer')
  await api.toggleBlock('author')

  await expect(api.followUser('author')).rejects.toThrow('User does not exist')
})

test('undoing a like or report is refused once the account goes private', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  const post = await api.createPost({ image_url: 'https://example.com/a.jpg', caption: 'hello' })
  await register(api, 'viewer')
  await api.likePost(post.post_identifier)
  await api.reportPost(post.post_identifier, 'x')

  await api.login({ username_or_email: 'author', password: 'password123' })
  await api.setAccountPrivacy(true)
  await api.login({ username_or_email: 'viewer', password: 'password123' })

  await expect(api.unlikePost(post.post_identifier)).rejects.toThrow('No post with that identifier')
  await expect(api.retractReportPost(post.post_identifier)).rejects.toThrow(
    'No post with that identifier',
  )
})

test('deleting a requester drops their pending follow request', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  await api.setAccountPrivacy(true)
  await register(api, 'viewer')
  await api.followUser('author')
  await api.deleteAccount()

  await api.login({ username_or_email: 'author', password: 'password123' })
  expect(await api.getFollowRequests()).toEqual([])
  expect((await api.getProfile('author')).follow_request_count).toBe(0)
})

test('a requester who verified into the other age band cannot be approved', async () => {
  const api = new StatefulStubbedAPI()
  await api.register({
    username: 'author',
    email: 'author@example.com',
    password: 'password123',
    date_of_birth: '1980-01-01',
  })
  await api.setAccountPrivacy(true)
  await register(api, 'viewer')
  await api.followUser('author')
  await api.verifyIdentity(`${new Date().getFullYear() - 16}-01-01`) // viewer is a minor

  await api.login({ username_or_email: 'author', password: 'password123' })
  expect(await api.getFollowRequests()).toEqual([])
  expect((await api.getProfile('author')).follow_request_count).toBe(0)
  await expect(api.approveFollowRequest('viewer')).rejects.toThrow('User does not exist')

  await api.setAccountPrivacy(false)
  expect((await api.getProfile('author')).follower_count).toBe(0)
})

test('follow requests page by request-id cursor, unaffected by answering rows', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'author')
  await api.setAccountPrivacy(true)
  for (const name of ['r1', 'r2', 'r3']) {
    await register(api, name)
    await api.followUser('author')
  }
  await api.login({ username_or_email: 'author', password: 'password123' })

  const first = await api.getFollowRequests()
  expect(first.map((r) => r.username)).toEqual(['r3', 'r2', 'r1'])
  await api.approveFollowRequest('r3')
  const older = await api.getFollowRequests(first[1].request_id)
  expect(older.map((r) => r.username)).toEqual(['r1'])
})

test('a request across age bands is refused up front', async () => {
  const api = new StatefulStubbedAPI()
  await api.register({
    username: 'author',
    email: 'author@example.com',
    password: 'password123',
    date_of_birth: '1980-01-01',
  })
  await api.setAccountPrivacy(true)
  await register(api, 'viewer')
  await api.verifyIdentity(`${new Date().getFullYear() - 16}-01-01`) // viewer is a minor

  await expect(api.followUser('author')).rejects.toThrow('User does not exist')
})

test('editPost replaces the caption and stamps edited_time, but refuses negative text (#462)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  const { post_identifier } = await api.createPost({ caption: 'sunny day' })

  const saved = await api.editPost(post_identifier, 'sunny day #beach')
  expect(saved.caption).toBe('sunny day #beach')
  expect(saved.tags).toEqual(['beach'])
  expect((await api.getPostDetails(post_identifier)).edited_time).not.toBeNull()

  await expect(api.editPost(post_identifier, 'a negative thought')).rejects.toBeInstanceOf(ApiError)
  expect((await api.getPostDetails(post_identifier)).caption).toBe('sunny day #beach')
})

test('audience changes are author-only and apply to listings at once (#650)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  const { post_identifier } = await api.createPost({ caption: 'sunny day' })
  const { comment_thread_identifier, comment_identifier } = await api.commentOnPost(
    post_identifier,
    'lovely',
  )

  await api.setCommentAudience(
    post_identifier,
    comment_thread_identifier,
    comment_identifier,
    'friends',
  )
  const [listed] = await api.getCommentsForThread(comment_thread_identifier, 0)
  expect(listed.audience).toBe('friends')

  await register(api, 'bob')
  expect(await api.getCommentsForThread(comment_thread_identifier, 0)).toEqual([])
  await expect(api.setPostAudience(post_identifier, 'family')).rejects.toBeInstanceOf(ApiError)
  await expect(
    api.setCommentAudience(
      post_identifier,
      comment_thread_identifier,
      comment_identifier,
      'public',
    ),
  ).rejects.toBeInstanceOf(ApiError)
})

test('editComment is author-only and keeps the original on a rejection (#462)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  const { post_identifier } = await api.createPost({ caption: 'sunny day' })
  const { comment_thread_identifier, comment_identifier } = await api.commentOnPost(
    post_identifier,
    'lovely',
  )

  const saved = await api.editComment(
    post_identifier,
    comment_thread_identifier,
    comment_identifier,
    'so lovely',
    [{ start: 0, end: 2, bold: true, italic: false, size: 'normal' }],
  )
  expect(saved.body).toBe('so lovely')
  expect(saved.edited_time).not.toBeNull()

  await expect(
    api.editComment(post_identifier, comment_thread_identifier, comment_identifier, 'negative'),
  ).rejects.toBeInstanceOf(ApiError)

  await register(api, 'bob')
  await expect(
    api.editComment(post_identifier, comment_thread_identifier, comment_identifier, 'mine now'),
  ).rejects.toBeInstanceOf(ApiError)
  const [listed] = await api.getCommentsForThread(comment_thread_identifier, 0)
  expect(listed.body).toBe('so lovely')
})

// ---------------------------------------------------------------------------
// Google sign-in consent gate (mirrors login_user_google)
// ---------------------------------------------------------------------------

/** An unsigned token carrying the claims the stub reads. Not a credential. */
function googleIdToken(sub: string, email: string, nonce?: string): string {
  const encode = (value: object) =>
    btoa(JSON.stringify(value)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
  return `${encode({ alg: 'none' })}.${encode({ sub, email, email_verified: true, nonce })}.sig`
}

test('a Google sign-in that would create an account is refused without consent', async () => {
  const api = new StatefulStubbedAPI()
  const idToken = googleIdToken('sub-1', 'hopefulperson@example.com')

  await expect(api.loginWithGoogle({ id_token: idToken })).rejects.toMatchObject({
    status: 403,
    message: 'policy_acceptance_required',
  })
  await expect(
    api.loginWithGoogle({ id_token: idToken, accepted_policies: false }),
  ).rejects.toThrow('policy_acceptance_required')
  expect(api.isAuthenticated()).toBe(false)

  // Nothing was written, so the retry with consent creates the account.
  const created = await api.loginWithGoogle({ id_token: idToken, accepted_policies: true })
  if (isTwoFactorRequired(created)) throw new Error('unexpected two-factor challenge')
  expect(created.created_account).toBe(true)
  expect(api.isAuthenticated()).toBe(true)
})

test('an existing Google member signs back in without consent', async () => {
  const api = new StatefulStubbedAPI()
  const idToken = googleIdToken('sub-1', 'hopefulperson@example.com')
  const first = await api.loginWithGoogle({ id_token: idToken, accepted_policies: true })

  const second = await api.loginWithGoogle({ id_token: idToken })

  if (isTwoFactorRequired(first) || isTwoFactorRequired(second)) {
    throw new Error('unexpected two-factor challenge')
  }
  expect(second.user_id).toBe(first.user_id)
  expect(second.created_account).toBe(false)
})

test('linking Google to an existing password account needs no consent', async () => {
  const api = new StatefulStubbedAPI()
  const registered = await register(api, 'existingperson')

  const linked = await api.loginWithGoogle({
    id_token: googleIdToken('sub-1', 'existingperson@example.com'),
  })

  if (isTwoFactorRequired(linked)) throw new Error('unexpected two-factor challenge')
  expect(linked.user_id).toBe(registered.user_id)
  expect(linked.created_account).toBe(false)
})

describe('setMood (#628)', () => {
  test('stores a preset or positive free text and shows it on the profile', async () => {
    const api = new StatefulStubbedAPI()
    await register(api, 'moody')

    expect((await api.setMood({ mood: MOOD_PRESETS[0] })).mood).toBe(MOOD_PRESETS[0])
    expect((await api.getProfile('moody')).mood).toBe(MOOD_PRESETS[0])

    expect((await api.setMood({ mood: '  🌈 Bright  ' })).mood).toBe('🌈 Bright')
    expect((await api.getPublicProfile('moody')).mood).toBe('🌈 Bright')
  })

  test('rejects free text that breaks the text rules and keeps the old mood', async () => {
    const api = new StatefulStubbedAPI()
    await register(api, 'moody')
    await api.setMood({ mood: MOOD_PRESETS[1] })

    for (const bad of ['negative', 'a;b', 'two\nlines', 'Hi there', 'Hi there', 'x'.repeat(MAX_MOOD_LENGTH + 1)]) {
      await expect(api.setMood({ mood: bad })).rejects.toBeInstanceOf(ApiError)
    }
    expect((await api.getProfile('moody')).mood).toBe(MOOD_PRESETS[1])
  })

  test('getBlockedUsers hides the mood of an account that blocked the viewer back', async () => {
    const api = new StatefulStubbedAPI()
    await register(api, 'calmone')
    await api.setMood({ mood: MOOD_PRESETS[2] })
    await register(api, 'sunnyone')
    await api.setMood({ mood: MOOD_PRESETS[9] })
    await api.toggleBlock('calmone')
    await register(api, 'viewer')
    await api.toggleBlock('calmone')
    await api.toggleBlock('sunnyone')
    await api.login({ username_or_email: 'sunnyone', password: 'password123' })
    await api.toggleBlock('viewer')
    await api.login({ username_or_email: 'viewer', password: 'password123' })

    const moods = Object.fromEntries((await api.getBlockedUsers()).map((u) => [u.username, u.author_mood]))
    expect(moods).toEqual({ calmone: MOOD_PRESETS[2], sunnyone: '' })
  })

  test('posts carry their author’s mood', async () => {
    const api = new StatefulStubbedAPI()
    await register(api, 'moody')
    await api.setMood({ mood: MOOD_PRESETS[0] })
    await api.createPost({ caption: 'words only' })

    const posts = await api.getPostsForUser('moody', 0)
    expect(posts).toHaveLength(1)
    expect(posts[0].author_mood).toBe(MOOD_PRESETS[0])
  })

  test('a blank mood clears it', async () => {
    const api = new StatefulStubbedAPI()
    await register(api, 'moody')
    await api.setMood({ mood: MOOD_PRESETS[2] })

    expect((await api.setMood({ mood: '   ' })).mood).toBe('')
    expect((await api.getProfile('moody')).mood).toBe('')
  })
})

test('an original replaces the photo of your own post and uses a slot (#651)', async () => {
  const api = new StatefulStubbedAPI()
  await register(api, 'ada')
  const { post_identifier } = await api.createPost({ caption: 'sunny', image_url: 'http://img/old.jpg' })

  expect(await api.replacePostImage(post_identifier, 'http://img/new.jpg')).toEqual({ image_replacement: null })
  const details = await api.getPostDetails(post_identifier)
  expect(details).toMatchObject({ image_url: 'http://img/new.jpg', is_uncompressed: true, image_replacement: null })
  expect((await api.getUncompressedQuota()).uncompressed_images_used).toBe(1)
  await expect(api.replacePostImage(post_identifier, 'http://img/x.jpg')).rejects.toThrow(/already uncompressed/)

  await register(api, 'bob')
  expect(await api.getPostDetails(post_identifier)).not.toHaveProperty('image_replacement')
  await expect(api.replacePostImage(post_identifier, 'http://img/x.jpg')).rejects.toBeInstanceOf(ApiError)
})

describe('passkeys (issue #694)', () => {
  const unpadded = (text: string) => text.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')

  /** What a browser answers: it decodes the challenge to bytes and encodes those again. */
  function answer(challenge: string, id = 'device-1') {
    const bytes = atob(challenge.replace(/-/g, '+').replace(/_/g, '/'))
    const clientDataJSON = unpadded(btoa(JSON.stringify({ challenge: unpadded(btoa(bytes)) })))
    return { id, rawId: id, type: 'public-key', response: { clientDataJSON } } as never
  }

  const approve = async (api: StatefulStubbedAPI, password = 'password123') =>
    (await api.startAddingPasskey({ password })).challenge

  test('challenges survive the trip through a browser', async () => {
    const api = new StatefulStubbedAPI()
    await register(api, 'ada')
    // Ids in the stub grow, so try challenges of several lengths.
    for (let i = 0; i < 12; i++) {
      await api.finishAddingPasskey({ credential: answer(await approve(api), `device-${i}`) })
      const { challenge } = await api.getPasskeyLoginOptions()
      const session = await api.loginWithPasskey({ credential: answer(challenge, `device-${i}`) })
      expect(session.username).toBe('ada')
    }
  })

  test('signing in is a device of its own, which can be signed out', async () => {
    const api = new StatefulStubbedAPI()
    await register(api, 'ada')
    const firstToken = api.getToken()
    await api.finishAddingPasskey({ credential: answer(await approve(api)) })
    const { challenge } = await api.getPasskeyLoginOptions()
    await api.loginWithPasskey({ credential: answer(challenge), remember_me: true })
    const passkeyToken = api.getToken()
    expect((await api.getSignedInDevices()).devices).toHaveLength(2)

    api.setToken(firstToken)
    await api.signOutOtherDevices()

    api.setToken(passkeyToken)
    await expect(api.getSignedInDevices()).rejects.toMatchObject({ status: 401 })
  })

  test('changing the password cancels a passkey being added but keeps finished ones', async () => {
    const api = new StatefulStubbedAPI()
    await register(api, 'ada')
    await api.finishAddingPasskey({ credential: answer(await approve(api)) })
    const pending = await approve(api)

    await api.changePassword({ password: 'password123', new_password: 'NewPassword1-' })

    await expect(
      api.finishAddingPasskey({ credential: answer(pending, 'device-2') }),
    ).rejects.toMatchObject({ message: 'invalid_passkey' })
    expect((await api.getPasskeys()).passkeys).toHaveLength(1)
  })

  test('turning on two-factor cancels a passkey being added', async () => {
    const api = new StatefulStubbedAPI()
    await register(api, 'ada')
    const pending = await approve(api)
    await api.setupTotp()
    await api.confirmTotp({ password: 'password123', totp_code: STUB_TOTP_CODE })
    await expect(
      api.finishAddingPasskey({ credential: answer(pending) }),
    ).rejects.toMatchObject({ message: 'invalid_passkey' })
  })

  test('a Google-only account needs a token with a new nonce', async () => {
    const api = new StatefulStubbedAPI()
    const signInToken = googleIdToken('sub-1', 'hopefulperson@example.com')
    await api.loginWithGoogle({ id_token: signInToken, accepted_policies: true })
    const refused = { message: 'reauthentication_required' }
    await expect(api.startAddingPasskey({ id_token: signInToken })).rejects.toMatchObject(refused)

    const nonce = await api.getPasskeyGoogleNonce()
    const id_token = googleIdToken('sub-1', 'hopefulperson@example.com', nonce)
    const { challenge } = await api.startAddingPasskey({ id_token })
    await expect(api.startAddingPasskey({ id_token })).rejects.toMatchObject(refused)
    await api.finishAddingPasskey({ credential: answer(challenge) })
    expect((await api.getPasskeys()).passkeys).toHaveLength(1)
  })

  test('resetting the password cancels a passkey being added', async () => {
    const api = new StatefulStubbedAPI()
    await register(api, 'ada')
    const pending = await approve(api)

    await api.requestReset({ username_or_email: 'ada' })
    const { reset_token } = await api.verifyReset({
      username_or_email: 'ada',
      verification_token: 'stub_verification_token_ada',
    })
    await api.resetPassword({
      username: 'ada', email: 'ada@example.com', password: 'newpassword1', reset_token,
    })
    await api.login({ username_or_email: 'ada', password: 'newpassword1' })

    await expect(
      api.finishAddingPasskey({ credential: answer(pending) }),
    ).rejects.toMatchObject({ message: 'invalid_passkey' })
  })
})
