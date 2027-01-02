/** Tabbable descendants of `root`, in DOM order. */
export function focusableIn(root: HTMLElement | null): HTMLElement[] {
  if (!root) {
    return []
  }

  return Array.from(
    root.querySelectorAll<HTMLElement>(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  )
}

/** What to give the focus back to once a dialog opening now has closed. A menu
 * closes as its row opens a dialog, so then it is the button the menu belongs to. */
export function findOpener(): HTMLElement | null {
  const focused = document.activeElement
  if (focused?.closest('[role="menu"]')) {
    return document.querySelector<HTMLElement>('[aria-haspopup="menu"][aria-expanded="true"]')
  }
  return focused instanceof HTMLElement ? focused : null
}
