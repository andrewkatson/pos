import type { PostAudience } from '../api/types'

/** Who may see a post (issue #392) or comment (issue #445), broadest to
 * closest, for the pickers. The values match the backend's tiers. */
export function audienceOptions(kind: 'post' | 'comment'): { value: PostAudience; label: string }[] {
  return [
    { value: 'public', label: `Public — anyone can see this ${kind}` },
    { value: 'following', label: 'People I follow' },
    { value: 'friends', label: 'Friends and family' },
    { value: 'family', label: 'Family only' },
  ]
}
