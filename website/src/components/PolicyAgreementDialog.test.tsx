import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import PolicyAgreementDialog from './PolicyAgreementDialog'
import { PRIVACY_POLICY_TEXT } from '../privacyPolicy'
import { TERMS_OF_SERVICE_SECTIONS } from '../termsOfService'

const onAgree = vi.fn()
const onDecline = vi.fn()

// jsdom has no layout: give every element a 1000px text in a 200px window.
beforeEach(() => {
  onAgree.mockReset()
  onDecline.mockReset()
  vi.spyOn(Element.prototype, 'scrollHeight', 'get').mockReturnValue(1000)
  vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(200)
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function renderDialog(props: { escapeDeclines?: boolean; disabled?: boolean } = {}) {
  render(
    <PolicyAgreementDialog
      title="Updated"
      body="Please read both."
      agreeLabel="Accept"
      declineLabel="Log Out"
      onAgree={onAgree}
      onDecline={onDecline}
      {...props}
    />,
  )
}

async function open(title: string) {
  await userEvent.click(screen.getByRole('button', { name: new RegExp(`^Read ${title}`) }))
  return screen.getByRole('region', { name: `${title} text` })
}

function scrollTo(region: HTMLElement, top: number) {
  region.scrollTop = top
  fireEvent.scroll(region)
}

const done = () => userEvent.click(screen.getByRole('button', { name: 'Done' }))
const accept = () => screen.getByRole('button', { name: 'Accept' })

test('accepting unlocks only once both texts are scrolled to the end', async () => {
  renderDialog()
  expect(accept()).toBeDisabled()

  scrollTo(await open('Terms of Service'), 800)
  await done()
  expect(accept()).toBeDisabled()
  expect(screen.getByRole('status')).toHaveTextContent('1 of 2 read')

  scrollTo(await open('Privacy Policy'), 800)
  await done()
  expect(accept()).toBeEnabled()

  await userEvent.click(accept())
  expect(onAgree).toHaveBeenCalledTimes(1)
})

test('opening a text, or stopping short of the end, does not count as reading it', async () => {
  renderDialog()
  scrollTo(await open('Privacy Policy'), 800)
  await done()

  scrollTo(await open('Terms of Service'), 700)
  await done()

  expect(accept()).toBeDisabled()
  await userEvent.click(accept())
  expect(onAgree).not.toHaveBeenCalled()
})

test('a text stays read after scrolling back up', async () => {
  renderDialog()
  for (const title of ['Terms of Service', 'Privacy Policy']) {
    const region = await open(title)
    scrollTo(region, 800)
    scrollTo(region, 0)
    await done()
  }
  expect(accept()).toBeEnabled()
})

test('a text that fits without scrolling counts once opened', async () => {
  vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(1000)
  renderDialog()
  await open('Terms of Service')
  await done()
  await open('Privacy Policy')
  await done()
  expect(accept()).toBeEnabled()
})

test('shows each text in full', async () => {
  renderDialog()
  const terms = await open('Terms of Service')
  expect(screen.getByRole('dialog', { name: 'Terms of Service' })).toBeInTheDocument()
  for (const section of TERMS_OF_SERVICE_SECTIONS) {
    expect(terms).toHaveTextContent(section.body)
  }
  await done()
  expect(await open('Privacy Policy')).toHaveTextContent(PRIVACY_POLICY_TEXT)
})

test('the text takes the focus, and closing it returns to its button', async () => {
  renderDialog()
  expect(screen.getByRole('button', { name: /^Read Terms/ })).toHaveFocus()
  expect(await open('Privacy Policy')).toHaveFocus()
  await done()
  expect(screen.getByRole('button', { name: /^Read Privacy/ })).toHaveFocus()
})

test('Escape closes an open text first, and only then declines', async () => {
  renderDialog({ escapeDeclines: true })
  await open('Terms of Service')
  await userEvent.keyboard('{Escape}')
  expect(onDecline).not.toHaveBeenCalled()
  expect(screen.getByRole('dialog', { name: 'Updated' })).toBeInTheDocument()

  await userEvent.keyboard('{Escape}')
  expect(onDecline).toHaveBeenCalledTimes(1)
})

test('Escape does not decline when an answer is required', async () => {
  renderDialog()
  await userEvent.keyboard('{Escape}')
  expect(onDecline).not.toHaveBeenCalled()
})
