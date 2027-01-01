import { useEffect, useRef, useState } from 'react'
import { Navigate, useNavigate } from 'react-router'
import { apiClient } from '../api/client'
import type { ApiError } from '../api/client'
import type { SignedInDevice } from '../api/types'
import Modal from '../components/Modal'
import { formatChangeDate } from '../utils/formatChangeDate'
import { formatRelativeTime } from '../utils/relativeTime'
import './MainApp.css'

/**
 * "Signed-In Devices" (issue #699): where the account is signed in, with a
 * button to sign each other device out. Mirrors the iOS SignedInDevicesView and
 * the Android SignedInDevicesScreen.
 */
function SignedInDevicesPage() {
  if (!apiClient.isAuthenticated()) {
    return <Navigate to="/login" replace />
  }
  return <SignedInDevicesView />
}

/** "Last active 3 hr ago · Signed in March 3, 2027 · 203.0.113.7", leaving out
 * whatever the backend doesn't know. */
function deviceDetails(device: SignedInDevice): string {
  const lastActive = device.last_active_time ? formatRelativeTime(device.last_active_time) : ''
  const signedIn = formatChangeDate(device.login_time)
  return [
    lastActive && `Last active ${lastActive} ago`,
    signedIn && `Signed in ${signedIn}`,
    device.ip,
  ]
    .filter(Boolean)
    .join(' · ')
}

function SignedInDevicesView() {
  const navigate = useNavigate()
  const isMounted = useRef(true)
  useEffect(() => {
    isMounted.current = true
    return () => {
      isMounted.current = false
    }
  }, [])

  const [devices, setDevices] = useState<SignedInDevice[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  // The devices with a sign-out in flight, so each row's button can be disabled
  // independently (several may overlap).
  const [signingOut, setSigningOut] = useState<ReadonlySet<string>>(new Set())
  const [isSigningOutOthers, setIsSigningOutOthers] = useState(false)
  const [confirmingOthers, setConfirmingOthers] = useState(false)

  useEffect(() => {
    // Per effect rather than isMounted: StrictMode runs this twice, and the
    // other run's answer could bring back a device signed out since.
    let isCurrent = true
    async function load() {
      if (!isCurrent) return
      try {
        const response = await apiClient.getSignedInDevices()
        if (isCurrent) setDevices(response.devices)
      } catch (err) {
        if (isCurrent) setErrorMessage((err as ApiError).message ?? 'Failed to load.')
      } finally {
        if (isCurrent) setIsLoading(false)
      }
    }
    void Promise.resolve().then(load)
    return () => {
      isCurrent = false
    }
  }, [])

  async function signOut(deviceIdentifier: string) {
    setSigningOut(current => new Set(current).add(deviceIdentifier))
    setErrorMessage(null)
    try {
      await apiClient.signOutDevice(deviceIdentifier)
      if (!isMounted.current) return
      setDevices(current => current.filter(d => d.device_identifier !== deviceIdentifier))
    } catch (err) {
      if (isMounted.current)
        setErrorMessage((err as ApiError).message ?? 'Failed to sign out the device.')
    } finally {
      if (isMounted.current)
        setSigningOut(current => {
          const next = new Set(current)
          next.delete(deviceIdentifier)
          return next
        })
    }
  }

  async function signOutOthers() {
    setConfirmingOthers(false)
    setIsSigningOutOthers(true)
    setErrorMessage(null)
    try {
      await apiClient.signOutOtherDevices()
      if (isMounted.current) setDevices(current => current.filter(d => d.is_current))
    } catch (err) {
      if (isMounted.current)
        setErrorMessage((err as ApiError).message ?? 'Failed to sign out the other devices.')
    } finally {
      if (isMounted.current) setIsSigningOutOthers(false)
    }
  }

  return (
    <div className="app-shell">
      <header className="app-bar">
        <button type="button" className="app-bar__back" onClick={() => navigate(-1)}>
          ← Back
        </button>
        <h1 className="app-bar__title">Signed-In Devices</h1>
      </header>

      <main className="app-content">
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

        {isLoading ? (
          <div className="center-spinner">
            <span className="spinner" />
          </div>
        ) : (
          <section className="settings-group">
            <ul className="user-list device-list">
              {devices.map(device => (
                <li key={device.device_identifier} className="user-list__item device-list__item">
                  <div className="device-list__text">
                    <span className="user-list__name">{device.device_name}</span>
                    <span className="device-list__details">{deviceDetails(device)}</span>
                  </div>
                  {device.is_current ? (
                    <span className="device-list__current">This device</span>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-primary appeal-item__action"
                      aria-label={`Sign out ${device.device_name}`}
                      disabled={isSigningOutOthers || signingOut.has(device.device_identifier)}
                      onClick={() => void signOut(device.device_identifier)}
                    >
                      Sign Out
                    </button>
                  )}
                </li>
              ))}
            </ul>
            {devices.some(device => !device.is_current) && (
              <button
                type="button"
                className="settings-row settings-row--destructive"
                disabled={isSigningOutOthers}
                onClick={() => setConfirmingOthers(true)}
              >
                Sign Out All Other Devices
              </button>
            )}
          </section>
        )}
      </main>

      {confirmingOthers && (
        <Modal
          title="Sign out all other devices?"
          body="Everywhere except this device will need to log in again."
        >
          <div className="modal__actions">
            <button
              type="button"
              className="modal__cancel"
              onClick={() => setConfirmingOthers(false)}
            >
              Cancel
            </button>
            <button type="button" className="modal__confirm" onClick={() => void signOutOthers()}>
              Sign Out
            </button>
          </div>
        </Modal>
      )}
    </div>
  )
}

export default SignedInDevicesPage
