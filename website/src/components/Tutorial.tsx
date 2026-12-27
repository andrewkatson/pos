import { useEffect, useId, useRef } from 'react'
import { TUTORIAL_OFFER_BODY, TUTORIAL_OFFER_TITLE, TUTORIAL_STEPS } from '../utils/tutorial'
import Modal from './Modal'

/** 'offer' asks whether to take the tour; a number is an index into TUTORIAL_STEPS. */
export type TutorialPosition = 'offer' | number

interface TutorialProps {
  position: TutorialPosition
  onMove: (step: number) => void
  /** Declined, skipped part-way (including with Escape), or finished. */
  onClose: (finished: boolean) => void
}

/**
 * The optional opening tutorial (issue #589). It starts as a yes/no offer; each
 * step is then a card above the tab bar, with the tab it describes on show
 * behind it. HomePage switches the tabs and makes the page behind inert.
 */
function Tutorial({ position, onMove, onClose }: TutorialProps) {
  const titleId = useId()
  const bodyId = useId()
  const nextRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose(false)
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  // Each step swaps the card's text, so put focus back on Next: a keyboard user
  // who pressed Back on step two would otherwise lose it with that button.
  useEffect(() => {
    nextRef.current?.focus()
  }, [position])

  if (position === 'offer') {
    return (
      <Modal title={TUTORIAL_OFFER_TITLE} body={TUTORIAL_OFFER_BODY}>
        <div className="modal__actions">
          <button type="button" className="modal__cancel" onClick={() => onClose(false)}>
            Not Now
          </button>
          <button ref={nextRef} type="button" className="modal__confirm" onClick={() => onMove(0)}>
            Show Me Around
          </button>
        </div>
      </Modal>
    )
  }

  const step = TUTORIAL_STEPS[position]
  const isLast = position === TUTORIAL_STEPS.length - 1

  return (
    <div className="tutorial">
      <div
        className="modal tutorial__card"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={bodyId}
      >
        {/* Announced on every move: focus stays on Next, so a screen reader
            would otherwise not say that the text above it changed. */}
        <div className="tutorial__text" aria-live="polite">
          <p className="tutorial__progress">
            Step {position + 1} of {TUTORIAL_STEPS.length}
          </p>
          <h2 className="modal__title" id={titleId}>
            {step.title}
          </h2>
          <p className="modal__body" id={bodyId}>
            {step.body}
          </p>
        </div>
        <div className="modal__actions">
          {/* On the last step too: Skip stays on this tab, Done leaves it. */}
          <button
            type="button"
            className="modal__cancel tutorial__skip"
            onClick={() => onClose(false)}
          >
            Skip
          </button>
          {position > 0 && (
            <button type="button" className="modal__cancel" onClick={() => onMove(position - 1)}>
              Back
            </button>
          )}
          <button
            ref={nextRef}
            type="button"
            className="modal__confirm"
            onClick={() => (isLast ? onClose(true) : onMove(position + 1))}
          >
            {isLast ? 'Done' : 'Next'}
          </button>
        </div>
      </div>
    </div>
  )
}

export default Tutorial
