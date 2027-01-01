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
 * The lock is let go just after the caller has the result, so a caller that
 * saves or clears the session without awaiting anything first is covered too.
 *
 * Not reentrant: `task` must not take the lock again.
 */
export async function withRememberMeCookieLock<T>(task: () => Promise<T>): Promise<T> {
  const locks = globalThis.navigator?.locks
  if (!locks) return task()

  const waiting = new AbortController()
  const timer = setTimeout(() => waiting.abort(), MAX_WAIT_MS)
  let started = false
  return new Promise<T>((resolve, reject) => {
    const run = () => task().then(resolve, reject)
    locks
      .request(LOCK_NAME, { signal: waiting.signal }, async () => {
        started = true
        clearTimeout(timer)
        await run()
        await new Promise(done => setTimeout(done, 0))
      })
      .catch(() => {
        clearTimeout(timer)
        if (!started) void run()
      })
  })
}
