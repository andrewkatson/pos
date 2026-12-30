// Lossless JPEG metadata stripping, for photos uploaded uncompressed (issue
// #651). A byte-for-byte port of backend/user_system/image_metadata.py: the
// result is hashed, and the hash only identifies a photo if every client and
// the server produce identical bytes for it. Change all four together.

const ORIENTATION_TAG = 0x0112

export function isJpeg(data: Uint8Array): boolean {
  return data.length >= 2 && data[0] === 0xff && data[1] === 0xd8
}

/** The orientation (2-8) held in an APP1 segment, or null if it has none. */
function readOrientation(segment: Uint8Array): number | null {
  // Marker, length, then "Exif\0\0" ahead of a TIFF block.
  const tiff = 10
  if (segment.length < tiff + 8 || String.fromCharCode(...segment.subarray(4, 8)) !== 'Exif') {
    return null
  }
  const view = new DataView(segment.buffer, segment.byteOffset, segment.byteLength)
  const littleEndian = segment[tiff] === 0x49
  const directory = tiff + view.getUint32(tiff + 4, littleEndian)
  if (directory + 2 > segment.length) return null
  const entries = view.getUint16(directory, littleEndian)
  for (let i = 0; i < entries; i++) {
    const entry = directory + 2 + i * 12
    if (entry + 12 > segment.length) return null
    if (view.getUint16(entry, littleEndian) === ORIENTATION_TAG) {
      const value = view.getUint16(entry + 8, littleEndian)
      return value >= 2 && value <= 8 ? value : null
    }
  }
  return null
}

/**
 * What to keep of an APPn segment, or null for nothing: a JFIF header without
 * its thumbnail, an ICC color profile and the Adobe color transform. The same
 * markers also carry thumbnails with their own EXIF and other private data.
 */
function keptAppSegment(segment: Uint8Array): Uint8Array | null {
  const payload = segment.subarray(4)
  const startsWith = (name: string) =>
    String.fromCharCode(...payload.subarray(0, name.length)) === name
  switch (segment[1]) {
    case 0xe0:
      if (!startsWith('JFIF\0') || payload.length < 14) return null
      return Uint8Array.of(0xff, 0xe0, 0x00, 0x10, ...payload.subarray(0, 12), 0, 0)
    case 0xe2:
      return startsWith('ICC_PROFILE\0') ? segment : null
    case 0xee:
      if (!startsWith('Adobe') || payload.length < 12) return null
      return Uint8Array.of(0xff, 0xee, 0x00, 0x0e, ...payload.subarray(0, 12))
    default:
      return null
  }
}

/** An APP1 segment whose EXIF block holds nothing but the orientation. */
function orientationSegment(orientation: number): number[] {
  return [
    0xff, 0xe1, 0x00, 0x22, 0x45, 0x78, 0x69, 0x66, 0x00, 0x00, 0x4d, 0x4d, 0x00, 0x2a,
    0x00, 0x00, 0x00, 0x08, 0x00, 0x01, 0x01, 0x12, 0x00, 0x03, 0x00, 0x00, 0x00, 0x01,
    0x00, orientation, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
  ]
}

/**
 * Returns the JPEG without its metadata (EXIF, GPS, comments, trailing data),
 * keeping only the orientation. The image data is copied untouched. Throws if
 * the file can't be parsed, so nothing unstripped is ever let through.
 */
export function stripJpegMetadata(data: Uint8Array): Uint8Array<ArrayBuffer> {
  if (!isJpeg(data)) throw new Error('Not a JPEG')
  const kept: Uint8Array[] = []
  let orientation: number | null = null
  let i = 2
  let ended = false

  while (!ended && i < data.length - 1) {
    if (data[i] !== 0xff) throw new Error('Malformed JPEG')
    const marker = data[i + 1]
    if (marker === 0xff) {
      kept.push(data.subarray(i, i + 1))
      i += 1
    } else if (marker === 0xd8) {
      throw new Error('Malformed JPEG')
    } else if (marker === 0xd9) {
      kept.push(data.subarray(i, i + 2))
      ended = true
    } else if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) {
      kept.push(data.subarray(i, i + 2))
      i += 2
    } else {
      if (i + 4 > data.length) throw new Error('Malformed JPEG')
      const length = data[i + 2] * 256 + data[i + 3]
      if (length < 2 || i + 2 + length > data.length) throw new Error('Malformed JPEG')
      const segment = data.subarray(i, i + 2 + length)
      i += 2 + length
      if (marker === 0xe1) orientation ??= readOrientation(segment)
      if (marker === 0xfe) continue
      if (marker >= 0xe0 && marker <= 0xef) {
        const app = keptAppSegment(segment)
        if (app) kept.push(app)
        continue
      }
      kept.push(segment)
      if (marker === 0xda) {
        // Image data runs until a marker that is neither a stuffed zero, fill
        // nor a restart.
        const start = i
        while (
          i < data.length - 1 &&
          !(
            data[i] === 0xff &&
            data[i + 1] !== 0x00 &&
            data[i + 1] !== 0xff &&
            !(data[i + 1] >= 0xd0 && data[i + 1] <= 0xd7)
          )
        ) {
          i += 1
        }
        kept.push(data.subarray(start, i))
      }
    }
  }
  if (!ended) throw new Error('Malformed JPEG')

  const head = [0xff, 0xd8, ...(orientation === null ? [] : orientationSegment(orientation))]
  const out = new Uint8Array(kept.reduce((total, part) => total + part.length, head.length))
  out.set(head)
  let offset = head.length
  for (const part of kept) {
    out.set(part, offset)
    offset += part.length
  }
  return out
}
