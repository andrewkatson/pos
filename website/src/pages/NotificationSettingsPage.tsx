import { useEffect, useState } from 'react'
import { Navigate, useNavigate } from 'react-router'
import { apiClient } from '../api/client'
import type { ApiError } from '../api/client'
import type { NotificationPreference } from '../api/types'
import {
  loadNotificationPreferences,
  saveNotificationPreference,
  visibleNotificationRows,
} from '../api/notificationPreferences'
import './MainApp.css'

/**
 * "Notifications": the per-type push toggles (issues #342/#343), on their own
 * page under Settings so the list doesn't crowd it (issue #593). Mirrors the
 * iOS NotificationSettingsView and the Android NotificationSettingsScreen.
 */
function NotificationSettingsPage() {
  if (!apiClient.isAuthenticated()) {
    return <Navigate to="/login" replace />
  }
  return <NotificationSettingsView />
}

function NotificationSettingsView() {
  const navigate = useNavigate()
  const [prefs, setPrefs] = useState<NotificationPreference[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  // Types with a save in flight: their row is disabled and a re-click is
  // ignored, so concurrent saves for one type can't race.
  const [savingTypes, setSavingTypes] = useState<string[]>([])

  // One row per type the backend reports, so a new type appears here with no
  // client change; rows nest under their parent and hide while it is off (#444).
  useEffect(() => {
    let cancelled = false
    loadNotificationPreferences()
      .then(loaded => {
        if (!cancelled) setPrefs(loaded)
      })
      .catch(err => {
        if (!cancelled) setErrorMessage((err as ApiError).message ?? 'Failed to load.')
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function toggle(pref: NotificationPreference) {
    if (savingTypes.includes(pref.type)) return
    const next = !pref.enabled
    // Clear any error from a previous failed toggle so the banner only ever
    // reflects the most recent attempt.
    setErrorMessage(null)
    // Optimistic: flip immediately, revert on failure.
    setPrefs(prev => prev.map(p => (p.type === pref.type ? { ...p, enabled: next } : p)))
    setSavingTypes(prev => [...prev, pref.type])
    try {
      await saveNotificationPreference(pref.type, next)
    } catch {
      setPrefs(prev => prev.map(p => (p.type === pref.type ? { ...p, enabled: !next } : p)))
      setErrorMessage('Could not update notification settings. Please try again.')
    } finally {
      setSavingTypes(prev => prev.filter(t => t !== pref.type))
    }
  }

  return (
    <div className="app-shell">
      <header className="app-bar">
        <button type="button" className="app-bar__back" onClick={() => navigate(-1)}>
          ← Back
        </button>
        <h1 className="app-bar__title">Notifications</h1>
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
            {prefs.length === 0 && <p className="muted">No notification settings to show.</p>}
            {visibleNotificationRows(prefs).map(({ pref, depth }) => (
              <button
                key={pref.type}
                type="button"
                className="settings-row settings-row--toggle"
                data-depth={depth}
                aria-pressed={pref.enabled}
                disabled={savingTypes.includes(pref.type)}
                onClick={() => void toggle(pref)}
              >
                <span>{pref.label}</span>
                <span className="settings-row__value">{pref.enabled ? 'On' : 'Off'}</span>
              </button>
            ))}
          </section>
        )}
      </main>
    </div>
  )
}

export default NotificationSettingsPage
