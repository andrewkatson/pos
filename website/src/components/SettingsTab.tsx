import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { apiClient } from '../api/client'
import { clearSession, updateStoredUsername } from '../api/session'
import type { CurrentUser, NotificationPreference } from '../api/types'
import { visibleNotificationRows } from '../api/notificationPreferences'
import { PRIVACY_POLICY_TEXT } from '../privacyPolicy'
import { TERMS_OF_SERVICE_LAST_UPDATED, TERMS_OF_SERVICE_SECTIONS } from '../termsOfService'
import { SUPPORT_EMAIL } from '../support'
import Modal from './Modal'
import InterestsModal from './InterestsModal'
import { ChangeEmailModal, ChangeUsernameModal } from './AccountDetailsModals'
import { formatChangeDate } from '../utils/formatChangeDate'
import {
  ChangePasswordModal,
  DisableTwoFactorModal,
  EnableTwoFactorModal,
} from './TwoFactorAuthModals'

type ActiveModal =
  | 'logout'
  | 'delete'
  | 'verify'
  | 'privacy'
  | 'terms'
  | 'enable2fa'
  | 'disable2fa'
  | 'changePassword'
  | 'interests'
  | 'changeUsername'
  | 'changeEmail'
  | null

interface SettingsTabProps {
  /** Starts the opening tutorial again (issue #589). HomePage runs it, since it
   * walks through the other tabs. */
  onStartTutorial?: () => void
}

/**
 * The "Settings" tab: contact info, logout, identity verification, privacy
 * policy, and account deletion — with confirmation dialogs. Mirrors iOS
 * SettingsView / SettingsViewModel.
 */
function SettingsTab({ onStartTutorial }: SettingsTabProps) {
  const navigate = useNavigate()
  const [activeModal, setActiveModal] = useState<ActiveModal>(null)
  const [dateOfBirth, setDateOfBirth] = useState('')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [infoMessage, setInfoMessage] = useState<string | null>(null)
  const [currentUser, setCurrentUser] = useState<CurrentUser | null>(null)
  const [notifPrefs, setNotifPrefs] = useState<NotificationPreference[]>([])
  // Types with a save in flight (#342/#343): their row is disabled and a
  // re-click is ignored, so concurrent saves for one type can't race.
  const [savingTypes, setSavingTypes] = useState<string[]>([])
  // The private account setting (issue #96), saved as soon as it is toggled.
  const [savingPrivacy, setSavingPrivacy] = useState(false)
  const [cancellingEmail, setCancellingEmail] = useState(false)
  // The clock the rename cooldown is judged against (issue #594). Advanced by a
  // timer when the cooldown runs out, so a Settings tab left open unlocks the
  // username row without being remounted.
  const [now, setNow] = useState(() => Date.now())

  // Load the signed-in account's own username + email for the Contact
  // Information section (load-on-mount, matching the rest of the app).
  useEffect(() => {
    let cancelled = false
    // The token this request is actually sent with: the client's, which can
    // differ from storage once another tab has signed in as someone else.
    const requestedToken = apiClient.getToken()
    apiClient
      .getCurrentUser()
      .then(user => {
        if (cancelled) return
        setCurrentUser(user)
        // Another device may have renamed the account (issue #594); keep the
        // cached name that "is this me?" checks use in step with the server —
        // unless another tab has since signed in as someone else.
        updateStoredUsername(user.username, user, requestedToken)
      })
      .catch(() => {
        // Non-fatal: the section falls back to a placeholder if this fails.
      })
    return () => {
      cancelled = true
    }
  }, [])

  // Load the push notification toggles (issues #342/#343). One row per type the
  // backend reports, so a new type appears here with no client change; rows
  // nest under their parent and hide while it is off (issue #444).
  useEffect(() => {
    let cancelled = false
    apiClient
      .getNotificationPreferences()
      .then(prefs => {
        if (!cancelled) setNotifPrefs(prefs)
      })
      .catch(() => {
        // Non-fatal: the section just doesn't render if this fails.
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function toggleNotification(pref: NotificationPreference) {
    // Serialize per type: ignore a re-click while this type's save is in flight
    // (the row is also disabled), so out-of-order responses can't leave the UI
    // or the backend on an unintended value.
    if (savingTypes.includes(pref.type)) return
    const next = !pref.enabled
    // Clear any error from a previous failed toggle so the banner only ever
    // reflects the most recent attempt.
    setErrorMessage(null)
    // Optimistic: flip immediately, revert on failure.
    setNotifPrefs(prev => prev.map(p => (p.type === pref.type ? { ...p, enabled: next } : p)))
    setSavingTypes(prev => [...prev, pref.type])
    try {
      await apiClient.setNotificationPreference(pref.type, next)
    } catch {
      setNotifPrefs(prev => prev.map(p => (p.type === pref.type ? { ...p, enabled: !next } : p)))
      setErrorMessage('Could not update notification settings. Please try again.')
    } finally {
      setSavingTypes(prev => prev.filter(t => t !== pref.type))
    }
  }

  async function togglePrivacy() {
    if (currentUser?.is_private === undefined || savingPrivacy) return
    const next = !(currentUser.is_private ?? false)
    setErrorMessage(null)
    // Optimistic: flip immediately, revert on failure (like the notification rows).
    setCurrentUser({ ...currentUser, is_private: next })
    setSavingPrivacy(true)
    try {
      await apiClient.setAccountPrivacy(next)
    } catch {
      setCurrentUser(user => (user ? { ...user, is_private: !next } : user))
      setErrorMessage('Could not update your privacy setting. Please try again.')
    } finally {
      setSavingPrivacy(false)
    }
  }

  const close = () => setActiveModal(null)

  async function cancelEmailChange() {
    if (cancellingEmail) return
    setErrorMessage(null)
    setCancellingEmail(true)
    try {
      await apiClient.cancelEmailChange()
      setCurrentUser(user => (user ? { ...user, pending_email: null } : user))
      setInfoMessage('Your email change was cancelled.')
    } catch {
      setErrorMessage('Could not cancel the email change. Please try again.')
    } finally {
      setCancellingEmail(false)
    }
  }

  // Account-settings fields from a backend new enough to support changing the
  // username and email (issue #594); an older one omits them.
  const canChangeAccountDetails = currentUser?.has_password !== undefined
  const nextRenameAt = currentUser?.next_username_change_time
    ? Date.parse(currentUser.next_username_change_time)
    : Number.NaN
  const renameLocked = Number.isFinite(nextRenameAt) && nextRenameAt > now
  const nextRenameDate = renameLocked ? formatChangeDate(currentUser?.next_username_change_time) : null

  useEffect(() => {
    if (!Number.isFinite(nextRenameAt) || nextRenameAt <= now) return
    // setTimeout overflows past ~24.8 days; a capped timer just re-arms.
    const delay = Math.min(nextRenameAt - now, 2 ** 31 - 1)
    const id = window.setTimeout(() => setNow(Date.now()), delay)
    return () => window.clearTimeout(id)
  }, [nextRenameAt, now])

  async function handleLogout() {
    close()
    try {
      await apiClient.logout()
    } catch {
      // Even if the backend call fails, log out locally (mirrors the native apps).
    }
    clearSession()
    navigate('/')
  }

  async function handleDelete() {
    close()
    try {
      await apiClient.deleteAccount()
      clearSession()
      navigate('/')
    } catch {
      setErrorMessage('Failed to delete account. Please try again.')
    }
  }

  async function handleVerify() {
    close()
    try {
      await apiClient.verifyIdentity(dateOfBirth)
      setInfoMessage('Identity verified successfully!')
    } catch {
      setErrorMessage('Verification failed. Please check your date of birth.')
    }
  }

  return (
    <div className="settings-list">
      {errorMessage && (
        <div className="auth-error" role="alert">
          <p>{errorMessage}</p>
          <button
            type="button"
            className="auth-error__dismiss"
            aria-label="Dismiss error"
            onClick={() => setErrorMessage(null)}
          >
            ✕
          </button>
        </div>
      )}
      {infoMessage && (
        <div className="auth-success" role="status">
          {infoMessage}
        </div>
      )}

      <div className="settings-group">
        <span className="settings-group__header">Contact Information</span>
        {currentUser && canChangeAccountDetails ? (
          <>
            <button
              type="button"
              className="settings-row settings-row--toggle"
              aria-label={`Username ${currentUser.username}. Change username`}
              // One rename per cooldown (issue #594): the row says when the
              // next one is allowed instead of opening a form that would fail.
              disabled={nextRenameDate !== null}
              onClick={() => setActiveModal('changeUsername')}
            >
              <span className="settings-row__label">{currentUser.username}</span>
              <span className="settings-row__value">Change</span>
            </button>
            {nextRenameDate && (
              <p className="settings-row__hint muted">
                You can change your username again on {nextRenameDate}.
              </p>
            )}
            <button
              type="button"
              className="settings-row settings-row--toggle"
              aria-label={`Email ${currentUser.email}. Change email`}
              onClick={() => setActiveModal('changeEmail')}
            >
              <span className="settings-row__label">{currentUser.email}</span>
              <span className="settings-row__value">Change</span>
            </button>
            {currentUser.pending_email && (
              <div className="settings-row__hint muted" role="status">
                <p>
                  Waiting for you to confirm {currentUser.pending_email} — open the link we sent
                  there.
                </p>
                <button
                  type="button"
                  className="auth-link"
                  disabled={cancellingEmail}
                  onClick={() => void cancelEmailChange()}
                >
                  Cancel email change
                </button>
              </div>
            )}
          </>
        ) : (
          <>
            <div className="settings-row settings-row--static">
              {currentUser ? currentUser.username : '…'}
            </div>
            <div className="settings-row settings-row--static">
              {currentUser ? currentUser.email : '…'}
            </div>
          </>
        )}
      </div>

      <div className="settings-group">
        <span className="settings-group__header">Privacy</span>
        <button
          type="button"
          className="settings-row settings-row--toggle"
          aria-pressed={currentUser?.is_private ?? false}
          // Disabled until the backend reports the setting: an older backend omits
          // is_private and may not have the endpoint (iOS and Android do the same).
          disabled={currentUser?.is_private === undefined || savingPrivacy}
          onClick={() => void togglePrivacy()}
        >
          <span>Private account</span>
          <span className="settings-row__value">{currentUser?.is_private ? 'On' : 'Off'}</span>
        </button>
        <p className="settings-row__hint muted">
          Only people you approve can see your posts. Your comments keep the audience you pick for
          each one.
        </p>
        <button
          type="button"
          className="settings-row"
          onClick={() => navigate('/follow-requests')}
        >
          Follow Requests
        </button>
      </div>

      <div className="settings-group">
        <span className="settings-group__header">Contact Us</span>
        <a className="settings-row settings-row--static" href={`mailto:${SUPPORT_EMAIL}`}>
          {SUPPORT_EMAIL}
        </a>
      </div>

      <div className="settings-group">
        <button
          type="button"
          className="settings-row settings-row--destructive"
          onClick={() => setActiveModal('logout')}
        >
          Logout
        </button>
        <button
          type="button"
          className="settings-row settings-row--action"
          onClick={() => setActiveModal('verify')}
        >
          Verify Identity
        </button>
        <button
          type="button"
          className="settings-row"
          onClick={() => navigate('/saved')}
        >
          Saved Posts
        </button>
        <button
          type="button"
          className="settings-row"
          onClick={() => navigate('/appeals')}
        >
          Hidden Content &amp; Appeals
        </button>
        <button
          type="button"
          className="settings-row"
          onClick={() => navigate('/blocked')}
        >
          Blocked Users
        </button>
        <button
          type="button"
          className="settings-row"
          onClick={() => setActiveModal('privacy')}
        >
          Privacy Policy
        </button>
        <button
          type="button"
          className="settings-row"
          onClick={() => setActiveModal('terms')}
        >
          Terms of Service
        </button>
        <button type="button" className="settings-row" onClick={onStartTutorial}>
          Take the Tour
        </button>
      </div>

      {notifPrefs.length > 0 && (
        <div className="settings-group">
          <span className="settings-group__header">Notifications</span>
          {visibleNotificationRows(notifPrefs).map(({ pref, depth }) => (
            <button
              key={pref.type}
              type="button"
              className="settings-row settings-row--toggle"
              data-depth={depth}
              aria-pressed={pref.enabled}
              disabled={savingTypes.includes(pref.type)}
              onClick={() => toggleNotification(pref)}
            >
              <span>{pref.label}</span>
              <span className="settings-row__value">{pref.enabled ? 'On' : 'Off'}</span>
            </button>
          ))}
        </div>
      )}

      <div className="settings-group">
        <span className="settings-group__header">Feed</span>
        <button
          type="button"
          className="settings-row settings-row--action"
          onClick={() => setActiveModal('interests')}
        >
          Interests
        </button>
      </div>

      <div className="settings-group">
        <span className="settings-group__header">Security</span>
        <button
          type="button"
          className="settings-row settings-row--action"
          onClick={() => setActiveModal('changePassword')}
        >
          Change Password
        </button>
        <button
          type="button"
          className="settings-row settings-row--action"
          onClick={() => setActiveModal('enable2fa')}
        >
          Enable Two-Factor Authentication
        </button>
        <button
          type="button"
          className="settings-row"
          onClick={() => setActiveModal('disable2fa')}
        >
          Disable Two-Factor Authentication
        </button>
      </div>

      <div className="settings-group">
        <span className="settings-group__header">Account Actions</span>
        <button
          type="button"
          className="settings-row settings-row--destructive"
          onClick={() => setActiveModal('delete')}
        >
          Delete Account
        </button>
      </div>

      {activeModal === 'logout' && (
        <Modal title="Are you sure you want to log out?">
          <div className="modal__actions">
            <button type="button" className="modal__cancel" onClick={close}>
              Cancel
            </button>
            <button type="button" className="modal__confirm" onClick={handleLogout}>
              Logout
            </button>
          </div>
        </Modal>
      )}

      {activeModal === 'delete' && (
        <Modal title="Delete Your Account?" body="This action is permanent and cannot be undone.">
          <div className="modal__actions">
            <button type="button" className="modal__cancel" onClick={close}>
              Cancel
            </button>
            <button type="button" className="modal__confirm" onClick={handleDelete}>
              Delete
            </button>
          </div>
        </Modal>
      )}

      {activeModal === 'verify' && (
        <Modal title="Verify Identity" body="Please enter your date of birth.">
          <input
            className="search-bar"
            type="date"
            aria-label="Date of birth"
            value={dateOfBirth}
            onChange={e => setDateOfBirth(e.target.value)}
          />
          <div className="modal__actions">
            <button type="button" className="modal__cancel" onClick={close}>
              Cancel
            </button>
            <button
              type="button"
              className="modal__confirm"
              disabled={dateOfBirth.length === 0}
              onClick={handleVerify}
            >
              Verify
            </button>
          </div>
        </Modal>
      )}

      {activeModal === 'enable2fa' && (
        <EnableTwoFactorModal
          onClose={close}
          onEnabled={() => {
            close()
            setInfoMessage('Two-factor authentication is now enabled.')
          }}
        />
      )}

      {activeModal === 'disable2fa' && (
        <DisableTwoFactorModal
          onClose={close}
          onDisabled={() => {
            close()
            setInfoMessage('Two-factor authentication has been disabled.')
          }}
        />
      )}

      {activeModal === 'changePassword' && (
        <ChangePasswordModal
          onClose={close}
          onChanged={() => {
            close()
            setInfoMessage('Your password has been changed.')
          }}
        />
      )}

      {activeModal === 'changeUsername' && currentUser && (
        <ChangeUsernameModal
          currentUsername={currentUser.username}
          onClose={close}
          onChanged={(username, nextChangeTime) => {
            close()
            setCurrentUser(user =>
              user ? { ...user, username, next_username_change_time: nextChangeTime } : user,
            )
            setInfoMessage(`Your username is now ${username}.`)
          }}
        />
      )}

      {activeModal === 'changeEmail' && currentUser && (
        <ChangeEmailModal
          currentEmail={currentUser.email}
          hasPassword={currentUser.has_password ?? true}
          onClose={close}
          onRequested={pendingEmail => {
            close()
            setCurrentUser(user => (user ? { ...user, pending_email: pendingEmail } : user))
            setInfoMessage(`We sent a confirmation link to ${pendingEmail}.`)
          }}
        />
      )}

      {activeModal === 'interests' && (
        <InterestsModal
          onClose={close}
          onSaved={message => {
            close()
            setInfoMessage(message)
          }}
        />
      )}

      {activeModal === 'privacy' && (
        <Modal title="Privacy Policy" body={PRIVACY_POLICY_TEXT}>
          <div className="modal__actions">
            <button type="button" className="modal__confirm" onClick={close}>
              Ok
            </button>
          </div>
        </Modal>
      )}

      {/* The terms run to several sections, so unlike the one-paragraph privacy
          policy they scroll inside the dialog rather than growing it past the
          viewport (issue #493). */}
      {activeModal === 'terms' && (
        // The date sits outside the scroll container, so which version this is
        // stays on screen while the sections scroll past it.
        <Modal title="Terms of Service" body={`Last updated ${TERMS_OF_SERVICE_LAST_UPDATED}`}>
          <div className="terms-modal">
            {TERMS_OF_SERVICE_SECTIONS.map(section => (
              <section key={section.heading}>
                <h3 className="terms-modal__heading">{section.heading}</h3>
                <p className="modal__body">{section.body}</p>
              </section>
            ))}
          </div>
          <div className="modal__actions">
            <button type="button" className="modal__confirm" onClick={close}>
              Ok
            </button>
          </div>
        </Modal>
      )}
    </div>
  )
}

export default SettingsTab
