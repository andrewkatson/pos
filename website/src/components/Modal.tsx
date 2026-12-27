import { useId, useLayoutEffect, useRef, type ReactNode } from 'react'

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
 * reach the controls behind it.
 */
function Modal({ title, body, children }: ModalProps) {
  const titleId = useId()
  const bodyId = useId()
  const overlayRef = useRef<HTMLDivElement>(null)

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
    return () => madeInert.forEach(element => element.removeAttribute('inert'))
  }, [])

  return (
    <div className="modal-overlay" ref={overlayRef}>
      <div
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

export default Modal
