import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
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
