import { useEffect, useState } from 'react'
import { apiClient } from '../api/client'
import { uploadPostImage } from '../api/s3Uploader'
import type { ImageReplacement, UncompressedQuota } from '../api/types'

interface ReplacePhotoDialogProps {
  postId: string
  onCancel: () => void
  /** The original was accepted for checking; null once it is already in place. */
  onSent: (replacement: ImageReplacement | null) => void
}

/**
 * Swaps the compressed photo of one of your own posts for the original (issue
 * #651), opened from its three-dots menu. Mount it only while open.
 */
export default function ReplacePhotoDialog({ postId, onCancel, onSent }: ReplacePhotoDialogProps) {
  const [quota, setQuota] = useState<UncompressedQuota | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [isSending, setIsSending] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  useEffect(() => {
    let current = true
    apiClient
      .getUncompressedQuota()
      .then(next => current && setQuota(next))
      .catch(
        () => current && setErrorMessage('Could not load your uncompressed photo allowance. Please try again later.'),
      )
    return () => {
      current = false
    }
  }, [])

  const slotsLeft = quota ? quota.uncompressed_image_limit - quota.uncompressed_images_used : 0

  async function send() {
    if (!file || !quota) return
    setIsSending(true)
    setErrorMessage(null)
    try {
      const { imageUrl, imageSha256 } = await uploadPostImage(file, quota.max_uncompressed_image_bytes)
      const result = await apiClient.replacePostImage(postId, imageUrl, imageSha256)
      onSent(result.image_replacement)
    } catch (err) {
      setErrorMessage((err as Error).message || 'Could not replace the photo.')
      setIsSending(false)
    }
  }

  return (
    <div className="modal-overlay">
      <div className="modal" role="dialog" aria-modal="true" aria-label="Replace with uncompressed photo">
        <h2 className="modal__title">Replace with uncompressed photo</h2>
        <p className="muted">
          Choose the original of the photo in this post. Once it has been checked it takes the place of
          the compressed one. Likes and comments stay.
        </p>
        {quota && (
          <p className="muted">
            {slotsLeft > 0
              ? `${quota.uncompressed_images_used} of ${quota.uncompressed_image_limit} used. Location data is always removed.`
              : `All ${quota.uncompressed_image_limit} used. Delete an uncompressed post to free one up.`}
          </p>
        )}
        <input
          type="file"
          accept="image/*"
          aria-label="Original photo"
          disabled={isSending || slotsLeft <= 0}
          onChange={e => {
            setFile(e.target.files?.[0] ?? null)
            setErrorMessage(null)
          }}
        />
        {errorMessage && (
          <p className="auth-error" role="alert">
            {errorMessage}
          </p>
        )}
        <div className="modal__actions">
          {/* Takes the focus, as the file input is disabled until the allowance has loaded. */}
          <button type="button" className="modal__cancel" autoFocus onClick={onCancel} disabled={isSending}>
            Cancel
          </button>
          <button
            type="button"
            className="modal__confirm"
            onClick={() => void send()}
            disabled={!file || slotsLeft <= 0 || isSending}
          >
            {isSending ? 'Uploading…' : 'Replace'}
          </button>
        </div>
      </div>
    </div>
  )
}
