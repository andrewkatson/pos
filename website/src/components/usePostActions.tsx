import { useState, type ReactNode } from 'react'
import { apiClient } from '../api/client'
import type { FeedPost, PostAudience } from '../api/types'
import { MAX_CAPTION_LENGTH } from '../auth/requirements'
import { savedEditIsNewer } from '../utils/editedTime'
import { currentAudience, savedAudience, saveInOrder, type SavedAudience } from '../utils/audienceSaves'
import { postShareUrl, shareLink } from '../utils/shareLink'
import AnchoredMenu, { AnchoredMenuItem } from './AnchoredMenu'
import ChangeAudienceDialog from './ChangeAudienceDialog'
import CommentComposerDialog from './CommentComposerDialog'
import LikesModal from './LikesModal'
import type { MenuAnchor } from './menuAnchor'
import { useOwnUsernames } from '../api/useCurrentUsername'

/** Anything can be thrown in JS, so never assume the caught value is an Error:
 * reading `.message` off a string or null would lose the text or throw again.
 * A thrown string carries its own message, so it's used as-is; anything else
 * has no text worth showing and falls back to the caller's wording. */
function messageFrom(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) return err.message
  if (typeof err === 'string' && err.trim()) return err
  return fallback
}

/** Per-post state the user has changed locally since the list was fetched. */
interface PostOverride {
  isLiked?: boolean
  likeCount?: number
  isSaved?: boolean
  isReported?: boolean
  reportReason?: string | null
  commentsDisabled?: boolean
  /** Who can see the post, as last changed from this menu (issue #650). Shown
   * only over rows read before that save finished. */
  audience?: SavedAudience
  /** The caption as last saved from the Edit dialog (issue #462), with the
   * edit time the server stamped on it. */
  caption?: string
  tags?: string[]
  captionEditedTime?: string | null
}

/** Whether a locally saved caption is still newer than what the list row
 * carries. A reloaded row that already reflects that edit, or a later one made
 * elsewhere, has an edited_time at least as new, and then the row wins. */
function overrideIsNewer(post: FeedPost, override: PostOverride): boolean {
  if (override.caption === undefined) return false
  return savedEditIsNewer(override.captionEditedTime, post.edited_time)
}

/** What the UI needs to render one post's controls. */
export interface PostActionState {
  /** The backend rejects liking your own post, so the like control is hidden
   * for it and the menu offers Delete instead of Report. */
  isOwn: boolean
  isLiked: boolean
  likeCount: number
  /** Whether the post is in the user's saved collection (issue #193). */
  isSaved: boolean
  isReported: boolean
  reportReason: string | null
  /** Whether commenting is turned off on this post (issue #492), either set
   * at creation or toggled from this menu. */
  commentsDisabled: boolean
}

type Dialog =
  // `anchor` is the ⋯ button's rect: the menu hangs off the button that opened
  // it rather than sitting in the middle of the screen (issue #477).
  | { kind: 'menu'; post: FeedPost; anchor: MenuAnchor }
  | { kind: 'report'; post: FeedPost }
  | { kind: 'retract'; post: FeedPost }
  | { kind: 'delete'; post: FeedPost }
  // Editing your own caption (issue #462), in the comment composer dialog.
  | { kind: 'edit'; post: FeedPost }
  // Changing who can see your own post (issue #650).
  | { kind: 'audience'; post: FeedPost }
  // Who liked one of your own posts (issue #478). Only reachable from your own
  // rows: the count is inert on everyone else's, and the backend refuses them.
  | { kind: 'likes'; post: FeedPost }
  // Shown only when Share fell back to copying the link (no OS share sheet), so
  // the user gets confirmation the link is now on their clipboard (issue #34).
  | { kind: 'shareCopied' }

interface UsePostActionsOptions {
  /** The signed-in user, used to tell your own posts from everyone else's. */
  currentUsername: string | null
  /** Called after a post is deleted so the caller can drop it from its list. */
  onPostDeleted: (postIdentifier: string) => void
  /** Called after a post is unsaved. The Saved Posts screen uses this to drop
   * the row; feed and profile grids leave it in place (issue #193). */
  onPostUnsaved?: (postIdentifier: string) => void
  /** Surfaces a failed action to the caller's error banner. */
  onError: (message: string) => void
}

/**
 * Like / report / retract-report / delete for posts shown in a list, so the user
 * can act on them without opening each one (issue #267). Shared by the profile
 * grid and the feed, which have different layouts but identical actions.
 *
 * Like/report state comes from the listing endpoints (is_liked / is_reported /
 * report_reason); local overrides layer on top so an action shows immediately
 * without refetching the whole page.
 *
 * Returns `dialogs`, which the caller must render — the confirmation modals are
 * shared by every row rather than duplicated per post.
 */
export function usePostActions({
  currentUsername,
  onPostDeleted,
  onPostUnsaved,
  onError,
}: UsePostActionsOptions): {
  stateFor: (post: FeedPost) => PostActionState
  /** The post as the list should render it, with a caption edited (issue #462)
   * or audience changed (issue #650) from this menu applied over the fetched one. */
  withEdits: (post: FeedPost) => FeedPost
  toggleLike: (post: FeedPost) => void
  toggleSave: (post: FeedPost) => void
  openMenu: (post: FeedPost, anchor: MenuAnchor) => void
  /** The post whose options menu is open, so its ⋯ button can say so with
   * aria-expanded. Null when no menu is open. */
  openMenuPostId: string | null
  openLikes: (post: FeedPost) => void
  dialogs: ReactNode
} {
  const [overrides, setOverrides] = useState<Record<string, PostOverride>>({})
  const [dialog, setDialog] = useState<Dialog | null>(null)
  // Names this account gave up this session (issue #594): rows fetched before a
  // rename still carry them, and they are reserved for this account.
  const ownUsernames = useOwnUsernames()
  const [reportReason, setReportReason] = useState('')

  function stateFor(post: FeedPost): PostActionState {
    const override = overrides[post.post_identifier] ?? {}
    return {
      isOwn:
        post.author_username === currentUsername ||
        (currentUsername !== null && ownUsernames.includes(post.author_username)),
      isLiked: override.isLiked ?? post.is_liked ?? false,
      likeCount: override.likeCount ?? post.post_likes ?? 0,
      isSaved: override.isSaved ?? post.is_saved ?? false,
      isReported: override.isReported ?? post.is_reported ?? false,
      // Retracting sets the override to null, which ?? would treat as absent and
      // fall back to the stale server reason — so test for the key instead.
      reportReason:
        'reportReason' in override
          ? (override.reportReason ?? null)
          : (post.report_reason ?? null),
      commentsDisabled: override.commentsDisabled ?? post.comments_disabled ?? false,
    }
  }

  function withEdits(post: FeedPost): FeedPost {
    const override = overrides[post.post_identifier]
    if (!override) return post
    const audience = currentAudience(override.audience, {
      audience: post.audience,
      mark: post.audience_mark ?? 0,
    })
    const shown = audience === post.audience ? post : { ...post, audience }
    if (!overrideIsNewer(post, override)) return shown
    return {
      ...shown,
      caption: override.caption ?? post.caption,
      tags: override.tags ?? post.tags,
      edited_time: override.captionEditedTime ?? post.edited_time,
    }
  }

  function setOverride(postIdentifier: string, patch: PostOverride) {
    setOverrides(prev => ({
      ...prev,
      [postIdentifier]: { ...prev[postIdentifier], ...patch },
    }))
  }

  /** Drops a post's local override once its row leaves the caller's list (a
   * delete, or an unsave on the Saved Posts screen), so entries don't
   * accumulate for the life of the session as the user pages through. */
  function dropOverride(postIdentifier: string) {
    setOverrides(prev => {
      if (!(postIdentifier in prev)) return prev
      const { [postIdentifier]: _removed, ...rest } = prev
      return rest
    })
  }

  async function toggleLikeAsync(post: FeedPost) {
    const { isOwn, isLiked, likeCount } = stateFor(post)
    // The control isn't rendered for your own post; guard anyway so a stray call
    // can't desync the count against a request the backend will reject.
    if (isOwn) return
    const liking = !isLiked
    setOverride(post.post_identifier, {
      isLiked: liking,
      likeCount: liking ? likeCount + 1 : Math.max(0, likeCount - 1),
    })
    try {
      if (liking) await apiClient.likePost(post.post_identifier)
      else await apiClient.unlikePost(post.post_identifier)
    } catch (err) {
      // Revert to the pre-click values.
      setOverride(post.post_identifier, { isLiked, likeCount })
      onError(messageFrom(err, 'Action failed.'))
    }
  }

  async function toggleCommentsLockAsync(post: FeedPost) {
    const { isOwn, commentsDisabled } = stateFor(post)
    if (!isOwn) return
    const locking = !commentsDisabled
    // Close the menu like its other items do, rather than leave it open with
    // the label flipped underneath the user.
    setDialog(null)
    setOverride(post.post_identifier, { commentsDisabled: locking })
    try {
      if (locking) await apiClient.lockComments(post.post_identifier)
      else await apiClient.unlockComments(post.post_identifier)
    } catch (err) {
      setOverride(post.post_identifier, { commentsDisabled })
      onError(messageFrom(err, 'Action failed.'))
    }
  }

  async function sharePost(post: FeedPost) {
    setDialog(null)
    const result = await shareLink(postShareUrl(post.post_identifier))
    if (result === 'copied') setDialog({ kind: 'shareCopied' })
    else if (result === 'failed') onError('Could not share this post.')
  }

  async function toggleSaveAsync(post: FeedPost) {
    const { isSaved } = stateFor(post)
    const saving = !isSaved
    setOverride(post.post_identifier, { isSaved: saving })
    try {
      if (saving) await apiClient.savePost(post.post_identifier)
      else await apiClient.unsavePost(post.post_identifier)
      // Only after the server confirms the unsave does the caller drop the row,
      // so a failed request leaves the post on the Saved screen to retry.
      if (!saving && onPostUnsaved) {
        // The row is about to leave the caller's list, so clear its override
        // too rather than let the entry linger (mirrors the delete cleanup).
        dropOverride(post.post_identifier)
        onPostUnsaved(post.post_identifier)
      }
    } catch (err) {
      setOverride(post.post_identifier, { isSaved })
      onError(messageFrom(err, saving ? 'Failed to save.' : 'Failed to unsave.'))
    }
  }

  async function submitReport() {
    const reason = reportReason.trim()
    if (!reason || dialog?.kind !== 'report') return
    const { post } = dialog
    setDialog(null)
    setReportReason('')
    try {
      await apiClient.reportPost(post.post_identifier, reason)
      setOverride(post.post_identifier, { isReported: true, reportReason: reason })
    } catch (err) {
      onError(messageFrom(err, 'Failed to report.'))
    }
  }

  async function submitRetract() {
    if (dialog?.kind !== 'retract') return
    const { post } = dialog
    setDialog(null)
    try {
      await apiClient.retractReportPost(post.post_identifier)
      setOverride(post.post_identifier, { isReported: false, reportReason: null })
    } catch (err) {
      onError(messageFrom(err, 'Failed to retract report.'))
    }
  }

  // Nothing changes on screen until the save succeeds: the backend judges the
  // new caption first, and a rejection keeps the original (issue #462).
  async function submitEdit(post: FeedPost, caption: string) {
    setDialog(null)
    try {
      const saved = await apiClient.editPost(post.post_identifier, caption)
      // Two saves can overlap (the composer closes before the request ends);
      // if the newer one's response landed first, this older one is stale.
      setOverrides(prev => {
        const current = prev[post.post_identifier]
        if (current && savedEditIsNewer(current.captionEditedTime, saved.edited_time)) return prev
        return {
          ...prev,
          [post.post_identifier]: {
            ...current,
            caption: saved.caption,
            tags: saved.tags,
            captionEditedTime: saved.edited_time,
          },
        }
      })
    } catch (err) {
      onError(messageFrom(err, 'Failed to edit caption.'))
    }
  }

  // The badge changes only once the save succeeds: showing a narrower audience
  // than the post really has would be the wrong way to be wrong (issue #650).
  async function submitAudience(post: FeedPost, audience: PostAudience) {
    setDialog(null)
    try {
      const saved = await saveInOrder(post.post_identifier, () =>
        apiClient.setPostAudience(post.post_identifier, audience),
      )
      setOverride(post.post_identifier, { audience: savedAudience(saved.audience) })
    } catch (err) {
      onError(messageFrom(err, 'Failed to change audience.'))
    }
  }

  async function submitDelete() {
    if (dialog?.kind !== 'delete') return
    const { post } = dialog
    setDialog(null)
    try {
      await apiClient.deletePost(post.post_identifier)
      // The row is gone from the caller's list, so drop its override too.
      dropOverride(post.post_identifier)
      onPostDeleted(post.post_identifier)
    } catch (err) {
      onError(messageFrom(err, 'Failed to delete.'))
    }
  }

  const dialogs = (
    <>
      {dialog?.kind === 'menu' && (
        <AnchoredMenu
          anchor={dialog.anchor}
          label="Post options"
          onDismiss={() => setDialog(null)}
        >
          {/* Share is offered on every post, yours and everyone else's. */}
          <AnchoredMenuItem onClick={() => void sharePost(dialog.post)}>Share</AnchoredMenuItem>
          {/* Lock/unlock commenting (issue #492) is owner-only, offered
              alongside Delete rather than replacing it. */}
          {stateFor(dialog.post).isOwn && (
            <AnchoredMenuItem onClick={() => void toggleCommentsLockAsync(dialog.post)}>
              {stateFor(dialog.post).commentsDisabled
                ? 'Turn on commenting'
                : 'Turn off commenting'}
            </AnchoredMenuItem>
          )}
          {/* Change who can see your own post (issue #650). */}
          {stateFor(dialog.post).isOwn && (
            <AnchoredMenuItem onClick={() => setDialog({ kind: 'audience', post: dialog.post })}>
              Change audience
            </AnchoredMenuItem>
          )}
          {/* Edit the caption (issue #462): your own posts, once live — a
              pending or hidden one isn't yours to rewrite. */}
          {stateFor(dialog.post).isOwn && !dialog.post.hidden && (
            <AnchoredMenuItem onClick={() => setDialog({ kind: 'edit', post: dialog.post })}>
              Edit
            </AnchoredMenuItem>
          )}
          {stateFor(dialog.post).isOwn ? (
            <AnchoredMenuItem
              destructive
              onClick={() => setDialog({ kind: 'delete', post: dialog.post })}
            >
              Delete
            </AnchoredMenuItem>
          ) : stateFor(dialog.post).isReported ? (
            <AnchoredMenuItem onClick={() => setDialog({ kind: 'retract', post: dialog.post })}>
              Retract Report
            </AnchoredMenuItem>
          ) : (
            <AnchoredMenuItem
              onClick={() => {
                setReportReason('')
                setDialog({ kind: 'report', post: dialog.post })
              }}
            >
              Report
            </AnchoredMenuItem>
          )}
        </AnchoredMenu>
      )}

      {dialog?.kind === 'edit' && (
        <CommentComposerDialog
          title="Edit caption"
          submitLabel="Save"
          initialText={withEdits(dialog.post).caption}
          allowFormatting={false}
          showAudience={false}
          maxLength={MAX_CAPTION_LENGTH}
          textLabel="Caption text"
          trimOnSubmit={false}
          onCancel={() => setDialog(null)}
          onSubmit={text => void submitEdit(dialog.post, text)}
        />
      )}

      {dialog?.kind === 'audience' && (
        <ChangeAudienceDialog
          kind="post"
          audience={withEdits(dialog.post).audience ?? 'public'}
          onCancel={() => setDialog(null)}
          onSave={audience => void submitAudience(dialog.post, audience)}
        />
      )}

      {dialog?.kind === 'likes' && (
        <LikesModal
          target={{ kind: 'post', postIdentifier: dialog.post.post_identifier }}
          onClose={() => setDialog(null)}
        />
      )}

      {dialog?.kind === 'shareCopied' && (
        <div className="modal-overlay">
          <div className="modal" role="dialog" aria-modal="true" aria-label="Link copied">
            <h2 className="modal__title">Link copied</h2>
            <p className="muted">The link to this post is on your clipboard.</p>
            <div className="modal__actions">
              <button type="button" className="modal__confirm" onClick={() => setDialog(null)}>
                OK
              </button>
            </div>
          </div>
        </div>
      )}

      {dialog?.kind === 'report' && (
        <div className="modal-overlay">
          <div className="modal" role="dialog" aria-modal="true" aria-label="Report post">
            <h2 className="modal__title">Report Post</h2>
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
                  setDialog(null)
                  setReportReason('')
                }}
              >
                Cancel
              </button>
              <button
                type="button"
                className="modal__confirm"
                disabled={reportReason.trim().length === 0}
                onClick={() => void submitReport()}
              >
                Submit Report
              </button>
            </div>
          </div>
        </div>
      )}

      {dialog?.kind === 'retract' && (
        <div className="modal-overlay">
          <div className="modal" role="dialog" aria-modal="true" aria-label="Retract report">
            <h2 className="modal__title">Retract Report?</h2>
            <p className="muted">
              You reported this post with the reason below. Retracting removes your report.
            </p>
            <input
              className="search-bar"
              type="text"
              readOnly
              aria-label="Your report reason"
              value={stateFor(dialog.post).reportReason ?? ''}
            />
            <div className="modal__actions">
              <button type="button" className="modal__cancel" onClick={() => setDialog(null)}>
                Cancel
              </button>
              <button type="button" className="modal__confirm" onClick={() => void submitRetract()}>
                Retract Report
              </button>
            </div>
          </div>
        </div>
      )}

      {dialog?.kind === 'delete' && (
        <div className="modal-overlay">
          <div className="modal" role="dialog" aria-modal="true" aria-label="Delete post">
            <h2 className="modal__title">Delete Post?</h2>
            <p className="muted">This can’t be undone.</p>
            <div className="modal__actions">
              <button type="button" className="modal__cancel" onClick={() => setDialog(null)}>
                Cancel
              </button>
              <button type="button" className="modal__confirm" onClick={() => void submitDelete()}>
                Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )

  return {
    stateFor,
    withEdits,
    toggleLike: post => void toggleLikeAsync(post),
    toggleSave: post => void toggleSaveAsync(post),
    openMenu: (post, anchor) => setDialog({ kind: 'menu', post, anchor }),
    openMenuPostId: dialog?.kind === 'menu' ? dialog.post.post_identifier : null,
    openLikes: post => setDialog({ kind: 'likes', post }),
    dialogs,
  }
}

