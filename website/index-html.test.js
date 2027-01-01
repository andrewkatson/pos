// The site-level link preview (issue #590): a texted https://smiling.social link
// must unfurl with a picture. These tags are static HTML no component renders,
// so nothing else would notice them pointing at a missing or mis-sized file.

import { existsSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const root = dirname(fileURLToPath(import.meta.url))
const page = new DOMParser().parseFromString(
  readFileSync(join(root, 'index.html'), 'utf-8'),
  'text/html',
)
const meta = name =>
  page.querySelector(`meta[property="${name}"], meta[name="${name}"]`)?.getAttribute('content')

describe('site link preview', () => {
  it('has an absolute image URL backed by a published PNG of the declared size', () => {
    const url = new URL(meta('og:image'))
    expect(url.origin).toBe('https://smiling.social')

    const png = readFileSync(join(root, 'public', url.pathname))
    expect(png.subarray(1, 4).toString('latin1')).toBe('PNG')
    // Width and height are the first two fields of the IHDR chunk.
    expect(String(png.readUInt32BE(16))).toBe(meta('og:image:width'))
    expect(String(png.readUInt32BE(20))).toBe(meta('og:image:height'))
  })

  it('uses the same image for a large Twitter card', () => {
    expect(meta('twitter:card')).toBe('summary_large_image')
    expect(meta('twitter:image')).toBe(meta('og:image'))
  })

  it('has an apple-touch-icon that exists', () => {
    const href = page.querySelector('link[rel="apple-touch-icon"]').getAttribute('href')
    expect(existsSync(join(root, 'public', href))).toBe(true)
  })
})
