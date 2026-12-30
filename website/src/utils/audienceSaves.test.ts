import { expect, test, vi } from 'vitest'
import { dropWaitingSaves, saveInOrder } from './audienceSaves'

test('saves of one item run one at a time, and a failure does not hold up the next', async () => {
  let failFirst: (reason: Error) => void = () => {}
  const first = saveInOrder('p1', () => new Promise((_, reject) => (failFirst = reject)))
  const send = vi.fn(async () => 'saved')
  const second = saveInOrder('p1', send)

  // Another item doesn't wait.
  await expect(saveInOrder('p2', async () => 'other')).resolves.toBe('other')
  expect(send).not.toHaveBeenCalled()

  failFirst(new Error('No connection'))
  await expect(first).rejects.toThrow('No connection')
  await expect(second).resolves.toBe('saved')
})

test('a save still waiting when the session changes is never sent', async () => {
  let finishFirst: (value: string) => void = () => {}
  const first = saveInOrder('p1', () => new Promise<string>(resolve => (finishFirst = resolve)))
  const send = vi.fn(async () => 'saved')
  const second = saveInOrder('p1', send)

  dropWaitingSaves()
  finishFirst('saved')

  await expect(first).resolves.toBe('saved')
  await expect(second).rejects.toThrow('your session ended')
  expect(send).not.toHaveBeenCalled()
  // The new session's own saves go through.
  await expect(saveInOrder('p1', send)).resolves.toBe('saved')
})
