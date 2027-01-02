import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import {
  PasskeyCancelledError,
  PasskeyExistsError,
  createPasskey,
  getPasskey,
  isPasskeySupported,
  waitForAutofillPasskey,
} from './passkeys'

const CREDENTIAL = { id: 'cred', rawId: 'cred', type: 'public-key', response: { clientDataJSON: 'x' } }
const CREATION = { challenge: 'c' } as PublicKeyCredentialCreationOptionsJSON
const REQUEST = { challenge: 'c' } as PublicKeyCredentialRequestOptionsJSON

const create = vi.fn()
const get = vi.fn()
const conditional = vi.fn()

function named(name: string) {
  return Object.assign(new Error(name), { name })
}

beforeEach(() => {
  create.mockReset().mockResolvedValue({ toJSON: () => CREDENTIAL })
  get.mockReset().mockResolvedValue({ toJSON: () => CREDENTIAL })
  conditional.mockReset().mockResolvedValue(true)
  vi.stubGlobal(
    'PublicKeyCredential',
    Object.assign(function () {}, {
      parseCreationOptionsFromJSON: (o: unknown) => ({ parsed: o }),
      parseRequestOptionsFromJSON: (o: unknown) => ({ parsed: o }),
      isConditionalMediationAvailable: conditional,
    }),
  )
  vi.stubGlobal('navigator', { credentials: { create, get } })
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

test('a browser without the JSON helpers counts as unsupported', () => {
  expect(isPasskeySupported()).toBe(true)
  vi.stubGlobal('PublicKeyCredential', function () {})
  expect(isPasskeySupported()).toBe(false)
  vi.stubGlobal('PublicKeyCredential', undefined)
  expect(isPasskeySupported()).toBe(false)
})

test('create and get pass the options through and return the JSON form', async () => {
  await expect(createPasskey(CREATION)).resolves.toEqual(CREDENTIAL)
  expect(create).toHaveBeenCalledWith({ publicKey: { parsed: CREATION } })
  await expect(getPasskey(REQUEST)).resolves.toEqual(CREDENTIAL)
  expect(get).toHaveBeenCalledWith({ publicKey: { parsed: REQUEST } })
})

test('browser refusals become our own errors', async () => {
  create.mockRejectedValueOnce(named('NotAllowedError'))
  await expect(createPasskey(CREATION)).rejects.toBeInstanceOf(PasskeyCancelledError)
  create.mockRejectedValueOnce(named('InvalidStateError'))
  await expect(createPasskey(CREATION)).rejects.toBeInstanceOf(PasskeyExistsError)
  get.mockResolvedValueOnce(null)
  await expect(getPasskey(REQUEST)).rejects.toBeInstanceOf(PasskeyCancelledError)
  get.mockRejectedValueOnce(named('SecurityError'))
  await expect(getPasskey(REQUEST)).rejects.toThrow('SecurityError')
})

describe('autofill', () => {
  /** Like the browser: pending until chosen, rejecting when aborted. */
  function pendingGet({ signal }: { signal: AbortSignal }) {
    return new Promise((_, reject) => {
      signal.addEventListener('abort', () => reject(named('AbortError')))
    })
  }

  test('resolves with the passkey the user picks', async () => {
    const result = await waitForAutofillPasskey(async () => REQUEST, new AbortController().signal)
    expect(result).toEqual(CREDENTIAL)
    expect(get.mock.calls[0][0].mediation).toBe('conditional')
  })

  test('does nothing where the browser cannot offer it', async () => {
    conditional.mockResolvedValue(false)
    const fetchOptions = vi.fn()
    await expect(waitForAutofillPasskey(fetchOptions, new AbortController().signal)).resolves.toBeNull()
    expect(fetchOptions).not.toHaveBeenCalled()
  })

  test('stays silent when the backend cannot be reached', async () => {
    const offline = () => Promise.reject(new Error('offline'))
    await expect(waitForAutofillPasskey(offline, new AbortController().signal)).resolves.toBeNull()
  })

  test('stops when aborted', async () => {
    get.mockImplementation(pendingGet)
    const stop = new AbortController()
    const result = waitForAutofillPasskey(async () => REQUEST, stop.signal)
    await vi.waitFor(() => expect(get).toHaveBeenCalled())
    stop.abort()
    await expect(result).resolves.toBeNull()
  })

  test('gets a fresh challenge before the old one expires', async () => {
    vi.useFakeTimers()
    get.mockImplementationOnce(pendingGet)
    const fetchOptions = vi.fn().mockResolvedValue(REQUEST)
    const result = waitForAutofillPasskey(fetchOptions, new AbortController().signal)
    await vi.advanceTimersByTimeAsync(4 * 60 * 1000 - 1)
    expect(fetchOptions).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    await expect(result).resolves.toEqual(CREDENTIAL)
    expect(fetchOptions).toHaveBeenCalledTimes(2)
  })
})
