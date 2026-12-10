import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test } from 'vitest'
import { persistSession, updateStoredUsername } from './session'
import { useCurrentUsername, useOwnUsernames } from './useCurrentUsername'

function ShowUsername() {
  return <span>{useCurrentUsername() ?? 'nobody'}</span>
}

beforeEach(() => {
  sessionStorage.setItem('session_token', 'token')
  sessionStorage.setItem('username', 'before_rename')
})

afterEach(() => {
  sessionStorage.clear()
})

test('a view that already rendered follows a rename (#594)', () => {
  render(<ShowUsername />)
  expect(screen.getByText('before_rename')).toBeInTheDocument()

  act(() => updateStoredUsername('after_rename'))

  expect(screen.getByText('after_rename')).toBeInTheDocument()
})

test('a reply for a session another tab replaced does not rename the new account', () => {
  // The request went out as "token"; meanwhile another tab signed in as a
  // different account, so the stored session now uses another token.
  sessionStorage.setItem('session_token', 'other_account_token')
  sessionStorage.setItem('username', 'other_account')
  render(<ShowUsername />)

  act(() => updateStoredUsername('after_rename', undefined, 'token'))

  expect(screen.getByText('other_account')).toBeInTheDocument()
})

test('a reply for the session still stored applies its rename', () => {
  render(<ShowUsername />)
  act(() => updateStoredUsername('after_rename', undefined, 'token'))
  expect(screen.getByText('after_rename')).toBeInTheDocument()
})

function ShowOwnNames() {
  return <span>{useOwnUsernames().join(',') || 'none'}</span>
}

test('names given up this session still count as the account’s own (#594)', () => {
  render(<ShowOwnNames />)
  expect(screen.getByText('before_rename')).toBeInTheDocument()

  act(() =>
    updateStoredUsername('after_rename', {
      former_username: 'before_rename',
      former_username_held_until: new Date(Date.now() + 60_000).toISOString(),
    }),
  )

  // Rows fetched before the rename still carry the old name, which stays
  // reserved for this account until its hold ends.
  expect(screen.getByText('after_rename,before_rename')).toBeInTheDocument()
})

test('a former name is not remembered once its hold is over (#594)', () => {
  render(<ShowOwnNames />)
  // A refresh that finds a rename whose hold has already ended (the server
  // reports no hold) must not count the old name: someone else may hold it.
  act(() => updateStoredUsername('after_rename', { former_username: null, former_username_held_until: null }))
  expect(screen.getByText('after_rename')).toBeInTheDocument()
})

test('after a missed rename, only the name the server says is held counts (#594)', () => {
  // This tab cached "before_rename" but missed A -> B -> C on another device:
  // the live hold is on B. A may belong to someone else now, so it must not be
  // paired with B's expiry.
  render(<ShowOwnNames />)
  act(() =>
    updateStoredUsername('name_c_now', {
      former_username: 'name_b_then',
      former_username_held_until: new Date(Date.now() + 60_000).toISOString(),
    }),
  )
  expect(screen.getByText('name_c_now,name_b_then')).toBeInTheDocument()
})

test('a fresh sign-in forgets the previous session’s former names', () => {
  act(() =>
    updateStoredUsername('after_rename', {
      former_username: 'before_rename',
      former_username_held_until: new Date(Date.now() + 60_000).toISOString(),
    }),
  )
  persistSession({ session_management_token: 't2', user_id: 'u2', username: 'someone_else' }, false)

  render(<ShowOwnNames />)
  expect(screen.getByText('someone_else')).toBeInTheDocument()
})
