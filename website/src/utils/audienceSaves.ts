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

/** An audience the server confirmed, and when relative to reads. */
export interface SavedAudience {
  audience: PostAudience
  sequence: number
}

/** Call when a save succeeds. */
export function savedAudience(audience: PostAudience): SavedAudience {
  sequence += 1
  return { audience, sequence }
}

/** The latest save of each post or comment that has one unfinished, by id. */
const unfinished = new Map<string, Promise<void>>()

/**
 * Sends an audience save once any earlier one for the same post or comment has
 * finished, from whichever screen it came. Overlapping saves could reach the
 * server in one order and answer in another, leaving a badge that shows a
 * narrower audience than the item really has.
 */
export function saveInOrder<T>(id: string, save: () => Promise<T>): Promise<T> {
  const previous = unfinished.get(id)
  const result = previous ? previous.then(save) : save()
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
  saved: SavedAudience | null | undefined,
  read: { audience: T; mark: number },
): T | PostAudience {
  return saved && saved.sequence > read.mark ? saved.audience : read.audience
}

/** Runs a post listing request and notes on each row when it was sent. */
export async function markAudienceReads(fetchPosts: () => Promise<FeedPost[]>): Promise<FeedPost[]> {
  const mark = audienceMark()
  const posts = await fetchPosts()
  return posts.map(post => ({ ...post, audience_mark: mark }))
}
