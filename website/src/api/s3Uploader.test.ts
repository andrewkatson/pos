import { afterEach, beforeEach, expect, test, vi } from 'vitest'

vi.mock('./client', () => ({ apiClient: { createUploadUrl: vi.fn() } }))

import { apiClient } from './client'
import { uploadPostImage } from './s3Uploader'

// The smallest thing the stripper accepts: a comment to drop, then the end.
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xfe, 0x00, 0x04, 0x68, 0x69, 0xff, 0xd9])
const STRIPPED = [0xff, 0xd8, 0xff, 0xd9]
const file = new File([JPEG], 'a.jpg', { type: 'image/jpeg' })
const put = vi.fn()

// jsdom has no Blob.arrayBuffer; every browser we support does.
Blob.prototype.arrayBuffer ??= function (this: Blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as ArrayBuffer)
    reader.onerror = () => reject(reader.error)
    reader.readAsArrayBuffer(this)
  })
}

beforeEach(() => {
  put.mockReset().mockResolvedValue({ ok: true })
  vi.stubGlobal('fetch', put)
  vi.mocked(apiClient.createUploadUrl).mockResolvedValue({
    upload_url: 'http://up',
    image_url: 'http://img',
  })
})
afterEach(() => vi.unstubAllGlobals())

test('an uncompressed photo is sent as is, without its metadata', async () => {
  const result = await uploadPostImage(file, 100)
  const body: Blob = put.mock.calls[0][1].body
  expect([...new Uint8Array(await body.arrayBuffer())]).toEqual(STRIPPED)
  expect(result.imageUrl).toBe('http://img')
  expect(result.imageSha256).toMatch(/^[0-9a-f]{64}$/)
})

test('an uncompressed photo over the limit is refused before uploading', async () => {
  await expect(uploadPostImage(file, 3)).rejects.toThrow(/larger than/)
  expect(put).not.toHaveBeenCalled()
})

test('a photo that cannot be stripped is never sent uncompressed', async () => {
  const broken = new File([JPEG.subarray(0, 8)], 'a.jpg')
  await expect(uploadPostImage(broken, 100)).rejects.toThrow()
  expect(put).not.toHaveBeenCalled()
})

test.each([undefined, 100])('a photo the browser cannot read says so (limit %s)', async limit => {
  vi.stubGlobal('createImageBitmap', vi.fn().mockRejectedValue(new Error('InvalidStateError')))
  const heic = new File([new Uint8Array([0, 0, 0, 24])], 'a.heic', { type: 'image/heic' })
  await expect(uploadPostImage(heic, limit)).rejects.toThrow(/JPEG or PNG/)
  expect(put).not.toHaveBeenCalled()
})
