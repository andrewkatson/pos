//
//  ImageDownsampling.swift
//  Positive Only Social
//

import CoreGraphics
import Kingfisher
import SwiftUI

/// Decode-size caps for the Kingfisher-backed image views.
///
/// Without a processor Kingfisher decodes every photo at full resolution, so a
/// 12 MP camera shot (4032x3024) became a ~48 MB bitmap even for a 32pt avatar
/// or a third-of-the-screen grid tile. ImageIO's hardware path can't produce a
/// buffer that size in RGBA and logs "CVPixelBufferCreate returned err -6680"
/// before falling back to a slow software decode, and the oversized bitmaps
/// thrash Kingfisher's memory cache — which is why iOS loaded images far slower
/// than Android, whose Coil loader decodes to the view's size by default.
enum ImageDownsampling {
    /// `DownsamplingImageProcessor` caps the image's *long* edge, but the grid
    /// and avatars crop with `scaledToFill`, so the *short* edge has to cover
    /// the view. Overshooting by 2x keeps photos up to a 2:1 aspect ratio sharp.
    static let fillOverscan: CGFloat = 2

    /// Long-edge cap for the post detail view, which fits the photo inside a
    /// full-width square. Matches the compression Lambda's cap, so it only ever
    /// shrinks the full-resolution fallback (or a pre-cap compressed copy).
    static let detailMaxPixelSize: CGFloat = 1440

    /// The long-edge pixel cap for a photo cropped to fill a view whose longer
    /// side is `pointSize` points on a screen of the given `scale`.
    /// Falls back to the detail cap for an unmeasured (zero-size) view rather
    /// than asking ImageIO for a zero-pixel thumbnail.
    static func maxPixelSize(toFill pointSize: CGFloat, scale: CGFloat) -> CGFloat {
        guard pointSize > 0 else { return detailMaxPixelSize }
        return pointSize * scale * fillOverscan
    }
}

extension KFImage {
    /// Decodes the image straight to at most `maxPixelSize` pixels on its long
    /// edge via ImageIO's thumbnail API, so the full-size bitmap is never built.
    /// The downloaded original is disk-cached too, so another view of the same
    /// image at a different size (grid tile → detail view) reuses the download —
    /// as long as the image was loaded through `SignedImageURL`, whose cache key
    /// ignores the per-response signature.
    func downsampled(toMaxPixelSize maxPixelSize: CGFloat) -> KFImage {
        // The processor's size is in points multiplied by the `scaleFactor`
        // option, which defaults to 1, so this size is in pixels.
        setProcessor(DownsamplingImageProcessor(size: CGSize(width: maxPixelSize, height: maxPixelSize)))
            .cacheOriginalImage()
    }
}

/// Builds the Kingfisher source for a CloudFront-signed image URL.
///
/// The backend signs every image URL it returns with a fresh `Expires` and
/// `Signature` (`cloudfront.py`), so the same photo arrives under a different
/// URL on every feed refresh and detail fetch. Kingfisher caches by URL by
/// default, so each of those re-downloaded the image. Keying the cache on the
/// URL minus its query string (domain + object key) lets every signed copy of
/// a photo share one cache entry, while the request still uses the signed URL.
/// The compressed and original CloudFront domains differ, so their copies stay
/// separate entries.
enum SignedImageURL {
    static func source(for urlString: String) -> Source? {
        guard let url = URL(string: urlString) else { return nil }
        return .network(KF.ImageResource(downloadURL: url, cacheKey: cacheKey(for: url)))
    }

    /// The URL without its signature, which every response renews: the same as
    /// long as the image is.
    static func unsigned(_ urlString: String) -> String {
        URL(string: urlString).map(cacheKey(for:)) ?? urlString
    }

    static func cacheKey(for url: URL) -> String {
        guard var components = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            return url.absoluteString
        }
        components.query = nil
        components.fragment = nil
        return components.string ?? url.absoluteString
    }
}
