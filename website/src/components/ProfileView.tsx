import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { apiClient, ApiError } from '../api/client'
import { uploadImage } from '../api/s3Uploader'
import { isWithinLimit, MAX_BIO_LENGTH, MAX_MOOD_LENGTH, MOOD_PRESETS } from '../auth/requirements'
import type {
  FeedPost,
  FollowCategory,
  PostStatusResponse,
  ProfileDetails,
  PublicProfileDetails,
} from '../api/types'
import { markAudienceReads } from '../utils/audienceSaves'
import { focusableIn } from '../utils/focusable'
import { profileShareUrl, shareLink } from '../utils/shareLink'
import AnchoredMenu, { AnchoredMenuItem } from './AnchoredMenu'
import { anchorFrom, type MenuAnchor } from './menuAnchor'
import PostGrid from './PostGrid'
import FeedEndBanner from './FeedEndBanner'
import Avatar from './Avatar'
import CharacterCounter from './CharacterCounter'
import Modal from './Modal'

/** Relationship-category options shown once you follow someone (issue #392). */
const CATEGORY_OPTIONS: { value: FollowCategory; label: string }[] = [
  { value: 'following', label: 'Following' },
  { value: 'friend', label: 'Friend' },
  { value: 'family', label: 'Family' },
]

/** How often the bounded post-classification poll checks pending posts (#282). */
const STATUS_POLL_INTERVAL_MS = 3000
/** Poll budget: ~30s of checks after which reconciliation falls back to the
 * user's own Refresh (there is deliberately no standing timer in this app). */
const STATUS_POLL_MAX_ATTEMPTS = 10
/** At most this many pending posts are polled per round, keeping the worst
 * case (3 posts every 3s = 60 requests/min) inside the status endpoint's
 * 120/m per-user rate limit; older pending posts reconcile on refresh. */
const STATUS_POLL_MAX_POSTS = 3

interface ProfileViewProps {
  username: string
  /** Hides the follow/block actions, which don't apply to your own account. */
  isOwnProfile: boolean
  /** The signed-in user, passed to the grid so it can offer Delete on own posts. */
  currentUsername: string | null
  /**
   * False for a visitor with no session who opened a shared profile link
   * (issue #510). The view then reads through the public endpoints, offers
   * Share and nothing that needs an account, and shows a prompt to log in or
   * join in place of Follow / Block. Defaults to signed in.
   */
  isSignedIn?: boolean
  /**
   * Called when the profile came back under a different name than the one
   * asked for — an old username the account gave up, which the backend still
   * resolves for a while (issue #594) — so the page can move to the current one.
   */
  onCanonicalUsername?: (username: string) => void
}

/**
 * What this view holds about the profile: the public header every visitor gets,
 * plus — when signed in — the viewer's relationship and the owner-only review
 * state, which the public endpoint never serves.
 */
type LoadedProfile = PublicProfileDetails & Partial<ProfileDetails>

// A profile response that started before a mood save predates the new mood
// (issue #628): take everything else from it but keep the mood on screen.
function withSavedMood(
  details: LoadedProfile,
  shown: LoadedProfile | null,
  moodSavedSince: boolean,
): LoadedProfile {
  return moodSavedSince && shown ? { ...details, mood: shown.mood } : details
}

/**
 * A user's profile body: stats, follow/block actions, and their post grid.
 * Mirrors iOS ProfileView / ProfileViewModel (optimistic follow/block,
 * paginated grid).
 *
 * Shared by the Profile tab (your own account, reached from the bottom bar per
 * issue #347) and the /profile/:username route (anyone else), so both render an
 * identical profile and the same in-place post actions.
 *
 * Its options menu (⋯) offers Share on every profile, your own and everyone
 * else's (issue #510): the link is the /profile/:username page, which this same
 * view renders read-only for a recipient without an account. On your own
 * profile it also holds add / edit / delete for the bio and mood (issue #673).
 */
function ProfileView({
  username,
  isOwnProfile,
  currentUsername,
  isSignedIn = true,
  onCanonicalUsername,
}: ProfileViewProps) {
  const navigate = useNavigate()
  // Track mount state so async loads that resolve after navigating away don't
  // set state on an unmounted view.
  const isMounted = useRef(true)
  useEffect(() => {
    isMounted.current = true
    return () => {
      isMounted.current = false
    }
  }, [])

  const [profile, setProfile] = useState<LoadedProfile | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [isFollowing, setIsFollowing] = useState(false)
  // The viewer asked to follow this private account and is awaiting an answer
  // (issue #96); the Follow button reads "Requested" and tapping it cancels.
  const [followRequestPending, setFollowRequestPending] = useState(false)
  const [followCategory, setFollowCategory] = useState<FollowCategory>('following')
  const [isBlocked, setIsBlocked] = useState(false)
  // The viewer's own standing report of this account (issue #602).
  const [isReported, setIsReported] = useState(false)
  const [reportDialogOpen, setReportDialogOpen] = useState(false)
  const [reportReason, setReportReason] = useState('')
  // The report dialog's focus lifecycle: it opens from the options menu, which
  // closes as it does, so focus goes back to the options button afterwards.
  const optionsButtonRef = useRef<HTMLButtonElement>(null)
  const reportDialogRef = useRef<HTMLDivElement>(null)
  const reportReasonRef = useRef<HTMLInputElement>(null)
  const [isBusy, setIsBusy] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  // The profile's options menu (issue #510), anchored to the ⋯ button that
  // opened it like the post and comment menus (issue #477).
  const [menuAnchor, setMenuAnchor] = useState<MenuAnchor | null>(null)
  // Shown only when Share fell back to copying the link (no OS share sheet), so
  // the user learns where the link went.
  const [shareCopiedOpen, setShareCopiedOpen] = useState(false)

  // Own profile-photo controls (issue #7). Uploading reuses the post image
  // pipeline (compress + EXIF-strip + presigned PUT) then hands the URL to
  // setProfilePhoto; the photo is classified asynchronously, so we reload the
  // profile afterwards to reflect the new pending/approved state.
  const [photoBusy, setPhotoBusy] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)

  // Own bio editing (issue #380). Unlike the photo, a bio is plain text
  // moderated synchronously on the server, so a rejection comes back inline as
  // an error and there is no pending/approved state to poll.
  const [bioEditing, setBioEditing] = useState(false)
  const [bioDraft, setBioDraft] = useState('')
  const [bioBusy, setBioBusy] = useState(false)
  const [bioError, setBioError] = useState<string | null>(null)

  // Own mood editing (issue #628): pick a preset or write your own. Like the
  // bio it is moderated synchronously (presets skip the classifier server-side),
  // so a rejection comes back inline.
  const [moodEditing, setMoodEditing] = useState(false)
  const [moodDraft, setMoodDraft] = useState('')
  const [moodBusy, setMoodBusy] = useState(false)
  const [moodError, setMoodError] = useState<string | null>(null)

  // Which of the two the owner asked to delete from the options menu (issue
  // #673), while the confirmation is open. A delete is a save of '', so it
  // shares that field's busy and error state.
  const [deleteTarget, setDeleteTarget] = useState<'bio' | 'mood' | null>(null)
  const deleteBusy = deleteTarget === 'bio' ? bioBusy : moodBusy
  const deleteError = deleteTarget === 'bio' ? bioError : moodError

  const [posts, setPosts] = useState<FeedPost[]>([])
  const [page, setPage] = useState(0)
  const [canLoadMore, setCanLoadMore] = useState(true)
  // Set only when a page comes back empty — every post is on screen — not when
  // a load fails, which also stops paging (issue #528).
  const [reachedEnd, setReachedEnd] = useState(false)
  // Start loading so the spinner shows on mount without a synchronous setState
  // inside the fetch effect.
  const [isLoadingPosts, setIsLoadingPosts] = useState(true)

  // Reconciling async classification (#282): a bounded number of status polls
  // after a pending post is seen, plus a dismissible notice for rejections.
  // Only your own posts ever carry a status — everyone else's pending/hidden
  // posts are filtered out server-side — so this is gated on isOwnProfile.
  const pollAttempts = useRef(0)
  const [pollTick, setPollTick] = useState(0)
  const [reviewNotice, setReviewNotice] = useState<string | null>(null)

  // Both loads go through the public endpoints for a signed-out visitor: they
  // serve the same header and grid minus anything about the viewer, and 404 for
  // an account that is not public (a shadow ban, a verified minor).
  const fetchProfile = useCallback(
    (): Promise<LoadedProfile> =>
      isSignedIn ? apiClient.getProfile(username) : apiClient.getPublicProfile(username),
    [isSignedIn, username],
  )
  const fetchPosts = useCallback(
    (pageToLoad: number) =>
      markAudienceReads(() =>
        isSignedIn
          ? apiClient.getPostsForUser(username, pageToLoad)
          : apiClient.getPublicPostsForUser(username, pageToLoad),
      ),
    [isSignedIn, username],
  )

  // Set when an unfollow or block may have just revoked access to a profile
  // whose privacy the cached payload can't vouch for (issue #96): the stats
  // stay hidden until a fresh profile read clears it.
  const [awaitingRevalidation, setAwaitingRevalidation] = useState(false)

  // The viewer's relationship flags, from a signed-in payload; the public one
  // carries none, and a visitor with no account follows and blocks nobody.
  const applyRelationship = useCallback((details: LoadedProfile) => {
    // A fresh server read settles any revalidation an unfollow or block began.
    setAwaitingRevalidation(false)
    setIsFollowing(details.is_following ?? false)
    setFollowRequestPending(details.follow_request_pending ?? false)
    setFollowCategory(details.follow_category ?? 'following')
    setIsBlocked(details.is_blocked ?? false)
    setIsReported(details.is_reported ?? false)
  }, [])

  // Bumped by every refresh (issue #96): each profile/posts load remembers the
  // generation it started in and drops its response if a newer load has begun
  // since, so a slow, older response can't land after a newer one — e.g. undo
  // the fail-closed private state a follow just applied by restoring a stale
  // public grid and counts.
  const loadGeneration = useRef(0)
  // Profile (header/relationship) loads also track their own generation, which
  // a confirmed follow, follow request or cancel bumps on its own: an older
  // profile response can't then flip the button back, while the posts load in
  // flight is left alone.
  const profileGeneration = useRef(0)
  // Bumped by a saved mood (issue #628). Unlike profileGeneration it doesn't
  // drop an older profile response — that may carry other news, like a
  // removed photo — it only keeps that response from restoring the old mood.
  const moodGeneration = useRef(0)

  // In a ref so a new callback identity on re-render never re-runs the load.
  const onCanonicalUsernameRef = useRef(onCanonicalUsername)
  useEffect(() => {
    onCanonicalUsernameRef.current = onCanonicalUsername
  })

  const loadProfile = useCallback(async () => {
    const generation = loadGeneration.current
    const profileGen = profileGeneration.current
    const moodGen = moodGeneration.current
    try {
      const details = await fetchProfile()
      if (
        !isMounted.current ||
        generation !== loadGeneration.current ||
        profileGen !== profileGeneration.current
      )
        return
      if (details.username !== username && onCanonicalUsernameRef.current) {
        onCanonicalUsernameRef.current(details.username)
        return
      }
      setProfile(shown => withSavedMood(details, shown, moodGen !== moodGeneration.current))
      applyRelationship(details)
      setLoadFailed(false)
    } catch {
      // Could be a missing user or a transient network/server error — we can't
      // tell them apart, so offer a retry rather than a dead end. The Profile
      // tab has no other way back from this, since it can't be navigated away
      // from and re-entered like the pushed profile route can. A superseded
      // load's failure is ignored, like its success: a newer load owns the view.
      if (
        isMounted.current &&
        generation === loadGeneration.current &&
        profileGen === profileGeneration.current
      )
        setLoadFailed(true)
    }
  }, [fetchProfile, applyRelationship, username])

  // Deferred to a microtask so the fetch's setState calls don't run
  // synchronously inside the effect (React flags that as cascading renders),
  // matching how the post load below is kicked off.
  useEffect(() => {
    void Promise.resolve().then(() => loadProfile())
  }, [loadProfile])

  // Bumped by every grid replacement (mount, refresh, the classification
  // poll's reload): a page still in flight from before it would otherwise
  // append onto the fresh first page, duplicating tiles and skewing `page`.
  const postsGeneration = useRef(0)

  const loadPosts = useCallback(
    async (pageToLoad: number, replace: boolean) => {
      const generation = loadGeneration.current
      if (replace) {
        postsGeneration.current += 1
        // Holds off automatic filling and Load more until the new first page
        // lands, so no page is requested against the grid being replaced.
        setIsLoadingPosts(true)
        // Cleared as the replacement starts, not when it lands: a failed
        // reload must not bring back the old banner — remounted, it would
        // celebrate again without a new finish.
        setReachedEnd(false)
      }
      const postsGen = postsGeneration.current
      const isCurrent = () =>
        isMounted.current &&
        generation === loadGeneration.current &&
        postsGen === postsGeneration.current
      try {
        const newPosts = await fetchPosts(pageToLoad)
        if (!isCurrent()) return
        if (replace) {
          setPosts(newPosts)
          setCanLoadMore(newPosts.length > 0)
          setPage(newPosts.length > 0 ? 1 : 0)
        } else if (newPosts.length === 0) {
          setCanLoadMore(false)
          setReachedEnd(true)
        } else {
          setPosts(prev => [...prev, ...newPosts])
          setPage(prev => prev + 1)
        }
      } catch {
        if (isCurrent()) setCanLoadMore(false)
      } finally {
        // A superseded load leaves the spinner to the load that replaced it.
        if (isCurrent()) setIsLoadingPosts(false)
      }
    },
    [fetchPosts],
  )

  const loadNextPosts = useCallback(() => {
    setIsLoadingPosts(true)
    void loadPosts(page, false)
  }, [loadPosts, page])

  // Deferred to a microtask so the fetch's setState calls don't run
  // synchronously inside the effect (React flags that as cascading renders).
  useEffect(() => {
    void Promise.resolve().then(() => loadPosts(0, true))
  }, [loadPosts])

  // Short bounded poll while any of your posts is pending classification
  // (#282). Runs only while this view is mounted, stops as soon as nothing is
  // pending or the budget is spent; the ordinary mount/Refresh reload is the
  // backstop after that.
  useEffect(() => {
    if (!isOwnProfile) return
    // The grid is newest-first, so this polls the most recent pending posts.
    const pendingPosts = posts.filter(p => p.status === 'pending').slice(0, STATUS_POLL_MAX_POSTS)
    if (pendingPosts.length === 0 || pollAttempts.current >= STATUS_POLL_MAX_ATTEMPTS) return
    const id = setTimeout(async () => {
      pollAttempts.current += 1
      try {
        const results = await Promise.allSettled(
          pendingPosts.map(p => apiClient.getPostStatus(p.post_identifier)),
        )
        if (!isMounted.current) return
        const statuses = results
          .filter((r): r is PromiseFulfilledResult<PostStatusResponse> => r.status === 'fulfilled')
          .map(r => r.value)
        const resolved = statuses.filter(s => s.status !== 'pending')
        if (resolved.length > 0) {
          const rejection = resolved.find(
            s => s.status === 'rejected' || s.status === 'rejected_final',
          )
          if (rejection) {
            setReviewNotice(
              rejection.message ?? 'One of your recent posts did not pass automated review.',
            )
          }
          // Reload from the server so the grid reflects the resolved state
          // (approved posts lose the badge; final rejections drop out).
          void loadPosts(0, true)
        } else {
          // Nothing resolved yet: re-arm the timer by bumping the tick.
          setPollTick(t => t + 1)
        }
      } catch {
        // A failed poll round just ends this cycle; Refresh remains available.
      }
    }, STATUS_POLL_INTERVAL_MS)
    return () => clearTimeout(id)
  }, [isOwnProfile, posts, pollTick, loadPosts])

  // Manual refresh reloads both the posts and the profile details
  // (follow/block/counts) so the whole view stays in sync — not just the grid.
  function refresh() {
    // Supersede any load still in flight: only this refresh's responses apply.
    loadGeneration.current += 1
    profileGeneration.current += 1
    const generation = loadGeneration.current
    const profileGen = profileGeneration.current
    const moodGen = moodGeneration.current
    setIsLoadingPosts(true)
    // A manual refresh grants a fresh reconcile-poll budget (#282).
    pollAttempts.current = 0
    fetchProfile()
      .then(details => {
        if (
          !isMounted.current ||
          generation !== loadGeneration.current ||
          profileGen !== profileGeneration.current
        )
          return
        setProfile(shown => withSavedMood(details, shown, moodGen !== moodGeneration.current))
        applyRelationship(details)
      })
      .catch(() => {
        // Deliberately not loadProfile(): a failed manual refresh keeps the
        // already-loaded profile on screen rather than replacing it with the
        // retry prompt, since the user still has working data in front of them.
      })
    void loadPosts(0, true)
  }

  // Deleting from the grid drops the post locally and decrements the stat, so
  // the count doesn't contradict the grid until the next refresh (issue #267).
  function handlePostDeleted(postIdentifier: string) {
    setPosts(prev => prev.filter(post => post.post_identifier !== postIdentifier))
    setProfile(p => (p ? { ...p, post_count: Math.max(0, p.post_count - 1) } : p))
  }

  async function handlePhotoSelected(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    // Clear the input so picking the same file again still fires onChange.
    event.target.value = ''
    if (!file || photoBusy) return
    setPhotoBusy(true)
    setErrorMessage(null)
    try {
      const imageUrl = await uploadImage(file)
      await apiClient.setProfilePhoto({ image_url: imageUrl })
      if (!isMounted.current) return
      // Reload so the header shows the new photo / review state. On async
      // backends it reads back as 'pending'; the eager (no-Redis) path and the
      // stub have already approved it.
      await loadProfile()
    } catch {
      if (isMounted.current) {
        setErrorMessage('Could not update your profile photo. Please try again.')
      }
    } finally {
      if (isMounted.current) setPhotoBusy(false)
    }
  }

  async function handleRemovePhoto() {
    if (photoBusy) return
    setPhotoBusy(true)
    setErrorMessage(null)
    try {
      await apiClient.removeProfilePhoto()
      if (!isMounted.current) return
      await loadProfile()
    } catch {
      if (isMounted.current) {
        setErrorMessage('Could not remove your profile photo. Please try again.')
      }
    } finally {
      if (isMounted.current) setPhotoBusy(false)
    }
  }

  // The editors open from the options menu, so focus goes back to its button
  // when one closes — unless the user has already moved on to something else.
  function returnFocusToOptions() {
    const focused = document.activeElement
    if (!focused || focused === document.body || focused.closest('.profile-bio__edit')) {
      optionsButtonRef.current?.focus()
    }
  }

  function startEditingBio() {
    setMenuAnchor(null)
    // Already open: keep the draft rather than resetting it.
    if (bioEditing) return
    setBioDraft(profile?.bio ?? '')
    setBioError(null)
    setBioEditing(true)
  }

  function cancelEditingBio() {
    setBioEditing(false)
    setBioError(null)
    returnFocusToOptions()
  }

  async function saveBio(next: string) {
    if (bioBusy) return
    // Guard on the same code-point limit the counter shows and the server
    // enforces; an empty value is allowed and clears the bio.
    if (!isWithinLimit(next, MAX_BIO_LENGTH)) return
    setBioBusy(true)
    setBioError(null)
    try {
      const { bio } = await apiClient.setBio({ bio: next })
      if (!isMounted.current) return
      setProfile(p => (p ? { ...p, bio } : p))
      setBioEditing(false)
      setDeleteTarget(null)
      returnFocusToOptions()
    } catch (err) {
      if (!isMounted.current) return
      // A moderation rejection (or length error) comes back as a 400 with a
      // human-readable message; show it inline so the user can edit and retry.
      setBioError(
        err instanceof ApiError && err.status === 400
          ? err.message
          : 'Could not update your bio. Please try again.',
      )
    } finally {
      if (isMounted.current) setBioBusy(false)
    }
  }

  function startEditingMood() {
    setMenuAnchor(null)
    if (moodEditing) return
    setMoodDraft(profile?.mood ?? '')
    setMoodError(null)
    setMoodEditing(true)
  }

  function cancelEditingMood() {
    setMoodEditing(false)
    setMoodError(null)
    returnFocusToOptions()
  }

  async function saveMood(next: string) {
    if (moodBusy) return
    // A preset always fits; free text is held to the same code-point limit the
    // counter shows and the server enforces. An empty value clears the mood.
    if (!isWithinLimit(next.trim(), MAX_MOOD_LENGTH)) return
    setMoodBusy(true)
    setMoodError(null)
    try {
      const { mood } = await apiClient.setMood({ mood: next })
      if (!isMounted.current) return
      // A profile load already in flight (a refresh started before the save)
      // predates the new mood; withSavedMood keeps it from putting the old
      // one back while still applying the rest of that response.
      moodGeneration.current += 1
      setProfile(p => (p ? { ...p, mood } : p))
      setMoodEditing(false)
      setDeleteTarget(null)
      returnFocusToOptions()
    } catch (err) {
      if (!isMounted.current) return
      setMoodError(
        err instanceof ApiError && err.status === 400
          ? err.message
          : 'Could not update your mood. Please try again.',
      )
    } finally {
      if (isMounted.current) setMoodBusy(false)
    }
  }

  function openDeleteDialog(target: 'bio' | 'mood') {
    setMenuAnchor(null)
    if (target === 'bio') setBioError(null)
    else setMoodError(null)
    setDeleteTarget(target)
  }

  function closeDeleteDialog() {
    setBioError(null)
    setMoodError(null)
    setDeleteTarget(null)
  }

  // Share this profile (issue #510): the OS share sheet where the browser has
  // one, otherwise the clipboard — the same hand-off a post's Share uses.
  async function shareProfile() {
    setMenuAnchor(null)
    const result = await shareLink(profileShareUrl(username))
    if (!isMounted.current) return
    if (result === 'copied') setShareCopiedOpen(true)
    if (result === 'failed') setErrorMessage('Could not share this profile.')
  }

  // A profile-only reload (header, relationship, report state), for after a
  // mutation superseded the load in flight. Unlike loadProfile a failure keeps
  // the header already on screen, as a manual refresh does.
  async function reloadProfileDetails() {
    const generation = loadGeneration.current
    const profileGen = profileGeneration.current
    const moodGen = moodGeneration.current
    try {
      const details = await fetchProfile()
      if (
        !isMounted.current ||
        generation !== loadGeneration.current ||
        profileGen !== profileGeneration.current
      )
        return
      setProfile(shown => withSavedMood(details, shown, moodGen !== moodGeneration.current))
      applyRelationship(details)
    } catch {
      /* keep the loaded header; the next refresh retries */
    }
  }

  // Report this account — its username, bio or photo (issue #602). Like a post
  // report it hides nothing by itself; it asks for a review.
  function openReportDialog() {
    setMenuAnchor(null)
    setReportReason('')
    setReportDialogOpen(true)
  }

  function closeReportDialog() {
    setReportDialogOpen(false)
    setReportReason('')
    if (optionsButtonRef.current?.isConnected) optionsButtonRef.current.focus()
  }

  // While the report dialog is open: move focus to the reason field, close on
  // Escape, and keep Tab cycling inside it so a keyboard user can't land on
  // the page behind the backdrop — what `aria-modal` promises assistive tech.
  useEffect(() => {
    if (!reportDialogOpen) return

    const dialog = reportDialogRef.current
    reportReasonRef.current?.focus()

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault()
        closeReportDialog()
        return
      }
      if (event.key !== 'Tab' || !dialog) return

      const focusable = focusableIn(dialog)
      if (focusable.length === 0) {
        event.preventDefault()
        return
      }
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      // -1 when focus is outside the dialog or on something no longer
      // tabbable (Submit disables when the reason is cleared); wrap either way.
      const index = focusable.indexOf(document.activeElement as HTMLElement)
      if (event.shiftKey && index <= 0) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && (index === -1 || index === focusable.length - 1)) {
        event.preventDefault()
        first.focus()
      }
    }

    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [reportDialogOpen])

  async function submitAccountReport() {
    const reason = reportReason.trim()
    if (!reason || isBusy) return
    closeReportDialog()
    setIsBusy(true)
    setErrorMessage(null)
    try {
      await apiClient.reportAccount(username, reason)
      if (isMounted.current) {
        // Supersede an older profile load so it can't restore the previous
        // report state, and start a replacement so whatever that load was
        // settling (the header itself, or an unfollow/block revalidation)
        // still settles.
        profileGeneration.current += 1
        setIsReported(true)
        if (!profile) refresh()
        else void reloadProfileDetails()
      }
    } catch (err) {
      if (isMounted.current) setErrorMessage(err instanceof Error ? err.message : 'Failed to report.')
    } finally {
      if (isMounted.current) setIsBusy(false)
    }
  }

  async function retractAccountReport() {
    setMenuAnchor(null)
    if (isBusy) return
    setIsBusy(true)
    setErrorMessage(null)
    try {
      await apiClient.retractReportAccount(username)
      if (isMounted.current) {
        // Supersede an older profile load so it can't restore the previous
        // report state, and start a replacement so whatever that load was
        // settling (the header itself, or an unfollow/block revalidation)
        // still settles.
        profileGeneration.current += 1
        setIsReported(false)
        if (!profile) refresh()
        else void reloadProfileDetails()
      }
    } catch (err) {
      if (isMounted.current) setErrorMessage(err instanceof Error ? err.message : 'Failed to retract report.')
    } finally {
      if (isMounted.current) setIsBusy(false)
    }
  }

  async function toggleFollow() {
    if (isBusy) return
    setIsBusy(true)
    const wasFollowing = isFollowing
    try {
      if (followRequestPending) {
        // "Requested" → withdraw the pending request (issue #96).
        try {
          await apiClient.cancelFollowRequest(username)
          // Supersede an older profile load so it can't put "Requested" back.
          profileGeneration.current += 1
          setFollowRequestPending(false)
          // If that was the only profile load (the header never arrived),
          // start a replacement.
          if (!profile) refresh()
        } catch {
          // Most likely the owner already answered the request (or went public
          // and approved it) while this page was open, so the cached
          // "Requested" state is stale: reload the profile and posts rather
          // than keep showing it — the viewer may now be an approved follower.
          refresh()
        }
      } else if (wasFollowing) {
        await apiClient.unfollowUser(username)
        setIsFollowing(false)
        // Losing the follow edge may revoke access: the account may have gone
        // private since this page loaded, which the cached is_private can't
        // tell. Fail closed — drop the grid and hide the counts until a fresh
        // profile read (indefinitely if the reload fails) — and let the reload
        // below bring back whatever the viewer may still see (issue #96).
        setPosts([])
        setAwaitingRevalidation(true)
        // Clear the relationship category so in-memory state matches the API
        // contract (follow_category is null when not following) and doesn't go
        // stale for any later UI that reads it.
        setFollowCategory('following')
        setProfile(p =>
          p ? { ...p, follow_category: null, follower_count: Math.max(0, p.follower_count - 1) } : p,
        )
        refresh()
      } else {
        const response = await apiClient.followUser(username)
        const filedRequest = response.follow_request_pending ?? false
        if (filedRequest !== (profile?.is_private ?? false)) {
          // The owner changed their privacy since this page loaded, so the
          // cached privacy, counts and grid are all stale: reload them from the
          // server rather than patching only the follow state (issue #96).
          if (filedRequest) {
            // The account went private. Fail closed before the best-effort
            // reload: if it fails, the cached public grid and counts must not
            // stay on screen for someone who is now only a requester.
            setFollowRequestPending(true)
            setProfile(p =>
              p ? { ...p, is_private: true, post_count: 0, follower_count: 0, following_count: 0 } : p,
            )
            setPosts([])
          } else {
            // The account went public and the server just created the follow:
            // apply that now, so a failed reload can't leave the page locked
            // with a Follow button that would only get "Already following".
            setFollowRequestPending(false)
            setIsFollowing(true)
            setFollowCategory('following')
            setProfile(p => (p ? { ...p, is_private: false, follow_category: 'following' } : p))
          }
          refresh()
        } else if (filedRequest) {
          // A private account: the call filed a request, nothing changes until
          // the owner approves it (issue #96). Supersede an older profile load
          // so it can't flip the button back to Follow.
          profileGeneration.current += 1
          setFollowRequestPending(true)
          if (!profile) refresh()
        } else {
          profileGeneration.current += 1
          // If that dropped the only profile load (the header never arrived),
          // start a replacement.
          if (!profile) refresh()
          setIsFollowing(true)
          setFollowCategory('following')
          setProfile(p => (p ? { ...p, follow_category: 'following', follower_count: p.follower_count + 1 } : p))
        }
      }
    } catch {
      /* state is only updated after a successful call, so nothing to revert */
    } finally {
      setIsBusy(false)
    }
  }

  async function changeCategory(next: FollowCategory) {
    if (isBusy || next === followCategory) return
    setIsBusy(true)
    const previous = followCategory
    // Optimistic: reflect the choice immediately, revert if the call fails.
    setFollowCategory(next)
    try {
      await apiClient.setFollowCategory(username, next)
      setProfile(p => (p ? { ...p, follow_category: next } : p))
    } catch {
      setFollowCategory(previous)
    } finally {
      setIsBusy(false)
    }
  }

  async function toggleBlock() {
    if (isBusy) return
    setIsBusy(true)
    const wasFollowing = isFollowing
    try {
      await apiClient.toggleBlock(username)
      const nowBlocked = !isBlocked
      setIsBlocked(nowBlocked)
      // Blocking severs the follow relationship on the backend; reflect that in
      // the follow button and the follower count so the stats stay consistent.
      // A block also drops any pending follow request (issue #96).
      if (nowBlocked) setFollowRequestPending(false)
      if (nowBlocked && wasFollowing) {
        setIsFollowing(false)
        // Blocking severs the follow, so clear the category too (matches the
        // API contract: follow_category is null when not following).
        setFollowCategory('following')
        setProfile(p =>
          p ? { ...p, follow_category: null, follower_count: Math.max(0, p.follower_count - 1) } : p,
        )
      }
      // A block removes any follow edge and hides each side's posts from the
      // other, so the cached grid can't stand: fail closed and reload (issue
      // #96). Unblocking reloads too, to bring the grid back.
      if (nowBlocked) {
        setPosts([])
        setAwaitingRevalidation(true)
      }
      refresh()
    } catch {
      /* state is only updated after a successful call, so nothing to revert */
    } finally {
      setIsBusy(false)
    }
  }

  // A private account someone other than its owner does not follow (issue
  // #96): the backend serves it no posts and zeroed counts, so the view hides
  // the stats and shows a "this account is private" note in place of the grid.
  const isLocked = !isOwnProfile && !!profile?.is_private && !isFollowing
  // Counts are shown only when known to be readable: not on a locked profile,
  // nor while an unfollow or block waits for the server to say whether the
  // viewer can still see them.
  const hideStats = isLocked || awaitingRevalidation

  if (loadFailed) {
    return (
      <div className="profile-load-failed">
        <p className="muted">
          {isOwnProfile ? "Couldn't load your profile." : `Couldn't load ${username}'s profile.`}
        </p>
        {/* Only public accounts are readable without a session, so a shared
            link can land here for a reason a retry won't fix — say so rather
            than leaving the recipient thinking the site is down. */}
        {!isSignedIn && (
          <p className="muted">
            This profile may not be public. <Link to="/login">Log in</Link> to check.
          </p>
        )}
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => {
            setLoadFailed(false)
            setIsLoadingPosts(true)
            void loadProfile()
            void loadPosts(0, true)
          }}
        >
          Try again
        </button>
      </div>
    )
  }

  return (
    <>
      {errorMessage && (
        <div className="auth-error" role="alert">
          <p>{errorMessage}</p>
          <button
            type="button"
            className="auth-error__dismiss"
            aria-label="Dismiss error"
            onClick={() => setErrorMessage(null)}
          >
            ✕
          </button>
        </div>
      )}

      <div className="profile-header">
        <div className="profile-identity">
          <Avatar
            // The owner previews their own not-yet-approved upload immediately;
            // everyone else (and the owner once approved) sees the live photo.
            src={
              (isOwnProfile && profile?.pending_profile_image_url) ||
              profile?.profile_image_url
            }
            // Fall back to the previously approved photo, not the pending URL, so
            // if a pending preview fails to load the owner still sees their live
            // avatar (the approved photo stays visible while a new one is under
            // review) rather than dropping to the placeholder.
            originalSrc={profile?.profile_image_original_url}
            // The hash describes the *approved* photo, so it is withheld while
            // the owner is previewing a pending upload: blurring in the old
            // picture behind the new one would just look like a glitch.
            blurhash={
              isOwnProfile && profile?.pending_profile_image_url
                ? null
                : profile?.profile_image_blurhash
            }
            username={username}
            size="lg"
          />
          <div className="profile-identity__details">
            <div className="profile-identity__name">
              {username}
              {profile?.is_private && (
                <span className="profile-private-badge" role="img" aria-label="Private account">
                  🔒
                </span>
              )}
              {/* Mood (issue #628), shown next to the name for everyone. */}
              {profile?.mood && (
                <span className="profile-mood" data-testid="profile-mood">
                  <span className="visually-hidden">Mood: </span>
                  {profile.mood}
                </span>
              )}
            </div>
            {isOwnProfile && (
              <div className="profile-photo-actions">
                <button
                  type="button"
                  className="btn btn-outline"
                  disabled={photoBusy}
                  onClick={() => fileInputRef.current?.click()}
                >
                  {profile?.profile_image_url || profile?.pending_profile_image_url
                    ? 'Change photo'
                    : 'Add photo'}
                </button>
                {(profile?.profile_image_url || profile?.pending_profile_image_url) && (
                  <button
                    type="button"
                    className="btn btn-danger"
                    disabled={photoBusy}
                    onClick={() => void handleRemovePhoto()}
                  >
                    Remove
                  </button>
                )}
                {photoBusy && <span className="spinner" aria-label="Working" />}
                {!photoBusy && profile?.profile_image_status === 'pending' && (
                  <span className="profile-photo-status">
                    Your new photo is being reviewed.
                  </span>
                )}
                {!photoBusy && profile?.profile_image_status === 'rejected' && (
                  <span className="profile-photo-status">
                    Your last photo wasn't approved — try another.
                  </span>
                )}
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*"
                  hidden
                  onChange={handlePhotoSelected}
                />
              </div>
            )}
          </div>
          {/* The profile's options menu (issue #510). Offered on every
              profile — your own and everyone else's, signed in or not — since
              Share needs no session. A signed-in viewer of someone else's
              profile can also report the account there (issue #602), and the
              owner manages their bio and mood there (issue #673). */}
          <button
            type="button"
            ref={optionsButtonRef}
            className="profile-menu-button"
            aria-label="Profile options"
            aria-haspopup="menu"
            aria-expanded={menuAnchor !== null}
            onClick={e => setMenuAnchor(anchorFrom(e.currentTarget))}
          >
            ⋯
          </button>
        </div>

        {isOwnProfile && (profile?.is_private || (profile?.follow_request_count ?? 0) > 0) && (
          <button
            type="button"
            className="btn btn-outline profile-follow-requests"
            onClick={() => navigate('/follow-requests')}
          >
            Follow requests
            {(profile?.follow_request_count ?? 0) > 0 && ` (${profile?.follow_request_count})`}
          </button>
        )}

        {!hideStats && (
          <div className="profile-stats">
            <div>
              <span className="profile-stat__count">{profile?.post_count ?? posts.length}</span>
              <span className="profile-stat__label">Posts</span>
            </div>
            {/* Only your own follow lists are viewable, so the counts are a
                tap-through on your own profile and plain stats on anyone else's
                (issue #8). */}
            {isOwnProfile ? (
              <button
                type="button"
                className="profile-stat profile-stat--action"
                onClick={() => navigate('/followers')}
              >
                <span className="profile-stat__count">{profile?.follower_count ?? 0}</span>
                <span className="profile-stat__label">Followers</span>
              </button>
            ) : (
              <div>
                <span className="profile-stat__count">{profile?.follower_count ?? 0}</span>
                <span className="profile-stat__label">Followers</span>
              </div>
            )}
            {isOwnProfile ? (
              <button
                type="button"
                className="profile-stat profile-stat--action"
                onClick={() => navigate('/following')}
              >
                <span className="profile-stat__count">{profile?.following_count ?? 0}</span>
                <span className="profile-stat__label">Following</span>
              </button>
            ) : (
              <div>
                <span className="profile-stat__count">{profile?.following_count ?? 0}</span>
                <span className="profile-stat__label">Following</span>
              </div>
            )}
          </div>
        )}

        {profile?.membership_number != null && (
          <p className="profile-membership" title="Join number — position in line since launch">
            🎉 Member #{profile.membership_number.toLocaleString()}
          </p>
        )}

        {/* Mood editor (issue #628): owner-only, opened from the options menu.
            Pick a preset or write your own; free text is checked like any other
            text on the server. */}
        {isOwnProfile && profile && moodEditing && (
          <div className="profile-bio">
            <div className="profile-bio__edit">
              <span className="auth-label" id="profile-mood-presets-label">
                Pick a mood
              </span>
              <div
                className="profile-mood__chips"
                role="group"
                aria-labelledby="profile-mood-presets-label"
              >
                {MOOD_PRESETS.map((preset, index) => (
                  <button
                    key={preset}
                    type="button"
                    className={`profile-mood__chip${moodDraft === preset ? ' profile-mood__chip--selected' : ''}`}
                    aria-pressed={moodDraft === preset}
                    disabled={moodBusy}
                    autoFocus={index === 0}
                    onClick={() => setMoodDraft(preset)}
                  >
                    {preset}
                  </button>
                ))}
              </div>
              <label className="auth-label" htmlFor="profile-mood-input">
                Or write your own
              </label>
              <input
                id="profile-mood-input"
                className="search-bar profile-mood__input"
                type="text"
                value={moodDraft}
                placeholder="e.g. ☕ Cozy"
                disabled={moodBusy}
                onChange={e => setMoodDraft(e.target.value)}
              />
              <CharacterCounter value={moodDraft} max={MAX_MOOD_LENGTH} />
              {moodError && (
                <p className="auth-error" role="alert">
                  {moodError}
                </p>
              )}
              <div className="profile-bio__actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={moodBusy || !isWithinLimit(moodDraft.trim(), MAX_MOOD_LENGTH)}
                  onClick={() => void saveMood(moodDraft)}
                >
                  Save
                </button>
                <button
                  type="button"
                  className="btn btn-outline"
                  disabled={moodBusy}
                  onClick={cancelEditingMood}
                >
                  Cancel
                </button>
                {profile.mood && (
                  <button
                    type="button"
                    className="btn btn-outline"
                    disabled={moodBusy}
                    onClick={() => void saveMood('')}
                  >
                    Clear mood
                  </button>
                )}
                {moodBusy && <span className="spinner" aria-label="Saving" />}
              </div>
            </div>
          </div>
        )}

        {/* Bio (issue #380): shown to everyone when set; the owner can edit it
            inline, from the options menu on their own profile. */}
        <div className="profile-bio">
          {bioEditing ? (
            <div className="profile-bio__edit">
              <label className="auth-label" htmlFor="profile-bio-input">
                Your bio
              </label>
              <textarea
                id="profile-bio-input"
                className="text-area"
                rows={4}
                value={bioDraft}
                placeholder="Tell people a little about yourself"
                disabled={bioBusy}
                autoFocus
                onChange={e => setBioDraft(e.target.value)}
              />
              <CharacterCounter value={bioDraft} max={MAX_BIO_LENGTH} />
              {bioError && (
                <p className="auth-error" role="alert">
                  {bioError}
                </p>
              )}
              <div className="profile-bio__actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={bioBusy || !isWithinLimit(bioDraft, MAX_BIO_LENGTH)}
                  onClick={() => void saveBio(bioDraft)}
                >
                  Save
                </button>
                <button
                  type="button"
                  className="btn btn-outline"
                  disabled={bioBusy}
                  onClick={cancelEditingBio}
                >
                  Cancel
                </button>
                {bioBusy && <span className="spinner" aria-label="Saving" />}
              </div>
            </div>
          ) : profile?.bio ? (
            <p className="profile-bio__text">{profile.bio}</p>
          ) : (
            isOwnProfile && <p className="profile-bio__empty muted">You haven't added a bio yet.</p>
          )}
        </div>

        {!isSignedIn ? (
          /* A shared profile opened by someone with no account (issue #510):
             the header and the grid are readable, but following and blocking
             need one. Sharing deliberately isn't listed — it still works signed
             out, so naming it here would imply the opposite. */
          <p className="muted signed-out-prompt">
            <Link to="/login">Log in</Link> or <Link to="/register">join</Link> to follow{' '}
            {username} and share your own good vibes.
          </p>
        ) : !isOwnProfile && (
          <div className="profile-actions">
            <button
              type="button"
              className={`btn ${isFollowing || followRequestPending ? 'btn-outline' : 'btn-primary'}`}
              disabled={isBusy}
              onClick={toggleFollow}
            >
              {isFollowing ? 'Following' : followRequestPending ? 'Requested' : 'Follow'}
            </button>
            {isFollowing && (
              <label className="profile-category">
                <span className="visually-hidden">Relationship category</span>
                <select
                  className="select-input"
                  aria-label={`Relationship with ${username}`}
                  value={followCategory}
                  disabled={isBusy}
                  onChange={e => void changeCategory(e.target.value as FollowCategory)}
                >
                  {CATEGORY_OPTIONS.map(opt => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <button
              type="button"
              className={`btn ${isBlocked ? 'btn-danger--filled' : 'btn-danger'}`}
              disabled={isBusy}
              onClick={toggleBlock}
            >
              {isBlocked ? 'Unblock' : 'Block'}
            </button>
          </div>
        )}
      </div>

      <button
        type="button"
        className="refresh-button"
        aria-label="Refresh"
        disabled={isLoadingPosts}
        onClick={refresh}
      >
        <span aria-hidden="true">↻</span> Refresh
      </button>

      {reviewNotice && (
        <div className="auth-error" role="alert">
          <p>{reviewNotice}</p>
          <button
            type="button"
            className="auth-error__dismiss"
            aria-label="Dismiss notice"
            onClick={() => setReviewNotice(null)}
          >
            ✕
          </button>
        </div>
      )}

      {isLocked && !isLoadingPosts ? (
        <div className="profile-locked">
          <p className="profile-locked__title">
            <span aria-hidden="true">🔒</span> This account is private
          </p>
          <p className="muted">
            {isSignedIn
              ? followRequestPending
                ? `Once ${username} approves your request, you'll see their posts.`
                : `Follow ${username} to see their posts.`
              : `Only people ${username} approves can see their posts.`}
          </p>
        </div>
      ) : posts.length === 0 && !isLoadingPosts ? (
        <p className="muted">
          {isOwnProfile ? "You haven't posted anything yet." : `${username} hasn't posted anything yet.`}
        </p>
      ) : (
        <PostGrid
          posts={posts}
          currentUsername={currentUsername}
          onPostDeleted={handlePostDeleted}
          onError={setErrorMessage}
          // No session, no in-place actions: the tiles still open each post.
          readOnly={!isSignedIn}
          onFillRequest={canLoadMore && !isLoadingPosts ? loadNextPosts : undefined}
        />
      )}

      {isLoadingPosts && (
        <div className="center-spinner">
          <span className="spinner" />
        </div>
      )}
      {canLoadMore && !isLoadingPosts && posts.length > 0 && (
        <button
          type="button"
          className="load-more"
          onClick={loadNextPosts}
        >
          Load more
        </button>
      )}
      {reachedEnd && !isLocked && !isLoadingPosts && posts.length > 0 && (
        <FeedEndBanner
          message={
            isOwnProfile ? "That's every post you've shared." : `You've seen all of ${username}'s posts.`
          }
        />
      )}

      {menuAnchor && (
        <AnchoredMenu
          anchor={menuAnchor}
          label="Profile options"
          onDismiss={() => setMenuAnchor(null)}
        >
          <AnchoredMenuItem onClick={() => void shareProfile()}>Share</AnchoredMenuItem>
          {/* Waits for the profile: until then there's no telling Add from Edit. */}
          {isOwnProfile && profile && (
            <>
              <AnchoredMenuItem onClick={startEditingBio}>
                {profile.bio ? 'Edit bio' : 'Add bio'}
              </AnchoredMenuItem>
              {profile.bio && (
                <AnchoredMenuItem destructive onClick={() => openDeleteDialog('bio')}>
                  Delete bio
                </AnchoredMenuItem>
              )}
              <AnchoredMenuItem onClick={startEditingMood}>
                {profile.mood ? 'Edit mood' : 'Add mood'}
              </AnchoredMenuItem>
              {profile.mood && (
                <AnchoredMenuItem destructive onClick={() => openDeleteDialog('mood')}>
                  Delete mood
                </AnchoredMenuItem>
              )}
            </>
          )}
          {isSignedIn && !isOwnProfile && (
            isReported ? (
              <AnchoredMenuItem onClick={() => void retractAccountReport()}>
                Retract Report
              </AnchoredMenuItem>
            ) : (
              <AnchoredMenuItem onClick={openReportDialog}>Report</AnchoredMenuItem>
            )
          )}
        </AnchoredMenu>
      )}

      {reportDialogOpen && (
        <div className="modal-overlay">
          <div
            ref={reportDialogRef}
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-label="Report account"
          >
            <h2 className="modal__title">Report {username}</h2>
            <p className="muted">
              Tell us what's wrong with this account's username, bio or profile photo.
            </p>
            <input
              className="search-bar"
              type="text"
              placeholder="Reason for reporting..."
              aria-label="Reason for reporting"
              ref={reportReasonRef}
              value={reportReason}
              onChange={e => setReportReason(e.target.value)}
            />
            <div className="modal__actions">
              <button
                type="button"
                className="modal__cancel"
                onClick={closeReportDialog}
              >
                Cancel
              </button>
              <button
                type="button"
                className="modal__confirm"
                disabled={reportReason.trim().length === 0}
                onClick={() => void submitAccountReport()}
              >
                Submit Report
              </button>
            </div>
          </div>
        </div>
      )}

      {deleteTarget && (
        <Modal
          title={`Delete ${deleteTarget}?`}
          body={`Your ${deleteTarget} will be removed from your profile.`}
        >
          {deleteError && (
            <p className="auth-error" role="alert">
              {deleteError}
            </p>
          )}
          <div className="modal__actions">
            <button
              type="button"
              className="modal__cancel"
              autoFocus
              disabled={deleteBusy}
              onClick={closeDeleteDialog}
            >
              Cancel
            </button>
            <button
              type="button"
              className="modal__confirm"
              disabled={deleteBusy}
              onClick={() => void (deleteTarget === 'bio' ? saveBio('') : saveMood(''))}
            >
              Delete
            </button>
          </div>
        </Modal>
      )}

      {shareCopiedOpen && (
        <div className="modal-overlay">
          <div className="modal" role="dialog" aria-modal="true" aria-label="Link copied">
            <h2 className="modal__title">Link copied</h2>
            <p className="muted">The link is on your clipboard.</p>
            <div className="modal__actions">
              <button
                type="button"
                className="modal__confirm"
                onClick={() => setShareCopiedOpen(false)}
              >
                OK
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}

export default ProfileView
