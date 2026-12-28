//
//  OriginalPhoto.swift
//  Positive Only Social
//
//  A picked photo in full quality but without its metadata, for posts kept
//  uncompressed (issue #651), and the hash that identifies it.
//

import CryptoKit
import Foundation
import UIKit

enum OriginalPhoto {

    /// The photo as the author has it, minus metadata. A JPEG keeps its exact
    /// image data; any other format (HEIC, PNG) is converted at the best quality
    /// that fits `maxBytes`, never dropping below roughly what an ordinary
    /// upload starts at, so the result can still exceed `maxBytes`.
    static func jpeg(from data: Data, maxBytes: Int = .max) throws -> Data {
        if isJPEG(data) {
            return try strippingMetadata(from: data)
        }
        guard let image = UIImage(data: data), var best = image.jpegData(compressionQuality: 1) else {
            throw ImageUploadError.imageProcessingFailed
        }
        for quality in [0.95, 0.9] where best.count > maxBytes {
            if let smaller = image.jpegData(compressionQuality: quality) { best = smaller }
        }
        return best
    }

    /// The photo ready to upload, and its hash. Off the main actor, since a
    /// large photo takes a moment. Throws if it is over `maxBytes`.
    static func prepare(_ data: Data, maxBytes: Int = .max) async throws -> (jpeg: Data, sha256: String) {
        try await Task.detached(priority: .userInitiated) {
            let jpeg = try OriginalPhoto.jpeg(from: data, maxBytes: maxBytes)
            guard jpeg.count <= maxBytes else {
                throw ImageUploadError.tooLargeUncompressed(maxBytes: maxBytes)
            }
            return (jpeg, OriginalPhoto.sha256(of: jpeg))
        }.value
    }

    /// SHA-256 in lowercase hex, as the backend stores it.
    static func sha256(of data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    private static func isJPEG(_ data: Data) -> Bool {
        data.starts(with: [0xFF, 0xD8])
    }

    // MARK: - Metadata

    /// Returns the JPEG without its metadata (EXIF, GPS, comments, trailing
    /// data), keeping only the orientation. The image data is copied untouched.
    /// Throws if the file can't be parsed, so nothing unstripped is let through.
    ///
    /// A byte-for-byte port of backend/user_system/image_metadata.py: the hash
    /// only identifies a photo if every client and the server produce identical
    /// bytes for it. Change all four together.
    static func strippingMetadata(from data: Data) throws -> Data {
        let bytes = [UInt8](data)
        let count = bytes.count
        let malformed = ImageUploadError.imageProcessingFailed
        guard isJPEG(data) else { throw malformed }

        var kept: [ArraySlice<UInt8>] = []
        var orientation: UInt8?
        var ended = false
        var i = 2
        while !ended, i < count - 1 {
            guard bytes[i] == 0xFF else { throw malformed }
            let marker = bytes[i + 1]
            switch marker {
            case 0xFF: // fill byte
                kept.append(bytes[i..<i + 1])
                i += 1
            case 0xD8:
                throw malformed
            case 0xD9:
                kept.append(bytes[i..<i + 2])
                ended = true
            case 0x01, 0xD0...0xD7:
                kept.append(bytes[i..<i + 2])
                i += 2
            default:
                guard i + 4 <= count else { throw malformed }
                let length = Int(bytes[i + 2]) << 8 | Int(bytes[i + 3])
                guard length >= 2, i + 2 + length <= count else { throw malformed }
                let segment = i..<i + 2 + length
                i = segment.upperBound
                if marker == 0xE1, orientation == nil {
                    orientation = readOrientation(Array(bytes[segment]))
                }
                if marker == 0xFE { continue }
                if (0xE0...0xEF).contains(marker) {
                    kept.append(keptAppSegment(bytes[segment]))
                    continue
                }
                kept.append(bytes[segment])
                if marker == 0xDA {
                    // Image data runs until a marker that is neither a stuffed
                    // zero, fill nor a restart.
                    let start = i
                    while i < count - 1 {
                        let next = bytes[i + 1]
                        if bytes[i] == 0xFF, next != 0x00, next != 0xFF, !(0xD0...0xD7).contains(next) { break }
                        i += 1
                    }
                    kept.append(bytes[start..<i])
                }
            }
        }
        guard ended else { throw malformed }

        var out = Data([0xFF, 0xD8])
        if let orientation { out.append(contentsOf: orientationSegment(orientation)) }
        for part in kept { out.append(contentsOf: part) }
        return out
    }

    /// What to keep of an APPn segment, possibly nothing: a JFIF header without
    /// its thumbnail, an ICC color profile and the Adobe color transform. The
    /// same markers also carry thumbnails with their own EXIF and other private
    /// data.
    private static func keptAppSegment(_ segment: ArraySlice<UInt8>) -> ArraySlice<UInt8> {
        let marker = segment[segment.startIndex + 1]
        let payload = segment.dropFirst(4)
        switch marker {
        case 0xE0 where payload.starts(with: "JFIF\0".utf8) && payload.count >= 14:
            return [0xFF, 0xE0, 0x00, 0x10] + payload.prefix(12) + [0, 0]
        case 0xE2 where payload.starts(with: "ICC_PROFILE\0".utf8):
            return segment
        case 0xEE where payload.starts(with: "Adobe".utf8) && payload.count >= 12:
            return [0xFF, 0xEE, 0x00, 0x0E] + payload.prefix(12)
        default:
            return []
        }
    }

    /// The orientation (2-8) held in an APP1 segment, or nil if it has none.
    private static func readOrientation(_ segment: [UInt8]) -> UInt8? {
        // Marker, length, then "Exif\0\0" ahead of a TIFF block.
        let tiff = 10
        guard segment.count >= tiff + 8, Array(segment[4..<8]) == Array("Exif".utf8) else { return nil }
        let littleEndian = segment[tiff] == 0x49
        func read(_ offset: Int, _ size: Int) -> Int {
            let field = segment[offset..<offset + size]
            return (littleEndian ? Array(field.reversed()) : Array(field)).reduce(0) { $0 << 8 | Int($1) }
        }
        let directory = tiff + read(tiff + 4, 4)
        guard directory + 2 <= segment.count else { return nil }
        for index in 0..<read(directory, 2) {
            let entry = directory + 2 + index * 12
            guard entry + 12 <= segment.count else { return nil }
            if read(entry, 2) == 0x0112 {
                let value = read(entry + 8, 2)
                return (2...8).contains(value) ? UInt8(value) : nil
            }
        }
        return nil
    }

    /// An APP1 segment whose EXIF block holds nothing but the orientation.
    private static func orientationSegment(_ orientation: UInt8) -> [UInt8] {
        [0xFF, 0xE1, 0x00, 0x22, 0x45, 0x78, 0x69, 0x66, 0x00, 0x00, 0x4D, 0x4D, 0x00, 0x2A,
         0x00, 0x00, 0x00, 0x08, 0x00, 0x01, 0x01, 0x12, 0x00, 0x03, 0x00, 0x00, 0x00, 0x01,
         0x00, orientation, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]
    }
}
