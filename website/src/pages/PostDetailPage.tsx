import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router'
import { apiClient } from '../api/client'
import { useOwnUsernames } from '../api/useCurrentUsername'
import type {
  Comment,
  CommentFormatSpan,
  FollowCategory,
  ImageReplacement,
  PostAudience,
  PostDetails,
} from '../api/types'
import { MAX_CAPTION_LENGTH } from '../auth/requirements'
import PostThumbnail from '../components/PostThumbnail'
import ChangeAudienceDialog from '../components/ChangeAudienceDialog'
import ReplacePhotoDialog from '../components/ReplacePhotoDialog'
import CommentComposerDialog from '../components/CommentComposerDialog'
import { CaptionText } from '../components/CaptionText'
import Avatar from '../components/Avatar'
import AuthorMood from '../components/AuthorMood'
import AudienceBadge from '../components/AudienceBadge'
import UncompressedBadge from '../components/UncompressedBadge'
import AnchoredMenu, { AnchoredMenuItem } from '../components/AnchoredMenu'
import { anchorFrom, type MenuAnchor } from '../components/menuAnchor'
import FormattedText from '../components/FormattedText'
import LikesModal, { type LikesTarget } from '../components/LikesModal'
import { captionFontClass } from '../components/textFormatting'
import { formatRelativeTime } from '../utils/relativeTime'
import { savedEditIsNewer } from '../utils/editedTime'
import { profilePathFor } from '../utils/profilePath'
import {
  audienceMark,
  currentAudience,
  onAudienceSaved,
  recordAudience,
  saveInOrder,
} from '../utils/audienceSaves'
import {
  commentShareUrl,
  postShareUrl,
  shareLink,
  sharedCommentId,
} from '../utils/shareLink'
import './MainApp.css'

/** A comment enriched with per-user like/report state for the UI. */
interface CommentView {
  id: string
  threadId: string
  authorUsername: string
  /** The comment author's approved profile photo (compressed + original
   * fallback), or null when they have none (issue #7). */
  authorAvatarUrl: string | null
  authorAvatarOriginalUrl: string | null
  /** BlurHash of that photo (issue #460), shown blurred while it loads. */
  authorAvatarBlurhash: string | null
  /** The author's mood (issue #628), '' when they have none. */
  authorMood: string
  body: string
  /** Inline formatting spans over `body` (issue #318); null = plain text. */
  formatting: CommentFormatSpan[] | null
  /** Who may see this comment (issue #445); 'public' when unspecified. */
  audience: PostAudience
  createdTime: string
  /** When the author last edited it (issue #462); null if never. */
  editedTime: string | null
  likeCount: number
  isLiked: boolean
  isReported: boolean
  /** The current user's own report reason, shown pre-populated in the retract
   * dialog (issue #176). Null when they haven't reported this comment. */
  reportReason: string | null
  // Whether the current user wrote it is not stored here: it is derived at
  // render time from the account's names (ownsComment), so a username refresh
  // after the comments loaded (issue #594) is reflected immediately.
}

interface ThreadView {
  threadId: string
  comments: CommentView[]
}

// The comment-list filter chips, the same toggles the Following feed offers
// (issue #445). 'all' clears the filter; the rest are relationship categories.
type CommentGroup = 'all' | FollowCategory
const COMMENT_GROUP_OPTIONS: { value: CommentGroup; label: string }[] = [
  { value: 'all', label: 'Everyone' },
  { value: 'following', label: 'Following' },
  { value: 'friend', label: 'Friends' },
  { value: 'family', label: 'Family' },
]

// How many extra pages of comment threads a shared `#comment-<id>` link may
// pull in while looking for its target (issue #381). The backend pages threads
// COMMENT_THREAD_BATCH_SIZE (10) at a time, so this reaches ~50 threads deep —
// enough for a real conversation, and bounded so a link to a comment that was
// since removed or hidden costs a few requests rather than the whole thing.
const MAX_SHARED_COMMENT_THREAD_BATCHES = 5

// Each thread-comments endpoint page contains up to 30 comments. Keep fetching
// while a page is full so collapse controls are correct even at page boundaries.
const COMMENT_BATCH_SIZE = 30

// How often, and how many times, an open page asks whether a replacement photo
// has been checked (issue #651). Opening the post again shows the outcome too.
const PHOTO_CHECK_INTERVAL_MS = 5000
const MAX_PHOTO_CHECKS = 24

/** The parts of a post that swapping its photo changes. */
const photoOf = (post: PostDetails) => ({
  image_url: post.image_url,
  original_image_url: post.original_image_url,
  image_blurhash: post.image_blurhash,
  is_uncompressed: post.is_uncompressed,
  image_replacement: post.image_replacement,
})

type ReportTarget = { type: 'post' } | { type: 'comment'; comment: CommentView }
type AudienceTarget = { type: 'post' } | { type: 'comment'; comment: CommentView }
type DeleteTarget = { type: 'post' } | { type: 'comment'; comment: CommentView }
// The three-dots menu next to the post caption / each comment (issue #304).
// `anchor` is the rect of the ⋯ button that opened it, so the menu appears next
// to that button rather than in the middle of the screen (issue #477).
type MenuTarget = ({ type: 'post' } | { type: 'comment'; comment: CommentView }) & {
  anchor: MenuAnchor
}
// The comment composer is shared between a brand-new post comment, a reply to
// an existing thread, and editing your own comment or caption (issue #462), so
// all of them go through the same character-limit dialog.
type ComposerTarget =
  | { type: 'post' }
  | { type: 'reply'; thread: ThreadView }
  | { type: 'editComment'; comment: CommentView }
  | { type: 'editCaption' }

/**
 * Full post view: image, like count, caption, and threaded comments with
 * replies. Supports liking the post and each comment, adding new comments or
 * replies, and a three-dots menu per item offering Report / Retract Report /
 * Delete (issues #304, #176). Mirrors iOS PostDetailView / PostDetailViewModel.
 *
 * This is also the page a shared link opens (issue #381), so it renders for
 * signed-out visitors too: they read the post and its comments through the
 * public endpoints and see a prompt to sign in instead of the controls that
 * need a session.
 *
 * Per-user like/report state comes from the API (is_liked / is_reported /
 * report_reason); local refs only backstop responses that omit those fields.
 *
 * The inner view is keyed by postId so navigating to a different post fully
 * resets its state instead of briefly showing the previous post's data.
 */
function PostDetailPage() {
  const { postId = '' } = useParams<{ postId: string }>()
  // Read once per mount rather than per render: the session cannot change
  // underneath this page without a navigation, and a stable value keeps the
  // load effect from re-running.
  const [isSignedIn] = useState(() => apiClient.isAuthenticated())
  return <PostDetailView key={postId} postId={postId} isSignedIn={isSignedIn} />
}

function PostDetailView({ postId, isSignedIn }: { postId: string; isSignedIn: boolean }) {
  const navigate = useNavigate()
  const location = useLocation()

  // Every name the signed-in account answers to, for hiding the like control
  // on its own post/comments (the backend rejects liking your own content).
  // Empty for a signed-out visitor, who owns nothing on the page. Includes
  // still-held names given up this session (issue #594), so content fetched
  // under an old name is still the user's. Ownership is always derived from
  // this at render time — never stored with a comment — so a username refresh
  // that lands after the comments loaded, or a menu already open on one, sees
  // the latest names.
  const allOwnUsernames = useOwnUsernames()
  const ownUsernames = useMemo(() => (isSignedIn ? allOwnUsernames : []), [isSignedIn, allOwnUsernames])
  const ownsComment = (comment: CommentView) => ownUsernames.includes(comment.authorUsername)

  // The comment a shared `#comment-<id>` link points at, so the page can scroll
  // to it once the threads have rendered.
  const targetCommentId = useMemo(() => sharedCommentId(location.hash), [location.hash])

  // Track mount state so async loads that resolve after navigating away don't
  // set state on an unmounted view.
  const isMounted = useRef(true)
  useEffect(() => {
    isMounted.current = true
    return () => {
      isMounted.current = false
    }
  }, [])

  const [post, setPost] = useState<PostDetails | null>(null)
  const [postLikeCount, setPostLikeCount] = useState(0)
  const [postLiked, setPostLiked] = useState(false)
  const [postReported, setPostReported] = useState(false)
  // The current user's own report reason for the post, pre-populated in the
  // retract dialog (issue #176).
  const [postReportReason, setPostReportReason] = useState<string | null>(null)
  const [threads, setThreads] = useState<ThreadView[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [notFound, setNotFound] = useState(false)

  // A single composer dialog drives new post comments, thread replies and
  // edits, so every surface shows the same character-limit popup instead of an
  // inline field duplicated in every thread (issues #266, #289, #290, #462).
  const [composer, setComposer] = useState<ComposerTarget | null>(null)
  // The active comment-list filter — the followed-feed toggle applied to
  // comments (issue #445). 'all' means no filter.
  const [commentGroup, setCommentGroup] = useState<CommentGroup>('all')
  // The filter a load should apply. loadAll writes the current commentGroup here
  // when it is invoked (in an effect/handler, never during render), and
  // performLoad reads it — so a coalesced re-run driven by pendingReloadRef uses
  // the latest requested group instead of a stale captured value (issue #445).
  const requestedGroupRef = useRef<CommentGroup>(commentGroup)
  const [reportTarget, setReportTarget] = useState<ReportTarget | null>(null)
  const [reportReason, setReportReason] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<DeleteTarget | null>(null)
  // Whose audience the change-audience dialog is open for (issue #650).
  const [audienceTarget, setAudienceTarget] = useState<AudienceTarget | null>(null)
  const [replacePhotoOpen, setReplacePhotoOpen] = useState(false)
  // Which item's three-dots action menu is open, and which already-reported
  // item a retract confirmation is showing for (issues #304, #176).
  const [menuTarget, setMenuTarget] = useState<MenuTarget | null>(null)
  const [retractTarget, setRetractTarget] = useState<ReportTarget | null>(null)
  // Whose likes the "who liked this" dialog is showing, or null when closed
  // (issue #478). Only ever set from your own post or comment.
  const [likesTarget, setLikesTarget] = useState<LikesTarget | null>(null)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  // Shown only when Share fell back to copying the link (no OS share sheet), so
  // the user knows the link is on their clipboard (issue #34).
  const [shareCopiedOpen, setShareCopiedOpen] = useState(false)
  // Ids of comments whose thread below them is collapsed. Tapping a comment's
  // username/time header toggles it (issue #243).
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(new Set())

  function toggleCollapsed(id: string) {
    setCollapsedIds(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  // Local like/report state, kept in refs so the in-app reload after posting a
  // comment/reply doesn't drop it. The API now returns per-user is_liked /
  // is_reported flags, so these only backstop responses that omit them; server
  // state wins when present.
  const likedCommentIds = useRef<Set<string>>(new Set())
  const reportedCommentIds = useRef<Set<string>>(new Set())
  // The reason the user gave when reporting a comment this session, so the
  // retract dialog can pre-fill it even if a reload rebuilds the comment from
  // an older API response that omits report_reason.
  const reportedCommentReasons = useRef<Map<string, string>>(new Map())

  // Single in-flight guard shared by every loadAll() caller (initial load,
  // pull-to-refresh, and the post-comment/reply reloads) so two loads can't
  // overlap and clobber each other's state or duplicate API requests. A request
  // that arrives mid-load isn't dropped — it sets pendingReloadRef so the load
  // re-runs once afterward, ensuring the freshest state (e.g. a just-posted
  // comment) is always reflected.
  const isLoadingRef = useRef(false)
  const pendingReloadRef = useRef(false)

  // Edits saved on this page (issue #462). A load whose request went out
  // before a save can land after it with the old text, so each load re-applies
  // these over anything older than them (see savedEditIsNewer).
  const savedCaptionEdit = useRef<{ caption: string; tags: string[]; editedTime: string | null } | null>(
    null,
  )
  const savedCommentEdits = useRef<
    Map<string, { body: string; formatting: CommentFormatSpan[] | null; editedTime: string | null }>
  >(new Map())

  // Counts the changes to the post's photo or its replacement seen on this page
  // (issue #651), so a load sent before the latest one keeps what it brought.
  const photoVersion = useRef(0)

  // An audience saved here or on another screen (issue #650), even one that has
  // closed since. Loads sent before the save finished apply it themselves.
  useEffect(
    () =>
      onAudienceSaved((id, audience) => {
        if (id === postId) setPost(prev => (prev ? { ...prev, audience } : prev))
        setThreads(prev =>
          prev.map(thread =>
            thread.comments.some(c => c.id === id)
              ? { ...thread, comments: thread.comments.map(c => (c.id === id ? { ...c, audience } : c)) }
              : thread,
          ),
        )
      }),
    [postId],
  )

  const loadAll = useCallback(async () => {
    // Record the group this (and any coalesced follow-up) load should apply.
    // Set here rather than during render, and read in performLoad, so a re-run
    // triggered by pendingReloadRef always uses the latest group (issue #445).
    requestedGroupRef.current = commentGroup
    // A load is already running: request a follow-up run instead of dropping
    // this call, then let the in-flight load pick it up when it finishes.
    if (isLoadingRef.current) {
      pendingReloadRef.current = true
      return
    }
    isLoadingRef.current = true

    const performLoad = async () => {
      const mark = audienceMark()
      const photoMark = photoVersion.current
      const toView = (c: Comment, threadId: string): CommentView => ({
        id: c.comment_identifier,
        threadId,
        authorUsername: c.author_username,
        authorAvatarUrl: c.author_profile_image_url ?? null,
        authorAvatarOriginalUrl: c.author_profile_image_original_url ?? null,
        authorAvatarBlurhash: c.author_profile_image_blurhash ?? null,
        authorMood: c.author_mood ?? '',
        body: c.body,
        formatting: c.body_formatting ?? null,
        audience: c.audience ?? 'public',
        createdTime: c.creation_time,
        editedTime: c.edited_time ?? null,
        likeCount: c.comment_likes,
        isLiked: c.is_liked ?? likedCommentIds.current.has(c.comment_identifier),
        isReported: c.is_reported ?? reportedCommentIds.current.has(c.comment_identifier),
        reportReason: c.report_reason ?? reportedCommentReasons.current.get(c.comment_identifier) ?? null,
      })

      // A failure to load the post itself is the only "not found" case. Comment
      // loading is handled separately so a transient comments error doesn't hide
      // a post that loaded fine.
      let details: PostDetails
      try {
        details = isSignedIn
          ? await apiClient.getPostDetails(postId)
          : await apiClient.getPublicPostDetails(postId)
      } catch {
        if (isMounted.current) {
          setNotFound(true)
          setIsLoading(false)
        }
        return
      }
      if (!isMounted.current) return
      const savedCaption = savedCaptionEdit.current
      if (savedCaption && savedEditIsNewer(savedCaption.editedTime, details.edited_time)) {
        details = {
          ...details,
          caption: savedCaption.caption,
          tags: savedCaption.tags,
          edited_time: savedCaption.editedTime,
        }
      }
      const isPhotoStale = photoVersion.current !== photoMark
      setPost(prev => ({
        ...details,
        audience: currentAudience(postId, { audience: details.audience, mark }),
        ...(prev && isPhotoStale ? photoOf(prev) : {}),
      }))
      setPostLikeCount(details.post_likes)
      // Like/report state comes from the server so it survives reloads; older
      // responses without the fields leave the current local state alone.
      if (details.is_liked !== undefined) setPostLiked(details.is_liked)
      if (details.is_reported !== undefined) setPostReported(details.is_reported)
      if (details.report_reason !== undefined) setPostReportReason(details.report_reason)

      // The comment filter (issue #445): 'all' sends no category, otherwise the
      // followed-feed category narrows the threads and their comments alike.
      // Read from the ref (not a captured value) so a coalesced re-run always
      // uses the latest requested group rather than a stale closure value.
      const group = requestedGroupRef.current
      // A signed-out visitor has no relationships, so the public endpoints take
      // no category filter and the chips that set it are not rendered.
      const groupFilter = !isSignedIn || group === 'all' ? undefined : group
      try {
        const built: ThreadView[] = []
        // When each comment was read: a save may finish between two requests.
        const commentMarks = new Map<string, number>()
        let threadBatch = 0
        for (;;) {
          const refs = isSignedIn
            ? await apiClient.getCommentsForPost(postId, threadBatch, groupFilter)
            : await apiClient.getPublicCommentsForPost(postId, threadBatch)
          if (refs.length === 0) break
          const threadLists = await Promise.all(
            refs.map(async ref => {
              const comments: Comment[] = []
              for (let commentBatch = 0; ; commentBatch += 1) {
                const pageMark = audienceMark()
                const page = isSignedIn
                  ? await apiClient.getCommentsForThread(
                      ref.comment_thread_identifier,
                      commentBatch,
                      groupFilter,
                    )
                  : await apiClient.getPublicCommentsForThread(
                      ref.comment_thread_identifier,
                      commentBatch,
                    )
                // The thread is paged by a live ranking, so a comment can shift
                // onto the next page between requests; keep the first copy.
                for (const c of page) {
                  if (commentMarks.has(c.comment_identifier)) continue
                  commentMarks.set(c.comment_identifier, pageMark)
                  comments.push(c)
                }
                if (page.length < COMMENT_BATCH_SIZE) break
              }
              return { threadId: ref.comment_thread_identifier, comments }
            }),
          )
          if (!isMounted.current) return

          built.push(
            ...threadLists
              .filter(t => t.comments.length > 0)
              .map(t => ({
                threadId: t.threadId,
                comments: t.comments
                  .slice()
                  .sort((a, b) => a.creation_time.localeCompare(b.creation_time))
                  .map(c => toView(c, t.threadId)),
              })),
          )

          // Normally one batch is all this page loads. The exception is a shared
          // `#comment-<id>` link (issue #381): the backend pages threads 10 at a
          // time, so a link to a comment in the 11th thread would land on a page
          // that never renders it — the scroll would silently do nothing. Keep
          // paging until it turns up, bounded so a link to an already-removed
          // comment can't walk the whole conversation.
          if (!targetCommentId) break
          if (built.some(t => t.comments.some(c => c.id === targetCommentId))) break
          threadBatch += 1
          if (threadBatch >= MAX_SHARED_COMMENT_THREAD_BATCHES) break
        }

        built.sort((a, b) =>
          (a.comments[0]?.createdTime ?? '').localeCompare(b.comments[0]?.createdTime ?? ''),
        )
        // Saved edits are laid over the fetched comments only now, at the
        // moment of publishing: earlier batches were buffered while later ones
        // loaded, and an edit saved meanwhile (issue #462) must not be undone
        // by that buffered copy.
        // Saved audiences (issue #650) are laid over them for the same reason.
        const withSavedEdit = (fetched: CommentView): CommentView => {
          const view = {
            ...fetched,
            audience: currentAudience(fetched.id, {
              audience: fetched.audience,
              mark: commentMarks.get(fetched.id) ?? mark,
            }),
          }
          const saved = savedCommentEdits.current.get(view.id)
          if (!saved || !savedEditIsNewer(saved.editedTime, view.editedTime)) return view
          return { ...view, body: saved.body, formatting: saved.formatting, editedTime: saved.editedTime }
        }
        setThreads(built.map(thread => ({ ...thread, comments: thread.comments.map(withSavedEdit) })))
        // Clear any stale "failed to load comments" message from a prior attempt.
        setErrorMessage(null)
      } catch {
        if (isMounted.current) setErrorMessage('Failed to load comments.')
      } finally {
        if (isMounted.current) setIsLoading(false)
      }
    }

    try {
      // Re-run while another load was requested mid-flight (and we're still
      // mounted), so a coalesced refresh/post-comment reload isn't lost.
      do {
        pendingReloadRef.current = false
        await performLoad()
      } while (pendingReloadRef.current && isMounted.current)
    } finally {
      isLoadingRef.current = false
    }
  }, [postId, commentGroup, isSignedIn, targetCommentId])

  // Kick the initial load off a microtask so the fetch's setState calls don't
  // run synchronously inside the effect (React flags that as cascading renders).
  useEffect(() => {
    void Promise.resolve().then(loadAll)
  }, [loadAll])

  // Bring the comment a shared `#comment-<id>` link points at into view once its
  // thread has rendered (issue #381). The browser cannot do this itself: the
  // element does not exist yet when the fragment is resolved on load. Runs at
  // most once — after that the user is in charge of the scroll position.
  const scrolledToSharedComment = useRef(false)
  useEffect(() => {
    if (!targetCommentId || scrolledToSharedComment.current || threads.length === 0) return
    const element = document.getElementById(`comment-${targetCommentId}`)
    if (!element) return
    scrolledToSharedComment.current = true
    element.scrollIntoView({ block: 'center' })
  }, [targetCommentId, threads])

  // Manual refresh — the web equivalent of the iOS/Android pull-to-refresh — so
  // comments added by others can be pulled in without a full page reload.
  async function refreshComments() {
    if (isRefreshing) return
    setIsRefreshing(true)
    try {
      await loadAll()
    } finally {
      if (isMounted.current) setIsRefreshing(false)
    }
  }

  // ---- Post actions ----

  // The backend rejects liking your own post, so don't optimistically like it.
  const isOwnPost = post ? ownUsernames.includes(post.author_username) : false

  async function togglePostLike() {
    if (isOwnPost || !isSignedIn) return
    const liking = !postLiked
    setPostLiked(liking)
    setPostLikeCount(n => (liking ? n + 1 : Math.max(0, n - 1)))
    try {
      if (liking) await apiClient.likePost(postId)
      else await apiClient.unlikePost(postId)
    } catch (err) {
      // Revert on failure.
      setPostLiked(!liking)
      setPostLikeCount(n => (liking ? Math.max(0, n - 1) : n + 1))
      setErrorMessage((err as Error).message ?? 'Action failed.')
    }
  }

  // ---- Comment actions ----

  function mutateComment(id: string, fn: (c: CommentView) => CommentView) {
    setThreads(prev =>
      prev.map(thread => ({
        ...thread,
        comments: thread.comments.map(c => (c.id === id ? fn(c) : c)),
      })),
    )
  }

  async function toggleCommentLike(comment: CommentView) {
    if (ownsComment(comment) || !isSignedIn) return
    const liking = !comment.isLiked
    if (liking) likedCommentIds.current.add(comment.id)
    else likedCommentIds.current.delete(comment.id)
    mutateComment(comment.id, c => ({
      ...c,
      isLiked: liking,
      likeCount: liking ? c.likeCount + 1 : Math.max(0, c.likeCount - 1),
    }))
    try {
      if (liking)
        await apiClient.likeComment(postId, comment.threadId, comment.id)
      else await apiClient.unlikeComment(postId, comment.threadId, comment.id)
    } catch (err) {
      if (liking) likedCommentIds.current.delete(comment.id)
      else likedCommentIds.current.add(comment.id)
      mutateComment(comment.id, c => ({
        ...c,
        isLiked: !liking,
        likeCount: liking ? Math.max(0, c.likeCount - 1) : c.likeCount + 1,
      }))
      setErrorMessage((err as Error).message ?? 'Action failed.')
    }
  }

  // Submitting closes the dialog immediately, before the request is sent, so
  // repeated taps can't post the same comment twice and the keyboard/dialog
  // disappear at once (issue #291).
  async function submitComposer(
    text: string,
    formatting: CommentFormatSpan[] | undefined,
    audience: PostAudience,
  ) {
    const target = composer
    if (!target) return
    setComposer(null)
    if (target.type === 'editComment' || target.type === 'editCaption') {
      await submitEdit(target, text, formatting)
      return
    }
    try {
      if (target.type === 'reply') {
        await apiClient.replyToCommentThread(
          postId,
          target.thread.threadId,
          text,
          formatting,
          audience,
        )
      } else {
        await apiClient.commentOnPost(postId, text, formatting, audience)
      }
      await loadAll()
    } catch (err) {
      const verb = target.type === 'reply' ? 'reply' : 'comment'
      setErrorMessage((err as Error).message ?? `Failed to post ${verb}.`)
    }
  }

  // Editing your own comment or the caption (issue #462). The backend judges
  // the new text before saving it, and a rejection leaves the original in
  // place — so nothing changes on screen until the save succeeds.
  async function submitEdit(
    target: Extract<ComposerTarget, { type: 'editComment' | 'editCaption' }>,
    text: string,
    formatting: CommentFormatSpan[] | undefined,
  ) {
    try {
      if (target.type === 'editCaption') {
        const saved = await apiClient.editPost(postId, text)
        // A slow response can arrive after a refresh already showed a later
        // edit (made on another device, or a newer save from here): then it is
        // stale and changes nothing.
        if (savedEditIsNewer(savedCaptionEdit.current?.editedTime, saved.edited_time)) return
        savedCaptionEdit.current = {
          caption: saved.caption,
          tags: saved.tags,
          editedTime: saved.edited_time,
        }
        setPost(prev =>
          !prev || savedEditIsNewer(prev.edited_time, saved.edited_time)
            ? prev
            : { ...prev, caption: saved.caption, edited_time: saved.edited_time, tags: saved.tags },
        )
      } else {
        const { comment } = target
        const saved = await apiClient.editComment(
          postId,
          comment.threadId,
          comment.id,
          text,
          formatting,
        )
        // As for captions: a response older than what is already shown (or
        // saved) is stale. Compared against the comment as it is now, not as
        // it was when the edit began.
        const cached = savedCommentEdits.current.get(comment.id)
        if (savedEditIsNewer(cached?.editedTime, saved.edited_time)) return
        savedCommentEdits.current.set(comment.id, {
          body: saved.body,
          formatting: saved.body_formatting ?? null,
          editedTime: saved.edited_time,
        })
        mutateComment(comment.id, c =>
          savedEditIsNewer(c.editedTime, saved.edited_time)
            ? c
            : {
                ...c,
                body: saved.body,
                formatting: saved.body_formatting ?? null,
                editedTime: saved.edited_time,
              },
        )
      }
    } catch (err) {
      const what = target.type === 'editCaption' ? 'caption' : 'comment'
      setErrorMessage((err as Error).message ?? `Failed to edit ${what}.`)
    }
  }

  // ---- Changing who can see your own post or comment (issue #650) ----

  // The badge changes only once the save succeeds: showing a narrower audience
  // than the item really has would be the wrong way to be wrong.
  async function submitAudience(target: AudienceTarget, audience: PostAudience) {
    setAudienceTarget(null)
    try {
      if (target.type === 'post') {
        const saved = await saveInOrder(postId, () => apiClient.setPostAudience(postId, audience))
        recordAudience(postId, saved.audience)
      } else {
        const { comment } = target
        const saved = await saveInOrder(comment.id, () =>
          apiClient.setCommentAudience(postId, comment.threadId, comment.id, audience),
        )
        recordAudience(comment.id, saved.audience)
      }
    } catch (err) {
      setErrorMessage((err as Error).message ?? 'Failed to change audience.')
    }
  }

  // ---- Swapping your post's photo for the original (issue #651) ----

  const canReplacePhoto =
    isSignedIn &&
    isOwnPost &&
    !!post?.image_url &&
    !post.is_uncompressed &&
    !post.hidden &&
    // Absent from a backend that can't do this yet.
    post.image_replacement !== undefined &&
    post.image_replacement?.status !== 'pending'

  function photoSent(replacement: ImageReplacement | null) {
    setReplacePhotoOpen(false)
    photoVersion.current += 1
    if (replacement) setPost(prev => (prev ? { ...prev, image_replacement: replacement } : prev))
    else void loadAll()
  }

  const isCheckingPhoto = post?.image_replacement?.status === 'pending'
  useEffect(() => {
    if (!isCheckingPhoto) return
    let checks = 0
    // A slow answer must not land on a later attempt.
    let isStale = false
    const timer = setInterval(() => {
      checks += 1
      if (checks >= MAX_PHOTO_CHECKS) clearInterval(timer)
      apiClient
        .getPostDetails(postId)
        .then(details => {
          if (isStale || details.image_replacement?.status === 'pending') return
          photoVersion.current += 1
          // Only what the swap changes, so nothing else on the page moves.
          setPost(prev => (prev ? { ...prev, ...photoOf(details) } : prev))
        })
        // The next check, or opening the post again, will tell.
        .catch(() => {})
    }, PHOTO_CHECK_INTERVAL_MS)
    return () => {
      isStale = true
      clearInterval(timer)
    }
  }, [isCheckingPhoto, postId])

  // ---- The three-dots action menu (issue #304) ----

  // What the menu offers for its target: Delete for your own content, Report
  // for someone else's, or Retract Report when you already reported it (#176).
  function menuState(target: MenuTarget) {
    if (target.type === 'post') {
      return { isOwn: isOwnPost, isReported: postReported }
    }
    return { isOwn: ownsComment(target.comment), isReported: target.comment.isReported }
  }

  function menuReport(target: MenuTarget) {
    setMenuTarget(null)
    setReportReason('')
    setReportTarget(target)
  }

  function menuRetract(target: MenuTarget) {
    setMenuTarget(null)
    setRetractTarget(target)
  }

  // Delete is offered on your own post and comments, and — so you can moderate
  // your own comment section (issue #603) — on anyone's comment on your post.
  function canDelete(target: MenuTarget): boolean {
    if (target.type === 'post') return isOwnPost
    return ownsComment(target.comment) || isOwnPost
  }

  function menuDelete(target: MenuTarget) {
    setMenuTarget(null)
    setDeleteTarget(target)
  }

  // Edit is offered on your own live post, and on your own comments while the
  // post still accepts comments — locking them (issue #492) freezes the
  // existing ones too, and the backend refuses those edits (issue #462).
  function canEdit(target: MenuTarget): boolean {
    if (!isSignedIn || !post) return false
    if (target.type === 'post') return isOwnPost && !post.hidden
    return ownsComment(target.comment) && !post.comments_disabled
  }

  function menuAudience(target: MenuTarget) {
    setMenuTarget(null)
    setAudienceTarget(target)
  }

  function menuEdit(target: MenuTarget) {
    setMenuTarget(null)
    setComposer(
      target.type === 'post'
        ? { type: 'editCaption' }
        : { type: 'editComment', comment: target.comment },
    )
  }

  // Lock/unlock commenting on the post (issue #492). Unlike Delete this is
  // reversible, so it takes effect immediately from the menu rather than
  // going through a confirm dialog, mirroring togglePostLike's optimistic
  // update + revert-on-failure shape.
  async function menuToggleCommentsLock() {
    setMenuTarget(null)
    if (!post) return
    const locking = !post.comments_disabled
    setPost({ ...post, comments_disabled: locking })
    try {
      if (locking) await apiClient.lockComments(postId)
      else await apiClient.unlockComments(postId)
    } catch (err) {
      setPost(prev => (prev ? { ...prev, comments_disabled: !locking } : prev))
      setErrorMessage((err as Error).message ?? 'Action failed.')
    }
  }

  // Share a post, or a specific comment (a #comment-<id> deep link into this
  // page). Offered on every item, yours and everyone else's (issue #34).
  async function menuShare(target: MenuTarget) {
    setMenuTarget(null)
    const url =
      target.type === 'post'
        ? postShareUrl(postId)
        : commentShareUrl(postId, target.comment.id)
    const result = await shareLink(url)
    if (result === 'copied') setShareCopiedOpen(true)
    else if (result === 'failed') {
      setErrorMessage(`Could not share this ${target.type}.`)
    }
  }

  // ---- Reporting ----

  async function submitReport() {
    const reason = reportReason.trim()
    const target = reportTarget
    if (!reason || !target) return
    try {
      if (target.type === 'post') {
        await apiClient.reportPost(postId, reason)
        setPostReported(true)
        setPostReportReason(reason)
      } else {
        await apiClient.reportComment(
          postId,
          target.comment.threadId,
          target.comment.id,
          reason,
        )
        reportedCommentIds.current.add(target.comment.id)
        reportedCommentReasons.current.set(target.comment.id, reason)
        mutateComment(target.comment.id, c => ({ ...c, isReported: true, reportReason: reason }))
      }
    } catch (err) {
      setErrorMessage((err as Error).message ?? 'Failed to report.')
    } finally {
      setReportReason('')
      setReportTarget(null)
    }
  }

  // ---- Retracting a report (issue #176) ----

  async function submitRetract() {
    const target = retractTarget
    if (!target) return
    try {
      if (target.type === 'post') {
        await apiClient.retractReportPost(postId)
        setPostReported(false)
        setPostReportReason(null)
      } else {
        await apiClient.retractReportComment(postId, target.comment.threadId, target.comment.id)
        reportedCommentIds.current.delete(target.comment.id)
        reportedCommentReasons.current.delete(target.comment.id)
        mutateComment(target.comment.id, c => ({ ...c, isReported: false, reportReason: null }))
      }
    } catch (err) {
      setErrorMessage((err as Error).message ?? 'Failed to retract report.')
    } finally {
      setRetractTarget(null)
    }
  }

  // ---- Deleting (own content, or any comment on your own post) ----

  async function submitDelete() {
    const target = deleteTarget
    if (!target) return
    try {
      if (target.type === 'post') {
        await apiClient.deletePost(postId)
        // The post no longer exists; leave the detail view for the feed.
        // (the finally block clears deleteTarget)
        navigate('/home')
        return
      }
      await apiClient.deleteComment(postId, target.comment.threadId, target.comment.id)
      // Reload so the deleted comment disappears from its thread.
      await loadAll()
    } catch (err) {
      setErrorMessage((err as Error).message ?? 'Failed to delete.')
    } finally {
      setDeleteTarget(null)
    }
  }

  // A shared link opened cold has no history entry to pop, so Back would be a
  // dead control (issue #381). Send those visitors somewhere real instead.
  function goBack() {
    if (window.history.length <= 1) navigate(isSignedIn ? '/home' : '/')
    else navigate(-1)
  }

  if (isLoading && !post) {
    return (
      <div className="app-shell">
        <DetailBar onBack={goBack} />
        <div className="center-spinner">
          <span className="spinner" />
        </div>
      </div>
    )
  }

  if (notFound || !post) {
    return (
      <div className="app-shell">
        <DetailBar onBack={goBack} />
        <main className="app-content">
          <p className="muted">Post not found.</p>
          {/* Only public posts are readable without a session, so a shared link
              to a friends-only post lands here — say so rather than leaving the
              recipient thinking it was deleted. */}
          {!isSignedIn && (
            <p className="muted">
              It may have been removed, or shared with a narrower audience.{' '}
              <Link to="/login">Log in</Link> to check.
            </p>
          )}
        </main>
      </div>
    )
  }

  // Compute the relative post time once: '' when creation_time is missing or
  // unparseable, so a single value drives both the guard and the rendered label.
  const postTime = post.creation_time ? formatRelativeTime(post.creation_time) : ''

  // Whose comment a reply answers: the viewer's own is "your comment", never
  // their username (issue #682).
  const replyRoot = composer?.type === 'reply' ? composer.thread.comments[0] : undefined
  const replyTarget =
    replyRoot && ownsComment(replyRoot) ? 'your comment' : (replyRoot?.authorUsername ?? 'comment')

  // The composer's wording and limits for whatever it was opened for.
  const composerProps =
    composer?.type === 'editCaption'
      ? {
          title: 'Edit caption',
          submitLabel: 'Save',
          initialText: post.caption,
          allowFormatting: false,
          showAudience: false,
          maxLength: MAX_CAPTION_LENGTH,
          textLabel: 'Caption text',
          trimOnSubmit: false,
        }
      : composer?.type === 'editComment'
        ? {
            title: 'Edit comment',
            submitLabel: 'Save',
            initialText: composer.comment.body,
            initialFormatting: composer.comment.formatting,
            showAudience: false,
            trimOnSubmit: false,
          }
        : composer?.type === 'reply'
          ? {
              title: `Replying to ${replyTarget}`,
              submitLabel: 'Send',
            }
          : { title: 'Add a comment', submitLabel: 'Post' }

  return (
    <div className="app-shell">
      <DetailBar onBack={goBack} />

      <main className="app-content">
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

        <PostThumbnail
          // A swapped photo (issue #651) gets its own try at the compressed copy.
          // Without the signature, which every response renews.
          key={post.image_url?.split('?')[0]}
          post={post}
          className="detail-image"
          variant="detail"
          onDoubleClick={isOwnPost || !isSignedIn ? undefined : togglePostLike}
        />

        <div className="detail-meta">
          {!isOwnPost && isSignedIn && (
            <button
              type="button"
              className="heart"
              aria-label={postLiked ? 'Unlike post' : 'Like post'}
              aria-pressed={postLiked}
              onClick={togglePostLike}
            >
              {postLiked ? '♥' : '♡'}
            </button>
          )}
          {/* Tapping the count lists who liked it, but only on your own post —
              who liked someone else's is between them and their likers (#478). */}
          {isOwnPost ? (
            <button
              type="button"
              className="detail-likes detail-likes--button"
              aria-label={`${postLikeCount} ${postLikeCount === 1 ? 'like' : 'likes'}, see who liked this`}
              aria-haspopup="dialog"
              onClick={() => setLikesTarget({ kind: 'post', postIdentifier: postId })}
            >
              {postLikeCount} likes
            </button>
          ) : (
            <span className="detail-likes">{postLikeCount} likes</span>
          )}
          {post.is_uncompressed && <UncompressedBadge href={post.original_image_url} />}
          {/* Who can see this post, shown to its author only (issue #518). */}
          {isOwnPost && <AudienceBadge audience={post.audience} />}
          {postReported && (
            <span className="flag-icon" aria-label="Reported">
              ⚑
            </span>
          )}
          {/* Three-dots menu: Delete for your own post, Report / Retract Report
              for someone else's (issues #304, #176). */}
          <button
            type="button"
            className="app-bar__back"
            style={{ marginLeft: 'auto' }}
            aria-label="Post options"
            aria-haspopup="menu"
            aria-expanded={menuTarget?.type === 'post'}
            onClick={e => setMenuTarget({ type: 'post', anchor: anchorFrom(e.currentTarget) })}
          >
            ⋯
          </button>
        </div>

        {post.image_replacement && (
          <p className="detail-photo-status" role="status">
            {post.image_replacement.message}
          </p>
        )}

        <div className="author-line">
          <Avatar
            src={post.author_profile_image_url}
            originalSrc={post.author_profile_image_original_url}
            blurhash={post.author_profile_image_blurhash}
            username={post.author_username}
            size="sm"
          />
          <button
            type="button"
            className="feed-post__author"
            onClick={() => navigate(profilePathFor(post.author_username))}
          >
            {post.author_username}
          </button>
          <AuthorMood mood={post.author_mood} />
        </div>
        <p className="detail-caption">
          {/* #hashtags stay tappable (issue #379); the font class still styles
              the whole caption (issue #318). */}
          <span className={captionFontClass(post.caption_font)}>
            <CaptionText caption={post.caption} />
          </span>
        </p>

        {/* When the post was made, at the same coarse granularity as comment
            times (issue #174). postTime is '' when creation_time is missing or
            unparseable — omit the label rather than render an empty line. */}
        {/* "edited" whenever the caption changed after posting (issue #462),
            so it never passes for what people originally liked. */}
        {(postTime || post.edited_time) && (
          <p className="detail-time">
            {[postTime, post.edited_time ? 'edited' : ''].filter(Boolean).join(' · ')}
          </p>
        )}

        {isSignedIn ? (
          <div className="comment-form">
            {/* Comments locked/disabled (issue #492): no compose entry point,
                just a plain notice so it reads as intentional, not broken. */}
            {post.comments_disabled ? (
              <p className="muted">Comments are turned off for this post.</p>
            ) : (
              <button
                type="button"
                className="comment-compose-trigger"
                onClick={() => setComposer({ type: 'post' })}
              >
                Add a comment...
              </button>
            )}
          </div>
        ) : (
          /* A shared link opened by someone with no account (issue #381): the
             post and its comments are readable, but liking, commenting and
             reporting all need one. Sharing deliberately isn't listed — it
             still works signed out, so naming it here would imply the opposite. */
          <p className="muted signed-out-prompt">
            <Link to="/login">Log in</Link> or <Link to="/register">join</Link> to like,
            comment, and post your own good vibes.
          </p>
        )}

        <h2 className="app-bar__title" style={{ fontSize: '1rem' }}>
          Comments
        </h2>

        {/* Filter the comment list by relationship group — the same toggles the
            Following feed offers (issue #445). A signed-out visitor has no
            relationships to filter by, so the chips are theirs to skip. */}
        {isSignedIn && (
          <label className="comment-group-filter">
            Show
            <select
              className="select-input"
              aria-label="Filter comments by group"
              value={commentGroup}
              onChange={e => {
                const next = e.target.value as CommentGroup
                if (next !== commentGroup) setCommentGroup(next)
              }}
            >
              {COMMENT_GROUP_OPTIONS.map(opt => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>
        )}

        <button
          type="button"
          className="refresh-button"
          aria-label="Refresh comments"
          disabled={isRefreshing}
          onClick={refreshComments}
        >
          <span aria-hidden="true">↻</span> Refresh
        </button>

        {threads.length === 0 ? (
          <p className="muted">No comments yet. Be the first!</p>
        ) : (
          threads.map(thread => {
            // Hide every comment that sits below the first collapsed one in the
            // thread, so tapping a comment's header folds away the replies under
            // it (issue #243).
            const collapseAt = thread.comments.findIndex(c => collapsedIds.has(c.id))
            const visible =
              collapseAt === -1 ? thread.comments : thread.comments.slice(0, collapseAt + 1)
            const [root, ...replies] = visible
            const commentIdsWithReplies = new Set(
              thread.comments.slice(0, -1).map(comment => comment.id),
            )
            return (
              <div key={thread.threadId} className="comment-thread">
                {root && (
                  <CommentRow
                    comment={root}
                    isOwn={ownsComment(root)}
                    canLike={isSignedIn}
                    isShared={root.id === targetCommentId}
                    isCollapsed={collapsedIds.has(root.id)}
                    hasReplies={commentIdsWithReplies.has(root.id)}
                    onToggleCollapse={() => toggleCollapsed(root.id)}
                    onToggleLike={() => toggleCommentLike(root)}
                    onOpenLikes={() =>
                      setLikesTarget({
                        kind: 'comment',
                        postIdentifier: postId,
                        commentThreadIdentifier: root.threadId,
                        commentIdentifier: root.id,
                      })
                    }
                    onMenu={anchor => setMenuTarget({ type: 'comment', comment: root, anchor })}
                    isMenuOpen={
                      menuTarget?.type === 'comment' && menuTarget.comment.id === root.id
                    }
                    onNavigate={() =>
                      navigate(profilePathFor(root.authorUsername))
                    }
                  />
                )}
                {isSignedIn && !post.comments_disabled && (
                  <button
                    type="button"
                    className="comment-reply-btn"
                    onClick={() => setComposer({ type: 'reply', thread })}
                  >
                    Reply
                  </button>
                )}
                {replies.length > 0 && (
                  <div className="comment-replies">
                    {replies.map(reply => (
                      <CommentRow
                        key={reply.id}
                        comment={reply}
                        isOwn={ownsComment(reply)}
                        canLike={isSignedIn}
                        isShared={reply.id === targetCommentId}
                        isCollapsed={collapsedIds.has(reply.id)}
                        hasReplies={commentIdsWithReplies.has(reply.id)}
                        onToggleCollapse={() => toggleCollapsed(reply.id)}
                        onToggleLike={() => toggleCommentLike(reply)}
                        onOpenLikes={() =>
                          setLikesTarget({
                            kind: 'comment',
                            postIdentifier: postId,
                            commentThreadIdentifier: reply.threadId,
                            commentIdentifier: reply.id,
                          })
                        }
                        onMenu={anchor => setMenuTarget({ type: 'comment', comment: reply, anchor })}
                        isMenuOpen={
                          menuTarget?.type === 'comment' && menuTarget.comment.id === reply.id
                        }
                        onNavigate={() =>
                          navigate(profilePathFor(reply.authorUsername))
                        }
                      />
                    ))}
                  </div>
                )}
              </div>
            )
          })
        )}
      </main>

      {composer && (
        <CommentComposerDialog
          {...composerProps}
          onCancel={() => setComposer(null)}
          onSubmit={(text, formatting, audience) =>
            void submitComposer(text, formatting, audience)
          }
        />
      )}

      {likesTarget && (
        <LikesModal target={likesTarget} onClose={() => setLikesTarget(null)} />
      )}

      {menuTarget && (
        <AnchoredMenu
          anchor={menuTarget.anchor}
          label={menuTarget.type === 'post' ? 'Post options' : 'Comment options'}
          onDismiss={() => setMenuTarget(null)}
        >
          {/* Share is offered on every item, yours and everyone else's. */}
          <AnchoredMenuItem onClick={() => void menuShare(menuTarget)}>Share</AnchoredMenuItem>
          {/* Lock/unlock commenting (issue #492) is post-only and owner-only,
              offered alongside Delete rather than replacing it. */}
          {isSignedIn && menuTarget.type === 'post' && isOwnPost && (
            <AnchoredMenuItem onClick={() => void menuToggleCommentsLock()}>
              {post?.comments_disabled ? 'Turn on commenting' : 'Turn off commenting'}
            </AnchoredMenuItem>
          )}
          {/* Change who can see your own post or comment (issue #650). Unlike
              Edit, it stays available when commenting is off: the text is
              frozen, but who sees it is still its author's choice. */}
          {isSignedIn && menuState(menuTarget).isOwn && (
            <AnchoredMenuItem onClick={() => menuAudience(menuTarget)}>
              Change audience
            </AnchoredMenuItem>
          )}
          {menuTarget.type === 'post' && canReplacePhoto && (
            <AnchoredMenuItem
              onClick={() => {
                setMenuTarget(null)
                setReplacePhotoOpen(true)
              }}
            >
              Replace with uncompressed photo
            </AnchoredMenuItem>
          )}
          {/* Edit your own caption or comment (issue #462), in the same
              composer dialog used to write them. */}
          {canEdit(menuTarget) && (
            <AnchoredMenuItem onClick={() => menuEdit(menuTarget)}>Edit</AnchoredMenuItem>
          )}
          {/* Report / Retract / Delete all need a session; a signed-out
              visitor gets Share and nothing else (issue #381). Someone else's
              comment on your own post offers both Report and Delete. */}
          {isSignedIn &&
            !menuState(menuTarget).isOwn &&
            (menuState(menuTarget).isReported ? (
              <AnchoredMenuItem onClick={() => menuRetract(menuTarget)}>Retract Report</AnchoredMenuItem>
            ) : (
              <AnchoredMenuItem onClick={() => menuReport(menuTarget)}>Report</AnchoredMenuItem>
            ))}
          {isSignedIn && canDelete(menuTarget) && (
            <AnchoredMenuItem destructive onClick={() => menuDelete(menuTarget)}>
              Delete
            </AnchoredMenuItem>
          )}
        </AnchoredMenu>
      )}

      {replacePhotoOpen && (
        <ReplacePhotoDialog
          postId={postId}
          onCancel={() => setReplacePhotoOpen(false)}
          onSent={photoSent}
        />
      )}

      {audienceTarget && (
        <ChangeAudienceDialog
          kind={audienceTarget.type}
          audience={
            (audienceTarget.type === 'post' ? post.audience : audienceTarget.comment.audience) ??
            'public'
          }
          onCancel={() => setAudienceTarget(null)}
          onSave={audience => void submitAudience(audienceTarget, audience)}
        />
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

      {retractTarget && (
        <div className="modal-overlay">
          <div className="modal" role="dialog" aria-modal="true" aria-label="Retract report">
            <h2 className="modal__title">Retract Report?</h2>
            <p className="muted">
              You reported this {retractTarget.type === 'post' ? 'post' : 'comment'} with the
              reason below. Retracting removes your report.
            </p>
            <input
              className="search-bar"
              type="text"
              readOnly
              aria-label="Your report reason"
              value={
                (retractTarget.type === 'post'
                  ? postReportReason
                  : retractTarget.comment.reportReason) ?? ''
              }
            />
            <div className="modal__actions">
              <button
                type="button"
                className="modal__cancel"
                onClick={() => setRetractTarget(null)}
              >
                Cancel
              </button>
              <button type="button" className="modal__confirm" onClick={submitRetract}>
                Retract Report
              </button>
            </div>
          </div>
        </div>
      )}

      {reportTarget && (
        <div className="modal-overlay">
          <div className="modal" role="dialog" aria-modal="true" aria-label="Report item">
            <h2 className="modal__title">Report Item</h2>
            <input
              className="search-bar"
              type="text"
              placeholder="Reason for reporting..."
              aria-label="Reason for reporting"
              value={reportReason}
              onChange={e => setReportReason(e.target.value)}
            />
            <div className="modal__actions">
              <button
                type="button"
                className="modal__cancel"
                onClick={() => {
                  setReportTarget(null)
                  setReportReason('')
                }}
              >
                Cancel
              </button>
              <button
                type="button"
                className="modal__confirm"
                disabled={reportReason.trim().length === 0}
                onClick={submitReport}
              >
                Submit Report
              </button>
            </div>
          </div>
        </div>
      )}

      {deleteTarget && (
        <div className="modal-overlay">
          <div className="modal" role="dialog" aria-modal="true" aria-label="Delete item">
            <h2 className="modal__title">
              Delete {deleteTarget.type === 'post' ? 'Post' : 'Comment'}?
            </h2>
            <p className="muted">This can’t be undone.</p>
            <div className="modal__actions">
              <button
                type="button"
                className="modal__cancel"
                onClick={() => setDeleteTarget(null)}
              >
                Cancel
              </button>
              <button type="button" className="modal__confirm" onClick={submitDelete}>
                Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function DetailBar({ onBack }: { onBack: () => void }) {
  return (
    <header className="app-bar">
      <button type="button" className="app-bar__back" onClick={onBack}>
        ← Back
      </button>
      <h1 className="app-bar__title">Post</h1>
    </header>
  )
}

interface CommentRowProps {
  comment: CommentView
  /** Whether the signed-in user wrote it, derived by the page at render time
   * (issue #594) — the backend rejects liking your own comment. */
  isOwn: boolean
  /** False for a signed-out visitor, who has no session to like with. */
  canLike: boolean
  /** True when a `#comment-<id>` share link points at this comment, so it is
   * marked out from the rest of the thread (issue #381). */
  isShared: boolean
  isCollapsed: boolean
  hasReplies: boolean
  onToggleCollapse: () => void
  onToggleLike: () => void
  /** Opens "who liked this comment" (issue #478). Wired only for your own
   * comments — the backend answers for nobody else's. */
  onOpenLikes: () => void
  /** `anchor` is the ⋯ button's rect, so the menu opens next to it (#477). */
  onMenu: (anchor: MenuAnchor) => void
  /** Whether this comment's options menu is the one currently open, announced
   * on the ⋯ button as aria-expanded. */
  isMenuOpen: boolean
  onNavigate: () => void
}

function CommentRow({
  comment,
  isOwn,
  canLike,
  isShared,
  isCollapsed,
  hasReplies,
  onToggleCollapse,
  onToggleLike,
  onOpenLikes,
  onMenu,
  isMenuOpen,
  onNavigate,
}: CommentRowProps) {
  return (
    // The id is the anchor a shared `#comment-<id>` link resolves against.
    <div
      id={`comment-${comment.id}`}
      className={`comment-row${isShared ? ' comment-row--shared' : ''}`}
    >
      <Avatar
        src={comment.authorAvatarUrl}
        originalSrc={comment.authorAvatarOriginalUrl}
        blurhash={comment.authorAvatarBlurhash}
        username={comment.authorUsername}
        size="sm"
      />
      <div className="comment-row__main">
        {/* The username + time form a header band. The chevron is the real,
            keyboard-accessible collapse control; the surrounding band also
            toggles on click as a mouse convenience (issue #243). The author name
            and chevron are sibling <button>s — never nested inside an interactive
            role — and each stops click propagation so activating one doesn't also
            trigger the band's collapse. */}
        <div
          className={`comment-row__header${hasReplies ? '' : ' comment-row__header--static'}`}
          onClick={hasReplies ? onToggleCollapse : undefined}
        >
          <button
            type="button"
            className="feed-post__author"
            style={{ display: 'inline', padding: 0 }}
            onClick={e => {
              e.stopPropagation()
              onNavigate()
            }}
          >
            <span className="comment-row__author">{comment.authorUsername}</span>
          </button>
          <AuthorMood mood={comment.authorMood} />
          <span className="comment-row__time">
            {formatRelativeTime(comment.createdTime)}
            {/* Marks a comment changed after it was posted (issue #462). */}
            {comment.editedTime && ' · edited'}
          </span>
          {/* Who can see this comment, on your own comments only (issue #518):
              who a commenter chose to share with is their information, so
              other readers see no badge. */}
          {isOwn && <AudienceBadge audience={comment.audience} />}
          {/* Three-dots menu next to the timestamp: Delete for your own
              comment, Report / Retract Report for someone else's (issue #304). */}
          <button
            type="button"
            className="comment-row__collapse"
            style={{ marginLeft: 0 }}
            aria-label={isOwn ? 'Options for your comment' : `Options for comment by ${comment.authorUsername}`}
            aria-haspopup="menu"
            aria-expanded={isMenuOpen}
            onClick={e => {
              e.stopPropagation()
              onMenu(anchorFrom(e.currentTarget))
            }}
          >
            ⋯
          </button>
          {hasReplies && (
            <button
              type="button"
              className="comment-row__collapse"
              aria-expanded={!isCollapsed}
              aria-label={isCollapsed ? 'Expand thread' : 'Collapse thread'}
              onClick={e => {
                e.stopPropagation()
                onToggleCollapse()
              }}
            >
              {isCollapsed ? '▸' : '▾'}
            </button>
          )}
        </div>
        {/* The comment body sits below the username/time header line. */}
        <p className="comment-row__body">
          <FormattedText text={comment.body} spans={comment.formatting} />
        </p>
        <div className="comment-row__info">
          {!isOwn && canLike && (
            <button
              type="button"
              className="heart"
              aria-label={comment.isLiked ? 'Unlike comment' : 'Like comment'}
              aria-pressed={comment.isLiked}
              onClick={onToggleLike}
            >
              {comment.isLiked ? '♥' : '♡'}
            </button>
          )}
          {/* Same rule as the post's count: tappable only on your own comment
              (issue #478). */}
          {isOwn ? (
            <button
              type="button"
              className="comment-row__likes"
              aria-label={`${comment.likeCount} ${comment.likeCount === 1 ? 'like' : 'likes'}, see who liked this comment`}
              aria-haspopup="dialog"
              onClick={onOpenLikes}
            >
              {comment.likeCount} likes
            </button>
          ) : (
            <span>{comment.likeCount} likes</span>
          )}
          {comment.isReported && (
            <span className="flag-icon" aria-label="Reported">
              ⚑
            </span>
          )}
        </div>
      </div>
    </div>
  )
}

export default PostDetailPage
