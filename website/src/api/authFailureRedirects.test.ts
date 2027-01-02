import { vi, beforeEach, test, expect } from 'vitest'

// Capture the handlers the installer hands to the client, so each test can
// fire them the way a failing startup request would.
const handlers: {
  onAccountBanned?: () => void
  onEmailNotVerified?: () => void
  onSessionEnded?: (token: string) => void
} = {}

vi.mock('./client', () => ({
  apiClient: {
    setOnAccountBanned: (fn: () => void) => {
      handlers.onAccountBanned = fn
    },
    setOnEmailNotVerified: (fn: () => void) => {
      handlers.onEmailNotVerified = fn
    },
    setOnSessionEnded: (fn: (token: string) => void) => {
      handlers.onSessionEnded = fn
    },
  },
}))

vi.mock('./session', () => ({
  clearSession: vi.fn(),
  clearSessionUnlessReplaced: vi.fn(),
  getTabSignInId: () => 'this-sign-in',
  getStoredSessionToken: vi.fn(),
}))

import { installAuthFailureHandlers } from './authFailureRedirects'
import { clearSession, clearSessionUnlessReplaced, getStoredSessionToken } from './session'

const mockClearSession = vi.mocked(clearSession)
const mockClearUnlessReplaced = vi.mocked(clearSessionUnlessReplaced)
const mockStoredToken = vi.mocked(getStoredSessionToken)

const mockReload = vi.fn()

function install(pathname: string) {
  const assign = vi.fn()
  installAuthFailureHandlers({ pathname: () => pathname, assign, reload: mockReload })
  return assign
}

beforeEach(() => {
  mockClearSession.mockReset()
  mockClearUnlessReplaced.mockReset().mockReturnValue(true)
  mockReload.mockReset()
  mockStoredToken.mockReset().mockReturnValue('token')
  handlers.onAccountBanned = undefined
  handlers.onEmailNotVerified = undefined
  handlers.onSessionEnded = undefined
})

test('a suspended session on a private page lands on the login page', () => {
  const assign = install('/home')

  handlers.onAccountBanned!()

  expect(mockClearUnlessReplaced).toHaveBeenCalledWith('this-sign-in')
  expect(assign).toHaveBeenCalledWith('/login?suspended=1')
})

test('an unverified session on a private page lands on the login page', () => {
  const assign = install('/home')

  handlers.onEmailNotVerified!()

  expect(mockClearUnlessReplaced).toHaveBeenCalledWith('this-sign-in')
  expect(assign).toHaveBeenCalledWith('/login?verify_email=1')
})

// The support page exists for people who cannot sign in. Startup work on a
// stored suspended/unverified session used to bounce them to /login, taking
// Apple's Support URL down for exactly its audience.
test('a suspended session stays on the support page', () => {
  const assign = install('/support')

  handlers.onAccountBanned!()

  expect(mockClearUnlessReplaced).toHaveBeenCalledWith('this-sign-in')
  expect(assign).not.toHaveBeenCalled()
})

test('an unverified session stays on the support page', () => {
  const assign = install('/support')

  handlers.onEmailNotVerified!()

  expect(mockClearUnlessReplaced).toHaveBeenCalledWith('this-sign-in')
  expect(assign).not.toHaveBeenCalled()
})

test.each(['/privacy-policy', '/terms-of-service', '/support/'])(
  'a suspended session stays on %s',
  path => {
    const assign = install(path)

    handlers.onAccountBanned!()

    expect(assign).not.toHaveBeenCalled()
  },
)

// /delete-account signs the visitor in itself and reports these errors in the
// form, so it is not a public path and keeps the redirect.
test('the deletion page still redirects a suspended session', () => {
  const assign = install('/delete-account')

  handlers.onAccountBanned!()

  expect(assign).toHaveBeenCalledWith('/login?suspended=1')
})

test.each(['onAccountBanned', 'onEmailNotVerified'] as const)(
  "%s does not clear another tab's newer session",
  handler => {
    mockClearUnlessReplaced.mockReturnValue(false)
    const assign = install('/home')

    handlers[handler]!()

    expect(mockClearSession).not.toHaveBeenCalled()
    expect(mockReload).toHaveBeenCalled()
    expect(assign).not.toHaveBeenCalled()
  },
)

// Signed out from another device (issue #699).
test('an ended session on a private page lands on the login page', () => {
  const assign = install('/home')

  handlers.onSessionEnded!('token')

  expect(mockClearSession).toHaveBeenCalled()
  expect(assign).toHaveBeenCalledWith('/login?signed_out=1')
})

test('an ended session stays on the support page', () => {
  const assign = install('/support')

  handlers.onSessionEnded!('token')

  expect(mockClearSession).toHaveBeenCalled()
  expect(assign).not.toHaveBeenCalled()
})

// It asks the visitor to sign in again itself, to finish deleting the account.
test.each(['/delete-account', '/Delete-Account/'])('an ended session stays on %s', path => {
  const assign = install(path)

  handlers.onSessionEnded!('token')

  expect(mockClearSession).toHaveBeenCalled()
  expect(assign).not.toHaveBeenCalled()
})

test("an ended session does not clear another tab's newer one", () => {
  const assign = install('/home')
  mockStoredToken.mockReturnValue('newer')

  handlers.onSessionEnded!('token')

  expect(mockClearSession).not.toHaveBeenCalled()
  // Reloaded rather than sent to a path, which would drop the query string.
  expect(mockReload).toHaveBeenCalled()
  expect(assign).not.toHaveBeenCalled()
})
