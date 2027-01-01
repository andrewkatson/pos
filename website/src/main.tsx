import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router'
import App from './App'
import { apiClient } from './api/client'
import {
  getCurrentUsername,
  getStoredSessionToken,
  updateStoredUsername,
} from './api/session'
import { refreshRememberMeSession } from './api/rememberMe'
import { registerForPush } from './push/webPush'
import { installAuthFailureHandlers } from './api/authFailureRedirects'
import './index.css'

// Restore the session token persisted at login so a page reload keeps the user
// authenticated (the ApiClient otherwise only holds the token in memory). The
// token lives in localStorage for "remember me" sessions and sessionStorage
// otherwise; getStoredSessionToken checks both.
const storedToken = getStoredSessionToken()
if (storedToken) {
  apiClient.setToken(storedToken)
}

// A banned account has its sessions revoked server-side, and an unverified
// email blocks every authenticated endpoint, so a restored session that hits
// either is useless: drop it and land on the login page, which explains why.
// Public pages (the support and legal URLs) are the exception and stay put —
// see api/authFailureRedirects.ts.
installAuthFailureHandlers({
  pathname: () => window.location.pathname,
  assign: url => window.location.assign(url),
  reload: () => window.location.reload(),
})

// Refresh a remembered session, then (whether or not it rotated) refresh this
// browser's push token if we're signed in. promptIfNeeded is left false so a
// returning user isn't asked for notification permission on every load — that
// prompt happens at login. Best-effort; never blocks startup.
//
// This runs on every load, public pages included. Registration is the only
// thing that subscribes this tab to foreground messages, and the rest of the
// app is reached from here by client-side navigation that never re-runs it —
// so a signed-in user whose first load happened to be /support or a legal page
// would browse on with notifications silently dead. Doing the work everywhere
// also means a session that has since been suspended is cleared promptly
// rather than lingering in storage; what must not happen on these pages is the
// *redirect*, and that is handled above.
//
// The cached username is refreshed too: another device may have renamed the
// account (issue #594), and "is this me?" checks compare against the cache.
// The old name keeps resolving for a while, so a stale cache is not urgent.
void refreshRememberMeSession().finally(() => {
  void registerForPush()
  // The token /me/ is actually sent with: the client's, which can differ from
  // storage once another tab has signed in as someone else.
  const requestedToken = apiClient.getToken()
  if (requestedToken) {
    const requestedUsername = getCurrentUsername()
    apiClient
      .getCurrentUser()
      .then(user => {
        // A slow response must not undo a rename made in this tab meanwhile, or
        // write this account's name into a session that replaced it — whether
        // the replacement landed before the request went out or while it ran.
        if (getStoredSessionToken() !== requestedToken || getCurrentUsername() !== requestedUsername) return
        updateStoredUsername(user.username, user, requestedToken)
      })
      .catch(() => {
        // Best-effort; an auth failure is handled by the handlers above.
      })
  }
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
)
