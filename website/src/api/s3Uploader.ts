// Uploads a picked photo to S3 and returns its public URL, mirroring the native
// clients' uploader (ios/.../uploader/AWSManager.swift and
// android/.../data/uploader/ImageUploader.kt).
//
// The site used to hold unauthenticated Cognito guest credentials and write to
// the bucket with the AWS SDK, but that identity pool allowed anonymous writes
// to arbitrary keys (issue #310). Now the backend picks the object key (scoped
// to the authenticated user) and signs a short-lived presigned PUT URL for
// exactly that key and content type, so the browser holds no AWS credentials.
//
// NOTE: a browser PUT requires the S3 bucket to allow the site's origin via CORS
// (the native SDKs aren't subject to CORS). The bucket's CORS policy must permit
// PUT from wherever the web app is served.

import { apiClient } from './client'
import { isJpeg, stripJpegMetadata } from '../utils/jpegMetadata'

const MAX_SIZE_BYTES = 10 * 1024 * 1024 // 10 MB, matching the native uploaders.

// The presigned URL is signed over this exact content type; sending anything
// else makes S3 reject the signature.
const CONTENT_TYPE = 'image/jpeg'

/**
 * Uploads an image file to S3 via a backend-issued presigned PUT URL and
 * returns the public URL of the object.
 *
 * @param file The image picked by the user.
 */
export async function uploadImage(file: File): Promise<string> {
  return putImage(await compressImage(file, MAX_SIZE_BYTES))
}

async function putImage(body: Blob): Promise<string> {
  const { upload_url, image_url } = await apiClient.createUploadUrl()

  const response = await fetch(upload_url, {
    method: 'PUT',
    headers: { 'Content-Type': CONTENT_TYPE },
    body,
  })
  if (!response.ok) {
    throw new Error(`The image upload was rejected (HTTP ${response.status}).`)
  }

  return image_url
}

export interface UploadedPostImage {
  imageUrl: string
  /** Hash of the original photo; absent if it could not be computed. */
  imageSha256?: string
}

/**
 * Uploads a post's photo, compressed like any other or, with
 * `maxUncompressedBytes`, as the original (issue #651). Either way the
 * original's hash comes back, so it can be recognized if uploaded later.
 */
export async function uploadPostImage(
  file: File,
  maxUncompressedBytes?: number,
): Promise<UploadedPostImage> {
  if (maxUncompressedBytes === undefined) {
    // The hash only helps a future re-upload, so never lose a post over it.
    const imageSha256 = await originalJpeg(file, Infinity)
      .then(sha256Hex)
      .catch(() => undefined)
    return { imageUrl: await uploadImage(file), imageSha256 }
  }

  const original = await originalJpeg(file, maxUncompressedBytes)
  if (original.size > maxUncompressedBytes) {
    const limit = Math.floor(maxUncompressedBytes / (1024 * 1024))
    throw new Error(
      `This photo is larger than ${limit} MB. Turn off “Keep uncompressed” to share it.`,
    )
  }
  const imageSha256 = await sha256Hex(original)
  return { imageUrl: await putImage(original), imageSha256 }
}

/**
 * The photo as the author has it, minus metadata. A JPEG keeps its exact image
 * data; any other format is converted at the best quality that fits
 * `maxSizeBytes`, never dropping below what an ordinary upload starts at.
 */
async function originalJpeg(file: File, maxSizeBytes: number): Promise<Blob> {
  const data = new Uint8Array(await file.arrayBuffer())
  if (isJpeg(data)) {
    return new Blob([stripJpegMetadata(data)], { type: CONTENT_TYPE })
  }
  const bitmap = await decodeImage(file)
  try {
    let blob = await encodeJpeg(bitmap, bitmap.width, bitmap.height, 1)
    for (const quality of [0.95, 0.9]) {
      if (blob.size <= maxSizeBytes) break
      blob = await encodeJpeg(bitmap, bitmap.width, bitmap.height, quality)
    }
    return blob
  } finally {
    bitmap.close()
  }
}

/** Browsers differ in what they can read: most can't open HEIC, for one. */
async function decodeImage(file: File): Promise<ImageBitmap> {
  try {
    return await createImageBitmap(file)
  } catch {
    throw new Error('This browser can’t open that photo. Try a JPEG or PNG version of it.')
  }
}

async function sha256Hex(blob: Blob): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('')
}

/**
 * Re-encodes the image as JPEG and, if it exceeds `maxSizeBytes`, iteratively
 * lowers quality and then downscales until it fits — the same strategy the
 * native uploaders use.
 *
 * Re-encoding through a canvas also strips the photo's metadata: the output
 * blob carries no EXIF, so the camera's GPS coordinates never reach the source
 * bucket (issue #346). Do not add a fast path that uploads the original file
 * untouched — that would leak that metadata. (`originalJpeg` strips it instead.)
 */
async function compressImage(file: File, maxSizeBytes: number): Promise<Blob> {
  const bitmap = await decodeImage(file)
  try {
    let width = bitmap.width
    let height = bitmap.height
    let quality = 0.9

    let blob = await encodeJpeg(bitmap, width, height, quality)

    // 1. Reduce quality.
    while (blob.size > maxSizeBytes && quality > 0.1) {
      quality -= 0.1
      blob = await encodeJpeg(bitmap, width, height, quality)
    }

    // 2. Still too big — progressively downscale at the lowest quality.
    while (blob.size > maxSizeBytes && width > 1 && height > 1) {
      width = Math.max(1, Math.floor(width * 0.9))
      height = Math.max(1, Math.floor(height * 0.9))
      blob = await encodeJpeg(bitmap, width, height, quality)
    }

    return blob
  } finally {
    bitmap.close()
  }
}

function encodeJpeg(
  bitmap: ImageBitmap,
  width: number,
  height: number,
  quality: number,
): Promise<Blob> {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) {
    return Promise.reject(new Error('Could not get a 2D canvas context'))
  }
  ctx.drawImage(bitmap, 0, 0, width, height)
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      blob => (blob ? resolve(blob) : reject(new Error('Image encoding failed'))),
      'image/jpeg',
      quality,
    )
  })
}
