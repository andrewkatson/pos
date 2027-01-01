import { useEffect, useRef, useState } from 'react'
import {
  googleClientId,
  isGoogleSignInConfigured,
  loadGoogleIdentityServices,
} from '../auth/googleIdentity'

interface GoogleSignInButtonProps {
  /** Called with the Google ID token once the user picks an account. */
  onCredential: (idToken: string) => void
  /** Called when Google itself could not be reached or set up. */
  onError?: (message: string) => void
  /** Google's button takes no `disabled` attribute, so it is hidden instead. */
  disabled?: boolean
  /** 'signin_with' on the login page, 'signup_with' on the register page. */
  text?: 'signin_with' | 'signup_with' | 'continue_with'
  /**
   * What to say when Google itself can't be reached. Supplied by the caller
   * because the way out differs per surface: on the login page there is a
   * password to fall back on, but someone signing *up* with Google has no
   * account yet, so telling them to use their password is nonsense.
   */
  unavailableMessage?: string
  /**
   * A value from the backend for Google to sign into the ID token, where it has
   * to be one made just now. Give the button a new `key` along with a new one.
   */
  nonce?: string
}

/**
 * Google's own rendered sign-in button (issue #10).
 *
 * The button has to be drawn by Google — their branding terms require their
 * markup, and the credential callback only fires for a button GIS rendered
 * itself — so this component owns a bare container and hands it over. Renders
 * nothing when no client ID is configured.
 */
function GoogleSignInButton({
  onCredential,
  onError,
  disabled = false,
  text = 'signin_with',
  unavailableMessage = 'Google sign-in is unavailable right now. Please use your password.',
  nonce,
}: GoogleSignInButtonProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [isReady, setIsReady] = useState(false)

  // Held in refs so the setup effect below never re-runs (and re-renders
  // Google's button) just because the page re-rendered with a new callback
  // identity. Kept current in an effect rather than during render, and always
  // long before either can fire — both are only reached from a user action.
  const onCredentialRef = useRef(onCredential)
  const onErrorRef = useRef(onError)
  const unavailableMessageRef = useRef(unavailableMessage)
  useEffect(() => {
    onCredentialRef.current = onCredential
    onErrorRef.current = onError
    unavailableMessageRef.current = unavailableMessage
  })

  useEffect(() => {
    if (!isGoogleSignInConfigured()) return

    let cancelled = false

    loadGoogleIdentityServices()
      .then(google => {
        if (cancelled || !containerRef.current) return
        google.accounts.id.initialize({
          client_id: googleClientId(),
          callback: response => onCredentialRef.current(response.credential),
          // Never sign someone in without them asking: a returning visitor
          // should land on the login page, not be silently authenticated by a
          // Google session they forgot they had.
          auto_select: false,
          ...(nonce && { nonce }),
        })
        google.accounts.id.renderButton(containerRef.current, {
          type: 'standard',
          // Paired with the light auth pages, and the pairing is deliberate:
          // when the visitor is signed in to Google this button arrives as a
          // cross-origin iframe with a white interior we cannot restyle, so the
          // page is white to match it. A dark theme here would put a dark pill
          // inside that white surround and reinstate the white box the light
          // pages exist to avoid. See the `.auth-google` comment in
          // LoginPage.css before changing either half.
          theme: 'filled_blue',
          size: 'large',
          shape: 'pill',
          text,
          logo_alignment: 'center',
        })
        setIsReady(true)
      })
      .catch(() => {
        if (cancelled) return
        onErrorRef.current?.(unavailableMessageRef.current)
      })

    return () => {
      cancelled = true
    }
  }, [text, nonce])

  if (!isGoogleSignInConfigured()) {
    return null
  }

  return (
    <div className="auth-google">
      {/* The divider only earns its place when there is a button under it to
          separate. Gated on `disabled` as well as `isReady` because the button
          is hidden while a request is in flight, and an "or" with nothing
          beneath it just looks broken. */}
      {isReady && !disabled && (
        <div className="auth-divider">
          <span>or</span>
        </div>
      )}
      <div
        ref={containerRef}
        className="auth-google__button"
        // Hidden outright while a request is in flight — a click that arrived
        // mid-login would start a second one. Hiding rather than disabling
        // because neither thing Google renders here can be disabled: signed
        // out it is a `div[role=button]`, signed in a cross-origin iframe, and
        // `disabled` means nothing to either.
        hidden={disabled}
        data-testid="google-sign-in-button"
      />
    </div>
  )
}

export default GoogleSignInButton
