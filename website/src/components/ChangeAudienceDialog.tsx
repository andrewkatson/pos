import { useState } from 'react'
import type { PostAudience } from '../api/types'
import { audienceOptions } from './audienceOptions'
import Modal from './Modal'

interface ChangeAudienceDialogProps {
  kind: 'post' | 'comment'
  /** Who can see it now, preselected. */
  audience: PostAudience
  onCancel: () => void
  onSave: (audience: PostAudience) => void
}

/**
 * Changes who can see one of your own posts or comments after it was shared
 * (issue #650), opened from its three-dots menu. Mount it only while open, so
 * each open starts from the current audience.
 */
export default function ChangeAudienceDialog({
  kind,
  audience,
  onCancel,
  onSave,
}: ChangeAudienceDialogProps) {
  const [selected, setSelected] = useState(audience)
  return (
    <Modal title="Change Audience">
      <label className="composer-audience">
        Who can see this?
        <select
          className="select-input"
          autoFocus
          value={selected}
          onChange={e => setSelected(e.target.value as PostAudience)}
        >
          {audienceOptions(kind).map(opt => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </label>
      <div className="modal__actions">
        <button type="button" className="modal__cancel" onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className="modal__confirm" onClick={() => onSave(selected)}>
          Save
        </button>
      </div>
    </Modal>
  )
}
