import { useEffect, useState } from 'react'
import { PASSKEY_MESSAGES, apiClient } from '../api/client'
import type { Passkey, PasskeyList } from '../api/types'
import { isGoogleSignInConfigured } from '../auth/googleIdentity'
import { PasskeyCancelledError, createPasskey, isPasskeySupported } from '../auth/passkeys'
import { formatChangeDate } from '../utils/formatChangeDate'
import { findOpener } from '../utils/focusable'
import GoogleSignInButton from './GoogleSignInButton'
import Modal from './Modal'

/** How long the backend's go-ahead lasts (PASSKEY_CHALLENGE_MINUTES, 5), less a
 * margin for the prompt itself. */
const OPTIONS_LIFETIME_MS = 4 * 60 * 1000

const MAX_NAME_LENGTH = 50

const GOOGLE_UNAVAILABLE = 'Google sign-in is unavailable right now. Please try again later.'

function messageFor(err: unknown, fallback: string): string {
  const message = (err as Error | null)?.message
  return (message && PASSKEY_MESSAGES[message]) || message || fallback
}

interface PasskeysModalProps {
  onClose: () => void
}

/** Settings → Passkeys (issue #694): see, add and remove the account's passkeys. */
function PasskeysModal({ onClose }: PasskeysModalProps) {
  // The dialogs here replace each other, and the buttons that lead from one to
  // the next go with them, so all of them return the focus to the first's opener.
  const [opener] = useState(findOpener)
  const [list, setList] = useState<PasskeyList | null>(null)
  const [loadRound, setLoadRound] = useState(0)
  const [isAdding, setIsAdding] = useState(false)
  const [removing, setRemoving] = useState<Passkey | null>(null)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [statusMessage, setStatusMessage] = useState<string | null>(null)
  const [isBusy, setIsBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    apiClient
      .getPasskeys()
      .then(result => {
        if (!cancelled) setList(result)
      })
      .catch(err => {
        if (!cancelled) setErrorMessage(messageFor(err, 'Could not load your passkeys.'))
      })
    return () => {
      cancelled = true
    }
  }, [loadRound])

  async function remove(passkey: Passkey) {
    setIsBusy(true)
    setErrorMessage(null)
    setStatusMessage(null)
    try {
      await apiClient.deletePasskey(passkey.passkey_id)
      setList(current =>
        current && {
          ...current,
          passkeys: current.passkeys.filter(p => p.passkey_id !== passkey.passkey_id),
        },
      )
      setStatusMessage(
        `Removed "${passkey.name}". It may still show up on your device; you can delete it there too.`,
      )
    } catch (err) {
      setErrorMessage(messageFor(err, 'Could not remove that passkey.'))
    } finally {
      setRemoving(null)
      setIsBusy(false)
    }
  }

  if (isAdding && list) {
    return (
      <AddPasskeyModal
        opener={opener}
        hasPassword={list.has_password}
        needsCode={list.totp_enabled}
        onCancel={() => setIsAdding(false)}
        onAdded={passkey => {
          setIsAdding(false)
          setList({ ...list, passkeys: [...list.passkeys, passkey] })
          setStatusMessage(`Added "${passkey.name}". You can now sign in with it.`)
        }}
      />
    )
  }

  if (removing) {
    return (
      <Modal
        key="remove"
        opener={opener}
        title={`Remove "${removing.name}"?`}
        body="You won't be able to sign in with this passkey any more."
      >
        <div className="modal__actions">
          <button
            type="button"
            className="modal__cancel"
            onClick={() => setRemoving(null)}
            disabled={isBusy}
          >
            Cancel
          </button>
          <button
            type="button"
            className="modal__confirm"
            onClick={() => void remove(removing)}
            disabled={isBusy}
          >
            Remove
          </button>
        </div>
      </Modal>
    )
  }

  return (
    <Modal
      key="list"
      opener={opener}
      title="Passkeys"
      body="Sign in with your face, fingerprint or screen lock instead of a password. No two-factor code needed."
    >
      {errorMessage && (
        <p className="twofa-error" role="alert">
          {errorMessage}
        </p>
      )}
      {statusMessage && (
        <p className="modal__body" role="status">
          {statusMessage}
        </p>
      )}

      {!list && !errorMessage && <p className="modal__body">Loading…</p>}
      {list?.passkeys.length === 0 && <p className="modal__body">You don&apos;t have any passkeys yet.</p>}
      {list && list.passkeys.length > 0 && (
        <ul className="passkey-list">
          {list.passkeys.map(passkey => (
            <li key={passkey.passkey_id} className="passkey-list__row">
              <div className="passkey-list__details">
                <span className="passkey-list__name">{passkey.name}</span>
                <span className="muted">
                  Added {formatChangeDate(passkey.creation_time)}
                  {passkey.last_used_time && ` · Last used ${formatChangeDate(passkey.last_used_time)}`}
                </span>
              </div>
              <button
                type="button"
                className="passkey-list__remove"
                aria-label={`Remove ${passkey.name}`}
                onClick={() => setRemoving(passkey)}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {list && !isPasskeySupported() && (
        <p className="modal__body">This browser can&apos;t create passkeys. Try an up-to-date one.</p>
      )}

      <div className="modal__actions">
        <button type="button" className="modal__cancel" onClick={onClose}>
          Close
        </button>
        {/* One button, so that the focus stays on it when trying again works. */}
        {(list ? isPasskeySupported() : errorMessage !== null || loadRound > 0) && (
          <button
            type="button"
            className="modal__confirm"
            onClick={() => {
              setErrorMessage(null)
              setStatusMessage(null)
              if (list) setIsAdding(true)
              else setLoadRound(round => round + 1)
            }}
          >
            {list ? 'Add a Passkey' : 'Try Again'}
          </button>
        )}
      </div>
    </Modal>
  )
}

interface AddPasskeyModalProps {
  opener: HTMLElement | null
  /** False for a Google-only account: it confirms with Google, not a password. */
  hasPassword: boolean
  /** Whether two-factor authentication is on, and so a code is needed too. */
  needsCode: boolean
  onCancel: () => void
  onAdded: (passkey: Passkey) => void
}

/**
 * Confirm it's really the owner, then let the browser make the passkey. Once the
 * backend has accepted the confirmation its go-ahead is kept, so closing the
 * browser's prompt and trying again doesn't ask for everything a second time
 * (a two-factor code can't be reused).
 */
function AddPasskeyModal({ opener, hasPassword, needsCode, onCancel, onAdded }: AddPasskeyModalProps) {
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [useRecoveryCode, setUseRecoveryCode] = useState(false)
  const [approved, setApproved] = useState<{
    options: PublicKeyCredentialCreationOptionsJSON
    expires: number
  } | null>(null)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [isBusy, setIsBusy] = useState(false)

  // Google signs this into its answer, which shows the backend it is from now
  // and not left over from signing in. It works once and lasts as long as the
  // go-ahead, so get another after each use and before it runs out.
  const [googleNonce, setGoogleNonce] = useState<string | null>(null)
  const [nonceRound, setNonceRound] = useState(0)
  const needsGoogle = !hasPassword && !approved && isGoogleSignInConfigured()
  useEffect(() => {
    if (!needsGoogle) return
    let cancelled = false
    apiClient
      .getPasskeyGoogleNonce()
      .then(nonce => {
        if (!cancelled) setGoogleNonce(nonce)
      })
      .catch(err => {
        if (!cancelled) setErrorMessage(messageFor(err, GOOGLE_UNAVAILABLE))
      })
    const timer = setTimeout(() => setNonceRound(round => round + 1), OPTIONS_LIFETIME_MS)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [needsGoogle, nonceRound])

  const trimmedCode = code.trim()
  const isCodeValid = useRecoveryCode
    ? /^[0-9a-fA-F]{10}$/.test(trimmedCode)
    : /^\d{6}$/.test(trimmedCode)
  const hasCode = !needsCode || isCodeValid
  const canSubmit = !isBusy && (approved !== null || (hasCode && password.length > 0))

  async function submit(proof: { password?: string; id_token?: string }) {
    if (isBusy) return
    setErrorMessage(null)
    if (approved && approved.expires <= Date.now()) {
      setApproved(null)
      setCode('')
      setErrorMessage("That took a while, so please confirm it's you again.")
      return
    }
    setIsBusy(true)
    if (proof.id_token) setGoogleNonce(null)
    try {
      let options = approved?.options
      if (!options) {
        options = await apiClient.startAddingPasskey({
          ...proof,
          ...(needsCode &&
            (useRecoveryCode
              ? { recovery_code: trimmedCode.toLowerCase() }
              : { totp_code: trimmedCode })),
        })
        setApproved({ options, expires: Date.now() + OPTIONS_LIFETIME_MS })
      }
      const credential = await createPasskey(options)
      // Presenting the passkey uses the go-ahead up, whatever the answer.
      setApproved(null)
      setCode('')
      onAdded(await apiClient.finishAddingPasskey({ credential, name: name.trim() }))
    } catch (err) {
      setErrorMessage(
        err instanceof PasskeyCancelledError
          ? 'No passkey was saved. Try again when you’re ready.'
          : messageFor(err, 'Could not add a passkey.'),
      )
      if (proof.id_token) setNonceRound(round => round + 1)
    } finally {
      setIsBusy(false)
    }
  }

  return (
    <Modal key="add" title="Add a Passkey" opener={opener}>
      <p className="modal__body">
        {approved
          ? 'Your browser will ask where to save the passkey.'
          : "First, confirm it's you. Your browser will then ask where to save the passkey."}
      </p>

      {errorMessage && (
        <p className="twofa-error" role="alert">
          {errorMessage}
        </p>
      )}

      <input
        className="search-bar"
        type="text"
        autoComplete="off"
        maxLength={MAX_NAME_LENGTH}
        aria-label="Passkey name"
        placeholder="Name, like “My laptop” (optional)"
        value={name}
        onChange={e => setName(e.target.value)}
        disabled={isBusy}
      />

      {!approved && (
        <>
          {hasPassword && (
            <input
              className="search-bar"
              type="password"
              autoComplete="current-password"
              aria-label="Current password"
              placeholder="Current password"
              value={password}
              onChange={e => setPassword(e.target.value)}
              disabled={isBusy}
            />
          )}
          {needsCode && (
            <>
              <input
                className="search-bar"
                type="text"
                inputMode={useRecoveryCode ? 'text' : 'numeric'}
                autoComplete="one-time-code"
                autoCapitalize="none"
                maxLength={useRecoveryCode ? 10 : 6}
                aria-label={useRecoveryCode ? 'Recovery code' : 'Authenticator code'}
                placeholder={useRecoveryCode ? 'Recovery code' : 'Authenticator code'}
                value={code}
                onChange={e => setCode(e.target.value)}
                disabled={isBusy}
              />
              <button
                type="button"
                className="twofa-toggle-kind"
                disabled={isBusy}
                onClick={() => {
                  setUseRecoveryCode(v => !v)
                  setCode('')
                }}
              >
                {useRecoveryCode ? 'Use an authenticator code instead' : 'Use a recovery code instead'}
              </button>
            </>
          )}
          {!hasPassword &&
            (isGoogleSignInConfigured() ? (
              googleNonce && (
                <GoogleSignInButton
                  key={googleNonce}
                  nonce={googleNonce}
                  text="continue_with"
                  disabled={isBusy || !hasCode}
                  onCredential={idToken => void submit({ id_token: idToken })}
                  onError={setErrorMessage}
                  unavailableMessage={GOOGLE_UNAVAILABLE}
                />
              )
            ) : (
              <p className="modal__body">Google sign-in isn&apos;t available right now.</p>
            ))}
        </>
      )}

      <div className="modal__actions">
        <button type="button" className="modal__cancel" onClick={onCancel} disabled={isBusy}>
          Cancel
        </button>
        {(hasPassword || approved) && (
          <button
            type="button"
            className="modal__confirm"
            disabled={!canSubmit}
            onClick={() => void submit({ password })}
          >
            {approved ? 'Try Again' : 'Continue'}
          </button>
        )}
      </div>
    </Modal>
  )
}

export default PasskeysModal
