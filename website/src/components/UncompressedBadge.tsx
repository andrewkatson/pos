interface UncompressedBadgeProps {
  /** Icon only, for the narrow profile-grid tiles; the label still reaches
   * assistive tech and the tooltip. */
  compact?: boolean
  /** Where the full-quality photo is. Given, the badge links to it: lists and
   * the post itself show the small copy, so the original loads only on demand. */
  href?: string | null
}

/** Marks a post whose photo was kept uncompressed (issue #651). */
function UncompressedBadge({ compact = false, href }: UncompressedBadgeProps) {
  const className = compact ? 'audience-badge audience-badge--compact' : 'audience-badge'
  const content = (
    <>
      <span aria-hidden="true">💎</span>
      {!compact && <span aria-hidden="true">Uncompressed</span>}
    </>
  )
  if (href) {
    const label = 'Uncompressed photo, open full quality'
    return (
      <a className={className} href={href} target="_blank" rel="noopener noreferrer" title={label} aria-label={label}>
        {content}
      </a>
    )
  }
  return (
    <span className={className} role="img" title="Uncompressed photo" aria-label="Uncompressed photo">
      {content}
    </span>
  )
}

export default UncompressedBadge
