import { useEffect, useRef, useState, type FormEvent } from 'react'
import { apiClient } from '../api/client'
import type { ApiError } from '../api/client'
import type { BackgroundColor, CaptionFont, PostAudience, UncompressedQuota } from '../api/types'
import { getCurrentUserId, getCurrentUsername } from '../api/session'
import { uploadPostImage } from '../api/s3Uploader'
import { isWithinLimit, MAX_CAPTION_LENGTH } from '../auth/requirements'
import CharacterCounter from './CharacterCounter'
import Avatar from './Avatar'
import CaptionTile from './CaptionTile'
import {
  BACKGROUND_COLOR_OPTIONS,
  CAPTION_FONT_OPTIONS,
  captionFontClass,
} from './textFormatting'

interface NewPostTabProps {
  /** Called after a successful post so the shell can switch back to the Home tab. */
  onPosted: () => void
}

/**
 * The photo preview is always a locally-created object URL (`URL.createObjectURL`
 * of the picked File), never remote or user-authored text. Restricting the
 * `<img src>` to the `blob:` scheme makes that explicit and keeps anything else
 * from reaching the image. (CodeQL's js/xss-through-dom still flags the File →
 * createObjectURL → src flow; that's an accepted false positive — an `<img src>`
 * is not reinterpreted as HTML — dismissed the same way as the prior single-image
 * preview alert.)
 */
function blobPreviewSrc(url: string | null): string | undefined {
  return url && url.startsWith('blob:') ? url : undefined
}

const POST_TYPE_OPTIONS: { value: PostType; label: string }[] = [
  { value: 'text', label: 'Text' },
  { value: 'image', label: 'Image' },
]

/** Stand-in caption shown in the preview until the user types one. */
const PREVIEW_PLACEHOLDER = 'Your caption will look like this.'

/** Audience options, broadest to closest (issue #392). */
const AUDIENCE_OPTIONS: { value: PostAudience; label: string; hint: string }[] = [
  { value: 'public', label: 'Public', hint: 'Anyone can see this post' },
  { value: 'following', label: 'People I follow', hint: 'Everyone you follow' },
  { value: 'friends', label: 'Friends', hint: 'Friends and family only' },
  { value: 'family', label: 'Family', hint: 'Family only' },
]

/** Which kind of post is being composed (issue #520). */
export type PostType = 'text' | 'image'

/**
 * The "Post" tab. A Text / Image switch at the top (issue #520) keeps the two
 * kinds of post apart: a text post is just a caption rendered as a tile, an
 * image post needs a photo and shows its caption underneath. When a photo is
 * chosen it is uploaded to S3 via a backend-issued presigned URL (the backend
 * scopes the key to the signed-in user) and the resulting URL is sent to the
 * backend; a text post skips the upload entirely (#307). Mirrors iOS
 * NewPostView (photo picker, preview, share button, success/failure handling).
 */
function NewPostTab({ onPosted }: NewPostTabProps) {
  const [postType, setPostType] = useState<PostType>('text')
  // Whether the formatting disclosure is expanded. Text posts are all about
  // the caption so the controls start open; on an image post they're a
  // secondary "Advanced options" that starts collapsed (issue #520).
  const [formattingOpen, setFormattingOpen] = useState(true)
  const [file, setFile] = useState<File | null>(null)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [caption, setCaption] = useState('')
  const [audience, setAudience] = useState<PostAudience>('public')
  // Turn off commenting from the moment the post is created (issue #492).
  const [commentsDisabled, setCommentsDisabled] = useState(false)
  // Keep the photo as it is instead of compressing it (issue #651). The option
  // is offered only once the member's allowance is known.
  const [keepUncompressed, setKeepUncompressed] = useState(false)
  const [quota, setQuota] = useState<UncompressedQuota | null>(null)
  const [captionFont, setCaptionFont] = useState<CaptionFont>('default')
  const [backgroundColor, setBackgroundColor] = useState<BackgroundColor>('default')
  const [isLoading, setIsLoading] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)

  // Revoke the preview object URL when it changes or the component unmounts.
  // (The URL is created in handleFileChange, not here, to avoid a synchronous
  // setState inside the effect.)
  useEffect(() => {
    if (!previewUrl) return
    return () => URL.revokeObjectURL(previewUrl)
  }, [previewUrl])

  function handleFileChange(next: File | null) {
    setFile(next)
    setPreviewUrl(next ? URL.createObjectURL(next) : null)
  }

  function selectPostType(next: PostType) {
    if (next === postType) return
    setPostType(next)
    setFormattingOpen(next === 'text')
  }

  const isImagePost = postType === 'image'

  useEffect(() => {
    if (!isImagePost) return
    let current = true
    apiClient
      .getUncompressedQuota()
      .then(next => current && setQuota(next))
      // Without it the option just isn't shown; posting still works.
      .catch(() => current && setQuota(null))
    return () => {
      current = false
    }
  }, [isImagePost])

  const slotsLeft = quota ? quota.uncompressed_image_limit - quota.uncompressed_images_used : 0
  const uncompressed = isImagePost && keepUncompressed && slotsLeft > 0

  // The photo only counts on the Image tab: a picked file is kept in state
  // across a tab switch (so flipping back doesn't lose it) but a Text post
  // never sends it.
  const photo = isImagePost ? file : null

  // On an image post the background color applies to nothing visible (the
  // photo, not a caption tile, fills the post), so the control is hidden and
  // `default` is sent (issue #421). The user's pick survives a round trip
  // through the Image tab so it's still there if they come back to Text.
  const showBackgroundControls = !isImagePost
  const effectiveBackgroundColor: BackgroundColor = isImagePost ? 'default' : backgroundColor

  // An image post needs its photo before it can be shared — that's what makes
  // it an image post rather than a text post with a stray picture (issue #520).
  const isFormValid =
    caption.trim().length > 0 &&
    isWithinLimit(caption, MAX_CAPTION_LENGTH) &&
    (!isImagePost || photo !== null)

  // The signed-in user's name for the preview's author line, so the preview
  // reads like the real post the feed will render (issue #418).
  const username = getCurrentUsername()
  const trimmedCaption = caption.trim()
  // Guarded object URL (blob: only) shared by the picker tile and the preview.
  const previewSrc = blobPreviewSrc(previewUrl)

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    if (!isFormValid) return

    const userId = getCurrentUserId()
    if (!userId) {
      setErrorMessage('You must be logged in to post.')
      return
    }

    setIsLoading(true)
    setErrorMessage(null)
    setSuccessMessage(null)
    try {
      const uploaded = photo
        ? await uploadPostImage(
            photo,
            uncompressed ? quota?.max_uncompressed_image_bytes : undefined,
          )
        : undefined
      const base = {
        caption: caption.trim(),
        audience,
        comments_disabled: commentsDisabled,
        caption_font: captionFont,
        background_color: effectiveBackgroundColor,
      }
      const result = await apiClient.createPost(
        uploaded
          ? {
              ...base,
              image_url: uploaded.imageUrl,
              uncompressed,
              ...(uploaded.imageSha256 && { image_sha256: uploaded.imageSha256 }),
            }
          : base,
      )
      // Back to a fresh composer, including the Text tab and its expanded
      // formatting group — otherwise a second post would open on an empty
      // Image tab with Share disabled.
      setPostType('text')
      setFormattingOpen(true)
      setFile(null)
      setPreviewUrl(null)
      setCaption('')
      setAudience('public')
      setCommentsDisabled(false)
      setKeepUncompressed(false)
      setCaptionFont('default')
      setBackgroundColor('default')
      // Classification is asynchronous (issue #282): the backend accepts the
      // post in a pending state and reviews it in the background, so tell the
      // user it's under review — the Home grid shows its progress and outcome.
      // Older backends classified inline; their hidden response means the post
      // was flagged but is appealable.
      if (result.status === 'pending' || result.hidden_reason === 'pending_classification') {
        setSuccessMessage(
          result.message ??
            'Your post is being reviewed and will be visible to others once it is approved.',
        )
      } else if (result.hidden) {
        setSuccessMessage(
          result.message ??
            'Your post did not pass automated review. It is hidden for now but you can appeal the decision.',
        )
      } else {
        setSuccessMessage('Your post was shared successfully!')
      }
      onPosted()
    } catch (err) {
      const apiErr = err as ApiError
      setErrorMessage(apiErr.message ?? 'Failed to share post.')
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <form className="form-section" onSubmit={handleSubmit} noValidate>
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

      {successMessage && (
        <div className="auth-success" role="status">
          {successMessage}
        </div>
      )}

      {/* Text vs. image post (issue #520). Same segmented control as the feed's
          For You / Keep Up With switch. */}
      <div className="segmented" role="tablist" aria-label="Post type">
        {POST_TYPE_OPTIONS.map(option => (
          <button
            key={option.value}
            type="button"
            role="tab"
            aria-selected={postType === option.value}
            className={`segmented__option${
              postType === option.value ? ' segmented__option--active' : ''
            }`}
            onClick={() => selectPostType(option.value)}
            disabled={isLoading}
          >
            {option.label}
          </button>
        ))}
      </div>

      {/* The photo picker is the image itself (issue #417): tapping the tile
          opens the file chooser. Before a photo is picked it's a grey box with a
          "+"; afterwards it shows the chosen photo, and tapping it re-picks.
          Only an image post has one (issue #520). */}
      {isImagePost && (
        <div className="auth-field">
          <span className="auth-label">Photo</span>
          <button
            type="button"
            className="photo-picker"
            onClick={() => fileInputRef.current?.click()}
            disabled={isLoading}
            aria-label={file ? 'Change photo' : 'Add a photo'}
          >
            {previewSrc ? (
              <img className="photo-picker__image" src={previewSrc} alt="Selected post preview" />
            ) : (
              <span className="photo-picker__placeholder" aria-hidden="true">
                +
              </span>
            )}
          </button>
          {/* The real control is visually hidden but keeps its accessible label so
              assistive tech (and tests) still reach it; the tile above drives it. */}
          <input
            ref={fileInputRef}
            id="photo"
            className="visually-hidden"
            type="file"
            accept="image/*"
            aria-label="Choose a photo"
            onChange={e => {
              handleFileChange(e.target.files?.[0] ?? null)
              // Clear the input so picking the *same* file again still fires
              // onChange (browsers skip it when the value is unchanged), letting
              // "Change photo" re-select the current image. Safe because the
              // chosen File is held in state, not read back off the input.
              e.target.value = ''
            }}
            disabled={isLoading}
          />
        </div>
      )}

      {isImagePost && quota && (
        <div className="auth-toggle-row">
          <span>
            <span className="auth-label">Keep uncompressed</span>
            <span className="uncompressed-hint">
              {slotsLeft > 0
                ? `${quota.uncompressed_images_used} of ${quota.uncompressed_image_limit} used. Location data is always removed.`
                : `All ${quota.uncompressed_image_limit} used. Delete an uncompressed post to free one up.`}
            </span>
          </span>
          <label className="toggle" aria-label="Keep this photo uncompressed">
            <input
              type="checkbox"
              checked={uncompressed}
              onChange={e => setKeepUncompressed(e.target.checked)}
              disabled={isLoading || slotsLeft <= 0}
            />
            <span className="toggle__track" />
          </label>
        </div>
      )}

      <div className="auth-field">
        <label className="auth-label" htmlFor="caption">
          Caption
        </label>
        <textarea
          id="caption"
          className="text-area"
          rows={4}
          value={caption}
          placeholder="Put a description here"
          onChange={e => setCaption(e.target.value)}
          disabled={isLoading}
        />
        <CharacterCounter value={caption} max={MAX_CAPTION_LENGTH} />
      </div>

      <div className="auth-field">
        <label className="auth-label" htmlFor="audience">
          Audience
        </label>
        <select
          id="audience"
          className="select-input"
          value={audience}
          onChange={e => setAudience(e.target.value as PostAudience)}
          disabled={isLoading}
        >
          {AUDIENCE_OPTIONS.map(opt => (
            <option key={opt.value} value={opt.value}>
              {opt.label} — {opt.hint}
            </option>
          ))}
        </select>
      </div>

      {/* Let the author turn off commenting from the moment the post goes up
          (issue #492), instead of only being able to lock it afterward. */}
      <div className="auth-toggle-row">
        <span className="auth-label">Turn off commenting</span>
        <label className="toggle" aria-label="Turn off commenting on this post">
          <input
            type="checkbox"
            checked={commentsDisabled}
            onChange={e => setCommentsDisabled(e.target.checked)}
            disabled={isLoading}
          />
          <span className="toggle__track" />
        </label>
      </div>

      {/* Text customization (issue #318) lives in a collapsible disclosure so
          Share Post can sit at the very bottom (issue #419). On a text post the
          caption *is* the post, so the controls start expanded under "Text
          formatting"; on an image post they're a secondary "Advanced options"
          that starts collapsed. Either way the user can toggle it (issue #520).
          `open` is controlled so switching tabs can reset it; onToggle keeps
          state in sync with the user's own clicks. */}
      <details
        className="advanced-options"
        open={formattingOpen}
        onToggle={e => setFormattingOpen(e.currentTarget.open)}
      >
        <summary className="advanced-options__summary">
          {isImagePost ? 'Advanced options' : 'Text formatting'}
        </summary>

        <div className="auth-field">
          <label className="auth-label" htmlFor="caption-font">
            Font
          </label>
          <select
            id="caption-font"
            className="auth-input"
            value={captionFont}
            onChange={e => setCaptionFont(e.target.value as CaptionFont)}
            disabled={isLoading}
          >
            {CAPTION_FONT_OPTIONS.map(option => (
              <option key={option.key} value={option.key}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        {/* On an image post the background color never shows (the image fills
            the post), so hide the control to avoid promising a change that never
            appears (issue #421). The font, which does style an image post's
            caption, stays available. */}
        {showBackgroundControls && (
          <div className="auth-field">
            <span className="auth-label" id="bg-color-label">
              Background color
            </span>
            {/* Toggle buttons in a labeled group rather than an ARIA radiogroup:
                a radiogroup implies roving-tabindex/arrow-key navigation we don't
                implement, so aria-pressed toggles are the more honest semantics. */}
            <div className="color-swatches" role="group" aria-labelledby="bg-color-label">
              {BACKGROUND_COLOR_OPTIONS.map(option => (
                <button
                  key={option.key}
                  type="button"
                  aria-pressed={option.key === backgroundColor}
                  aria-label={option.label}
                  className={`color-swatch post-bg--${option.key}${
                    option.key === backgroundColor ? ' color-swatch--selected' : ''
                  }`}
                  onClick={() => setBackgroundColor(option.key)}
                  disabled={isLoading}
                />
              ))}
            </div>
          </div>
        )}
      </details>

      {/* A full-post preview (issue #418): the author line, the square image (or
          the caption tile for a text-only post) and the caption underneath —
          laid out exactly as the feed renders it, so the user sees where each
          element lands rather than just a style swatch. */}
      <div className="auth-field">
        <span className="auth-label">Preview</span>
        <article className="post-preview">
          <div className="author-line">
            <Avatar username={username ?? undefined} size="sm" />
            <span className="feed-post__author">{username ?? 'You'}</span>
          </div>
          <div className="post-preview__media">
            {!isImagePost ? (
              <CaptionTile
                caption={trimmedCaption || PREVIEW_PLACEHOLDER}
                captionFont={captionFont}
                backgroundColor={backgroundColor}
              />
            ) : previewSrc ? (
              // Decorative here: the picker above already carries the labeled
              // copy of this same image, so the preview copy needs no alt.
              <img className="post-preview__image" src={previewSrc} alt="" />
            ) : (
              // No photo yet: hold its place so the caption below still lands
              // where the feed will put it (issue #520).
              <div className="post-preview__placeholder">Your photo will appear here</div>
            )}
          </div>
          {/* An image post shows its caption below the photo, matching the feed;
              a text post already shows it as the tile above. The chosen font
              applies either way (issue #450), and the caption line is always
              present on an image post — with placeholder copy until something
              is typed — so the styling is visible before a photo is chosen. */}
          {isImagePost && (
            <p
              className={`feed-post__caption ${captionFontClass(captionFont)}${
                trimmedCaption ? '' : ' post-preview__caption--placeholder'
              }`.trim()}
            >
              {trimmedCaption || PREVIEW_PLACEHOLDER}
            </p>
          )}
        </article>
      </div>

      {/* Keep the button in place while submitting and swap its label to a
          processing state rather than hiding it (issue #306). */}
      <button
        type="submit"
        className="btn btn-primary"
        disabled={isLoading || !isFormValid}
        aria-busy={isLoading}
      >
        {isLoading ? 'Processing…' : 'Share Post'}
      </button>
    </form>
  )
}

export default NewPostTab
