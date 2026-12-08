/**
 * An author's mood (issue #628), shown as a small pill beside their name on
 * posts and comments. Renders nothing when they have none. Moods are capped at
 * MAX_MOOD_LENGTH (10) code points, so the pill always fits on the name line.
 */
export default function AuthorMood({ mood }: { mood?: string | null }) {
  if (!mood) return null
  return (
    <span className="author-mood" data-testid="author-mood">
      <span className="visually-hidden">Mood: </span>
      {mood}
    </span>
  )
}
