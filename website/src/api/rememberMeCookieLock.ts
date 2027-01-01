const LOCK_NAME = 'remember-me-cookie'

/** How long to wait for another request or tab before going ahead regardless,
 * so a stalled one can't block signing in. */
const MAX_WAIT_MS = 10_000

/**
 * Runs `task` while no other request that changes the remember-me cookie is in
 * flight, in this tab or another. The browser stores a response's cookie before
 * any script sees it, so a slow startup refresh could otherwise replace the
 * cookie of a newer sign-in with one that has been revoked.
 *
 * Not reentrant: `task` must not take the lock again.
 */
export async function withRememberMeCookieLock<T>(task: () => Promise<T>): Promise<T> {
  const locks = globalThis.navigator?.locks
  if (!locks) return task()

  const waiting = new AbortController()
  const timer = setTimeout(() => waiting.abort(), MAX_WAIT_MS)
  let started = false
  try {
    return await locks.request(LOCK_NAME, { signal: waiting.signal }, () => {
      started = true
      clearTimeout(timer)
      return task()
    })
  } catch (err) {
    if (started) throw err
    return task()
  } finally {
    clearTimeout(timer)
  }
}
