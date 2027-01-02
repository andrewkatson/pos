// Small helpers around the locally-persisted session, mirroring how the native
// clients read the signed-in user out of the keychain. The session token itself
// lives on the ApiClient; these helpers expose the current username/user id and
// clear everything on logout.
//
// Where the session is persisted depends on the "Remember Me" choice:
//   - remembered  -> localStorage   (survives browser restarts)
//   - not         -> sessionStorage (cleared when the tab/window closes, so the
//                                     session is ephemeral)
// Reads check both stores so callers don't need to know which one was used.

import { apiClient } from './client'
import { USERNAME_CHANGED_EVENT } from './sessionEvents'
import { parseFormerUsernames } from './formerUsernames'
import { resetPrivacyPolicyAcceptance } from '../auth/privacyPolicyConsent'

// former_usernames: names this account gave up during the session (issue #594),
// one "name<TAB>held-until epoch ms" per line. See useOwnUsernames.
// sign_in_id: marks one sign-in. Refreshing a remembered login replaces the token
// but not this, so the two can be told apart.
const SESSION_KEYS = ['session_token', 'user_id', 'username', 'former_usernames', 'sign_in_id'] as const

// The sign_in_id of the session this tab's ApiClient uses. The stored one can
// belong to a newer sign-in from another tab.
let tabSignInId: string | null = null

function readSessionValue(key: string): string | null {
  return localStorage.getItem(key) ?? sessionStorage.getItem(key)
}

/**
 * Persists the signed-in session. When `rememberMe` is true the session is kept
 * in localStorage (survives browser restarts); otherwise it lives in
 * sessionStorage and is dropped when the tab/window closes. The session is
 * written to exactly one store so a previous choice can't linger.
 */
export function persistSession(
  session: { session_management_token: string; user_id: string; username?: string },
  rememberMe: boolean,
): void {
  const store = rememberMe ? localStorage : sessionStorage
  const other = rememberMe ? sessionStorage : localStorage
  store.setItem('session_token', session.session_management_token)
  store.setItem('user_id', session.user_id)
  tabSignInId = crypto.getRandomValues(new Uint32Array(4)).join('-')
  store.setItem('sign_in_id', tabSignInId)
  // A fresh sign-in starts with no names given up.
  store.removeItem('former_usernames')
  if (session.username) {
    store.setItem('username', session.username)
  } else {
    // Don't let a username from a previous session linger in this store.
    store.removeItem('username')
  }
  SESSION_KEYS.forEach(key => other.removeItem(key))
  // Every sign-in is asked to accept the privacy policy (issue #620), even one
  // that replaces a session nobody logged out of first.
  resetPrivacyPolicyAcceptance()
}

export function getStoredSessionToken(): string | null {
  return readSessionValue('session_token')
}

export function getStoredSignInId(): string | null {
  return readSessionValue('sign_in_id')
}

/** The stored one differs once another tab has signed in again. */
export function getTabSignInId(): string | null {
  return tabSignInId
}

/** Makes this tab use the stored session, if there is one. */
export function restoreSession(): void {
  const token = getStoredSessionToken()
  if (!token) return
  apiClient.setToken(token)
  tabSignInId = getStoredSignInId()
  // It can be another account's, signed in from another tab.
  resetPrivacyPolicyAcceptance()
}

export function getCurrentUsername(): string | null {
  return readSessionValue('username')
}

/** The server's `former_username` / `former_username_held_until` pair: the
 * name this account gave up whose hold is still running, and until when. */
export interface HeldFormerUsername {
  former_username?: string | null
  former_username_held_until?: string | null
}

/**
 * Replaces the cached username after a rename (issue #594), in whichever store
 * holds the session, so "is this me?" checks keep recognising the account. Also
 * used to refresh a name another device changed. No-op without a session.
 *
 * `held` is the server's report of which old name is still reserved for this
 * account, and until when. Only that exact, server-confirmed name is remembered
 * as the user's own — never the name this tab happened to have cached, which
 * after a missed rename elsewhere may already belong to someone else.
 *
 * `requestedToken` is the session token the request that produced `username`
 * was made with. When given, nothing is written unless the stored session still
 * uses it: another tab may have signed in as a different account meanwhile
 * (localStorage is shared), and that account must not get this one's name.
 */
export function updateStoredUsername(
  username: string,
  held?: HeldFormerUsername,
  requestedToken?: string | null,
): void {
  for (const store of [localStorage, sessionStorage]) {
    const token = store.getItem('session_token')
    if (token !== null) {
      if (requestedToken !== undefined && token !== requestedToken) return
      const previous = store.getItem('username')
      const previousFormer = store.getItem('former_usernames') ?? ''
      const now = Date.now()
      const former = parseFormerUsernames(previousFormer, now).filter(entry => entry.name !== username)
      const heldName = held?.former_username
      const heldUntil = held?.former_username_held_until ? Date.parse(held.former_username_held_until) : Number.NaN
      if (heldName && heldName !== username && Number.isFinite(heldUntil) && heldUntil > now) {
        const existing = former.find(entry => entry.name === heldName)
        if (existing) existing.heldUntil = heldUntil
        else former.push({ name: heldName, heldUntil })
      }
      const nextFormer = former.map(e => `${e.name}\t${e.heldUntil}`).join('\n')
      if (previous === username && nextFormer === previousFormer) return
      store.setItem('username', username)
      store.setItem('former_usernames', nextFormer)
      // Lets views that already read the old name re-render (useCurrentUsername).
      window.dispatchEvent(new Event(USERNAME_CHANGED_EVENT))
      return
    }
  }
}

export function getCurrentUserId(): string | null {
  return readSessionValue('user_id')
}

/** Clears the persisted session and the in-memory token (used by logout/delete). */
export function clearSession(): void {
  apiClient.setToken(null)
  tabSignInId = null
  SESSION_KEYS.forEach(key => {
    localStorage.removeItem(key)
    sessionStorage.removeItem(key)
  })
  clearRemembered()
  // Acceptance belongs to the session that gave it; the next sign-in asks again.
  resetPrivacyPolicyAcceptance()
}

/**
 * Clears the session after a request that ends it. `signInId` is
 * getTabSignInId() from before the request. If there has been a newer sign-in,
 * in another tab say, that one stays and this returns false; the caller should
 * then reload, to restart with it.
 *
 * Compares sign-ins, not tokens: each new tab refreshes a remembered login,
 * which replaces its token.
 */
export function clearSessionUnlessReplaced(signInId: string | null): boolean {
  if (getStoredSessionToken() !== null && getStoredSignInId() !== signInId) return false
  clearSession()
  return true
}

/**
 * Logs out, locally even if the backend call fails. Returns false if the page is
 * reloading instead, with another tab's newer session.
 */
export async function logOut(): Promise<boolean> {
  const signInId = getTabSignInId()
  try {
    await apiClient.logout()
  } catch {
    // Same as the native apps: log out here regardless.
  }
  if (clearSessionUnlessReplaced(signInId)) return true
  window.location.reload()
  return false
}

// "Remember Me" credentials live in an HttpOnly cookie the backend sets, so no
// script on the page can read them (issue #268). All that is stored here is
// that there is one, so startup knows to rotate the session (see rememberMe.ts).
const REMEMBERED_KEY = 'remembered'

// Where the credentials themselves were kept before issue #268.
const LEGACY_SERIES_IDENTIFIER_KEY = 'series_identifier'
const LEGACY_LOGIN_COOKIE_TOKEN_KEY = 'login_cookie_token'

export interface LegacyRememberMeTokens {
  series_identifier: string
  login_cookie_token: string
}

/** Records that the backend set a remember-me cookie, and drops any legacy tokens. */
export function markRemembered(): void {
  clearLegacyRememberMeTokens()
  localStorage.setItem(REMEMBERED_KEY, '1')
}

export function isRemembered(): boolean {
  return localStorage.getItem(REMEMBERED_KEY) !== null
}

/** Tokens an older version of the site left in localStorage, if any. */
export function loadLegacyRememberMeTokens(): LegacyRememberMeTokens | null {
  const seriesIdentifier = localStorage.getItem(LEGACY_SERIES_IDENTIFIER_KEY)
  const loginCookieToken = localStorage.getItem(LEGACY_LOGIN_COOKIE_TOKEN_KEY)
  if (!seriesIdentifier || !loginCookieToken) {
    // If either key is missing, treat any partial state as stale.
    clearLegacyRememberMeTokens()
    return null
  }
  return { series_identifier: seriesIdentifier, login_cookie_token: loginCookieToken }
}

function clearLegacyRememberMeTokens(): void {
  localStorage.removeItem(LEGACY_SERIES_IDENTIFIER_KEY)
  localStorage.removeItem(LEGACY_LOGIN_COOKIE_TOKEN_KEY)
}

/**
 * Stops startup from using the remember-me cookie. Only the backend can clear
 * the cookie itself (logging out does); one left behind is no use alone, as the
 * remember endpoint also needs a live session token for the same account.
 */
export function clearRemembered(): void {
  localStorage.removeItem(REMEMBERED_KEY)
  clearLegacyRememberMeTokens()
}
