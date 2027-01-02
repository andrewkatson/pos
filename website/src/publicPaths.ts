/**
 * Routes that must render for a visitor who is not — and may not be able to be
 * — signed in.
 *
 * These are the pages an app store, a search engine, or a locked-out user
 * reaches directly: Apple's required Support URL and the two legal URLs. The
 * catch is that a stale session in storage makes startup do authenticated work
 * (remember-me rotation, push registration), and a suspended or unverified
 * account fails that work with `account_banned` / `email_not_verified` — whose
 * handlers bounce the tab to /login. That would throw exactly the people the
 * support page exists for off the support page, so on these paths the dead
 * session is cleared in place and the page stays put.
 *
 * Only the redirect is suppressed, never the startup work itself: push
 * registration is what subscribes a tab to foreground messages, and nothing
 * re-runs it on the client-side navigation that carries a signed-in reader
 * from here into the app.
 *
 * /delete-account is deliberately *not* here: it has to sign the visitor in
 * before it can delete anything, so it handles those same errors itself with a
 * message rather than silently continuing.
 * A session that has ended stays on it for that (see isDeleteAccountPath).
 */
export const PUBLIC_PATHS = [
  '/support',
  '/privacy-policy',
  '/terms-of-service',
  // The emailed link confirming a new address (issue #594) needs no session and
  // may be opened in a browser holding some other, dead one; bouncing to /login
  // would throw away the token in the URL.
  '/verify-email-change',
] as const

/**
 * True when `pathname` is one of the signed-out-reachable pages above.
 *
 * Matches the way React Router matches these routes, which ignores case and any
 * number of trailing slashes, so `/Support` and `/support//` count too. A URL
 * that renders the page but missed this check would still bounce to /login.
 */
export function isPublicPath(pathname: string): boolean {
  return (PUBLIC_PATHS as readonly string[]).includes(normalize(pathname))
}

/** True for the account deletion page, matched the same way. */
export function isDeleteAccountPath(pathname: string): boolean {
  return normalize(pathname) === '/delete-account'
}

function normalize(pathname: string): string {
  return pathname.toLowerCase().replace(/\/+$/, '')
}
