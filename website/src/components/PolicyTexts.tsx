import { PRIVACY_POLICY_TEXT } from '../privacyPolicy'
import { TERMS_OF_SERVICE_LAST_UPDATED, TERMS_OF_SERVICE_SECTIONS } from '../termsOfService'

/**
 * The full terms of service and privacy policy, for the dialogs that ask the
 * user to agree to both: Register's confirmation and the re-accept prompt
 * (issue #632). POLICY_VERSION covers the two texts together, so they are
 * always shown together.
 *
 * Scrolls on its own so a short screen or enlarged text can't push the dialog's
 * buttons out of reach. Focusable so it scrolls by keyboard.
 */
function PolicyTexts() {
  return (
    <div
      className="policy-texts"
      role="region"
      aria-label="Terms of Service and Privacy Policy"
      tabIndex={0}
    >
      <h3 className="policy-texts__title">Terms of Service</h3>
      <p className="modal__body">Last updated {TERMS_OF_SERVICE_LAST_UPDATED}</p>
      {TERMS_OF_SERVICE_SECTIONS.map(section => (
        <section key={section.heading}>
          <h4 className="policy-texts__heading">{section.heading}</h4>
          <p className="modal__body">{section.body}</p>
        </section>
      ))}
      <h3 className="policy-texts__title">Privacy Policy</h3>
      <p className="modal__body">{PRIVACY_POLICY_TEXT}</p>
    </div>
  )
}

export default PolicyTexts
