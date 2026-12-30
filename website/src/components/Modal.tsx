import { useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'

interface ModalProps {
  title: string
  /** Optional plain-text body rendered above `children`. */
  body?: string
  children: ReactNode
}

/**
 * The app's modal shell: overlay, dialog role, title, and optional body.
 *
 * Shared so the dialog markup and ARIA live in one place — accessibility or
 * focus fixes then apply everywhere rather than drifting between copies.
 *
 * The dialog is named by the rendered heading (`aria-labelledby`) rather than a
 * duplicated `aria-label`, and described by the body paragraph when there is
 * one, so screen readers announce both on open.
 *
 * Everything else on the page is inert while it is open, so the keyboard can't
 * reach the controls behind it. Focus starts in the dialog, on its `autoFocus`
 * control if it has one, and returns to whatever opened it.
 */
function Modal({ title, body, children }: ModalProps) {
  const titleId = useId()
  const bodyId = useId()
  const overlayRef = useRef<HTMLDivElement>(null)
  const dialogRef = useRef<HTMLDivElement>(null)
  // Read while rendering, before `autoFocus` moves it.
  const [opener] = useState(findOpener)

  useLayoutEffect(() => {
    const madeInert: Element[] = []
    // Whatever sits beside the overlay, or beside anything that contains it.
    for (let node: Element | null = overlayRef.current; node && node !== document.body; node = node.parentElement) {
      for (const sibling of node.parentElement?.children ?? []) {
        // One that is inert already isn't ours to restore.
        if (sibling === node || sibling.hasAttribute('inert')) continue
        sibling.setAttribute('inert', '')
        madeInert.push(sibling)
      }
    }
    if (!dialogRef.current?.contains(document.activeElement)) dialogRef.current?.focus()
    const overlay = overlayRef.current
    return () => {
      madeInert.forEach(element => element.removeAttribute('inert'))
      // Once the dialog is gone, unless something else has taken the focus.
      queueMicrotask(() => {
        if (!overlay?.isConnected && document.activeElement === document.body) opener?.focus()
      })
    }
  }, [opener])

  return (
    <div className="modal-overlay" ref={overlayRef}>
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={body ? bodyId : undefined}
      >
        <h2 className="modal__title" id={titleId}>
          {title}
        </h2>
        {body && (
          <p className="modal__body" id={bodyId}>
            {body}
          </p>
        )}
        {children}
      </div>
    </div>
  )
}

/** What to give the focus back to. A menu closes as its row opens a dialog, so
 * then it is the button the menu belongs to. */
function findOpener(): HTMLElement | null {
  const focused = document.activeElement
  if (focused?.closest('[role="menu"]')) {
    return document.querySelector<HTMLElement>('[aria-haspopup="menu"][aria-expanded="true"]')
  }
  return focused instanceof HTMLElement ? focused : null
}

export default Modal
