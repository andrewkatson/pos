import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { expect, test } from 'vitest'
import AnchoredMenu, { AnchoredMenuItem } from './AnchoredMenu'
import Modal from './Modal'

function Page({ open }: { open: boolean }) {
  return (
    <>
      <header>
        <button>Outside</button>
      </header>
      <main>
        <button>Beside</button>
        <div inert>
          <button>Already inert</button>
        </div>
        {open && (
          <Modal title="Question">
            <button>Answer</button>
          </Modal>
        )}
      </main>
    </>
  )
}

const isInert = (name: string) => screen.getByText(name).closest('[inert]') !== null

test('keeps everything but the dialog inert while it is open', () => {
  const { rerender } = render(<Page open />)
  expect(isInert('Answer')).toBe(false)
  expect(isInert('Beside')).toBe(true)
  expect(isInert('Outside')).toBe(true)

  rerender(<Page open={false} />)
  expect(isInert('Beside')).toBe(false)
  expect(isInert('Outside')).toBe(false)
  expect(isInert('Already inert')).toBe(true)
})

function Opener({ autoFocus }: { autoFocus: boolean }) {
  const [open, setOpen] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  return (
    <>
      <button onClick={() => setOpen(true)}>Open</button>
      <button aria-haspopup="menu" aria-expanded={menuOpen} onClick={() => setMenuOpen(true)}>
        Options
      </button>
      {menuOpen && (
        <AnchoredMenu anchor={{ top: 0, bottom: 0, right: 0 }} label="Options" onDismiss={() => setMenuOpen(false)}>
          <AnchoredMenuItem
            onClick={() => {
              setMenuOpen(false)
              setOpen(true)
            }}
          >
            Row
          </AnchoredMenuItem>
        </AnchoredMenu>
      )}
      {open && (
        <Modal title="Question">
          <button autoFocus={autoFocus} onClick={() => setOpen(false)}>
            Close
          </button>
        </Modal>
      )}
    </>
  )
}

test('takes the focus and returns it to the button that opened it', async () => {
  render(<Opener autoFocus={false} />)
  await userEvent.click(screen.getByText('Open'))
  expect(screen.getByRole('dialog')).toHaveFocus()
  await userEvent.click(screen.getByText('Close'))
  await waitFor(() => expect(screen.getByText('Open')).toHaveFocus())
})

test('opened from a menu, it returns the focus to the button of that menu', async () => {
  render(<Opener autoFocus />)
  await userEvent.click(screen.getByRole('button', { name: 'Options' }))
  await userEvent.click(screen.getByText('Row'))
  expect(screen.getByText('Close')).toHaveFocus()
  await userEvent.click(screen.getByText('Close'))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Options' })).toHaveFocus())
})
