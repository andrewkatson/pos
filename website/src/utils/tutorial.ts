// The optional opening tutorial (issue #589): its copy, and whether a brand-new
// member still has to be offered it.
//
// Registration notes the new account's id on this device, and the first visit
// to /home offers the tour to that account. It is keyed by user id because a
// password sign-up only reaches /home later, after verifying the email and
// logging in — and possibly after someone else has used this browser. It lives
// in localStorage, outside the session, so clearSession() leaves it alone.

export type TutorialTab = 'profile' | 'feed' | 'post' | 'settings'

export interface TutorialStep {
  /** The bottom-bar tab shown behind this step. */
  tab: TutorialTab
  title: string
  body: string
}

/** Kept in sync with the iOS (Tutorial.swift) and Android (Tutorial.kt) copy. */
export const TUTORIAL_STEPS: TutorialStep[] = [
  {
    tab: 'profile',
    title: 'Your profile',
    body: 'Your posts, followers and following live here. Use the search bar to find people to follow.',
  },
  {
    tab: 'feed',
    title: 'Your feed',
    body: 'For You suggests posts, Keep Up With shows the people you follow, and Top shows the most-liked posts and most-followed profiles.',
  },
  {
    tab: 'post',
    title: 'Share something positive',
    body: 'Post a photo or just words. Vibes is for positivity only, so every post is checked before other people can see it.',
  },
  {
    tab: 'settings',
    title: 'Make it yours',
    body: 'Pick your interests, choose your notifications or make your account private. You can take this tour again from here, too.',
  },
]

export const TUTORIAL_OFFER_TITLE = 'Take a quick tour?'
export const TUTORIAL_OFFER_BODY =
  "We'll show you around Vibes in four short steps. You can skip it now and take it later from Settings."

const PENDING_VALUE = '1'

function pendingKey(userId: string): string {
  return `tutorial_pending:${userId}`
}

/** Remembers to offer the tour to an account that was just created. */
export function markTutorialPending(userId: string): void {
  try {
    localStorage.setItem(pendingKey(userId), PENDING_VALUE)
  } catch {
    // Storage is full or blocked. Missing the offer mustn't break signing up;
    // the tour is still in Settings.
  }
}

export function isTutorialPending(userId: string | null): boolean {
  return userId !== null && localStorage.getItem(pendingKey(userId)) === PENDING_VALUE
}

/** Called once the offer is answered, either way, so it is only made once. */
export function clearTutorialPending(userId: string | null): void {
  if (userId !== null) localStorage.removeItem(pendingKey(userId))
}
