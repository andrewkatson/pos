/**
 * The browser half of passkeys (issue #694): hand the backend's options to the
 * platform, hand its answer back. The backend does all the checking.
 *
 * Uses the browser's own JSON conversions, so a browser too old to have them
 * (before about 2025) is treated as having no passkey support at all.
 */

import type { PasskeyCredentialJSON } from '../api/types'

/** The user closed the browser's passkey prompt, or it timed out. Not an error
 * to shout about. */
export class PasskeyCancelledError extends Error {
  constructor() {
    super('The passkey prompt was closed.')
  }
}

/** This device already holds a passkey for the account. */
export class PasskeyExistsError extends Error {
  constructor() {
    super('This device already has a passkey for your account.')
  }
}

export function isPasskeySupported(): boolean {
  return (
    typeof window.PublicKeyCredential === 'function' &&
    typeof window.PublicKeyCredential.parseCreationOptionsFromJSON === 'function' &&
    typeof window.PublicKeyCredential.parseRequestOptionsFromJSON === 'function' &&
    typeof navigator.credentials?.get === 'function'
  )
}

function translateError(err: unknown): unknown {
  const name = (err as { name?: string } | null)?.name
  if (name === 'NotAllowedError' || name === 'AbortError') return new PasskeyCancelledError()
  if (name === 'InvalidStateError') return new PasskeyExistsError()
  return err
}

/** Have the device create a passkey and return it in the form the backend takes. */
export async function createPasskey(
  options: PublicKeyCredentialCreationOptionsJSON,
): Promise<PasskeyCredentialJSON> {
  try {
    const credential = await navigator.credentials.create({
      publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options),
    })
    if (!credential) throw new PasskeyCancelledError()
    return (credential as PublicKeyCredential).toJSON() as PasskeyCredentialJSON
  } catch (err) {
    throw translateError(err)
  }
}

/** Ask the device to sign in with one of its passkeys for this site. */
export async function getPasskey(
  options: PublicKeyCredentialRequestOptionsJSON,
  extra: { mediation?: CredentialMediationRequirement; signal?: AbortSignal } = {},
): Promise<PasskeyCredentialJSON> {
  try {
    const credential = await navigator.credentials.get({
      publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(options),
      ...extra,
    })
    if (!credential) throw new PasskeyCancelledError()
    return (credential as PublicKeyCredential).toJSON() as PasskeyCredentialJSON
  } catch (err) {
    throw translateError(err)
  }
}

/** Replaces an autofill request before its challenge expires on the backend
 * (PASSKEY_CHALLENGE_MINUTES, 5), for a login page left open. */
const AUTOFILL_REFRESH_MS = 4 * 60 * 1000

/**
 * Offer passkeys in the username field's autofill until the user picks one or
 * `signal` aborts. Resolves to null if that never happens. Silent throughout:
 * this is an extra, and the login form works without it.
 *
 * Only one passkey request can be open at a time, so abort this one before
 * calling getPasskey for a button.
 */
export async function waitForAutofillPasskey(
  fetchOptions: () => Promise<PublicKeyCredentialRequestOptionsJSON>,
  signal: AbortSignal,
): Promise<PasskeyCredentialJSON | null> {
  try {
    if (!isPasskeySupported()) return null
    if (!(await PublicKeyCredential.isConditionalMediationAvailable?.())) return null
    while (!signal.aborted) {
      const options = await fetchOptions()
      if (signal.aborted) return null

      const round = new AbortController()
      const stop = () => round.abort()
      signal.addEventListener('abort', stop)
      let expired = false
      const timer = setTimeout(() => {
        expired = true
        round.abort()
      }, AUTOFILL_REFRESH_MS)
      try {
        return await getPasskey(options, { mediation: 'conditional', signal: round.signal })
      } catch (err) {
        if (!expired) throw err
      } finally {
        clearTimeout(timer)
        signal.removeEventListener('abort', stop)
      }
    }
  } catch {
    // Offline, rate limited, dismissed: no autofill, nothing to say.
  }
  return null
}
