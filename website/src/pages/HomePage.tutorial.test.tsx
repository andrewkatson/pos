import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router'
import { vi, beforeEach, test, expect } from 'vitest'
import HomePage from './HomePage'
import {
  markPrivacyPolicyAccepted,
  resetPrivacyPolicyAcceptance,
} from '../auth/privacyPolicyConsent'
import {
  TUTORIAL_OFFER_TITLE,
  TUTORIAL_STEPS,
  isTutorialPending,
  markTutorialPending,
} from '../utils/tutorial'

vi.mock('../api/client', () => ({ apiClient: { isAuthenticated: vi.fn(() => true) } }))
// The tour only cares which tab is up, so each tab is reduced to its name.
vi.mock('../components/ProfileTab', () => ({ default: () => <div>profile tab</div> }))
vi.mock('../components/FeedTab', () => ({ default: () => <div>feed tab</div> }))
vi.mock('../components/NewPostTab', () => ({ default: () => <div>post tab</div> }))
vi.mock('../components/SettingsTab', () => ({
  default: ({ onStartTutorial }: { onStartTutorial: () => void }) => (
    <div>
      settings tab
      <button onClick={onStartTutorial}>Take the Tour</button>
    </div>
  ),
}))

function renderHome(path = '/home') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/home" element={<HomePage />} />
      </Routes>
    </MemoryRouter>,
  )
}

const offer = () => screen.queryByRole('dialog', { name: TUTORIAL_OFFER_TITLE })
const click = (name: string) => userEvent.click(screen.getByRole('button', { name }))

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  sessionStorage.setItem('user_id', 'u1')
  resetPrivacyPolicyAcceptance()
  markPrivacyPolicyAccepted()
})

test('is not offered to a member who did not just register', () => {
  renderHome()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

test('is not offered to a different account on the same browser', () => {
  markTutorialPending('someone-else')
  renderHome()
  expect(offer()).not.toBeInTheDocument()
  expect(isTutorialPending('someone-else')).toBe(true)
})

test('declining the offer dismisses it for good', async () => {
  markTutorialPending('u1')
  const { container, unmount } = renderHome()
  expect(offer()).toBeInTheDocument()
  expect(container.querySelector('.app-shell')).toHaveAttribute('inert')

  await click('Not Now')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(container.querySelector('.app-shell')).not.toHaveAttribute('inert')

  unmount()
  renderHome()
  expect(offer()).not.toBeInTheDocument()
})

test('walks through every tab, then returns to the profile', async () => {
  markTutorialPending('u1')
  renderHome()
  await click('Show Me Around')

  for (const [i, step] of TUTORIAL_STEPS.entries()) {
    expect(screen.getByRole('dialog', { name: step.title })).toBeInTheDocument()
    expect(screen.getByText(`${step.tab} tab`)).toBeInTheDocument()
    await click(i === TUTORIAL_STEPS.length - 1 ? 'Done' : 'Next')
  }

  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.getByText('profile tab')).toBeInTheDocument()
  expect(isTutorialPending('u1')).toBe(false)
})

test('Back returns to the previous step and keeps focus in the card', async () => {
  markTutorialPending('u1')
  renderHome()
  await click('Show Me Around')
  expect(screen.queryByRole('button', { name: 'Back' })).not.toBeInTheDocument()
  await click('Next')
  await click('Back')
  expect(screen.getByRole('dialog', { name: TUTORIAL_STEPS[0].title })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Next' })).toHaveFocus()
})

test('can be skipped part-way, by button or Escape, and is not offered again', async () => {
  markTutorialPending('u1')
  renderHome()
  await click('Show Me Around')
  await click('Next')
  await click('Skip')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.getByText('feed tab')).toBeInTheDocument()
  expect(isTutorialPending('u1')).toBe(false)
})

test('skipping the last step stays on Settings', async () => {
  markTutorialPending('u1')
  renderHome()
  await click('Show Me Around')
  for (let i = 1; i < TUTORIAL_STEPS.length; i++) await click('Next')
  await click('Skip')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.getByText('settings tab')).toBeInTheDocument()
})

test('Tab cycles through the buttons without leaving the dialog', async () => {
  markTutorialPending('u1')
  renderHome()
  const button = (name: string) => screen.getByRole('button', { name })
  // The offer opens on its confirm button, the last one.
  await userEvent.tab()
  expect(button('Not Now')).toHaveFocus()
  await userEvent.tab({ shift: true })
  expect(button('Show Me Around')).toHaveFocus()

  // The buttons change from step to step, so the ends move with them.
  await click('Show Me Around')
  await click('Next')
  await userEvent.tab()
  expect(button('Skip')).toHaveFocus()
  await userEvent.tab()
  expect(button('Back')).toHaveFocus()
  await userEvent.tab({ shift: true })
  await userEvent.tab({ shift: true })
  expect(button('Next')).toHaveFocus()
})

test('Escape declines the offer', async () => {
  markTutorialPending('u1')
  renderHome()
  await userEvent.keyboard('{Escape}')
  expect(offer()).not.toBeInTheDocument()
  expect(isTutorialPending('u1')).toBe(false)
})

test('Settings starts it again, straight at the first step', async () => {
  renderHome('/home?tab=settings')
  await click('Take the Tour')
  expect(screen.getByRole('dialog', { name: TUTORIAL_STEPS[0].title })).toBeInTheDocument()
  expect(screen.getByText('profile tab')).toBeInTheDocument()
})

test('waits for the privacy-policy check to settle', () => {
  resetPrivacyPolicyAcceptance()
  markTutorialPending('u1')
  renderHome()
  expect(offer()).not.toBeInTheDocument()
  act(() => markPrivacyPolicyAccepted())
  expect(offer()).toBeInTheDocument()
})
