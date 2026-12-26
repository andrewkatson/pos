import { expect, test } from 'vitest'
import { stripJpegMetadata } from './jpegMetadata'

// The same photo and expected hash are checked by the iOS and Android tests;
// both come from the backend's canonicalize_jpeg. It is a progressive JPEG with
// EXIF (camera make, orientation 6), a comment and trailing data.
const PHOTO =
  '/9j/4AAQSkZJRgABAQAAAQABAAD/4QA2RXhpZgAATU0AKgAAAAgAAgEPAAIAAAAHAAAAJgESAAMAAAABAAYAAAAAAABTcHlDYW0AAP/+AARoaf/bAEMADQkKCwoIDQsKCw4ODQ8TIBUTEhITJxweFyAuKTEwLiktLDM6Sj4zNkY3LC1AV0FGTE5SU1IyPlphWlBgSlFST//bAEMBDg4OExETJhUVJk81LTVPT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT09PT//CABEIAAQACAMBIgACEQEDEQH/xAAVAAEBAAAAAAAAAAAAAAAAAAAABf/EABUBAQEAAAAAAAAAAAAAAAAAAAQG/9oADAMBAAIQAxAAAAGeBUn/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAEFAn//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAEDAQE/AX//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAECAQE/AX//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAY/An//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/IX//2gAMAwEAAgADAAAAEA//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAEDAQE/EH//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAECAQE/EH//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/EH//2WxvY2F0aW9u'
const STRIPPED_SHA256 = '726f91bc6bfa02c09a13911ad89f01ad5387cc43b24f257e1949a7aa07366f94'

const photo = () => Uint8Array.from(atob(PHOTO), char => char.charCodeAt(0))
const text = (data: Uint8Array) => new TextDecoder('latin1').decode(data)

async function sha256(data: Uint8Array<ArrayBuffer>) {
  const digest = await crypto.subtle.digest('SHA-256', data)
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('')
}

test('strips to exactly the bytes the backend expects', async () => {
  expect(text(photo())).toContain('SpyCam')
  const stripped = stripJpegMetadata(photo())
  expect(await sha256(stripped)).toBe(STRIPPED_SHA256)
  expect(text(stripped)).not.toContain('SpyCam')
  expect(text(stripped)).not.toContain('location')
})

test('leaves an already clean photo alone', async () => {
  expect(await sha256(stripJpegMetadata(stripJpegMetadata(photo())))).toBe(STRIPPED_SHA256)
})

test('refuses what it cannot parse', () => {
  expect(() => stripJpegMetadata(new Uint8Array([1, 2, 3]))).toThrow()
  expect(() => stripJpegMetadata(photo().subarray(0, 300))).toThrow()
})
