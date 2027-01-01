import { SessionSupersededError, apiClient } from './client'
import { withRememberMeCookieLock } from './rememberMeCookieLock'
import {
  clearRemembered,
  isRemembered,
  loadLegacyRememberMeTokens,
  markRemembered,
} from './session'

/**
 * If the user chose "Remember Me", rotates the session and the remember-me
 * cookie on startup so the login survives across browser restarts (parity with
 * the native clients' WelcomeScreen auto-login).
 *
 * A remembered login only ever accompanies a persistent (localStorage) session,
 * so the session token is read straight from localStorage — never from an
 * ephemeral sessionStorage session, which we must not silently upgrade to
 * persistent. Best-effort and non-blocking: on any inconsistency or failure we
 * forget the remembered login and fall back to the existing session.
 */
export async function refreshRememberMeSession(): Promise<void> {
  if (!loadLegacyRememberMeTokens() && !isRemembered()) return
  // Storage is read inside the lock: another tab may rotate the session while
  // this one waits, and the old token would then be refused.
  await withRememberMeCookieLock(refreshWhileLocked)
}

async function refreshWhileLocked(): Promise<void> {
  // Credentials from before issue #268 are sent this once; the backend answers
  // by moving them into the cookie.
  const legacyTokens = loadLegacyRememberMeTokens()
  if (!legacyTokens && !isRemembered()) return
  const rememberedToken = localStorage.getItem('session_token')
  if (!rememberedToken) {
    // Nothing to refresh — stale, so forget it.
    clearRemembered()
    return
  }
  try {
    const result = await apiClient.loginWithRememberMe({
      session_management_token: rememberedToken,
      ...legacyTokens,
    })
    // Another tab signed in or out meanwhile; its session stands.
    if (localStorage.getItem('session_token') !== rememberedToken) return
    localStorage.setItem('session_token', result.session_management_token)
    // The remembered session lives only in localStorage; make sure no stray
    // ephemeral copies can shadow it.
    sessionStorage.removeItem('session_token')
    sessionStorage.removeItem('user_id')
    sessionStorage.removeItem('username')
    markRemembered()
  } catch (err) {
    // The user logged out or signed in again while this was in flight: leave
    // storage to whatever they did rather than writing over it.
    if (err instanceof SessionSupersededError) return
    if (localStorage.getItem('session_token') !== rememberedToken) return
    clearRemembered()
  }
}
