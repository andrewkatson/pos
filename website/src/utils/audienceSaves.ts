import type { FeedPost, PostAudience } from '../api/types'

/**
 * Orders audience saves (issue #650) against the reads that race them. The
 * server puts no timestamp on an audience, so a read can't be told from its
 * content to be stale; what counts is whether it was sent before the save
 * finished. Each save takes the next number, and each read notes the latest
 * number when it is sent.
 */
let sequence = 0

/** Take this just before sending a read. */
export function audienceMark(): number {
  return sequence
}

/** Audiences the server confirmed this session, by post or comment id, and when
 * relative to reads. */
const saved = new Map<string, { audience: PostAudience; sequence: number }>()

type Listener = (id: string, audience: PostAudience) => void
const listeners = new Set<Listener>()

/** Call when a save succeeds. Every screen showing the item is told, as the one
 * that sent the save may have closed since. */
export function recordAudience(id: string, audience: PostAudience) {
  sequence += 1
  saved.set(id, { audience, sequence })
  listeners.forEach(listener => listener(id, audience))
}

/** Calls `listener` on each successful save, until the returned function runs. */
export function onAudienceSaved(listener: Listener): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** The latest save of each post or comment that has one unfinished, by id. */
const unfinished = new Map<string, Promise<void>>()

/** Counts the changes of session, so a save can tell its own has ended. */
let session = 0

/** Call when the session changes. Saves still waiting are not sent: signing in
 * again, even to the same account, must not carry out an old choice. */
export function dropWaitingSaves() {
  session += 1
}

/**
 * Sends an audience save once any earlier one for the same post or comment has
 * finished, from whichever screen it came. Overlapping saves could reach the
 * server in one order and answer in another, leaving a badge that shows a
 * narrower audience than the item really has.
 */
export function saveInOrder<T>(id: string, save: () => Promise<T>): Promise<T> {
  const previous = unfinished.get(id)
  const queuedIn = session
  const result = previous
    ? previous.then(() => {
        if (queuedIn !== session) throw new Error("This change wasn't sent because your session ended.")
        return save()
      })
    : save()
  // A failed save must not hold up the next one.
  const finished = result.then(
    () => {},
    () => {},
  )
  unfinished.set(id, finished)
  void finished.then(() => {
    if (unfinished.get(id) === finished) unfinished.delete(id)
  })
  return result
}

/** The audience to show: the saved one over a read sent before it finished,
 * otherwise the read, which may carry a later change made elsewhere. */
export function currentAudience<T extends PostAudience | undefined>(
  id: string,
  read: { audience: T; mark: number },
): T | PostAudience {
  const save = saved.get(id)
  return save && save.sequence > read.mark ? save.audience : read.audience
}

/** Runs a post listing request and notes on each row when it was sent. */
export async function markAudienceReads(fetchPosts: () => Promise<FeedPost[]>): Promise<FeedPost[]> {
  const mark = audienceMark()
  const posts = await fetchPosts()
  return posts.map(post => ({ ...post, audience_mark: mark }))
}
