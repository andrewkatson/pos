import { useEffect, useRef, useState } from 'react'
import { PRIVACY_POLICY_TEXT } from '../privacyPolicy'
import { TERMS_OF_SERVICE_LAST_UPDATED, TERMS_OF_SERVICE_SECTIONS } from '../termsOfService'
import Modal from './Modal'

type PolicyDocument = 'terms' | 'privacy'

const DOCUMENT_TITLES: Record<PolicyDocument, string> = {
  terms: 'Terms of Service',
  privacy: 'Privacy Policy',
}

/** How close to the bottom counts as the end: scroll positions are fractional. */
const END_TOLERANCE_PX = 8

interface PolicyAgreementDialogProps {
  title: string
  body: string
  agreeLabel: string
  declineLabel: string
  onAgree: () => void
  onDecline: () => void
  /** Whether Escape declines. Off for the re-accept prompt, which needs an answer. */
  escapeDeclines?: boolean
  /** Disables both answers, while a decline is being carried out. */
  disabled?: boolean
}

/**
 * Asks the user to agree to the terms of service and privacy policy (issue
 * #632): Register's confirmation, the Google sign-up consent and the re-accept
 * prompt. Each text opens in the same dialog from its own button, and agreeing
 * is only possible once both have been scrolled to the end. POLICY_VERSION
 * covers the two together, so they are always agreed to together.
 */
function PolicyAgreementDialog({
  title,
  body,
  agreeLabel,
  declineLabel,
  onAgree,
  onDecline,
  escapeDeclines = false,
  disabled = false,
}: PolicyAgreementDialogProps) {
  const [openDocument, setOpenDocument] = useState<PolicyDocument | null>(null)
  const [read, setRead] = useState<Record<PolicyDocument, boolean>>({
    terms: false,
    privacy: false,
  })
  const buttons = useRef<Partial<Record<PolicyDocument, HTMLButtonElement | null>>>({})
  const lastOpened = useRef<PolicyDocument | null>(null)
  const readBoth = read.terms && read.privacy

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key !== 'Escape') return
      // Out of a text first, back to the question.
      if (openDocument) setOpenDocument(null)
      else if (escapeDeclines && !disabled) onDecline()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [openDocument, escapeDeclines, disabled, onDecline])

  // Closing a text hands the focus back to the button that opened it.
  useEffect(() => {
    if (openDocument) lastOpened.current = openDocument
    else if (lastOpened.current) buttons.current[lastOpened.current]?.focus()
  }, [openDocument])

  if (openDocument) {
    return (
      <Modal
        title={DOCUMENT_TITLES[openDocument]}
        body={openDocument === 'terms' ? `Last updated ${TERMS_OF_SERVICE_LAST_UPDATED}` : undefined}
      >
        <PolicyText
          key={openDocument}
          policy={openDocument}
          onReachedEnd={() => setRead(prev => ({ ...prev, [openDocument]: true }))}
        />
        <div className="modal__actions">
          <button type="button" className="modal__confirm" onClick={() => setOpenDocument(null)}>
            Done
          </button>
        </div>
      </Modal>
    )
  }

  return (
    <Modal title={title} body={body}>
      <div className="policy-agreement__documents">
        {(['terms', 'privacy'] as const).map(policy => (
          <button
            key={policy}
            ref={element => {
              buttons.current[policy] = element
            }}
            type="button"
            className="modal__cancel"
            onClick={() => setOpenDocument(policy)}
            disabled={disabled}
            autoFocus={policy === 'terms'}
          >
            Read {DOCUMENT_TITLES[policy]}
            {read[policy] && <span aria-hidden="true"> ✓</span>}
          </button>
        ))}
      </div>
      <p className="modal__body" role="status">
        {readBoth
          ? 'You have read both.'
          : `Scroll to the end of both to continue (${Number(read.terms) + Number(read.privacy)} of 2 read).`}
      </p>
      <div className="modal__actions">
        <button type="button" className="modal__cancel" onClick={onDecline} disabled={disabled}>
          {declineLabel}
        </button>
        <button
          type="button"
          className="modal__confirm"
          onClick={onAgree}
          disabled={disabled || !readBoth}
        >
          {agreeLabel}
        </button>
      </div>
    </Modal>
  )
}

/**
 * One text, scrolling on its own so the Done button stays in reach. Takes the
 * focus on opening, so it scrolls by keyboard straight away.
 */
function PolicyText({ policy, onReachedEnd }: { policy: PolicyDocument; onReachedEnd: () => void }) {
  const ref = useRef<HTMLDivElement>(null)

  function checkForEnd() {
    const element = ref.current
    if (!element) return
    if (element.scrollTop + element.clientHeight >= element.scrollHeight - END_TOLERANCE_PX) {
      onReachedEnd()
    }
  }

  useEffect(() => {
    ref.current?.focus()
    // A text short enough to fit has nothing to scroll: it is all on screen.
    checkForEnd()
    window.addEventListener('resize', checkForEnd)
    return () => window.removeEventListener('resize', checkForEnd)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- on opening only
  }, [])

  return (
    <div
      ref={ref}
      className="policy-text"
      role="region"
      aria-label={`${DOCUMENT_TITLES[policy]} text`}
      tabIndex={0}
      onScroll={checkForEnd}
    >
      {policy === 'privacy' ? (
        <p className="modal__body">{PRIVACY_POLICY_TEXT}</p>
      ) : (
        TERMS_OF_SERVICE_SECTIONS.map(section => (
          <section key={section.heading}>
            <h3 className="policy-text__heading">{section.heading}</h3>
            <p className="modal__body">{section.body}</p>
          </section>
        ))
      )}
    </div>
  )
}

export default PolicyAgreementDialog
