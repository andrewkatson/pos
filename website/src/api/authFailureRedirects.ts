import { apiClient } from './client'
import {
  clearSession,
  clearSessionUnlessReplaced,
  getStoredSessionToken,
  getTabSignInId,
} from './session'
import { isDeleteAccountPath, isPublicPath } from '../publicPaths'

/**
 * The bits of `window.location` these handlers need, injected so the wiring can
 * be tested without a real document.
 */
export interface LocationLike {
  pathname: () => string
  assign: (url: string) => void
  reload: () => void
}

/**
 * Install the global "this session is no longer usable" handlers.
 *
 * A restored session that turns out to be suspended, unverified or ended is dead: the
 * endpoints it would call all refuse it. Dropping it and landing on /login,
 * which explains why, is right nearly everywhere — but not on the pages that
 * are meant to be read signed out. A suspended user opening the support page to
 * find out how to appeal, or an App Store reviewer opening it with a stale
 * session in the tab, must not be redirected to a login screen they cannot get
 * past. On those paths the session is still cleared; the page just stays.
 */
export function installAuthFailureHandlers(location: LocationLike): void {
  const dropUnusableSession = (loginUrl: string) => {
    if (!clearSessionUnlessReplaced(getTabSignInId())) {
      // Another tab has signed in since, perhaps to an account that is fine.
      location.reload()
      return
    }
    if (isPublicPath(location.pathname())) return
    location.assign(loginUrl)
  }

  apiClient.setOnAccountBanned(() => dropUnusableSession('/login?suspended=1'))

  apiClient.setOnEmailNotVerified(() => dropUnusableSession('/login?verify_email=1'))

  // Signed out from another device (issue #699).
  apiClient.setOnSessionEnded(token => {
    const stored = getStoredSessionToken()
    if (stored !== null && stored !== token) {
      // Another tab has signed in again or refreshed the session since this one
      // loaded. Leave that one alone and restart with it, on the same URL: its
      // query may hold a token the page needs.
      location.reload()
      return
    }
    clearSession()
    // The deletion page has its own sign-in, which leads back to deleting.
    if (isPublicPath(location.pathname()) || isDeleteAccountPath(location.pathname())) return
    location.assign('/login?signed_out=1')
  })
}
