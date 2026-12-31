import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

/**
 * Opens and closes both texts in the agreement dialog (issue #632), which
 * unlocks its agree button. jsdom has no layout, so every text "fits" and
 * counts as scrolled to the end; PolicyAgreementDialog.test.tsx covers scrolling.
 */
export async function readBothPolicies(): Promise<void> {
  for (const name of [/^Read Terms of Service/, /^Read Privacy Policy/]) {
    await userEvent.click(await screen.findByRole('button', { name }))
    await userEvent.click(screen.getByRole('button', { name: 'Done' }))
  }
}
