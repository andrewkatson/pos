const LOCK_NAME = 'remember-me-cookie'

/** How long to wait for another request or tab. */
const MAX_WAIT_MS = 10_000

/**
 * Runs `task` while no other request that changes the remember-me cookie is in
 * flight, in this tab or another. The browser stores a response's cookie before
 * any script sees it, so a slow startup refresh could otherwise replace the
 * cookie of a newer sign-in with one that has been revoked.
 *
 * After waiting too long, a task takes the lock from its holder, so a stalled
 * request can't block signing in. `task` must pass its signal to the request:
 * it aborts when that happens, which keeps the late cookie from being stored.
 * With `takeOver` off, the returned promise rejects instead and `task` never runs.
 *
 * The lock is let go just after the caller has the result, so a caller that
 * saves or clears the session without awaiting anything first is covered too.
 *
 * Not reentrant: `task` must not take the lock again.
 */
export async function withRememberMeCookieLock<T>(
  task: (signal: AbortSignal) => Promise<T>,
  { takeOver = true }: { takeOver?: boolean } = {},
): Promise<T> {
  const taken = new AbortController()
  const locks = globalThis.navigator?.locks
  if (!locks) return task(taken.signal)

  const waiting = new AbortController()
  const timer = setTimeout(() => waiting.abort(), MAX_WAIT_MS)
  let started = false
  return new Promise<T>((resolve, reject) => {
    const hold = async () => {
      started = true
      clearTimeout(timer)
      await task(taken.signal).then(resolve, reject)
      await new Promise(done => setTimeout(done, 0))
    }
    locks
      .request(LOCK_NAME, { signal: waiting.signal }, hold)
      .catch(err => {
        if (started || !takeOver) throw err
        return locks.request(LOCK_NAME, { steal: true }, hold)
      })
      .catch(err => {
        clearTimeout(timer)
        if (started) taken.abort()
        else if (takeOver) void hold() // Locks don't work here at all.
        else reject(err)
      })
  })
}
